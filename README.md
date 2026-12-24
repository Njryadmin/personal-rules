# 🛡️ 个人分流规则集 · Clash / Mihomo / Shadowrocket / PassWall

面向**中国大陆用户**的个人规则集：把 GitHub 上 6 个主流上游规则仓库（162 个文件）**归一化、跨源冲突消解**后，产出可直接订阅的 Mihomo 配置、Shadowrocket 模块，以及面向 OpenWrt **PassWall / PassWall2** 的分流规则（Geo 数据源为 MetaCubeX）。

- 📊 **21 个规则集 · 463,850 条规则 · 162 个上游源 0 失败**；另有 **PassWall 分流规则 19 条（规则组 `PWS`）**
- ✅ **mihomo v1.19.35** `mihomo -t` 校验通过；PassWall 规则用 **Xray 26.12.22** 对 MetaCubeX geo 数据校验通过，并在 **iStoreOS 24.10.8（luci-app-passwall 26.12.13 / sing-box 1.14.9）** 实机跑通
- 📄 上游调研与选型依据：[docs/research.md](docs/research.md)

---

## 🚀 1. 快速开始

### 1️⃣ 确认仓库配置

编辑 `config/repo.json`：

```json
{
  "owner": "Njryadmin",
  "repo": "personal-rules",
  "branch": "main",
  "proxyProvider": "Subscribe"
}
```

### 2️⃣ 生成产物并推送

```bash
git clone https://github.com/Njryadmin/personal-rules.git
cd personal-rules
pwsh -File scripts/sync.ps1 -Refresh    # 需要 PowerShell 7+
git add -A && git commit -m "init" && git push
```

不本地跑也可以：推上去后 GitHub Actions 每天 03:17（UTC+8）自动同步并提交。

### 3️⃣ 客户端引用

- **Mihomo**：把 `dist/mihomo/profile.yaml` 作为配置模板，填入自己的机场订阅地址。
- **Shadowrocket**：模块地址填 `https://raw.githubusercontent.com/Njryadmin/personal-rules/main/dist/shadowrocket/mozzie-Rules.sgmodule`

---

## 📦 2. 规则集总览

| 规则集 | 条目 | 体积 | 走哪 | 说明 |
|---|---:|---:|---|---|
| `ads` | 256,827 | 8.7 MB | REJECT | 🚫 广告全量（Mihomo 默认） |
| `ads-lite` | 15,126 | 0.5 MB | REJECT | 🚫 广告精简版（Shadowrocket 默认） |
| `cn` | 115,494 | 3.0 MB | DIRECT | 🇨🇳 国内域名 |
| `cn-lite` | 6,687 | 0.2 MB | DIRECT | 🇨🇳 国内域名精简版（低配设备替换 cn） |
| `cnip` | 21,034 | 0.5 MB | DIRECT | 🇨🇳 国内 IP 段 |
| `proxy` | 8,090 | 0.2 MB | Proxy | 🌐 GFW 封锁清单 |
| `proxy-extra` | 32,061 | 0.9 MB | Proxy | 🌐 境外全量域名（默认不启用） |
| `media` | 2,244 | 70 KB | Streaming | 🎬 Netflix / Disney+ / HBO / YouTube / Spotify |
| `networktest` | 1,928 | 52 KB | DIRECT | ⚡ 测速与连通性检测 |
| `games` | 1,011 | 31 KB | Game | 🎮 Steam / Epic / 暴雪 / 任天堂 |
| `social` | 703 | 22 KB | Social | 💬 X / FB / IG / Reddit / TikTok |
| `microsoft` | 661 | 20 KB | Microsoft | 🪟 微软服务 |
| `payment` | 494 | 14 KB | Payment | 💳 PayPal / Binance |
| `fakeip-filter` | 545 | 17 KB | DNS | 🏷️ fake-ip 排除 |
| `ai` | 309 | 10 KB | AI | 🤖 ChatGPT / Claude / Gemini / Grok |
| `apple` | 178 | 6 KB | Apple | 🍎 Apple TV+ / 部分需代理接口 |
| `private` | 167 | 6 KB | DIRECT | 🏠 局域网与私有网络 |
| `trackers` | 119 | 4 KB | DNS | 📡 跟踪器（走 realip） |
| `telegram` | 59 | 3 KB | Telegram | ✈️ Telegram 域名 + 机房 IP 段 |
| `adult` | 24 | 1 KB | REJECT | 🔞 成人内容 |

---

## 🧭 3. 分流顺序（重点）

```text
private(局域网) → ads(广告) → adult → networktest(测速)
  → ai → telegram → media → social → games → payment
  → google → microsoft → apple
  → cn(国内域名,直连) → proxy(GFW清单,代理) → cnip(国内IP,直连)
  → GEOIP,CN → 屏蔽 QUIC → MATCH(兜底)
```

关键设计：

- **广告排最前**：广告域名一旦被后面的规则先命中，就会变成「能显示但带追踪」。
- **AI 组排在国内直连之前**：AI 服务的 CDN 域名有一部分落在国内段，先命中国内直连就会掉线。
- **cnip 排在 proxy 之后**：反过来会把「被墙但恰好解析到国内 IP」的域名劫持成直连。
- **屏蔽 QUIC（UDP/443）**：国内 UDP 443 常被 RST，强制回落 TCP 后 YouTube / Google 更稳。不想要就删掉那条 `AND,((NETWORK,udp),(DST-PORT,443)),REJECT`。

---

## 🧱 4. PassWall / PassWall2 分流规则（MetaCubeX Geo 数据源）

面向 OpenWrt **PassWall / PassWall2**（Sing-Box / Xray 核心）的 `config shunt_rules`，共 **19 条**（启用 18 条 + 可选 1 条），挂在独立规则组 `PWS` 下，不与自带规则组冲突。匹配内容不是逐条搬运 list，而是引用 **[MetaCubeX/meta-rules-dat](https://github.com/MetaCubeX/meta-rules-dat)** 的 `geosite:` / `geoip:` 分类；Geo 数据下载地址也指向 MetaCubeX（release 最新版，带 `.sha256sum` 校验）。

- 📁 配置源 `config/passwall.json` → 生成器 `scripts/make_passwall.py` → 产物 `dist/passwall/`（`install.sh` / `shunt-rules.uci` / `shunt-node.template.uci` / `README.md` / `MANIFEST.json`）→ 校验 `scripts/validate_passwall.py`
- 📐 顺序与 Mihomo 版一一对应：`Private → Ads → Adult → NetworkTest → AI → Telegram → Media → Social → GamesCN → Games → Payment → Google → Microsoft → Apple → CN → Proxy →（ProxyExtra 可选）→ CNIP → BlockQUIC`
- 🎯 落点：直连类（Private / NetworkTest / GamesCN / CN / CNIP）→ `_direct`；拦截类（Ads / Adult / BlockQUIC）→ `_blackhole`；代理类 → `_default`（跟随分流节点 `default_node`，等价 Mihomo 的 `MATCH → Proxies`）
- 🎮 游戏平台分国内 / 海外两条：`PWS_GamesCN`（直连）= `geosite:steam@cn` + `geosite:category-games@cn` + `geosite:category-games-cn` + `geosite:category-game-platforms-download@cn` + `geosite:category-game-accelerator-cn` + 23 个 Steam 下载/对局网段；`PWS_Games`（代理）= `geosite:steam` + `geosite:category-games-!cn` + `geosite:category-game-platforms-download`。`@cn` 只挑带 `cn` 属性的行（Steam 国内 CDN、蒸汽平台、国服游戏）先接走，Steam 商店 / 社区 / API 与 Epic、暴雪等海外平台落到后一条走代理

**一键安装**（路由器 SSH，root）：

```sh
wget -qO /tmp/pws-install.sh https://raw.githubusercontent.com/Njryadmin/personal-rules/main/dist/passwall/install.sh
sh /tmp/pws-install.sh                        # 出口节点不用传；默认 --core xray，节点全是 sing-box 就加 --core sing-box
```

- 🔌 **出口节点不在脚本里预设**：分流节点的 `default_node` 留 `_direct`（PassWall 对「未指定」的默认值）。装完到 LuCI「节点列表 → 编辑 `pws_shunt`」把 **Default** 行选成你自己的出口节点——代理类规则（`_default`）都用它，单条规则也能单独指定。重跑安装脚本会沿用你在 LuCI 里选好的节点；`--node <section>` 只是可选预设（批量部署才用，section 名用 `uci show passwall | grep "=nodes" | cut -d. -f2 | cut -d= -f1` 查，PassWall2 换成 `passwall2`）。没选之前代理类规则按直连走
- 🛡️ 脚本幂等（重跑即更新）；改配置前把 `/etc/config/<app>` 备份到 `/tmp/<app>.pws.bak.<时间>`，写入后冒烟校验，失败自动回滚
- ⚙️ 常用参数：`--dry-run` 只预览 · `--uninstall` 卸载 · `--core sing-box` 换内核 · `--geo-source jsdelivr` 换 Geo 源 · `--rules-only` 只装规则 · `--update-geo` 立刻更新 geo 文件 · `--node <section>` 可选预设出口节点
- 🖱️ 装完在 LuCI「基本设置 → 主节点」选 **PWS 分流总节点**，在「节点列表 → 编辑 pws_shunt」的 Default 行选出口节点，并在「规则管理」点一次 GeoSite/GeoIP 更新（或安装时加 `--update-geo`）
- 📖 细节（分流节点字段、手动安装、与 Mihomo 版的差异、校验命令）见 [`dist/passwall/README.md`](dist/passwall/README.md)

需要知道的差异：

- **广告拦截弱一些**：MetaCubeX 的 `category-ads-all` + `category-ads-and-telemetry` 约 1 千条，远小于 `ads-lite` 的 1.5 万条；要更强拦截就用 PassWall 自带广告拦截。
- **`geosite:google` / `geosite:apple` 含国内可直连域名**（`google.cn`、`apple.com.cn` 等）：二者排在 `cn` 之前，与 Mihomo 版一致。
- **`proxy-extra`（`PWS_ProxyExtra`，`geosite:geolocation-!cn`）默认不启用**：节点模板不给它设目标，需要时在分流节点里给它选节点即可生效。

---

## 🇨🇳 5. 中国大陆要点

**🧭 DNS**
- 默认走阿里/腾讯 DoH（`https://dns.alidns.com/dns-query` / `https://doh.pub/dns-query`），默认 DNS 用 223.5.5.5 / 119.29.29.29 明文解析（不被污染）。
- `proxy-server-nameserver` 单独用 Cloudflare / Google DoH（`https://1.1.1.1/dns-query` / `https://8.8.8.8/dns-query`）解析节点服务器域名：节点域名一旦解析错，代理直接连不上；用 IP 形式的 DoH 还能避开「解析 DoH 域名」的引导问题。
- fake-ip 排除清单引用 `fakeip-filter` 与 `trackers`，覆盖 NTP / STUN / 本地 / 连通性探测域名，避免拿到假 IP 后连不通。

**🌐 CDN 兜底**
- 每个 rule-provider 同时挂 `raw.githubusercontent.com` 与 `cdn.jsdelivr.net` 两个地址（后者规则名带 `-cdn` 后缀），任一可达即可命中。
- 若 jsDelivr 更快，把 `config/repo.json` 的 `"primaryCdn": "raw"` 改成 `"jsdelivr"`，或改成 `ghfast.top` 前缀。

**📡 IPv6**
- 默认关闭（`ipv6: false`）。很多机场不支持 IPv6，开着会有一半连接走不出去；家宽有原生 IPv6 且节点支持时再开。

**🎬 流媒体解锁**
- `Streaming` 是独立策略组，建议单独指定节点；默认节点地区不对会提示「仅限某地区」。

---

## 📁 6. 目录结构

```text
.
├── config/
│   ├── repo.json          # 你的 GitHub 仓库信息、CDN 策略、代理提供器名
│   ├── sources.json       # 上游源登记表（162 个文件：URL / 解析方式 / 归属规则集）
│   ├── policy.json        # 分流策略：规则集定义、规则顺序、策略组、冲突消解优先级
│   └── passwall.json      # PassWall 分流规则定义：MetaCubeX Geo 地址、规则顺序与落点
├── scripts/
│   ├── sync.ps1           # 同步 + 归一化 + 冲突消解 + 渲染（PowerShell 7+）
│   ├── summary.py         # 生成 Actions 摘要
│   ├── make_test_config.py# 生成离线校验用的测试配置
│   ├── make_passwall.py   # 生成 dist/passwall/*（纯标准库，不联网）
│   ├── install-passwall.sh# 路由器上执行的安装脚本模板（由 make_passwall.py 渲染）
│   └── validate_passwall.py # 解析 MetaCubeX geosite/geoip dat，校验标签与产物同步
├── dist/                  # 产物（由脚本生成，勿手改）
│   ├── rules/*.list       # 21 个规则集（classical 格式，通用）
│   ├── mihomo/profile.yaml
│   ├── shadowrocket/mozzie-Rules.sgmodule
│   ├── passwall/          # PassWall / PassWall2 分流规则（install.sh 等 5 个文件）
│   └── MANIFEST.json      # 每个上游的状态、每个规则集的条目数
├── docs/research.md       # 上游调研报告
└── .github/workflows/
    ├── sync.yml           # 每天自动同步上游并提交
    └── validate.yml       # PR 自动跑 mihomo -t 与 PassWall 规则校验
```

---

## 🛠️ 7. 自定义

**➕ 加一个新上游源**：编辑 `config/sources.json`，追加一条：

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

**⚖️ 改分流优先级**：`config/policy.json` → `merge`：

```json
{
  "adsWinOverEverything": true,
  "dedicatedWinOverCn": true,
  "cnWinOverProxy": true
}
```

- `cnWinOverProxy: false` → GFW 清单优先于国内清单（想让某些国内域名强制走代理时用）
- `dedicatedWinOverCn: false` → 专用分组也让位于国内直连

**🔀 改规则顺序 / 加规则**：`config/policy.json` → `rules` 数组，顺序即优先级。

**🧩 加策略组**：`config/policy.json` → `groups`（直接改 `dist/mihomo/profile.yaml` 会被下次同步覆盖，建议改配置源）。

**🧱 改 PassWall 分流规则**：编辑 `config/passwall.json`（`rules` 顺序即优先级，`target` 取 `_direct` / `_blackhole` / `_default` 或节点 section 名），然后重新生成并校验：

```bash
python scripts/make_passwall.py                  # 重新生成 dist/passwall/*
python scripts/validate_passwall.py              # 核对 MetaCubeX 标签 + 行格式 + 产物同步（首次会下载 dat 到 .cache/metacubex）
python scripts/validate_passwall.py --coverage --offline   # 顺带看每个规则集被标签覆盖的比例
```

**💻 本地跑一次**：`pwsh -File scripts/sync.ps1`（用缓存，秒级）；加 `-Refresh` 强制重拉上游。

---

## ⚙️ 8. 自动化

| 工作流 | 触发 | 作用 |
|---|---|---|
| `sync.yml` | 每天 03:17 UTC+8 / 手动 | 拉取 162 个上游 → 归一化 → 消解 → 生成 dist → 重新生成 `dist/passwall` → 自动提交 |
| `validate.yml` | 每次 PR / 手动 | 下载 mihomo 内核跑 `mihomo -t`；另有 job 用 MetaCubeX 最新 dat 校验 PassWall 规则引用的 `geosite:` / `geoip:` 标签全部存在、产物与配置同步 |

同步失败不会覆盖上一份可用产物：脚本按 URL 缓存到 `.cache/`，单个源拉取失败时回退到缓存，只要还有内容就继续。

---

## ❓ 9. 常见问题

**Q：规则里某个网站没走代理？**
A：先看它落在哪个规则集。改 `config/policy.json` 的 `rules` 顺序，或往对应 `out` 里加源，再重跑脚本。

**Q：广告规则太大，Shadowrocket 卡？**
A：Shadowrocket 模块默认已用 `ads-lite`。想更小就改 `config/repo.json` 的 `"shadowrocketAds"` 指向别的规则集。

**Q：想加新的流媒体 / AI 服务？**
A：优先在 `config/sources.json` 里加对应的细分规则（blackmatrix7 的目录名最全，仓库虽已归档但内容稳定），归到 `media` / `ai`。

**Q：`proxy-extra` 是什么，要不要开？**
A：境外全量域名（GFW 清单之外）。开了命中更全，但会多出一些「看起来像国内」的境外站点走代理。默认关闭，需要时在 `profile.yaml` 里取消对应注释。

**Q：规则什么时候更新？**
A：上游每日构建，仓库每天 03:17 UTC+8 自动同步；客户端侧 `interval: 86400` 每天拉一次。

---

## 📜 10. 上游与许可

上游：DustinWin/ruleset_geodata、Loyalsoldier/clash-rules、Repcz/Tool、ACL4SSR/ACL4SSR、Aethersailor/Custom_OpenClash_Rules、blackmatrix7/ios_rule_script（经 SukkaW/Surge）；PassWall 规则的 GeoIP/GeoSite 分类来自 **MetaCubeX/meta-rules-dat**（GPL-3.0）。

本仓库脚本与配置为 MIT；`dist/` 产物由上游派生，**受各自许可约束**（GPL-2.0 / GPL-3.0 / MIT / CC-BY-SA-4.0 / AGPL-3.0）。详见 [docs/research.md](docs/research.md) 第八、九节。
