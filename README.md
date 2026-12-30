# 🛡️ personal-rules

面向**中国大陆用户**的个人分流规则集：以 [appshubcc/bett-rules](https://github.com/appshubcc/bett-rules) 的 `meta` 分支规则集为主体上游（69 个源文件，另保留 1 个 DustinWin 的 fakeip-filter），**归一化、跨源冲突消解**后产出可直接订阅的 Mihomo 配置、Shadowrocket 模块，以及 OpenWrt **PassWall / PassWall2** 分流规则（PassWall 侧的 Geo 数据源为 MetaCubeX）。

> 📊 **18 个规则集 · 72,692 条规则 · 69 个上游源 0 失败**　|　🧱 **PassWall 19 条**（规则组 `PWS`）　|　📄 上游调研与选型：[docs/research.md](docs/research.md)　|　📦 多格式产物（.list / .yaml / .mrs / .json / .srs）：[Release latest](https://github.com/Njryadmin/personal-rules/releases/latest)

**✅ 校验状态**：**mihomo v1.19.35** `mihomo -t` 三份模板（主模板 / full / fallback）全部通过；PassWall 规则用 **Xray 26.12.22** 对 MetaCubeX geo 数据校验通过，并在 **iStoreOS 24.10.8**（luci-app-passwall 26.12.13 / sing-box 1.14.9）实机跑通。

---

## 🚀 快速开始

**1️⃣ 确认仓库配置** — `config/repo.json`：

```json
{
  "owner": "Njryadmin",
  "repo": "personal-rules",
  "branch": "main",
  "proxyProvider": "Subscribe"
}
```

**2️⃣ 生成产物并推送**

```bash
git clone https://github.com/Njryadmin/personal-rules.git
cd personal-rules
pwsh -File scripts/sync.ps1 -Refresh    # 需要 PowerShell 7+
git add -A && git commit -m "init" && git push
```

不本地跑也可以：推送后 GitHub Actions 每天 03:17（UTC+8）自动同步并提交。

**3️⃣ 客户端引用**

- 🐱 **Mihomo**：把 `dist/mihomo/profile.yaml` 作为配置模板，填入自己的机场订阅地址。变体：`profile.full.yaml`（全量地区版，多 7 个地区组，30 组）、`profile.fallback.yaml`（故障转移版，6 个业务/兜底组改 `fallback`，23 组）。
- 🚀 **Shadowrocket**：模块地址 `https://raw.githubusercontent.com/Njryadmin/personal-rules/main/dist/shadowrocket/mozzie-Rules.sgmodule`

**4️⃣ Shadowrocket 说明**

- 模块只定义规则、不定义策略组：先在客户端自建同名组 **Adult / AI / Telegram / Streaming / Social / Game / Payment / Google / Microsoft / Apple / Proxy / Proxies**（`Adult` 承接 `adult` 规则集，默认填 `Proxies`、要拦截就填 `REJECT`；`Proxy` 用于境外域名兜底，`Proxies` 用于 `FINAL` 兜底，两者不要混用；模块头部的 `#!notice` 也列出这份清单）。
- Mihomo 的兜底组叫 `Proxies`，所以模块收尾规则是 `FINAL,Proxies`；以前建过 `Final` 组的请改名或新建为 `Proxies`。
- 与 Mihomo 同源但不完全等价：规则只走 `raw.githubusercontent.com`、不含 QUIC 拦截、`GEOIP,CN` 使用 Shadowrocket 自带的 GeoIP 数据库。
- 精简版 `mozzie-Rules-mini.sgmodule`：只含 `ads` / `cn` / `proxy` / `cnip` + `GEOIP,CN` + `FINAL`，同样需要自建 `Proxy` 与 `Proxies` 两个策略组。

---

## 📦 规则集总览

| 规则集 | 条目 | 体积 | 走哪 | 说明 |
|---|---:|---:|---|---|
| `proxy` | 34,978 | 942 KB | Proxy | 🌐 境外域名兜底（bett `geolocation-!cn`，含 GFW 清单与 841 条国家/地区级 TLD 后缀） |
| `cnip` | 9,391 | 223 KB | DIRECT | 🇨🇳 国内 IP 段（bett `geoip/cn`） |
| `cn` | 8,179 | 214 KB | DIRECT | 🇨🇳 国内域名直连（bett `geolocation-cn`，**不含 `.cn` 顶级后缀**） |
| `adult` | 6,518 | 181 KB | Adult | 🔞 成人内容（bett `category-porn`），独立 `Adult` 组，默认走 `Proxies`，可在客户端切 `REJECT` |
| `google` | 2,052 | 54 KB | Google | 🔍 Google 全站服务（域名 + IP 段） |
| `microsoft` | 1,907 | 51 KB | Microsoft | 🪟 微软全站（含 Bing / Azure / OneDrive + IP 段） |
| `games` | 1,757 | 58 KB | Game | 🎮 Steam / Epic / 暴雪 / 任天堂（含国内 CDN 与 Steam IP 段） |
| `apple` | 1,713 | 55 KB | Apple | 🍎 Apple 全站（含 TV+ / Music / iCloud 专用代理 + IP 段） |
| `ipcheck` | 1,704 | 45 KB | Proxy | 🔎 查 IP / 归属地探测站点（bett `category-ip-geo-detect`，**必须走代理**） |
| `ads` | 1,337 | 43 KB | REJECT | 🚫 广告与追踪拦截（bett `category-ads-all`） |
| `media` | 792 | 24 KB | Streaming | 🎬 Netflix / Disney+ / HBO / YouTube / Spotify 等 |
| `social` | 623 | 18 KB | Social | 💬 X / FB / IG / Reddit / TikTok |
| `payment` | 491 | 14 KB | Payment | 💳 PayPal / Binance / 交易所 |
| `fakeip-filter` | 554 | 17 KB | DNS | 🏷️ fake-ip 排除（仍用 DustinWin 源） |
| `trackers` | 258 | 8 KB | DNS | 📡 跟踪器（走 realip） |
| `ai` | 254 | 8 KB | AI | 🤖 ChatGPT / Claude / Gemini / Grok（+ OpenAI IP 段） |
| `private` | 150 | 5 KB | DIRECT | 🏠 局域网与私有网络 |
| `telegram` | 34 | 1 KB | Telegram | ✈️ Telegram 域名 + 机房 IP 段 |

---

## 🧩 多格式产物与 Release

每个规则集在 `dist/rules/` 下除默认的 classical 文本外，还派生以下格式（`scripts/make_formats.py` 生成）：

| 文件 | 行为 / 格式 | 范围 | 说明 |
|---|---|---|---|
| `<name>.list` | classical / text | 全部 18 集 | 默认格式，`profile.yaml` 使用 |
| `<name>.yaml` | classical / yaml | 全部 18 集 | `payload:` 列表，条目与 `.list` 一一对应 |
| `<name>.mrs` | domain / mrs | 9 个纯域名集：`ads`、`adult`、`cn`、`fakeip-filter`、`ipcheck`、`payment`、`proxy`、`social`、`trackers` | 二进制，由 mihomo `convert-ruleset domain text` 生成 |
| `<name>.json` | sing-box / source | 全部 18 集 | sing-box rule-set 源格式（`"version": 2`，sing-box ≥ 1.10），由 `.list` 逐条映射 |
| `<name>.srs` | sing-box / binary | 全部 18 集 | 由 `sing-box rule-set compile` 把同名 `.json` 编译出的二进制 |
| `parts/<name>.domain.mrs` | domain / mrs | 8 个含域名的混合集 | 拆分产物：域名部分 |
| `parts/<name>.ipcidr.mrs` | ipcidr / mrs | 9 个含网段的混合集 | 拆分产物：网段部分（匹配前解析目的 IP） |
| `parts/<name>.ipcidr-nr.mrs` | ipcidr / mrs | 含 `no-resolve` 网段的混合集 | 拆分产物：网段部分（只按已知目的 IP 匹配；切换 bett 上游后当前没有 `no-resolve` 条目，故暂未生成） |
| `parts/<name>.rest.list` | classical / text | 混合集（仅当有 MRS 表达不了的条目时生成） | 拆分产物：其余条目（当前 18 个集合的条目都能用 domain / ipcidr 表达，未生成） |
| `SHA256SUMS` | — | 以上全部文件 | `sha256sum -c SHA256SUMS` 校验（`.list`/`.yaml`/`.json` 按 LF 归一后的哈希）；Release 里资产是平铺的，用 `sha256sum -c --ignore-missing SHA256SUMS` 可跳过未下载的文件 |

- ⚠️ **MRS 只支持 `domain` / `ipcidr` 两种行为**（mihomo `convert-ruleset` 对 classical 会 panic）。18 个集里 9 个是纯域名集（`ads` / `adult` / `cn` / `fakeip-filter` / `ipcheck` / `payment` / `proxy` / `social` / `trackers`），能整集转 `.mrs`；其余 9 个混合集（`private` / `ai` / `telegram` / `media` / `games` / `google` / `microsoft` / `apple` / `cnip`）含 `IP-CIDR` 网段，整集只能给 `.list` / `.yaml` / `.json` / `.srs`，mihomo 侧走下面的拆分产物。

- 🧩 **混合集的拆分产物**（`dist/rules/parts/`，mihomo 专用）：把一个混合规则集按语义拆成几份，让 mihomo 直接吃二进制，避免整集 classical 文本的下载体积与逐条扫描开销。

  | 产物 | 行为 | 来源条目 | 对应的 RULE-SET |
  |---|---|---|---|
  | `<name>.domain.mrs` | `domain` | `DOMAIN,x` → `x`；`DOMAIN-SUFFIX,x` → `+.x` | `RULE-SET,<name>-domain,<target>` |
  | `<name>.ipcidr.mrs` | `ipcidr` | 不带 `no-resolve` 的 `IP-CIDR` / `IP-CIDR6` | `RULE-SET,<name>-ipcidr,<target>` |
  | `<name>.ipcidr-nr.mrs` | `ipcidr` | 带 `no-resolve` 的 `IP-CIDR` / `IP-CIDR6` | `RULE-SET,<name>-ipcidr-nr,<target>,no-resolve` |
  | `<name>.rest.list` | `classical` | `DOMAIN-KEYWORD` / `IP-ASN` / `PROCESS-NAME` / `GEOIP` 与 MRS 不接受的域名 | `RULE-SET,<name>-rest,<target>` |

  - **拆分不改变路由结果**：几个 part 用的是同一个 target，classical 里「命中集合内任意一条就命中」等价于「命中任意一个 part」。
  - **`ipcidr` 与 `ipcidr-nr` 不能混用**：mihomo 匹配 ipcidr 规则集前会解析目的 IP，除非 RULE-SET 带 `no-resolve`。classical 的 `IP-CIDR,…,no-resolve` 因此必须配 `no-resolve` 的 RULE-SET，否则语义从「只看已知 IP」变成「解析后比对」。
  - **条目数守恒**：四个 part 的条目数之和恒等于 `.list` 的条目数；表达不了的条目（例如带通配符的 `DOMAIN-SUFFIX,a*.x.com`）退回 `rest.list`，不会被丢弃。
  - **体积**（切换 bett 上游后的实测）：`cnip` 从 237,410 B 的 classical 文本降到 42,931 B 的 ipcidr MRS（-82%）；`google` 从 57,330 B 降到 14,375 B（domain 9,123 B + ipcidr 5,252 B，-75%）；`microsoft` 从 53,718 B 降到 14,349 B（-73%）；纯域名集直接整集 `.mrs`：`cn` 227,655 B → 53,035 B、`proxy` 999,598 B → 226,990 B、`ads` 44,896 B → 12,772 B。

🔁 **sing-box 映射**（`.list` → headless rule 字段；同一字段内多值 OR，不同字段分属不同 rule 也是 OR）：

| classical 类型 | sing-box 字段 | 备注 |
|---|---|---|
| `DOMAIN` | `domain` | 精确匹配 |
| `DOMAIN-SUFFIX` | `domain_suffix` | 同时匹配 `x.com` 与 `*.x.com`；含 `*` 的通配符条目按字面保留（sing-box 的 `domain_suffix` 不做通配） |
| `DOMAIN-KEYWORD` | `domain_keyword` | 关键字匹配 |
| `IP-CIDR` / `IP-CIDR6` | `ip_cidr` | 第 3 列 `no-resolve` 不适用，已丢弃（rule-set 的 `ip_cidr` 只匹配目标 IP） |
| `PROCESS-NAME` | `process_name` | 原值保留；Android 上 sing-box 用 `package_name` 匹配包名，本仓库不做自动改写 |
| `IP-ASN` | `ip_cidr`（展开） | 由 `config/asn-prefixes.json` 把 ASN 展开为其 BGP 公告前缀（数据源 [IPtoASN](https://iptoasn.com/)，PDDL 公有领域；`sync.yml` 每日刷新）；ASN 当前没有 BGP 公告时展开为空（`cnip` 的 5,076 个 ASN 里有 395 个属于这种情况） |
| `GEOIP` | — | **rule-set 没有对应字段**；当前 18 个集合均不含 `GEOIP` 条目 |

- 🧮 **`ip_cidr` 合并**：sing-box 的 `.json` / `.srs` 会把 `IP-CIDR` / `IP-CIDR6` 规范化（主机位按掩码、IPv6 小写）并合并相邻/重叠前缀（与 sing-box 对 `ip_cidr` 的匹配语义一致），因此条目数通常少于 `.list`（例如 `cnip` 9,391 条 IP-CIDR → 合并后更少）；覆盖的 IP 集合不变。bett 的 geoip 已经是纯 CIDR，集合里不再有 `IP-ASN` 条目，`config/asn-prefixes.json` 的 ASN 展开流程保留但当前用不到（`make_asn_prefixes.py` 会提示无需生成）。

- 📦 **Release**：`https://github.com/Njryadmin/personal-rules/releases/latest`（`latest` 标签，每次同步重建；资产即上面的 `.list` / `.yaml` / `.mrs` / `.json` / `.srs` / `parts/` 下的拆分产物 / `SHA256SUMS`，共 99 个文件）。同样的文件也可以走 `raw.githubusercontent.com` 或 `cdn.jsdelivr.net`。

Mihomo 用法示例（把 `profile.yaml` 里对应 provider 换掉即可）：

```yaml
rule-providers:
  cn-yaml:
    type: http
    behavior: classical
    format: yaml
    path: ./ruleset/cn.yaml
    url: "https://raw.githubusercontent.com/Njryadmin/personal-rules/main/dist/rules/cn.yaml"
  ipcheck-mrs:
    type: http
    behavior: domain
    format: mrs
    path: ./ruleset/ipcheck.mrs
    url: "https://raw.githubusercontent.com/Njryadmin/personal-rules/main/dist/rules/ipcheck.mrs"
```

混合集的拆分用法（`games` 为例：每个 part 用同一个 target；若某集出现 `ipcidr-nr` part，对应 `RULE-SET` 必须带 `no-resolve`）：

```yaml
rule-providers:
  games-domain:
    type: http
    behavior: domain
    format: mrs
    path: ./ruleset/games-domain.mrs
    url: "https://raw.githubusercontent.com/Njryadmin/personal-rules/main/dist/rules/parts/games.domain.mrs"
  games-ipcidr:
    type: http
    behavior: ipcidr
    format: mrs
    path: ./ruleset/games-ipcidr.mrs
    url: "https://raw.githubusercontent.com/Njryadmin/personal-rules/main/dist/rules/parts/games.ipcidr.mrs"
rules:
  - RULE-SET,games-domain,Game
  - RULE-SET,games-ipcidr,Game
```

sing-box 用法示例（`route` 片段；`.srs` 用 `"format": "binary"`，`.json` 用 `"format": "source"`，二选一。建议同时开启 `experimental.cache_file` 缓存下载的规则集）：

```json
{
  "route": {
    "rule_set": [
      { "tag": "ads", "type": "remote", "format": "binary",
        "url": "https://github.com/Njryadmin/personal-rules/releases/download/latest/ads.srs" },
      { "tag": "cn", "type": "remote", "format": "binary",
        "url": "https://github.com/Njryadmin/personal-rules/releases/download/latest/cn.srs" }
    ],
    "rules": [
      { "rule_set": ["ads"], "action": "reject" },
      { "rule_set": ["cn"], "action": "route", "outbound": "direct" }
    ]
  }
}
```

---

## 🧭 分流顺序

```text
private(局域网) → ads(广告) → adult → ipcheck(查IP_探测,走代理)
  → ai → telegram → media → social → games → payment
  → google → microsoft → apple
  → cn(国内域名,直连) → proxy(境外域名,代理) → cnip(国内IP,直连)
  → GEOIP,CN → 屏蔽 QUIC → MATCH(兜底)
```

- **广告排最前**：被后面规则先命中就变成「能显示但带追踪」。
- **`ipcheck` 必须排在 `cn` / `cnip` / `GEOIP,CN` 之前**：它收的是查 IP / 归属地探测站点（ip-api.com、ip.sb、ipinfo.io、ipify.org、whatismyip.*、ifconfig.*、ip.skk.moe 等）。上一版把它们放在 `networktest → DIRECT`，所以客户端「获取的 IP」显示的是本地出口 IP、而不是节点出口 IP；现在这些域名走 `Proxy` 组（bett 的 `category-ip-geo-detect`）。
- **AI 排在国内直连之前**：AI 服务的 CDN 有一部分落在国内段，先直连会掉线。
- **`self.events.data.microsoft.com` 直连例外**：该域名被上游收进 `ai.list`，规则里在 AI 之前显式加了一条 `DOMAIN,self.events.data.microsoft.com,DIRECT`（Teams/Outlook 事件上报落 AI 组走代理会失败）。Shadowrocket `.sgmodule` 不输出 raw 规则，用完整配置才会带上这条。
- **cnip 排在 proxy 之后**：反过来会把「被墙但解析到国内 IP」的域名劫持成直连。
- **屏蔽 QUIC（UDP/443）**：国内 UDP 443 常被 RST，强制回落 TCP 后 YouTube / Google 更稳；不想要就删掉 `AND,((NETWORK,udp),(DST-PORT,443)),REJECT`。

---

## 🎛️ 策略组（`config/policy.json` → `groups`，主模板 23 组）

- **`Select`**：select + `include-all: true`，收纳全部订阅节点供单独选择；模板里只有它展开节点清单。
- **`Proxies` / `Proxy`**：均为 select，候选相同（`Select` → 6 个地区组 → `Other` / `HomeBroadband` / `LowRate` → `DIRECT`）。`Proxies` 是聚合出口与 `MATCH` 兜底；`Proxy` 是 GFW 清单出口，不引用 `Proxies`（避免回环）。
- **`Adult`**：成人内容（`adult` 规则集）的独立 select 组，候选与业务组一致（`Proxies` → `Select` → 6 个地区组 → 3 个补充组），末尾追加 `DIRECT` / `REJECT`；首项是 `Proxies`（默认放行走代理），要拦截就在客户端切到 `REJECT`（2026-12-30 起 `adult` 不再直接写死 `REJECT`）。非 mihomo 客户端同样生效：sing-box 侧是一个 selector outbound，Shadowrocket 侧规则指向同名 `Adult` 组。
- **9 个业务组**：`AI` / `Telegram` / `Streaming` / `Social` / `Game` / `Payment` / `Google` / `Microsoft` / `Apple`，select，只列候选组、不展开节点；候选统一为 `Proxies` → `Select` → 6 个地区组 → 3 个补充组（`AI` 末位带 `DIRECT`；`Game` / `Microsoft` / `Apple` 首项仍是 `DIRECT`）。
- **6 个地区 url-test 组**：`HongKong` / `Taiwan` / `Japan` / `Singapore` / `United States` / `Korea`，按节点名正则过滤（正则取自上游 Custom_OpenClash_Rules，覆盖国旗 emoji、中英文城市、三字码与 `HK01` 这类无分隔写法；`filter` 以 YAML 单引号输出，`\b` 才保持字面量）。健康检查统一 `url: http://www.gstatic.com/generate_204`、`interval: 300`、`tolerance: 150`；`proxy-providers.Subscribe.health-check` 单独设 `interval: 1800` / `timeout: 5000`（URL 相同）。
- **3 个补充 url-test 组**：`Other`（未被六个地区正则命中，排除正则自动拼出且不含 `Select`）、`HomeBroadband`（家宽/住宅关键词）、`LowRate`（`0.5x` 等低倍率）；**`NonstandardPort`**（select，`[DIRECT, Proxies]`）配合 `rules` 末尾 3 条 `DST-PORT` 规则，让 80/443 之外的端口默认直连（客户端可切到 `Proxies`）。
- **订阅预过滤**：`proxy-providers.Subscribe.filter` 先剔除「剩余流量 / 到期 / 官网」等非节点条目，避免混进策略组。
- **变体模板**（`scripts/make_templates.py` 只换 `proxy-groups` 段，业务组名与规则映射不变）：`profile.full.yaml` 追加 `Canada` / `United Kingdom` / `France` / `Germany` / `Netherlands` / `Turkey` / `Russia` 并加入 `Proxies` 与 `Other` 排除集（30 组）；`profile.fallback.yaml` 把首项为 `Proxies` 的 6 组（`AI` / `Telegram` / `Streaming` / `Social` / `Payment` / `Google`）改成 `fallback`（去掉 `Proxies` 与 `Select`，`DIRECT` 保留在末尾，若原来有），`Adult` 与 `Proxies` / `Select` / `Game` / `NonstandardPort` 仍保持 select（`Adult` 要保留 `REJECT` / `DIRECT` 的手动切换）。

---

## 🧱 PassWall / PassWall2 分流规则

面向 OpenWrt **PassWall / PassWall2**（Sing-Box / Xray 核心）的 `config shunt_rules`：**19 条**（全部启用），挂在独立规则组 `PWS` 下，不与自带规则组冲突。匹配引用 **[MetaCubeX/meta-rules-dat](https://github.com/MetaCubeX/meta-rules-dat)** 的 `geosite:` / `geoip:` 分类，Geo 数据下载地址同样指向 MetaCubeX（release 最新版，带 `.sha256sum` 校验）。

- 📁 配置源 `config/passwall.json` → 生成器 `scripts/make_passwall.py` → 产物 `dist/passwall/`（`install.sh` / `shunt-rules.uci` / `shunt-node.template.uci` / `README.md` / `MANIFEST.json`）→ 校验 `scripts/validate_passwall.py`
- 📐 顺序与 Mihomo 版对应：`Private → Ads → Adult → IPGeoDetect → NetworkTest → AI → Telegram → Media → Social → GamesCN → Games → Payment → Google → Microsoft → Apple → CN → Proxy → CNIP → BlockQUIC`
- 🎯 落点：直连类（Private / NetworkTest / GamesCN / CN / CNIP）→ `_direct`；拦截类（Ads / Adult / BlockQUIC）→ `_blackhole`；代理类（IPGeoDetect / AI / … / Proxy）→ `_default`（跟随分流节点 `default_node`，等价 Mihomo 的 `MATCH → Proxies`）
- 🔎 `PWS_IPGeoDetect`（`geosite:category-ip-geo-detect` + `geosite:test-ipv6` → `_default`）与 Mihomo 版 `ipcheck` 对应，查 IP 走代理；`PWS_NetworkTest` 只留纯测速与连通性检测（`category-speedtest` / `ookla-speedtest` / `speedtest` / `openspeedtest` / `connectivity-check`）走 `_direct`
- 🎮 游戏分国内 / 海外两条：`PWS_GamesCN`（直连）= `geosite:steam@cn` + `geosite:category-games@cn` + `geosite:category-games-cn` + `geosite:category-game-platforms-download@cn` + `geosite:category-game-accelerator-cn` + 23 个 Steam 下载/对局网段；`PWS_Games`（代理）= `geosite:steam` + `geosite:category-games-!cn` + `geosite:category-game-platforms-download`。`@cn` 先接走 Steam 国内 CDN / 蒸汽平台 / 国服游戏，商店、社区、API 与 Epic、暴雪等海外平台落到后一条走代理。

**一键安装**（路由器 SSH，root）：

```sh
wget -qO /tmp/pws-install.sh https://raw.githubusercontent.com/Njryadmin/personal-rules/main/dist/passwall/install.sh
sh /tmp/pws-install.sh                        # 默认 --core xray；节点全是 sing-box 就加 --core sing-box
```

- 🔌 **出口节点不预设**：`default_node` 留 `_direct`；装完到 LuCI「节点列表 → 编辑 `pws_shunt`」把 **Default** 行选成自己的出口节点（代理类规则都用它，单条规则也能单独指定）。重跑安装脚本会沿用你在 LuCI 里选好的节点；`--node <section>` 只是可选预设（批量部署；section 名用 `uci show passwall | grep "=nodes" | cut -d. -f2 | cut -d= -f1` 查，PassWall2 换 `passwall2`）。没选之前代理类规则按直连走。
- 🛡️ 幂等：重跑即更新；改配置前把 `/etc/config/<app>` 备份到 `/tmp/<app>.pws.bak.<时间>`，写入后冒烟校验，失败自动回滚。
- ⚙️ 常用参数：`--dry-run` · `--uninstall` · `--core sing-box` · `--geo-source jsdelivr` · `--rules-only` · `--update-geo` · `--node <section>`
- 🖱️ 装完在 LuCI「基本设置 → 主节点」选 **PWS 分流总节点**，并点一次 GeoSite/GeoIP 更新（或安装时加 `--update-geo`）。
- 📖 细节（分流节点字段、手动安装、校验命令）见 [`dist/passwall/README.md`](dist/passwall/README.md)

**与 Mihomo 版的差异**

- 广告拦截两边已对齐：MetaCubeX 的 `category-ads-all` + `category-ads-and-telemetry` 与 Mihomo 版 `ads`（bett `category-ads-all`）同为约 1 千余条。
- `geosite:google` / `geosite:apple` 含国内可直连域名（`google.cn`、`apple.com.cn` 等），排在 `cn` 之前，与 Mihomo 版一致。
- `PWS_CN` 用 `geosite:geolocation-cn`（不是 `geosite:cn`，后者会把整个 `.cn` 顶级后缀放行）、`PWS_Proxy` 用 `geosite:geolocation-!cn`（已含 gfw 清单），与 Mihomo 版的 `cn` / `proxy` 对齐。
- 游戏落点不同：Mihomo 的 `games → Game` 组首项是 `DIRECT`（全部游戏直连，可手动切代理）；PassWall 侧 `PWS_GamesCN → _direct`、`PWS_Games → _default`（跟随分流节点，默认走代理）。

---

## 🇨🇳 中国大陆要点

- 🧭 **DNS**：默认走阿里 / 腾讯 DoH（`https://dns.alidns.com/dns-query` / `https://doh.pub/dns-query`），默认 DNS 用 223.5.5.5 / 119.29.29.29 明文解析（不被污染）；fake-ip 排除清单引用 `fakeip-filter` 与 `trackers`。
- 🌐 **CDN 兜底**：每个 rule-provider 同时挂 `raw.githubusercontent.com` 与 `cdn.jsdelivr.net`（后者规则名带 `-cdn` 后缀，规则里也各有一条 `RULE-SET,<name>-cdn,...`），任一可达即可命中，由 `config/repo.json` 的 `cdnFallback` 控制。`primaryCdn` 只写进 `dist/MANIFEST.json` 作记录，不影响下载地址；Shadowrocket 模块只用 raw。
- 📡 **IPv6**：默认关闭（`ipv6: false`）；家宽有原生 IPv6 且节点支持时再开。
- 🎬 **流媒体解锁**：`Streaming` 是独立策略组，建议单独指定节点；地区不对会提示「仅限某地区」。

---

## 📁 目录结构

```text
.
├── config/
│   ├── repo.json          # 仓库信息、CDN 策略、代理提供器名
│   ├── sources.json       # 上游源登记表（69 个文件，appshubcc/bett-rules meta 分支：URL / 解析方式 / 归属规则集）
│   ├── policy.json        # 规则集定义、规则顺序、策略组、冲突消解优先级
│   ├── passwall.json      # PassWall 规则顺序、落点与 MetaCubeX Geo 地址
│   └── asn-prefixes.json  # IP-ASN 展开用的 ASN→CIDR 表（由 make_asn_prefixes.py 生成）
├── scripts/
│   ├── sync.ps1           # 同步 + 归一化 + 冲突消解 + 渲染（PowerShell 7+）
│   ├── make_templates.py  # 派生 profile.full.yaml / profile.fallback.yaml
│   ├── validate_mihomo.py # 离线校验已提交的 Mihomo / Shadowrocket 产物与 config 一致
│   ├── make_asn_prefixes.py # 刷新 config/asn-prefixes.json（IP-ASN → CIDR，数据源 IPtoASN）
│   ├── make_formats.py    # 派生 .yaml / .mrs / .json / .srs / SHA256SUMS 多格式产物
│   ├── make_passwall.py   # 生成 dist/passwall/*（纯标准库，不联网）
│   ├── install-passwall.sh# 路由器安装脚本模板（由 make_passwall.py 渲染）
│   ├── validate_passwall.py # 解析 MetaCubeX geosite/geoip dat，校验标签与产物同步
│   ├── make_test_config.py# 生成离线校验用的测试配置
│   └── summary.py         # 生成 Actions 摘要
├── dist/
│   ├── rules/*.list                 # 18 个规则集（classical 文本，默认）
│   ├── rules/*.yaml                 # 18 个规则集的 classical YAML 版
│   ├── rules/*.mrs                  # 纯域名集（9 个）的 domain 行为 MRS
│   ├── rules/parts/                 # 混合集（9 个）的拆分产物：domain / ipcidr（按需 ipcidr-nr / rest）
│   ├── rules/*.json                 # 18 个规则集的 sing-box 源格式（version 2）
│   ├── rules/*.srs                  # 18 个规则集的 sing-box 二进制 rule-set
│   ├── rules/SHA256SUMS             # 多格式产物的 SHA256 清单
│   ├── mihomo/profile.yaml          # 主模板（23 组）
│   ├── mihomo/profile.full.yaml     # 全量地区版（30 组）
│   ├── mihomo/profile.fallback.yaml # 故障转移版（23 组，6 个 fallback）
│   ├── shadowrocket/                # mozzie-Rules.sgmodule / mozzie-Rules-mini.sgmodule
│   ├── passwall/                    # PassWall 规则（install.sh 等 5 个文件）
│   └── MANIFEST.json                # 每个上游的状态、每个规则集的条目数
├── docs/research.md       # 上游调研报告
└── .github/workflows/     # sync.yml（每日同步）/ validate.yml（PR 与手动校验）
```

---

## 🛠️ 自定义

**➕ 加一个上游源**：编辑 `config/sources.json` 追加：

```json
{
  "id": "my-source",
  "upstream": "someone/repo",
  "url": "https://raw.githubusercontent.com/someone/repo/main/rule.list",
  "parse": "auto",
  "out": ["ads"],
  "note": "我的广告补充源",
  "enabled": true
}
```

`parse` 可选：`auto`（自动嗅探）、`domain`、`yaml`、`classical`、`ipcidr`。

- ⚖️ **分流优先级**（`config/policy.json` → `merge`）：只有 `cnWinOverProxy` 真正生效——`true` 时 `proxy` 与 `cn` 重叠域名按国内直连，`false` 则 GFW 清单优先；广告始终优先于其他规则集；`adsWinOverEverything` / `dedicatedWinOverCn` 未实现，保留仅为兼容旧配置。
- 🔀 **规则顺序 / 策略组**：改 `config/policy.json` 的 `rules`（顺序即优先级）与 `groups`；直接改 `dist/mihomo/profile.yaml` 会被下次同步覆盖。

**🧱 改 PassWall 分流规则**：编辑 `config/passwall.json`（`target` 取 `_direct` / `_blackhole` / `_default` 或节点 section 名），再重新生成并校验：

```bash
python scripts/make_passwall.py                  # 重新生成 dist/passwall/*
python scripts/validate_passwall.py              # 核对 MetaCubeX 标签 + 行格式 + 产物同步
python scripts/validate_passwall.py --coverage --offline   # 顺带看每个规则集被标签覆盖的比例
```

**✅ 校验已提交产物**：`python scripts/validate_mihomo.py`（离线、只读，核对 `profile.yaml`、两份变体、`dist/shadowrocket/*.sgmodule` 与多格式产物 `.yaml` / `.mrs` / `.json` / `.srs` / `SHA256SUMS` 是否与 `config/*.json` 渲染一致，并确认 `config/asn-prefixes.json` 覆盖所有引用的 `IP-ASN`）。改了 `policy.json` 后要重跑渲染与 `python scripts/make_templates.py`。
**🧩 生成 / 校验多格式产物**：先 `python scripts/make_asn_prefixes.py`（联网刷新 `config/asn-prefixes.json`，规则集新增了 ASN 时必须跑；数据源不可用且旧表已覆盖所需 ASN 时会沿用旧表并告警），再 `python scripts/make_formats.py --mihomo <mihomo> --sing-box <sing-box>`（写 `.yaml` / `.mrs` / `.json` / `.srs` / `SHA256SUMS`）；加 `--check` 只校验不写文件（`.mrs` 用 mihomo 回读做集合比对、`.srs` 用 sing-box 反编译后与 `.json` 做等价比对）。`.mrs` 需要 mihomo，`.json` / `.srs` 需要 sing-box，`.yaml` 纯 Python。
**💻 本地跑一次**：`pwsh -File scripts/sync.ps1`（用缓存，秒级）；加 `-Refresh` 强制重拉上游。

---

## ⚙️ 自动化

| 工作流 | 触发 | 作用 |
|---|---|---|
| `sync.yml` | 每天 03:17 UTC+8 / 手动 | 拉取 69 个上游 → 归一化 → 消解 → 生成 dist → 刷新 `config/asn-prefixes.json`（IPtoASN）→ 用 mihomo 生成 `.yaml` / `.mrs`、用 sing-box 生成 `.json` / `.srs` 与 `SHA256SUMS` → 派生两份变体 → 校验产物 → PassWall 按需重生 → 自动提交（含 ASN 表）→ 重建 `latest` Release（多格式资产） |
| `validate.yml` | 每次 PR / 手动 | 离线校验产物（含两份变体、多格式文件与 ASN 表覆盖）与 config 一致，再重跑同步与 `make_templates.py`，刷新 ASN 表并下载 mihomo 与 sing-box 内核重建多格式规则集，用 `make_formats.py --check` + `validate_mihomo.py` 复核，再对三份模板各跑一次 `mihomo -t`；另有 job 用 MetaCubeX 最新 dat 校验 PassWall 标签全部存在、产物与配置同步 |

同步失败不会覆盖上一份可用产物：脚本按 URL 缓存到 `.cache/`，单源失败回退缓存，只要有内容就继续。

---

## ❓ 常见问题

- **某个网站没走代理？** 先看它落在哪个规则集：改 `config/policy.json` 的 `rules` 顺序，或往对应 `out` 加源后重跑脚本。
- **广告规则太大，Shadowrocket 卡？** 模块默认用 `ads`（bett `category-ads-all`，仅 1,337 条 / 43 KB，已比旧版的 1.5 万条小很多）；想换成别的集合改 `config/repo.json` 的 `"shadowrocketAds"`。
- **想加新的流媒体 / AI 服务？** 在 `config/sources.json` 里加 bett-rules 的 geosite 集（`https://raw.githubusercontent.com/appshubcc/bett-rules/meta/geo/geosite/<name>.list`，`parse: domain`），归到对应 `media` / `ai`。
- **为什么查 IP 站点现在显示的是节点出口 IP？** 规则里 `ipcheck`（bett `category-ip-geo-detect`）排在 `cn` / `cnip` / `GEOIP,CN` 之前走 `Proxy`；旧版把它们放在 `networktest → DIRECT`，所以显示本地出口 IP。想让查 IP 直连就把这条规则改成 `DIRECT`。
- **规则什么时候更新？** 上游每日构建、仓库每天 03:17 UTC+8 自动同步、客户端侧 `interval: 86400` 每天拉一次。
- **为什么只有部分规则集有 `.mrs`？** MRS 只支持 `domain` / `ipcidr` 两种行为（`mihomo convert-ruleset` 对 classical 会报错）；9 个纯域名集（`ads` / `adult` / `cn` / `fakeip-filter` / `ipcheck` / `payment` / `proxy` / `social` / `trackers`）能整集转，其余混合集走 `.yaml` / `.list` 或拆分产物。
- **混合集怎么用二进制？** 用 `dist/rules/parts/` 下的拆分产物：域名部分转成 `domain` 行为 MRS，网段按「解析 / 不解析」拆成两份 `ipcidr` MRS，其余条目留在 classical 文本。几个 part 用同一个 target，路由结果与整集 classical 一致，下载体积能降到 1/4 左右。
- **为什么 sing-box 的 `.json` / `.srs` 条目数和 `.list` 对不上？** 因为 `ip_cidr` 会合并相邻/重叠前缀（条目变少但覆盖不变）；当前 18 个集合已没有 `IP-ASN` 与 `GEOIP` 条目（旧版 `cnip` 的 ASN 展开逻辑保留但用不到了）。

---

## 📜 上游与许可

上游主体：**[appshubcc/bett-rules](https://github.com/appshubcc/bett-rules)**（`meta` 分支的 geosite / geoip 规则集；GPL-3.0，fork 自 MetaCubeX/meta-rules-dat，源头 Loyalsoldier/v2ray-rules-dat）；`fakeip-filter` 仍来自 **DustinWin/ruleset_geodata**（bett 的同名集合首行是 `*`，等于关掉 fake-ip，不能直接当排除清单用）。PassWall 规则的 GeoIP/GeoSite 分类来自 **MetaCubeX/meta-rules-dat**（GPL-3.0）；`config/asn-prefixes.json` 的 ASN→CIDR 数据来自 **IPtoASN**（iptoasn.com，PDDL v1.0 公有领域），当前集合已无 `IP-ASN` 条目。

本仓库脚本与配置为 MIT；`dist/` 产物由上游派生，**受各自许可约束**（bett-rules 与 MetaCubeX/meta-rules-dat 为 GPL-3.0）。`docs/research.md` 是切到 bett 上游前对旧 6 个社区上游的调研记录，仅作历史参考。
