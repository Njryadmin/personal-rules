
#!/usr/bin/env pwsh
<#
.SYNOPSIS
    上游规则集同步 / 归一化 / 冲突消解 / 产物生成引擎。

.DESCRIPTION
    1. 读取 config/sources.json 登记表，按 CDN 顺序拉取上游规则
    2. 归一化为统一的 classical 规则行（DOMAIN-SUFFIX / DOMAIN / IP-CIDR ...）
    3. 按 config/policy.json 的优先级做跨源冲突消解（广告 > 专用分组 > GFW > 国内）
    4. 输出 dist/rules/*.list、dist/mihomo/profile.yaml、dist/shadowrocket/*.sgmodule

    本脚本只依赖 PowerShell 7+ 内置能力，GitHub Actions 的 ubuntu / windows
    runner 均自带 pwsh，可直接使用。

.EXAMPLE
    pwsh -File scripts/sync.ps1 -Refresh
#>
[CmdletBinding()]
param(
    [switch]$Refresh,
    [switch]$SkipRender,
    [string]$ConfigDir,
    [string]$OutDir
)

$ErrorActionPreference = 'Stop'
$ProgressPreference    = 'SilentlyContinue'

$RepoRoot  = Split-Path -Parent $PSScriptRoot
if (-not $ConfigDir) { $ConfigDir = Join-Path $RepoRoot 'config' }
if (-not $OutDir)   { $OutDir   = Join-Path $RepoRoot 'dist' }
$CacheDir  = Join-Path $RepoRoot '.cache'
New-Item -ItemType Directory -Force -Path $CacheDir | Out-Null

$repoCfg = Get-Content (Join-Path $ConfigDir 'repo.json')   -Raw -Encoding UTF8 | ConvertFrom-Json
$srcCfg  = Get-Content (Join-Path $ConfigDir 'sources.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$polCfg  = Get-Content (Join-Path $ConfigDir 'policy.json')  -Raw -Encoding UTF8 | ConvertFrom-Json

$NL = [string][char]10

# ---------------------------------------------------------------- 常量
$ClassicalTypes = @(
    'DOMAIN','DOMAIN-SUFFIX','DOMAIN-KEYWORD','IP-CIDR','IP-CIDR6','IP-ASN',
    'GEOIP','GEOSITE','PROCESS-NAME','SRC-IP-CIDR','DST-PORT','SRC-PORT',
    'IN-PORT','IN-TYPE','IN-USER','RULE-SET'
)
$TypePattern = '^(' + (($ClassicalTypes | ForEach-Object { [regex]::Escape($_) }) -join '|') + '),'
$DomainPattern = '^(?i)[a-z0-9]([a-z0-9\-_]*[a-z0-9])?(\.[a-z0-9]([a-z0-9\-_]*[a-z0-9])?)+$'
# 单标签（TLD 级）后缀：bett-rules 的 geolocation-!cn / geolocation-cn 等集合里有 `+.ac`、`+.apple` 这类
# 顶级域级别的条目，没有点号；如果按 $DomainPattern 判断会被静默丢掉，所以单独给一条只接受 +. / *. 前缀的模式
$LabelPattern = '^(?i)[a-z0-9]([a-z0-9\-_]*[a-z0-9])?$'
$Cidr4Pattern = '^(\d{1,3}\.){3}\d{1,3}/\d{1,2}$'
$Cidr6Pattern = '^[0-9a-fA-F:]+(/\d{1,3})?$'

# ---------------------------------------------------------------- 工具函数
function Get-UrlHash {
    param([string]$Url)
    $md5 = [System.Security.Cryptography.MD5]::Create()
    $bytes = $md5.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($Url))
    return ([System.BitConverter]::ToString($bytes)).Replace('-','').ToLower()
}

function Convert-LineToCanonical {
    <# 把任意上游条目转成 classical 规则行；无法识别返回 $null #>
    param([string]$Raw)

    $s = $Raw.Trim()
    if (-not $s) { return $null }
    if ($s.StartsWith('#') -or $s.StartsWith('!') -or $s.StartsWith(';')) { return $null }
    if ($s.StartsWith('[') -or $s.StartsWith('{')) { return $null }

    # YAML payload 列表项： - 'x'  /  - x
    if ($s -match '^-\s+(.+)$') { $s = $Matches[1].Trim() }
    if (($s.StartsWith("'") -and $s.EndsWith("'")) -or ($s.StartsWith('"') -and $s.EndsWith('"'))) {
        $s = $s.Substring(1, $s.Length - 2).Trim()
    }
    if (-not $s) { return $null }
    if ($s.StartsWith('#')) { return $null }

    # 1) 已经是 classical
    if ($s -match $TypePattern) { return $s }

    # 2) 裸 IPv4 CIDR
    if ($s -match $Cidr4Pattern) { return 'IP-CIDR,' + $s }

    # 3) 裸 IPv6 CIDR
    if ($s -match ':' -and $s -match $Cidr6Pattern) { return 'IP-CIDR6,' + $s }

    # 4) 裸域名（支持 +. / *. 前缀）
    $d = $s
    $hadPrefix = $false
    if ($d.StartsWith('+.')) { $d = $d.Substring(2); $hadPrefix = $true }
    elseif ($d.StartsWith('*.')) { $d = $d.Substring(2); $hadPrefix = $true }
    if ($d -match $DomainPattern) { return 'DOMAIN-SUFFIX,' + $d.ToLower() }
    # 4b) TLD 级后缀（+.ac / *.apple）：只有显式带前缀时才接受，避免把任意裸单词当成域名后缀
    if ($hadPrefix -and $d -match $LabelPattern) { return 'DOMAIN-SUFFIX,' + $d.ToLower() }

    return $null
}

function Test-ParseAllowed {
    param([string]$Parse, [string]$Canonical)
    switch ($Parse) {
        'classical' { return ($Canonical -match $TypePattern) }
        'ipcidr'    { return ($Canonical -match '^(IP-CIDR|IP-CIDR6),') }
        'domain'    { return ($Canonical -match '^(DOMAIN|DOMAIN-SUFFIX|IP-CIDR|IP-CIDR6),') }
        'yaml'      { return $true }
        default     { return $true }
    }
}

function Test-CoveredByDomain {
    <# 候选域名是否被给定的 suffix/exact 集合覆盖（含父域匹配） #>
    param(
        [string]$Domain,
        [hashtable]$SuffixSet,
        [hashtable]$ExactSet,
        [bool]$AsSuffix
    )
    if ($ExactSet.ContainsKey($Domain) -and -not $AsSuffix) { return $true }
    if ($SuffixSet.ContainsKey($Domain)) { return $true }
    if ($AsSuffix) {
        $parts = $Domain.Split('.')
        for ($i = 1; $i -lt ($parts.Count - 1); $i++) {
            $anc = ($parts[$i..($parts.Count - 1)] -join '.')
            if ($SuffixSet.ContainsKey($anc)) { return $true }
        }
    }
    return $false
}

# ---------------------------------------------------------------- 1. 拉取
Write-Host '[1/5] 拉取上游规则源 ...' -ForegroundColor Cyan

$jobs = @()
foreach ($s in $srcCfg.sources) {
    if ($s.enabled -eq $false) { continue }
    $jobs += [PSCustomObject]@{
        id = $s.id; url = $s.url; parse = $s.parse; out = @($s.out); upstream = $s.upstream
    }
}
Write-Host ("      启用源 {0} 个" -f $jobs.Count)

$results = $jobs | ForEach-Object -ThrottleLimit 4 -Parallel {
    $j    = $_
    $dir  = $using:CacheDir
    $md5  = [System.Security.Cryptography.MD5]::Create()
    $hash = ([System.BitConverter]::ToString($md5.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($j.url)))).Replace('-','').ToLower()
    $file = Join-Path $dir ($hash + '.txt')
    $txt  = ''
    $err  = $null
    try {
        if ($using:Refresh -or -not (Test-Path $file)) {
            $attempt = 0
            while ($attempt -lt 3) {
                $attempt++
                try {
                    $resp = Invoke-WebRequest -Uri $j.url -TimeoutSec 60 -UserAgent 'Mozilla/5.0 (compatible; clash-rules-sync/1.0)' -MaximumRedirection 8
                    $txt = if ($resp.Content -is [byte[]]) {
                        [System.Text.Encoding]::UTF8.GetString($resp.Content)
                    } else {
                        [string]$resp.Content
                    }
                    [System.IO.File]::WriteAllText($file, $txt, [System.Text.UTF8Encoding]::new($false))
                    $err = $null
                    break
                } catch {
                    $err = $_.Exception.Message
                    Start-Sleep -Milliseconds (700 * $attempt)
                }
            }
        } else {
            $txt = [System.IO.File]::ReadAllText($file)
        }
    } catch {
        $err = $_.Exception.Message
        if (Test-Path $file) { $txt = [System.IO.File]::ReadAllText($file) }
    }
    [PSCustomObject]@{
        id = $j.id; url = $j.url; parse = $j.parse; out = $j.out
        upstream = $j.upstream; text = $txt; err = $err
        bytes = $txt.Length
    }
}

$failed = @($results | Where-Object { $_.err -and $_.bytes -eq 0 })
if ($failed.Count -gt 0) {
    Write-Host ("      失败 {0} 个：" -f $failed.Count) -ForegroundColor Yellow
    foreach ($f in $failed) { Write-Host ("        - {0}: {1}" -f $f.id, $f.err) -ForegroundColor DarkYellow }
}

# ---------------------------------------------------------------- 2. 归一化
Write-Host '[2/5] 归一化与去重 ...' -ForegroundColor Cyan

$targets  = @{}
$sourcesOf = @{}
$perSource = @{}
foreach ($r in $results) {
    $lines = $r.text -split '\r?\n'
    $cnt = 0
    foreach ($ln in $lines) {
        $c = Convert-LineToCanonical -Raw $ln
        if (-not $c) { continue }
        if (-not (Test-ParseAllowed -Parse $r.parse -Canonical $c)) { continue }
        $cnt++
        foreach ($t in $r.out) {
            if (-not $targets.ContainsKey($t)) {
                $targets[$t] = New-Object 'System.Collections.Generic.HashSet[string]'
                $sourcesOf[$t] = New-Object 'System.Collections.Generic.HashSet[string]'
            }
            [void]$targets[$t].Add($c)
            [void]$sourcesOf[$t].Add($r.upstream)
        }
    }
    $perSource[$r.id] = [PSCustomObject]@{ id = $r.id; upstream = $r.upstream; entries = $cnt; out = (@($r.out) -join '+'); bytes = $r.bytes }
}

# ---------------------------------------------------------------- 3. IP 归一化 + 冲突消解
Write-Host '[3/5] IP 归一化与跨源冲突消解 ...' -ForegroundColor Cyan

# 同一网段在 classical 里可能出现 "IP-CIDR,x" 与 "IP-CIDR,x,no-resolve" 两种写法，
# 语义不同（前者会触发域名解析比对，后者只匹配字面 IP）。
# 同一规则集内只保留一种：需要"域名解析后比对"的规则集保留前者，其余保留后者。
# 同一网段还可能同时存在多个不带 no-resolve 的变体（上游把 IPv6 写成 IP-CIDR,fc00::/7），
# 所以按网段聚合后再整组移除，不能每个网段只记一条。
$resolveIpTargets = @{}
foreach ($p in $polCfg.providers) {
    if ($p.resolveIps -eq $true) { $resolveIpTargets[$p.name] = $true }
}
$ipNormalized = 0
foreach ($name in @($targets.Keys)) {
    $set = $targets[$name]
    $plain = @{}
    $noRes = @{}
    foreach ($c in $set) {
        if ($c -match '^(IP-CIDR|IP-CIDR6),([^,]+)$') {
            $k = $Matches[2]
            if (-not $plain.ContainsKey($k)) { $plain[$k] = New-Object 'System.Collections.Generic.List[string]' }
            [void]$plain[$k].Add($c)
        }
        elseif ($c -match '^(IP-CIDR|IP-CIDR6),([^,]+),no-resolve$') {
            $k = $Matches[2]
            if (-not $noRes.ContainsKey($k)) { $noRes[$k] = New-Object 'System.Collections.Generic.List[string]' }
            [void]$noRes[$k].Add($c)
        }
    }
    if ($plain.Count -eq 0 -and $noRes.Count -eq 0) { continue }
    $preferResolve = $resolveIpTargets.ContainsKey($name)
    foreach ($k in @($plain.Keys)) {
        if (-not $noRes.ContainsKey($k)) { continue }
        if ($preferResolve) {
            foreach ($v in @($noRes[$k])) { [void]$set.Remove($v) }
        } else {
            foreach ($v in @($plain[$k])) { [void]$set.Remove($v); $ipNormalized++ }
        }
    }
}
Write-Host ("      合并重复 IP 写法 {0} 处" -f $ipNormalized)

function New-DomainIndex {
    param($Set)
    $suffix = @{}
    $exact  = @{}
    foreach ($c in $Set) {
        $i = $c.IndexOf(',')
        if ($i -lt 0) { continue }
        $type = $c.Substring(0, $i)
        $val  = $c.Substring($i + 1)
        if ($type -eq 'DOMAIN-SUFFIX') { $suffix[$val] = $true }
        elseif ($type -eq 'DOMAIN')    { $exact[$val]  = $true }
    }
    return @{ Suffix = $suffix; Exact = $exact }
}

$adsIndex   = New-DomainIndex -Set $targets['ads']
$cnIndex    = New-DomainIndex -Set $targets['cn']
$merge      = $polCfg.merge

$removedByAds = 0
$removedByCn  = 0

foreach ($name in @($targets.Keys)) {
    if ($name -eq 'ads' -or $name -eq 'ads-lite') { continue }
    $set = $targets[$name]
    $toRemove = New-Object 'System.Collections.Generic.List[string]'

    foreach ($c in $set) {
        $i = $c.IndexOf(',')
        if ($i -lt 0) { continue }
        $type = $c.Substring(0, $i)
        if ($type -ne 'DOMAIN' -and $type -ne 'DOMAIN-SUFFIX') { continue }
        $val = $c.Substring($i + 1)

        if ($adsIndex.Suffix.Count -gt 0 -or $adsIndex.Exact.Count -gt 0) {
            if (Test-CoveredByDomain -Domain $val -SuffixSet $adsIndex.Suffix -ExactSet $adsIndex.Exact -AsSuffix ($type -eq 'DOMAIN-SUFFIX')) {
                $toRemove.Add($c); continue
            }
        }

        # GFW proxy 与国内清单冲突时，国内优先（cnWinOverProxy）
        if ($name -eq 'proxy' -and $merge.cnWinOverProxy) {
            if ($cnIndex.Suffix.Count -gt 0 -or $cnIndex.Exact.Count -gt 0) {
                if (Test-CoveredByDomain -Domain $val -SuffixSet $cnIndex.Suffix -ExactSet $cnIndex.Exact -AsSuffix ($type -eq 'DOMAIN-SUFFIX')) {
                    $toRemove.Add($c); continue
                }
            }
        }
    }
    foreach ($r in $toRemove) { [void]$set.Remove($r) }
    if ($name -eq 'proxy') { $removedByCn += $toRemove.Count } else { $removedByAds += $toRemove.Count }
}

Write-Host ("      剔除广告重叠 {0} 条，剔除国内重叠 {1} 条" -f $removedByAds, $removedByCn)

# ---------------------------------------------------------------- 4. 写出规则文件
Write-Host '[4/5] 写出规则文件 ...' -ForegroundColor Cyan

$RulesDir = Join-Path $OutDir 'rules'
$SrDir    = Join-Path $OutDir 'shadowrocket'
$SrRules  = Join-Path $SrDir 'rules'
New-Item -ItemType Directory -Force -Path $RulesDir, $SrDir | Out-Null
if (Test-Path $SrRules) { Remove-Item $SrRules -Recurse -Force }

$typeOrder = @{ 'DOMAIN'=1; 'DOMAIN-SUFFIX'=2; 'DOMAIN-KEYWORD'=3; 'IP-CIDR'=4; 'IP-CIDR6'=5 }
function Sort-Canonical {
    param([string[]]$Items)
    return ($Items | Sort-Object -Property @(
        @{ Expression = { $t = ($_ -split ',')[0]; if ($typeOrder.ContainsKey($t)) { $typeOrder[$t] } else { 9 } } },
        @{ Expression = { $_ } }
    ))
}

$providerMap = @{}
foreach ($p in $polCfg.providers) { $providerMap[$p.name] = $p }

$stamp = (Get-Date).ToUniversalTime().ToString('yyyy-MM-dd HH:mm:ss') + ' UTC'
$stats = @()

foreach ($p in $polCfg.providers) {
    $name = $p.name
    if (-not $targets.ContainsKey($name)) {
        Write-Host ("      跳过（无数据）：{0}" -f $name) -ForegroundColor DarkYellow
        continue
    }
    $items = Sort-Canonical -Items @($targets[$name])
    $srcs  = if ($sourcesOf.ContainsKey($name)) { (@($sourcesOf[$name]) | Sort-Object) -join ', ' } else { '-' }

    $header = @(
        ('# ' + $p.desc),
        ('# ruleset: ' + $name),
        ('# upstream: ' + $srcs),
        ('# entries: ' + $items.Count),
        ('# format: classical (DOMAIN-SUFFIX / DOMAIN / DOMAIN-KEYWORD / IP-CIDR / IP-CIDR6 / IP-ASN ...)'),
        ('# generated: ' + $stamp),
        ('# note: ' + $p.source)
    ) -join $NL

    $body = ($header + $NL + ($items -join $NL) + $NL)
    [System.IO.File]::WriteAllText((Join-Path $RulesDir ($name + '.list')), $body, [System.Text.UTF8Encoding]::new($false))

    $stats += [PSCustomObject]@{ name = $name; entries = $items.Count; desc = $p.desc }
    Write-Host ("      {0,-14} {1,8} 条  {2}" -f $name, $items.Count, $p.desc)
}

if ($SkipRender) {
    Write-Host '[5/5] 已跳过渲染（-SkipRender）' -ForegroundColor Cyan
    return
}

# ---------------------------------------------------------------- 5. 渲染客户端产物
Write-Host '[5/5] 渲染 Mihomo / Shadowrocket 产物 ...' -ForegroundColor Cyan

$owner  = $repoCfg.owner
$repo   = $repoCfg.repo
$branch = $repoCfg.branch
$rawBase    = 'https://raw.githubusercontent.com/' + $owner + '/' + $repo + '/' + $branch + '/' + $repoCfg.rulesPath + '/'
$jsdBase   = 'https://cdn.jsdelivr.net/gh/' + $owner + '/' + $repo + '@' + $branch + '/' + $repoCfg.rulesPath + '/'
$ghfastBase = 'https://ghfast.top/https://raw.githubusercontent.com/' + $owner + '/' + $repo + '/' + $branch + '/' + $repoCfg.rulesPath + '/'

function Get-ProviderUrl {
    param([string]$Name, [string]$Cdn)
    switch ($Cdn) {
        'raw'     { return $rawBase + $Name + '.list' }
        'jsdelivr'{ return $jsdBase + $Name + '.list' }
        'ghfast'  { return $ghfastBase + $Name + '.list' }
        default   { return $rawBase + $Name + '.list' }
    }
}

$y = New-Object 'System.Collections.Generic.List[string]'
function Y([string]$s) { $y.Add($s) }

Y '# ============================================================'
Y ('# 个人分流规则集 · ' + $owner + '/' + $repo)
Y ('# 生成时间: ' + $stamp)
Y '# 上游同步: scripts/sync.ps1  (config/sources.json -> dist/)'
Y '# 使用方法: 把本文件作为 mihomo 配置模板，填入 proxy-providers 即可'
Y '# ============================================================'
Y ''
Y 'mixed-port: 7890'
Y 'allow-lan: false'
Y 'mode: rule'
Y 'log-level: info'
Y 'ipv6: false'
Y 'unified-delay: true'
Y 'tcp-concurrent: true'
Y 'external-controller: 127.0.0.1:9090'
Y 'profile: { store-selected: true, store-fake-ip: false }'
Y ''
Y 'geodata-mode: true'
Y 'geo-auto-update: true'
Y 'geo-update-interval: 24'
Y 'geox-url:'
Y '  geoip: "https://cdn.jsdelivr.net/gh/DustinWin/ruleset_geodata@mihomo-geodata/geoip.dat"'
Y '  geosite: "https://cdn.jsdelivr.net/gh/DustinWin/ruleset_geodata@mihomo-geodata/geosite.dat"'
Y '  mmdb: "https://cdn.jsdelivr.net/gh/DustinWin/ruleset_geodata@mihomo-geodata/Country.mmdb"'
Y '  asn: "https://cdn.jsdelivr.net/gh/DustinWin/ruleset_geodata@mihomo-geodata/Country-ASN.mmdb"'
Y ''
Y 'dns:'
Y ('  enable: true')
Y ('  ipv6: false')
Y ('  listen: 0.0.0.0:1053')
Y ('  enhanced-mode: ' + $polCfg.dns.enhancedMode)
Y ('  fake-ip-range: ' + $polCfg.dns.fakeIpRange)
Y '  fake-ip-filter:'
Y '    - "rule-set:fakeip-filter"'
Y '    - "rule-set:trackers"'
Y '    - "+.lan"'
Y '    - "+.local"'
Y '    - "+.in-addr.arpa"'
Y '  cache-algorithm: arc'
Y '  default-nameserver:'
foreach ($n in $polCfg.dns.defaultNameserver) { Y ('    - "' + $n + '"') }
Y '  nameserver:'
foreach ($n in $polCfg.dns.nameserver) { Y ('    - "' + $n + '"') }
Y '  proxy-server-nameserver:'
foreach ($n in $polCfg.dns.proxyServerNameserver) { Y ('    - "' + $n + '"') }
Y '  direct-nameserver:'
foreach ($n in $polCfg.dns.directNameserver) { Y ('    - "' + $n + '"') }
Y ''
Y 'sniffer:'
Y '  enable: true'
Y '  force-dns-mapping: true'
Y '  parse-pure-ip: true'
Y '  sniff: { HTTP: { ports: [80], override-destination: true }, TLS: { ports: [443, 8443] } }'
Y ''
Y 'tun:'
Y '  enable: true'
Y '  stack: mixed'
Y '  dns-hijack: [any:53]'
Y '  auto-route: true'
Y '  auto-detect-interface: true'
Y ''
Y '# ---------- 节点订阅：把下面的 url 换成你自己的机场订阅 ----------'
Y 'proxy-providers:'
Y '  Subscribe:'
Y '    type: http'
Y '    url: "http://your-service-provider"'
Y '    interval: 86400'
Y '    path: ./proxy_providers/subscribe.yaml'
Y '    filter: "^(?!.*(DIRECT|直接连接|群|邀请|返利|循环|官网|客服|网站|网址|获取|订阅|流量|到期|机场|下次|版本|官址|备用|过期|已用|联系|邮箱|工单|贩卖|通知|倒卖|防止|地址|频道|无法|说明|提示|特别|访问|支持|教程|关注|更新|作者|加入|剩余|重置|套餐|USE|USED|TOTAL|EXPIRE|EMAIL|Panel|Channel|Author|Traffic|GB|Expire)).*$"'
Y '    health-check: { enable: true, url: "http://www.gstatic.com/generate_204", interval: 1800, timeout: 5000 }'
Y ''
Y '# ---------- 策略组 ----------'
Y 'proxy-groups:'
foreach ($g in $polCfg.groups.PSObject.Properties) {
    $v = $g.Value
    Y ('  - name: "' + $g.Name + '"')
    Y ('    type: ' + $v.type)
    if ($v.includeAll) { Y '    include-all: true' }
    # mihomo 会把 use 指向的 provider 全部节点追加进该组；普通 select 组只列 proxies 候选
    if ($repoCfg.proxyProvider -and ($v.type -ne 'select' -or $v.includeAll -or $v.filter)) {
        Y '    use:'
        Y ('      - "' + $repoCfg.proxyProvider + '"')
    }
    if ($v.filter)      { Y ("    filter: '" + ($v.filter -replace "'","''") + "'") }
    if ($v.proxies)     { Y ('    proxies: [' + (($v.proxies | ForEach-Object { '"' + $_ + '"' }) -join ', ') + ']') }
    if ($v.type -ne 'select') {
        Y '    url: "http://www.gstatic.com/generate_204"'
        Y '    interval: 300'
        Y '    tolerance: 150'
    }
}
Y ''
Y '# ---------- 规则集提供者 ----------'
Y 'rule-providers:'
foreach ($p in $polCfg.providers) {
    if ($p.optional) { continue }
    Y ('  ' + $p.name + ':')
    Y '    type: http'
    Y '    behavior: classical'
    Y '    format: text'
    Y '    interval: 86400'
    Y ('    path: ./ruleset/' + $p.name + '.list')
    Y ('    url: "' + (Get-ProviderUrl -Name $p.name -Cdn 'raw') + '"')
    if ($repoCfg.cdnFallback) {
        Y ('  ' + $p.name + '-cdn:')
        Y '    type: http'
        Y '    behavior: classical'
        Y '    format: text'
        Y '    interval: 86400'
        Y ('    path: ./ruleset/' + $p.name + '-cdn.list')
        Y ('    url: "' + (Get-ProviderUrl -Name $p.name -Cdn 'jsdelivr') + '"')
    }
}
Y ''
Y '# ---------- 规则顺序（改动前请读 docs/research.md）----------'
Y 'rules:'
foreach ($r in $polCfg.rules) {
    if ($r.raw) {
        if ($r.raw -like 'MATCH*') { Y ('  - ' + $r.raw) }
        else { Y ('  - ' + $r.raw + '   # ' + $r.why) }
        continue
    }
    if ($r.geoip) {
        Y ('  - GEOIP,' + $r.geoip + ',' + $r.policy + '   # ' + $r.why)
        continue
    }
    $pdef = $providerMap[$r.provider]
    if ($pdef -and $pdef.optional) {
        Y ('  # - RULE-SET,' + $r.provider + ',' + $r.policy + '   # 可选：' + $r.why)
        continue
    }
    Y ('  - RULE-SET,' + $r.provider + ',' + $r.policy + '   # ' + $r.why)
    if ($repoCfg.cdnFallback) {
        Y ('  - RULE-SET,' + $r.provider + '-cdn,' + $r.policy)
    }
}
$optionalProviders = @($polCfg.providers | Where-Object { $_.optional })
if ($optionalProviders.Count -gt 0) {
    Y ''
    Y '# ---------- 可选规则集（按需取消注释）----------'
    foreach ($p in $optionalProviders) {
        Y ('# ' + $p.name + ': { type: http, behavior: classical, format: text, interval: 86400, url: "' + (Get-ProviderUrl -Name $p.name -Cdn 'raw') + '" }')
    }
}
Y ''

$mihomoPath = Join-Path $OutDir 'mihomo'
New-Item -ItemType Directory -Force -Path $mihomoPath | Out-Null
[System.IO.File]::WriteAllText((Join-Path $mihomoPath 'profile.yaml'), (($y -join $NL) + $NL), [System.Text.UTF8Encoding]::new($false))

# ---- Shadowrocket 模块 ----
$srAds = if ($repoCfg.shadowrocketAds) { $repoCfg.shadowrocketAds } else { 'ads' }
$sr = New-Object 'System.Collections.Generic.List[string]'
$sr.Add('#!name=' + $owner + ' 个人分流规则集')
$sr.Add('#!desc=中国大陆用户优化 · 上游 appshubcc/bett-rules（+ DustinWin fakeip-filter）· 每日自动同步')
$sr.Add('#!author=' + $owner)
$sr.Add('#!homepage=https://github.com/' + $owner + '/' + $repo)
$sr.Add('#!version=' + (Get-Date).ToString('yyyy.MM.dd'))
# 兜底策略组名取自 policy.json 的 MATCH 规则（例如 MATCH,Proxies），避免在脚本里硬编码组名
$finalPolicy = 'DIRECT'
foreach ($r in $polCfg.rules) {
    if ($r.raw -like 'MATCH,*') { $finalPolicy = ($r.raw -replace '^MATCH,', '').Trim(); break }
}
# Shadowrocket 需要用户自建同名策略组：列出规则里引用到的分组（按规则顺序去重）
$srPolicies = New-Object 'System.Collections.Generic.List[string]'
foreach ($r in $polCfg.rules) {
    $p = if ($r.raw -like 'MATCH,*') { $finalPolicy } else { $r.policy }
    if ($p -and $p -notin @('DIRECT','REJECT','N/A') -and -not $srPolicies.Contains($p)) { $srPolicies.Add($p) }
}
$sr.Add('#!notice=需要自行创建同名策略组：' + ($srPolicies -join ' / '))
$sr.Add('[General]')
$sr.Add('skip-proxy = 127.0.0.1, 192.168.0.0/16, 10.0.0.0/8, 172.16.0.0/12, 100.64.0.0/10, 17.0.0.0/8, localhost, *.local')
$sr.Add('bypass-system = true')
$sr.Add('[Rule]')
foreach ($r in $polCfg.rules) {
    if ($r.raw) {
        # Shadowrocket 的收尾规则关键字是 FINAL（不是 Clash 的 MATCH）；
        # QUIC 拦截用的逻辑规则在 Shadowrocket 侧不通用，直接省掉。
        if ($r.raw -like 'MATCH*') { $sr.Add('FINAL,' + $finalPolicy) }
        continue
    }
    if ($r.geoip) {
        $sr.Add('GEOIP,' + $r.geoip + ',' + $r.policy)
        continue
    }
    $pdef = $providerMap[$r.provider]
    if ($pdef -and $pdef.optional) { continue }
    $policyName = $r.policy
    $srProvider = $r.provider
    if ($srProvider -eq 'ads' -and $repoCfg.shadowrocketAds) { $srProvider = $repoCfg.shadowrocketAds }
    $sr.Add('RULE-SET,' + (Get-ProviderUrl -Name $srProvider -Cdn 'raw') + ',' + $policyName)
}
$sr.Add('')
[System.IO.File]::WriteAllText((Join-Path $SrDir 'mozzie-Rules.sgmodule'), (($sr -join $NL) + $NL), [System.Text.UTF8Encoding]::new($false))

# 精简版：低配设备
$sr2 = New-Object 'System.Collections.Generic.List[string]'
$sr2.Add('#!name=' + $owner + ' 个人分流规则集（精简版）')
$sr2.Add('#!desc=只保留 广告 / 国内直连 / 境外兜底 三层，规则体积极小')
$sr2.Add('#!author=' + $owner)
$sr2.Add('#!version=' + (Get-Date).ToString('yyyy.MM.dd'))
$sr2.Add('[Rule]')
$sr2.Add('RULE-SET,' + (Get-ProviderUrl -Name $srAds -Cdn 'raw') + ',REJECT')
$sr2.Add('RULE-SET,' + (Get-ProviderUrl -Name 'cn' -Cdn 'raw') + ',DIRECT')
$sr2.Add('RULE-SET,' + (Get-ProviderUrl -Name 'proxy' -Cdn 'raw') + ',Proxy')
$sr2.Add('RULE-SET,' + (Get-ProviderUrl -Name 'cnip' -Cdn 'raw') + ',DIRECT')
$sr2.Add('GEOIP,CN,DIRECT')
$sr2.Add('FINAL,' + $finalPolicy)
$sr2.Add('')
[System.IO.File]::WriteAllText((Join-Path $SrDir 'mozzie-Rules-mini.sgmodule'), (($sr2 -join $NL) + $NL), [System.Text.UTF8Encoding]::new($false))

# ---- MANIFEST ----
$manifest = [ordered]@{
    generated = (Get-Date).ToUniversalTime().ToString('o')
    repository = ($owner + '/' + $repo)
    primary_cdn = $repoCfg.primaryCdn
    fallback_cdn = @('jsdelivr','ghfast')
    upstream = @($results | ForEach-Object {
        $ps = $perSource[$_.id]
        [ordered]@{ id = $_.id; upstream = $_.upstream; url = $_.url; bytes = $_.bytes; entries = $ps.entries; out = $ps.out; error = $_.err }
    })
    rulesets = @($stats)
    totals = [ordered]@{
        sources = $jobs.Count
        failed  = $failed.Count
        entries = ($stats | Measure-Object -Property entries -Sum).Sum
    }
}
[System.IO.File]::WriteAllText((Join-Path $OutDir 'MANIFEST.json'), (($manifest | ConvertTo-Json -Depth 8) + $NL), [System.Text.UTF8Encoding]::new($false))

Write-Host ''
Write-Host ('完成：{0} 个规则集，{1} 条规则，{2} 个上游源（失败 {3}）' -f $stats.Count, ($stats | Measure-Object -Property entries -Sum).Sum, $jobs.Count, $failed.Count) -ForegroundColor Green
