# 上游规则集调研报告

> 调研时间：2026-12-23　|　数据来源：GitHub REST API + 仓库快照实测 + mihomo v1.19.35 内核校验
> 所有 star 数 / 更新时间 / 归档状态均为当日实测值，非记忆推断。

---

## 一、结论先说

GitHub 上做 Clash/Mihomo/Shadowrocket 分流规则的仓库，**没有一个可以直接抄**。原因是它们的**分发格式不统一**（至少 4 种），且**相互之间存在语义冲突**（同一域名在 A 仓库是"直连"、在 B 仓库是"代理"）。

所以本仓库的做法是：

1. 用 `config/sources.json` 登记 **162 个上游文件**，覆盖 6 个仓库；
2. `scripts/sync.ps1` 把它们**归一化**成统一的 classical 规则行；
3. 按**明确的优先级**做跨源冲突消解（这一步是上游都没有的）；
4. 产出 21 个规则集 + Mihomo 配置 + Shadowrocket 模块。

当前合并产物：**21 个规则集 / 463,850 条规则 / 162 个上游源 0 失败**。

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

## 四、实测发现的 7 个坑（都会直接导致规则失效）

### 1. blackmatrix7/ios_rule_script 已归档

仓库状态 `archived: true`，最后提交停在 **2026-10-27**。内容冻结，只能当静态补充，不能指望它跟新服务（如 xAI/Grok）。本仓库因此只从中取 45 个稳定的应用级规则。

### 2. IP-CIDR 的两种写法语义不同，且会同时出现

- `IP-CIDR,x` → mihomo 会**解析域名**再比对 IP
- `IP-CIDR,x,no-resolve` → 只匹配**字面 IP** 目标

上游两个源同时给出同一网段的两种写法，合并后产生 **6,800 处语义打架的重复**。
处理规则：**cnip 保留可解析写法**（需要"域名 → 国内 IP → 直连"生效），**其余规则集保留 no-resolve**（避免每次请求都触发一次 DNS 解析）。归一后 cnip 从 27,834 条降到 21,034 条。

### 3. 广告规则体积会爆炸

合并后广告集达到 **256,827 条 / 8.7 MB**。贡献最大的两个源：

- `Loyalsoldier/reject.txt` → 217,932 条
- `SukkaW` 广告集（经 Repcz）→ 152,493 条

对 iOS 端（Shadowrocket）这是很大的下载与内存负担。因此拆出 **`ads-lite`（15,126 条 / ~500 KB）**：只保留 Repcz 小而精的广告源 + ACL4SSR 的 BanAD / BanProgramAD。Mihomo 默认用全量，Shadowrocket 默认用 lite。

### 4. mihomo 的 fake-ip-filter 里 rule-set: 不能带策略后缀

实测（mihomo v1.19.35）：

| 写法 | 结果 |
|---|---|
| `rule-set:fakeip-filter,global` | ❌ not found rule-set: global |
| `rule-set:fakeip-filter,DIRECT` | ❌ not found rule-set: DIRECT |
| `rule-set:fakeip-filter` | ✅ 通过 |

### 5. include-all: true 不满足 mihomo 的策略组校验

v1.19.35 直接报 `proxy group[0]: Korea: `use` or `proxies` missing`。策略组必须显式写 `proxies:` 或 `use:`（本仓库统一写 `use: [Subscribe]`）。

### 6. 规则顺序比规则内容更重要

`cnip`（国内 IP）**必须放在 `proxy`（GFW 清单）之后**。反过来的话，一个被墙域名如果恰好解析到国内 IP，会被劫持成直连——这是国内配置最常见的"网站打不开"原因。

本仓库的顺序是：`private → ads → adult → networktest → 专用分组 → cn → proxy → cnip → GEOIP,CN → QUIC 拦截 → MATCH`。

### 7. 跨源冲突必须显式消解

同一个域名在 `cn.list` 和 `proxy.list` 里同时出现的情况真实存在。合并阶段按**优先级**做**后缀感知**（父域匹配）的消解：

`广告  >  专用分组(AI/流媒体/社交/游戏/支付)  >  GFW proxy  >  国内 cn`

本次运行剔除了 **2,158 条**广告重叠、**226 条**国内重叠。校验：`cn` 与 `proxy` 的精确交集 = **0**。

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
| `ads` | 256,827 | 8.7 MB | REJECT | 广告全量（多源合并） |
| `ads-lite` | 15,126 | 0.5 MB | REJECT | 广告精简版（移动端默认） |
| `cn` | 115,494 | 3.0 MB | DIRECT | 国内域名 |
| `cn-lite` | 6,687 | 0.2 MB | DIRECT | 国内域名精简版（可选替换 cn） |
| `cnip` | 21,034 | 0.5 MB | DIRECT | 国内 IP 段 |
| `proxy-extra` | 32,061 | 0.9 MB | Proxy | 境外全量域名（可选，默认不启用） |
| `proxy` | 8,090 | 0.2 MB | Proxy | GFW 封锁清单 |
| `media` | 2,244 | 70 KB | Streaming | 流媒体 |
| `networktest` | 1,928 | 52 KB | DIRECT | 测速/连通性检测 |
| `games` | 1,011 | 31 KB | Game | 游戏平台 |
| `social` | 703 | 22 KB | Social | 社交平台 |
| `microsoft` | 661 | 20 KB | Microsoft | 微软服务 |
| `payment` | 494 | 14 KB | Payment | 支付/加密 |
| `ai` | 309 | 10 KB | AI | AI 服务 |
| `apple` | 178 | 6 KB | Apple | 苹果需代理部分 |
| `private` | 167 | 6 KB | DIRECT | 局域网/私有网络 |
| `fakeip-filter` | 545 | 17 KB | DNS | fake-ip 排除 |
| `trackers` | 119 | 4 KB | DNS | 跟踪器 |
| `telegram` | 59 | 3 KB | Telegram | Telegram（域名+机房 IP） |
| `adult` | 24 | 1 KB | REJECT | 成人内容 |

---

## 七、质量验证

产物不是"看起来对"，而是**用 mihomo 内核实测过**：

- `mihomo -t -f config.yaml` → `test is successful`（EXIT=0）
- 校验覆盖：YAML 语法、21 个 rule-provider 文件的 classical 规则语法、规则顺序、策略组引用、`fake-ip-filter` 的 `rule-set:` 引用、`GEOIP,CN` 加载（8,630 条记录）
- 校验脚本已内置到 `.github/workflows/validate.yml`，每次 PR 自动跑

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

`dist/` 下的产物由上游派生，**仍受各自许可约束**；本仓库自身的脚本与配置为 MIT。发布前请确认各许可的署名与"相同方式共享"要求。
