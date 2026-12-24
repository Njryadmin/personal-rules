# 上游规则集调研报告

> 调研时间：2026-12-23（第九节为 2026-12-24 追加）　|　数据来源：GitHub REST API + 仓库快照实测 + mihomo v1.19.35 / Xray 26.12.22 内核校验
> 所有 star 数 / 更新时间 / 归档状态均为当日实测值，非记忆推断。

---

## 一、结论先说

GitHub 上做 Clash/Mihomo/Shadowrocket 分流规则的仓库，**没有一个可以直接抄**。原因是它们的**分发格式不统一**（至少 4 种），且**相互之间存在语义冲突**（同一域名在 A 仓库是"直连"、在 B 仓库是"代理"）。

所以本仓库的做法是：

1. 用 `config/sources.json` 登记 **162 个上游文件**，覆盖 6 个仓库；
2. `scripts/sync.ps1` 把它们**归一化**成统一的 classical 规则行；
3. 按**明确的优先级**做跨源冲突消解（这一步是上游都没有的）；
4. 产出 21 个规则集 + Mihomo 配置 + Shadowrocket 模块。

当前合并产物：**21 个规则集 / 464,180 条规则 / 162 个上游源 0 失败**。

---

## 二、上游仓库横向对比

| 仓库 | Star | 最后提交 | 归档 | 许可 | 定位 | 我的取舍 |
|---|---:|---|---|---|---|---|
| [Loyalsoldier/clash-rules](https://github.com/Loyalsoldier/clash-rules) | 29,844 | 2026-12-22 | 否 | GPL-3.0 | GFWList 经典来源，release 分支发布 14 个 txt | **采用**：GFW 清单 + 国内 IP 段 + 广告 |
| [blackmatrix7/ios_rule_script](https://github.com/blackmatrix7/ios_rule_script) | 28,788 | 2026-10-27 | ⚠️ **已归档** | GPL-2.0 | 450+ 细粒度应用规则，Clash/SR/QX/Surge/Stash 同构 | **仅作静态补充**：取 45 个应用规则补 AI/流媒体/社交/游戏 |
| [v2fly/domain-list-community](https://github.com/v2fly/domain-list-community) | 10,198 | 2026-12-21 | 否 | MIT | geosite 底层数据源（最上游） | **间接采用**：经 DustinWin 二次加工 |
| [ACL4SSR/ACL4SSR](https://github.com/ACL4SSR/ACL4SSR) | 7,098 | 2026-12-19 | 否 | CC-BY-SA-4.0 | 广告 + GFW + 国内清单 | **采用**：广告源 + 国内 IP |
| [Aethersailor/Custom_OpenClash_Rules](https://github.com/Aethersailor/Custom_OpenClash_Rules) | 6,952 | 2026-12-23 | 否 | CC-BY-SA-4.0 | OpenClash 路由器向，游戏下载 CDN 细分 | **采用**：游戏/Steam CDN 直连 + 自定义直连 |
| [SukkaW/Surge](https://github.com/SukkaW/Surge) | 4,839 | 2026-12-18 | 否 | AGPL-3.0 | 规则片段 + ruleset.skk.moe 自建 CDN | **间接采用**：经 Repcz 引入其广告集 |
| [Repcz/Tool](https://github.com/Repcz/Tool) | 1,262 | 2026-12-22 | 否 | MIT | 8 个客户端同构规则（75 类） | **主力采用**：MIT 许可、含 xAI/Claude 等新条目 |
| [DustinWin/ruleset_geodata](https://github.com/DustinWin/ruleset_geodata) | 1,481 | 2026-12-22 | 否 | GPL-3.0 | 每日 3 点构建 geodata + 30+ 精选 ruleset | **主力采用**：国内向精选集，维护最勤 |

---

## 三、格式分析：整合的真正成本

上游至少有 4 种互不兼容的格式，同一个仓库甚至会同时产出两种：

| 来源 | 实际格式 | 样例 |
|---|---|---|
| DustinWin `*.list` | **裸域名**，无类型前缀（等价 mihomo `behavior: domain`） | `chatgpt.com` |
| DustinWin IP 文件 | **裸 CIDR**，无 `IP-CIDR,` 前缀 | `149.154.160.0/20` |
| Repcz / ACL4SSR | **classical**：`TYPE,value` | `DOMAIN-SUFFIX,chatgpt.com` |
| blackmatrix7 (Clash) | **YAML + payload** + classical | `payload:` 换行 `- DOMAIN-SUFFIX,chatgpt.com` |
| blackmatrix7 (Shadowrocket) | **纯文本 classical**，无 payload 头 | `DOMAIN-SUFFIX,chatgpt.com` |
| Loyalsoldier / Aethersailor | **YAML + payload** + 裸域名 / `+.` 前缀 | `payload:` 换行 `- '+.example.com'` |

**结论**：任何"整合"都必须先做归一化。本仓库统一输出 **classical**（`DOMAIN-SUFFIX` / `DOMAIN` / `DOMAIN-KEYWORD` / `IP-CIDR` / `IP-CIDR6` / `IP-ASN`），因为它同时兼容 Mihomo、Shadowrocket、Surge、Stash、Loon，是唯一通用格式。

---

## 四、实测发现的 8 个坑（都会直接导致规则失效）

### 1. blackmatrix7/ios_rule_script 已归档

仓库状态 `archived: true`，最后提交停在 **2026-10-27**。内容冻结，只能当静态补充，不能指望它跟新服务（如 xAI/Grok）。本仓库因此只从中取 45 个稳定的应用级规则。

### 2. IP-CIDR 的两种写法语义不同，且会同时出现

- `IP-CIDR,x` → mihomo 会**解析域名**再比对 IP
- `IP-CIDR,x,no-resolve` → 只匹配**字面 IP** 目标

上游两个源同时给出同一网段的两种写法，合并后产生 **6,800 处语义打架的重复**。
处理规则：**cnip 保留可解析写法**（需要"域名 → 国内 IP → 直连"生效），**其余规则集保留 no-resolve**（避免每次请求都触发一次 DNS 解析）。归一后 cnip 从 27,834 条降到 21,035 条。实现上必须**按网段聚合后再整组移除**不带 `no-resolve` 的变体：同一网段可能同时出现 `IP-CIDR6,x` 与 `IP-CIDR,x`（上游把 IPv6 写成 `IP-CIDR`），早期脚本每个网段只记一条，紧接着又把带 `no-resolve` 的那条删掉，导致 `private` 的 RFC1918 私网段（9 条 IPv4 + 3 条 IPv6 的 `no-resolve` 写法）整段丢失；2026-12-24 已修复并补齐。

### 3. 广告规则体积会爆炸

合并后广告集达到 **257,241 条 / 8.7 MB**。贡献最大的两个源：

- `Loyalsoldier/reject.txt` → 217,932 条
- `SukkaW` 广告集（经 Repcz）→ 152,493 条

对 iOS 端（Shadowrocket）这是很大的下载与内存负担。因此拆出 **`ads-lite`（15,132 条 / ~448 KB）**：只保留 Repcz 小而精的广告源 + ACL4SSR 的 BanAD / BanProgramAD。Mihomo 默认用全量，Shadowrocket 默认用 lite。

### 4. mihomo 的 fake-ip-filter 里 rule-set: 不能带策略后缀

实测（mihomo v1.19.35）：

| 写法 | 结果 |
|---|---|
| `rule-set:fakeip-filter,global` | ❌ not found rule-set: global |
| `rule-set:fakeip-filter,DIRECT` | ❌ not found rule-set: DIRECT |
| `rule-set:fakeip-filter` | ✅ 通过 |

### 5. include-all: true 不满足 mihomo 的策略组校验

v1.19.35 直接报 `proxy group[0]: Korea: `use` or `proxies` missing`。策略组必须显式写 `proxies:` 或 `use:`。

另外 `use: [Subscribe]` 会把该 provider 的全部节点追加进组内（v1.19.36 实测 `/proxies`：带 `use` 的 select 组 `all` 里会多出全部订阅节点，只有 `include-all: true` 的组才是纯净的全量节点）。所以本仓库只给需要从订阅取节点的组写 `use:`——url-test/fallback 等非 select 组、带 `filter` 的组、以及 `include-all: true` 的 `Select`；普通 select 组只列 `proxies` 候选，不写 `use:`，也不写 `include-all`。

### 6. 规则顺序比规则内容更重要

`cnip`（国内 IP）**必须放在 `proxy`（GFW 清单）之后**。反过来的话，一个被墙域名如果恰好解析到国内 IP，会被劫持成直连——这是国内配置最常见的"网站打不开"原因。

本仓库的顺序是：`private → ads → adult → networktest → 专用分组 → cn → proxy → cnip → GEOIP,CN → QUIC 拦截 → MATCH`。

### 7. 跨源冲突必须显式消解

同一个域名在 `cn.list` 和 `proxy.list` 里同时出现的情况真实存在。合并阶段按**优先级**做**后缀感知**（父域匹配）的消解：

`广告  >  专用分组(AI/流媒体/社交/游戏/支付)  >  GFW proxy  >  国内 cn`

本次运行剔除了 **2,158 条**广告重叠、**226 条**国内重叠。校验：`cn` 与 `proxy` 的精确交集 = **0**。

### 8. 策略组 filter 写在 YAML 双引号里，`\b` 会变成退格符

旧的地区组写法 `filter: "(?i)🇭🇰|香港|\b(HK|Hong ?Kong)\b"` 在 YAML 双引号标量里 `\b` 被解析成退格符（0x08），`\bHK…\b` 这一支实际从不生效，`HK-01`、`HK01`、`US01` 这类节点名命不中。2026-12-25 起 `sync.ps1` / `validate_mihomo.py` 统一用 YAML 单引号标量输出 `filter`，`\b`、`\.` 保持字面量；并用 mihomo 实测确认 `HK-02`/`HK01`/`US01`/`JP01`/`SGP`/`TWN-03`/`KR01` 等写法都能归入对应地区组（策略组模板的地区正则与 `Other` 排除正则参考上游 `Aethersailor/Custom_OpenClash_Rules` 的 `proxy-groups` 模板）。

---

## 五、CDN 与大陆可达性

本次运行所在网络实测（出口非大陆，仅作参考，大陆表现务必自行验证）：

| 通道 | 结果 |
|---|---|
| `raw.githubusercontent.com` | ✅ 200 |
| `cdn.jsdelivr.net` / `fastly.jsdelivr.net` / `gcore.jsdelivr.net` | ✅ 200 |
| `gh-proxy.com` | ✅ 200 |
| `ghfast.top` / `raw.gitmirror.com` / `hub.gitmirror.com` | ❌ DNS 解析失败（大陆解析通常正常） |
| `gh-proxy.net` / `cdn.statically.io` | ❌ 证书或连接失败 |

**本仓库的设计决策**：规则集托管在**你自己的 GitHub 仓库**，并对**每个** rule-provider 同时挂载 `raw.githubusercontent.com` 与 `cdn.jsdelivr.net` 两个来源（规则名加 `-cdn` 后缀），两条规则同时生效。任一 CDN 可达即可命中，另一个失败只会产生一条错误日志，不影响分流。

`config/repo.json` 里另有 `ghfast.top` 前缀备用，验证通过后可改为默认。

---

## 六、产出：21 个规则集

| 规则集 | 条目 | 体积 | 策略 | 说明 |
|---|---:|---:|---|---|
| `ads` | 257,241 | 8.7 MB | REJECT | 广告全量（多源合并） |
| `ads-lite` | 15,132 | 448 KB | REJECT | 广告精简版（移动端默认） |
| `cn` | 115,501 | 3.1 MB | DIRECT | 国内域名 |
| `cn-lite` | 6,687 | 189 KB | DIRECT | 国内域名精简版（可选替换 cn） |
| `cnip` | 21,035 | 497 KB | DIRECT | 国内 IP 段 |
| `proxy-extra` | 31,939 | 922 KB | Proxy | 境外全量域名（可选，默认不启用） |
| `proxy` | 8,090 | 225 KB | Proxy | GFW 封锁清单 |
| `media` | 2,244 | 71 KB | Streaming | 流媒体 |
| `networktest` | 1,928 | 54 KB | DIRECT | 测速/连通性检测 |
| `games` | 1,026 | 32 KB | Game | 游戏平台 |
| `social` | 703 | 21 KB | Social | 社交平台 |
| `microsoft` | 661 | 21 KB | Microsoft | 微软服务 |
| `payment` | 494 | 15 KB | Payment | 支付/加密 |
| `ai` | 310 | 10 KB | AI | AI 服务 |
| `apple` | 178 | 6 KB | Apple | 苹果需代理部分 |
| `google` | 89 | 3 KB | Google | Google 全站服务 |
| `private` | 176 | 6 KB | DIRECT | 局域网/私有网络 |
| `fakeip-filter` | 545 | 17 KB | DNS | fake-ip 排除 |
| `trackers` | 118 | 4 KB | DNS | 跟踪器 |
| `telegram` | 59 | 2 KB | Telegram | Telegram（域名+机房 IP） |
| `adult` | 24 | 1 KB | REJECT | 成人内容 |

---

## 七、质量验证

产物不是"看起来对"，而是**用 mihomo 内核实测过**：

- `mihomo -t -f config.yaml` → `test is successful`（EXIT=0）
- 校验覆盖：YAML 语法、`profile.yaml` 里 36 个 rule-provider（18 个启用规则集 × raw/cdn 双源）对应的 classical 规则文件语法、规则顺序、策略组引用、`fake-ip-filter` 的 `rule-set:` 引用、`GEOIP,CN` 加载（8,630 条记录）；`profile.yaml`、`profile.full.yaml`（全量地区版）、`profile.fallback.yaml`（故障转移版）三份模板各自通过 `mihomo -t`
- 校验脚本已内置到 `.github/workflows/validate.yml`，每次 PR 自动跑
- 离线一致性校验：`python scripts/validate_mihomo.py`（纯标准库、只读）核对已提交的 `dist/mihomo/profile.yaml`、两份派生模板（`profile.full.yaml` / `profile.fallback.yaml`，由 `make_templates.py` 从主模板 + `policy.json` 派生）与 `dist/shadowrocket/*.sgmodule` 是否与 `config/policy.json` + `config/repo.json` 的渲染一致，并校验 `Other` 的排除正则与各地区组 filter 同步，防止改了配置忘重新生成产物；validate.yml 在 `sync.ps1 -Refresh` 之前跑它，sync.yml 在渲染之后、提交之前跑它

内容抽查：`ai.list` 命中 `chatgpt.com` / `anthropic.com` / `claude.ai` / `grok.com` / `gemini.google.com`；`cn.list` 命中 `baidu.com` / `taobao.com` / `qq.com` / `aliyun.com`；`proxy.list` 命中 `google.com` / `twitter.com` / `github.com`。

---

## 八、上游许可

| 上游 | 许可 |
|---|---|
| DustinWin/ruleset_geodata | GPL-3.0 |
| Loyalsoldier/clash-rules | GPL-3.0 |
| blackmatrix7/ios_rule_script | GPL-2.0 |
| Repcz/Tool | MIT |
| ACL4SSR/ACL4SSR | CC-BY-SA-4.0 |
| Aethersailor/Custom_OpenClash_Rules | CC-BY-SA-4.0 |
| SukkaW/Surge | AGPL-3.0 |
| v2fly/domain-list-community | MIT |
| MetaCubeX/meta-rules-dat（PassWall 的 GeoIP/GeoSite 数据） | GPL-3.0 |

`dist/` 下的产物由上游派生，**仍受各自许可约束**；本仓库自身的脚本与配置为 MIT。发布前请确认各许可的署名与"相同方式共享"要求。

---

## 九、PassWall / PassWall2 适配（MetaCubeX Geo 数据源）

PassWall 没有"规则集文件"这个概念：分流靠 uci 的 `config shunt_rules` 段加一个分流节点（`protocol '_shunt'`），域名匹配走 Xray/Sing-Box 的 `geosite:`、IP 走 `geoip:`。所以最省事的做法是直接引用 MetaCubeX 维护好的分类，而不是把前面 21 个 list 再逐条搬一遍。

### 1. 上游数据实测（2026-12-24）

| 项目 | 实测值 |
|---|---|
| 仓库 | [MetaCubeX/meta-rules-dat](https://github.com/MetaCubeX/meta-rules-dat)（GPL-3.0，默认分支 master） |
| geoip.dat | 16,694,876 bytes，**261 个标签**（`CN` / `PRIVATE` / `TELEGRAM` / `GOOGLE` / `CLOUDFLARE` …） |
| geosite.dat | 4,378,050 bytes，**1,573 个标签**（文件内全大写存储） |
| GitHub 地址 | `https://github.com/MetaCubeX/meta-rules-dat/releases/latest/download/{geoip.dat,geosite.dat}`，同名 `.sha256sum` 存在（实测 HTTP 200） |
| jsDelivr 镜像 | `https://cdn.jsdelivr.net/gh/MetaCubeX/meta-rules-dat@release/{geoip.dat,geosite.dat}`（含 `.sha256sum`） |
| geosite 属性 | 10,628 条带属性域名，属性键 `ads`(4513) / `cn`(3279) / `telemetry`(1747) / `!cn`(1089) |

PassWall 的 `rule_update.lua` 默认 Geo 地址是 Loyalsoldier 的 geoip/geosite；本仓库安装脚本把 `@global_rules[0].geoip_url` / `geosite_url` 改成 MetaCubeX 地址，并把 `geoip_update` / `geosite_update` 置 1（PassWall 出厂默认是 `0`，不打开就永远不更新）。geo 文件落在 `v2ray_location_asset`（默认 `/usr/share/v2ray/`），下载时会取同名 `.sha256sum` 校验。

### 2. 从 PassWall 源码确认的实现细节

- 规则是 uci `config shunt_rules '<id>'`，字段：`remarks` / `group` / `domain_list` / `ip_list` / `network`(`tcp,udp`|`tcp`|`udp`) / `port` / `protocol`（MultiValue：`http` `tls` `quic` `bittorrent`）。`remarks` 不能重复。
- **UCI section 名只允许 `[A-Za-z0-9_]`**：带连字符的 `config nodes 'pws-shunt'` 会让真实 `uci` 直接报 `Parse error (invalid character in name field)`。所以节点 id 用 `pws_shunt`，生成器 `make_passwall.py` 也加了同名校验（开发机 mock 起初没校验这一点，才让这个错误漏到了实机）。
- 分流节点是 `config nodes`，`option protocol '_shunt'`、`option type 'Xray'` 或 `'sing-box'`、`option shunt_group` 必须与规则的 `option group` **严格相等**（`util_xray.lua`：`if node["shunt_group"] ~= e.group then return end`）；每条规则的目标存在分流节点上的同名 option：`_direct` / `_blackhole` / `_default` / 具体节点 section 名，兜底是 `default_node`。
- **出口节点不预设，交给用户在 LuCI 里选**：`util_xray.lua` / `util_sing-box.lua` 都是 `local default_node_id = node.default_node or "_direct"`（`_direct` 也会让 `dns.final = "direct"`），LuCI 分流节点表单（`shunt_options.lua`）里 Default 行同样 `_node_default = "_direct"`。所以模板把 `default_node` 写 `_direct`（=「未指定」，没选之前代理类规则 `_default` 直连、不会误走别家节点），`--node` 只是可选预设；重跑脚本会先读已有的 `pws_shunt.default_node` 并在它仍指向存在节点时沿用——用户在 LuCI 里选好的出口不会被更新覆盖，只有显式 `--node` 才覆盖。
- **裸域名语义不同**：`util_sing-box.lua` 把没有前缀的域名当 `domain_keyword`（子串匹配），Xray 当后缀匹配。所以生成的规则一律显式写 `domain:` / `full:` / `geosite:`。
- **只有 `protocol` 的规则**：`util_xray.lua` 里没有域名/IP 的规则，只有 `protocol` 非空时才会生成（QUIC 拦截规则靠这个，必须带 `option protocol 'quic'`）。
- `_shunt` 节点默认开 sniffing（`destOverride = {"http","tls","quic"}`），QUIC 协议识别依赖它；Sing-Box 内核会在用户规则后自己追加 QUIC/UDP443 拒绝规则。
- Sing-Box 核心的 `geosite:` 靠 geoview（`check_geoview()` 要求 ≥ 0.1.10）把 geosite 转成 `.srs`；Xray 直接读 dat。缺失 geoview 时 Sing-Box 分流不可用。
- 标签大小写：geoview 用 `strings.ToUpper` 匹配，Xray 实测大写 `geosite:GOOGLE` 也能通过。`@属性` 过滤（`geosite:steam@cn`、`geosite:category-games@cn`、`geosite:category-game-platforms-download@cn`）只在游戏拆分里使用：geoview 按 `@` 拆出属性，只把带该属性的行写进 `.srs`；Xray 26.12.22 对同样写法 `xray run -test` 也是 exit 0。**坑**：Xray 遇到不存在的属性（`geosite:steam@nosuchattr`）不报错、只是匹配不到任何域名，所以 `validate_passwall.py` 会核对 `@属性` 是否真的出现在该标签的 attrs 里（`steam@xx` 直接判错）。
- **单条规则里域名与 IP 是「或」关系**：PassWall 把 `domain_list` + `ip_list` 拼进同一条 sing-box 规则（`rule_set` + `ip_cidr`）。sing-box 1.14.9 `route/rule/rule_abstract.go` 的 `evaluateGroups` 把域名匹配项与目标 IP CIDR 放进同一个 `destinationAddress` 组（命中任一个即满足），Xray 路由规则同样是「任一条件命中」。实机用 `rule_set: geosite-cn` + `ip_cidr: 1.2.3.4/32` 测试，`www.baidu.com` 仍命中规则（走 `block`），证明是或而不是与。注意：域名目的地址（如 SOCKS 带域名）不会触发 IP 匹配，只有按 IP 拨号（透明代理/重定向的真实 LAN 流量就是按 IP）才走 `ip_cidr`。
- PassWall v1 与 PassWall2 的上述字段名与语义一致（两份源码分别核对过）。

### 3. 引用标签（68 个 geosite + 3 个 geoip）与个人 list 的覆盖率

`scripts/validate_passwall.py --coverage` 实测（域名口径，按 MetaCubeX 标签内容比对 `dist/rules/*.list`；带 `@cn` 的标签只比对真正带 `cn` 属性的行）：

| 规则 | 个人 list 域名条目 | 被引用 geosite 标签覆盖 |
|---|---:|---:|
| `PWS_Private` | 143 | 94.4% |
| `PWS_Ads` | 15,009 | **3.8%** |
| `PWS_Adult` | 23 | 87.0% |
| `PWS_NetworkTest` | 1,928 | 100.0% |
| `PWS_AI` | 300 | 89.3% |
| `PWS_Telegram` | 30 | 60.0% |
| `PWS_Media` | 1,636 | 42.3% |
| `PWS_Social` | 668 | 88.9% |
| `PWS_GamesCN`（国内，直连） | 987 | 5.6%（55 条：`steam@cn` / `category-games@cn` / `category-games-cn` / `category-game-platforms-download@cn`） |
| `PWS_Games`（海外，代理） | 987 | 92.3% |
| `PWS_Payment` | 482 | 67.0% |
| `PWS_Google` | 85 | 98.8% |
| `PWS_Microsoft` | 661 | 82.3% |
| `PWS_Apple` | 147 | 92.5% |
| `PWS_CN` | 114,787 | 96.6% |
| `PWS_Proxy` | 7,975 | 55.2% |
| `PWS_ProxyExtra`（可选） | 31,315 | 85.7% |

结论：除了广告（MetaCubeX 广告类目只有约 1 千条，远小于 `ads-lite` 的 1.5 万条）与流媒体（个人 list 收录了大量播放/CDN 域名，geosite 的媒体标签更窄），其余分类覆盖率在 60%~100%。广告要更狠只能另走 PassWall 自带广告拦截或 `block_host`。

游戏拆分的口径：`games.list` 987 条里 `PWS_GamesCN` 命中 55 条（54 个不重复域名）、`PWS_Games` 命中 911 条（908 个不重复），两者重叠 39 个域名（就是 `geosite:category-games-!cn` 里带 `cn` 属性的那 39 行），靠顺序由 `PWS_GamesCN` 先接走；并集 923 个不重复域名（93.5%），比拆分前单条 `PWS_Games`（只列 12 个平台标签，61.7%）高——`category-games-!cn`（909 行）实测是 11 个平台标签的超集，`category-game-platforms-download`（492 行）补上了下载 CDN 长尾。

### 4. 校验手段（都实际跑过）

- `scripts/validate_passwall.py`：纯标准库解析 v2ray 二进制格式的 `geosite.dat` / `geoip.dat`，逐条核对引用的 68 + 3 个标签存在（含 `steam@cn` / `category-games@cn` / `category-game-platforms-download@cn` 三个 `@cn` 属性标签，并核对属性真的出现在该标签里）、`domain:` / `full:` / `regexp:` 行与 IP/CIDR 行格式、每条规则都有匹配条件，并比对 `dist/passwall/*` 与 `config/passwall.json` 的渲染结果（忽略生成时间戳），防止"改了配置忘了重新生成"。解析时保留了每行的属性列表，`--coverage` 对 `@cn` 标签也能给出精确覆盖率。CI 用 `--refresh` 重新下载 dat。
- 行尾：仓库根加了 `.gitattributes`，把 `dist/passwall/*` 与 `scripts/install-passwall.sh` 固定为 `eol=lf`——Windows 上 `core.autocrlf=true` 时不会把它们 checkout / 提交成 CRLF（路由器上 `sh` 与 `uci` 对 `\r` 零容忍）。
- 真实内核：按 PassWall `util_xray.lua` 的语义把全部 19 条规则拼成 Xray routing 配置，用 **Xray 26.12.22 `xray run -test`** 针对 MetaCubeX dat 跑出 `Configuration OK.`（exit 0）；把某个 `geosite:` 换成不存在的标签、或 `geoip:` 换成不存在的名字，立刻 exit=23 失败（证明测试有牙齿）。注意 Xray 对不存在的 `@属性` 不报错（exit 0），这类错误由 `validate_passwall.py` 拦。
- 安装脚本：`sh -n` / `bash -n` 语法检查通过；开发机上用 mock `uci` 把 `install.sh` 跑了 **60 项流程校验**（dry-run、完整安装、重跑幂等、缺 `--node`、非法节点名、`--core sing-box`、`--rules-only`、损坏规则文件回滚、jsdelivr 源、主节点 / ACL 引用保护下的卸载拒绝、正常卸载），全部通过——这一步抓出一个真 bug：`--rules-only` 原本会把已有的分流节点也删掉。

### 5. 实机验证（2026-12-24，iStoreOS 24.10.8 / x86_64）

环境：`luci-app-passwall 26.12.13-r1`（PassWall v1，没装 PassWall2）、`sing-box 1.14.9`、`xray-core 26.11.9`、`geoview 0.2.9`；路由器已有 200+ 个节点全是 `type=sing-box`（anytls / hysteria2 / urltest），所以分流节点用 `--core sing-box`、`--node` 指向当时的默认 urltest 节点。

1. 第一次实机安装就踩坑：规则段追加后 `uci commit` 报 `uci: Parse error (invalid character in name field) at line 5199`，原因是节点 section 名带了连字符（`pws-shunt`）。脚本按设计把备份 `/etc/config/passwall` 恢复回去（`PWS_*` 为 0、主节点未变），没有留下半截配置。
2. 改成 `pws_shunt`（并在 mock `uci` 里补上 section 名合法性校验，复现同样的 Parse error）后安装成功：`PWS_*` 规则 + `pws_shunt`（`type=sing-box`、`protocol=_shunt`、`shunt_group=PWS`、`default_node=<urltest 节点>`、`domainStrategy=IPOnDemand`）写进 `/etc/config/passwall`，脚本里 `uci commit` / 数量校验 / 节点字段冒烟校验全部通过。（随后把脚本改成**不预设出口节点**：模板 `default_node` 写 `_direct`，`--node` 变成可选预设；重跑脚本会沿用已有的 `pws_shunt.default_node`，LuCI 里选好的出口不会被更新覆盖。路由器上的 `default_node=14eic282` 就是当初用 `--node` 装的，等效于在 LuCI 的 Default 行选它。）
3. 主节点切到 `pws_shunt` 并 `restart` 后（restart 用时约 4 秒）：
   - 生成的 `/tmp/etc/passwall/acl/default/global.json` 里，18 条启用规则按预期顺序出现在 `route.rules`，出口分别映射到 `direct` / `reject` / `urltest-<出口>`；可选规则 `PWS_ProxyExtra` 未启用所以没出现；sing-box 内建 QUIC 拒绝规则排在我们那条 `reject udp/443 quic` 后面。
   - 68 个 geosite + 3 个 geoip 标签经 geoview 转成 71 个 `.srs` 文件放在 `/tmp/etc/passwall_tmp/singbox_srss/`（合计 836 KB），`sing-box check -c global.json` 返回 0，进程稳定。
4. 局域网客户端（本机）实测：百度 / B站 / 淘宝直连 200；Google / YouTube / ChatGPT / GitHub / X 全部 200；Cloudflare trace 出口 `158.247.248.32`（`loc=KR`、`colo=ICN`，跟随 `default_node` 的韩国 urltest）；`doubleclick.net` / `googlesyndication.com` / `googleadservices.com` 直接连接失败（拦截规则在 DNS 阶段就 reject 掉）。
5. 一个容易误会的点：`ifconfig.me` / `ipinfo.io` / `api.ip.sb` 这些查 IP 站点落在 `geosite:category-ip-geo-detect`，被 `PWS_NetworkTest` 规则直连，所以它们显示的是宽带出口 IP 而不是代理出口 IP；要看代理出口得用 Cloudflare trace 之类不在该标签里的地址。
6. 游戏拆分（`PWS_GamesCN` 直连 → `PWS_Games` 代理）重装后（19 条 `PWS_*`，脚本自动备份为 `/tmp/passwall.pws.bak.20261224120340`，`restart` 重建配置，`sing-box check` 通过）：
   - `global.json` 的 `route.rules` 第 13 条是 `{"outbound":"direct","ip_cidr":[23 个 Steam 网段],"rule_set":["geosite-steam@cn","geosite-category-games@cn","geosite-category-games-cn","geosite-category-game-platforms-download@cn","geosite-category-game-accelerator-cn"],"action":"route"}`，第 14 条是 `{"outbound":"urltest-14eic282","rule_set":["geosite-steam","geosite-category-games-!cn","geosite-category-game-platforms-download"],"action":"route"}`——顺序与落点都对。geoview 为 `@cn` 标签单独生成 `.srs`：`geosite-steam@cn.srs` 314 B、`geosite-category-games@cn.srs` 505 B、`geosite-category-game-platforms-download@cn.srs` 428 B（很小，说明只装了带 `cn` 属性的行）。
   - 语义 A/B 测试：在路由器上用 sing-box 1.14.9 另起一个只含这两条规则的临时 SOCKS 实例（`rule_set` 直接指向 `/tmp/etc/passwall_tmp/singbox_srss/` 里的真实 `.srs`）。**A 配置**（国内→`direct`，海外→`block`，兜底 `block`）：`steamchina.com` 302、`dl.steam.clngaa.com` 200、`www.4399.com` 301、`www.leigod.com` 301、`dl.delivery.mp.microsoft.com` 404 全部放行（命中 GamesCN）；`store.steampowered.com` / `steamcommunity.com` / `www.epicgames.com` / `www.blizzard.com` 全被 block。**B 配置**（国内→`block`，海外→`direct`）：前 5 个全被 block，后 4 个 302 / 302 / 301 / 307 放行（命中 Games）；`example.com` 两套都 block（落到兜底）。
   - `ip_list`：同一配置下按 IP 拨 `103.28.54.136`（Steam 内容缓存网段）→ 200 放行，`1.1.1.1` → block；按域名拨 `cache1-hkg1.steamcontent.com`（域名不在 `@cn` 标签里、但解析到该网段）→ block，因为 sing-box 对「域名目的地」不会自动解析去匹配 `ip_cidr`；局域网流量走透明代理（重定向）时目的地址本来就是 IP，这条网段才生效。
   - 局域网客户端实测：`store.steampowered.com` 200（3.0s，经代理）、`steamcommunity.com` 200、`api.steampowered.com` 404（可达）、`www.epicgames.com` 403（可达）、`www.blizzard.com` 307、`steamchina.com` 302（0.25s）、`dl.steam.clngaa.com` 200（0.23s）、`st.dl.eccdnx.com` 200（0.25s）；对照百度 200（0.09s），Google / YouTube 200；Cloudflare trace 出口 `158.247.235.77`（`loc=KR`、`colo=ICN`）。

**仍未实机验证**：`--core xray` 路径（这台路由器节点全是 sing-box 类型；含 `@cn` 标签的 19 条规则只在本机 Xray 26.12.22 跑过 `run -test` 配置加载）、PassWall2、真正 QUIC 流量的拦截效果（本机 curl 不带 HTTP/3，只在生成的 sing-box 规则里确认了那两条 reject 规则）、`--update-geo` 触发 `rule_update.lua` 重新下载 MetaCubeX 大文件（路由器上此前已有 MetaCubeX 的 geo 文件，安装脚本只是把地址与开关对齐）、真实 Steam 客户端下载走直连（只验证了规则语义、`ip_list` 按 IP 命中与站点可达，没有跑客户端下载测速/抓包）。
