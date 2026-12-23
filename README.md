# 个人分流规则集 · Clash / Mihomo / Shadowrocket

面向**中国大陆用户**的个人规则集：把 GitHub 上 6 个主流上游规则仓库（162 个文件）**归一化、跨源冲突消解**后，产出可直接订阅的 Mihomo 配置与 Shadowrocket 模块。

> 上游调研与选型依据见 **[docs/research.md](docs/research.md)**（含实测踩坑记录）。
> 产物已用 **mihomo v1.19.35 内核 `mihomo -t` 校验通过**。

当前状态：**21 个规则集 · 463,850 条规则 · 162 个上游源 0 失败**

---

## 1. 快速开始（三步）

### 第 1 步：确认仓库配置

编辑 `config/repo.json`：

```json
{
  "owner": "Njryadmin",
  "repo": "personal-rules",
  "branch": "main",
  "proxyProvider": "Subscribe"
}
```

### 第 2 步：生成产物并推送

```bash
git clone https://github.com/Njryadmin/personal-rules.git
cd personal-rules
pwsh -File scripts/sync.ps1 -Refresh    # 需要 PowerShell 7+
git add -A && git commit -m "init" && git push
```

> 想省事也可以不本地跑——仓库自带 GitHub Actions，推上去后每天 03:17（UTC+8）会自动同步并提交。

### 第 3 步：客户端引用

**Mihomo**：把 `dist/mihomo/profile.yaml` 作为配置模板，填入自己的机场订阅地址。
**Shadowrocket**：模块地址填 `https://raw.githubusercontent.com/Njryadmin/personal-rules/main/dist/shadowrocket/mozzie-Rules.sgmodule`

---

## 2. 规则集总览

| 规则集 | 条目 | 体积 | 走哪 | 说明 |
|---|---:|---:|---|---|
| `ads` | 256,827 | 8.7 MB | REJECT | 广告全量（Mihomo 默认） |
| `ads-lite` | 15,126 | 0.5 MB | REJECT | 广告精简版（Shadowrocket 默认） |
| `cn` | 115,494 | 3.0 MB | DIRECT | 国内域名 |
| `cn-lite` | 6,687 | 0.2 MB | DIRECT | 国内域名精简版（低配设备替换 cn） |
| `cnip` | 21,034 | 0.5 MB | DIRECT | 国内 IP 段 |
| `proxy` | 8,090 | 0.2 MB | Proxy | GFW 封锁清单 |
| `proxy-extra` | 32,061 | 0.9 MB | Proxy | 境外全量域名（默认不启用） |
| `media` | 2,244 | 70 KB | Streaming | Netflix / Disney+ / HBO / YouTube / Spotify |
| `networktest` | 1,928 | 52 KB | DIRECT | 测速与连通性检测 |
| `games` | 1,011 | 31 KB | Game | Steam / Epic / 暴雪 / 任天堂 |
| `social` | 703 | 22 KB | Social | X / FB / IG / Reddit / TikTok |
| `microsoft` | 661 | 20 KB | Microsoft | 微软服务 |
| `payment` | 494 | 14 KB | Payment | PayPal / Binance |
| `fakeip-filter` | 545 | 17 KB | DNS | fake-ip 排除 |
| `ai` | 309 | 10 KB | AI | ChatGPT / Claude / Gemini / Grok |
| `apple` | 178 | 6 KB | Apple | Apple TV+ / 部分需代理接口 |
| `private` | 167 | 6 KB | DIRECT | 局域网与私有网络 |
| `trackers` | 119 | 4 KB | DNS | 跟踪器（走 realip） |
| `telegram` | 59 | 3 KB | Telegram | Telegram 域名 + 机房 IP 段 |
| `adult` | 24 | 1 KB | REJECT | 成人内容 |

---

## 3. 分流顺序（重点）

```text
private(局域网) → ads(广告) → adult → networktest(测速)
  → ai → telegram → media → social → games → payment
  → google → microsoft → apple
  → cn(国内域名,直连) → proxy(GFW清单,代理) → cnip(国内IP,直连)
  → GEOIP,CN → 屏蔽 QUIC → MATCH(兜底)
```

几个刻意的设计：

- **广告排最前**：广告域名如果被后面的规则先命中，就会变成"能显示但带追踪"。
- **AI 组排在国内直连之前**：AI 服务的 CDN 域名有一部分落在国内段，先命中国内直连就会掉线。
- **cnip 排在 proxy 之后**：反过来会把"被墙但恰好解析到国内 IP"的域名劫持成直连——这是国内配置最常见的"打不开"。
- **屏蔽 QUIC(UDP/443)**：国内 UDP 443 常被 RST，强制回落 TCP 后 YouTube / Google 反而更稳。不想要就删掉那条 `AND,((NETWORK,udp),(DST-PORT,443)),REJECT`。

---

## 4. 中国大陆要点

**DNS**
- 默认走阿里/腾讯 DoH（`https://dns.alidns.com/dns-query` / `https://doh.pub/dns-query`），默认 DNS 服务器用 223.5.5.5 / 119.29.29.29 明文解析（不被污染）。
- fake-ip 排除清单引用 `fakeip-filter` 与 `trackers` 两个规则集，覆盖 NTP / STUN / 本地 / 连通性探测域名，避免这些域名拿到假 IP 后连不通。

**CDN 兜底**
- 每个 rule-provider 同时挂 `raw.githubusercontent.com` 与 `cdn.jsdelivr.net` 两个地址（后者规则名带 `-cdn` 后缀）。任一可达即可命中。
- 如果你测出来 jsDelivr 更快，把 `config/repo.json` 的 `"primaryCdn": "raw"` 改成 `"jsdelivr"`，或者自行改成 `ghfast.top` 前缀。

**IPv6**
- 默认关闭（`ipv6: false`）。很多机场不支持 IPv6，开着会有一半连接走不出去。家里宽带有原生 IPv6 且节点支持时再开。

**流媒体解锁**
- `Streaming` 是独立策略组，建议单独指定节点。默认节点地区不对会提示"仅限某地区"。

---

## 5. 目录结构

```text
.
├── config/
│   ├── repo.json          # 你的 GitHub 仓库信息、CDN 策略、代理提供器名
│   ├── sources.json       # 上游源登记表（162 个文件：URL / 解析方式 / 归属规则集）
│   └── policy.json        # 分流策略：规则集定义、规则顺序、策略组、冲突消解优先级
├── scripts/
│   ├── sync.ps1           # 同步 + 归一化 + 冲突消解 + 渲染（PowerShell 7+）
│   ├── summary.py         # 生成 Actions 摘要
│   └── make_test_config.py# 生成离线校验用的测试配置
├── dist/                  # 产物（由脚本生成，勿手改）
│   ├── rules/*.list       # 21 个规则集（classical 格式，通用）
│   ├── mihomo/profile.yaml
│   ├── shadowrocket/mozzie-Rules.sgmodule
│   └── MANIFEST.json      # 每个上游的状态、每个规则集的条目数
├── docs/research.md       # 上游调研报告
└── .github/workflows/
    ├── sync.yml           # 每天自动同步上游并提交
    └── validate.yml       # PR 自动跑 mihomo -t 校验
```

---

## 6. 自定义

**加一个新上游源**：编辑 `config/sources.json`，追加一条：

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

`parse` 可选：`auto`（自动嗅探）、`domain`（裸域名）、`yaml`（带 payload 的 YAML）、`classical`（已是 TYPE,value）、`ipcidr`（纯 IP）。

**改分流优先级**：`config/policy.json` → `merge`：

```json
{
  "adsWinOverEverything": true,
  "dedicatedWinOverCn": true,
  "cnWinOverProxy": true
}
```

- `cnWinOverProxy: false` → GFW 清单优先于国内清单（想让某些国内域名强制走代理时用）
- `dedicatedWinOverCn: false` → 专用分组也让位于国内直连

**改规则顺序 / 加规则**：`config/policy.json` → `rules` 数组，顺序即优先级。

**加策略组**：`config/policy.json` → `groups`，或直接改 `dist/mihomo/profile.yaml`（但会被下次同步覆盖，建议改配置源）。

**本地跑一次**：`pwsh -File scripts/sync.ps1`（用缓存，秒级）；加 `-Refresh` 强制重拉上游。

---

## 7. 自动化

| 工作流 | 触发 | 作用 |
|---|---|---|
| `sync.yml` | 每天 03:17 UTC+8 / 手动 | 拉取 162 个上游 → 归一化 → 消解 → 生成 dist → 自动提交 |
| `validate.yml` | 每次 PR / 手动 | 下载 mihomo 内核，跑 `mihomo -t` 校验配置与规则集 |

同步失败不会覆盖上一份可用产物：脚本按 URL 缓存到 `.cache/`，单个源拉取失败时回退到缓存，只要还有内容就继续。

---

## 8. 常见问题

**Q：规则里某个网站没走代理？**
A：先看它落在哪个规则集。改 `config/policy.json` 的 `rules` 顺序，或往对应 `out` 里加源，再重跑脚本。

**Q：广告规则太大，Shadowrocket 卡？**
A：Shadowrocket 模块默认已用 `ads-lite`。想更小就改 `config/repo.json` 的 `"shadowrocketAds"` 指向别的规则集。

**Q：想加新的流媒体 / AI 服务？**
A：优先在 `config/sources.json` 里加对应的细分规则（blackmatrix7 的目录名最全，虽然仓库已归档但内容稳定），归到 `media` / `ai`。

**Q：`proxy-extra` 是什么，要不要开？**
A：境外全量域名（GFW 清单之外）。开了命中更全，但会多出一些"看起来像国内"的境外站点走代理。默认关闭，需要时在 `profile.yaml` 里取消对应注释。

**Q：规则什么时候更新？**
A：上游每日构建，仓库每天 03:17 UTC+8 自动同步；客户端侧 `interval: 86400` 每天拉一次。

---

## 9. 上游与许可

上游：DustinWin/ruleset_geodata、Loyalsoldier/clash-rules、Repcz/Tool、ACL4SSR/ACL4SSR、Aethersailor/Custom_OpenClash_Rules、blackmatrix7/ios_rule_script（经 SukkaW/Surge）。

本仓库脚本与配置为 MIT；`dist/` 产物由上游派生，**受各自许可约束**（GPL-2.0 / GPL-3.0 / MIT / CC-BY-SA-4.0 / AGPL-3.0）。详见 [docs/research.md](docs/research.md) 第八节。
