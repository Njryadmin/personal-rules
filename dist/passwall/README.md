# PassWall / PassWall2 分流规则（MetaCubeX Geo 数据源）

> 由 `scripts/make_passwall.py` 从 `config/passwall.json` 生成，勿手改。
> 生成时间（UTC）：2026-12-25 20:06 UTC

面向 OpenWrt **PassWall / PassWall2** 的 Sing-Box / Xray 分流规则：19 条 `config shunt_rules`（启用 18 条，可选 1 条），全部挂在规则组 `PWS` 下；匹配内容引用 **MetaCubeX/meta-rules-dat** 维护的 `geosite:` / `geoip:` 分类。

## 文件

| 文件 | 作用 |
|---|---|
| `install.sh` | 路由器上运行的安装脚本（幂等，重跑即更新；支持卸载 / dry-run） |
| `shunt-rules.uci` | 纯规则段：`config shunt_rules` × 19，可直接追加到 `/etc/config/passwall(2)` |
| `shunt-node.template.uci` | 分流节点（`protocol '_shunt'`）模板，含每条规则的默认落点；安装脚本替换 `__CORE__` 后写入。出口节点不预设：`default_node` 留 `_direct`，装完在 LuCI 的 Default 行选 |
| `MANIFEST.json` | 规则、引用标签、geo 地址的机器可读清单 |

## 一键安装（推荐）

在路由器 SSH 里执行（出口节点不用写死，装完到 LuCI 里选）：

```sh
wget -qO /tmp/pws-install.sh https://raw.githubusercontent.com/Njryadmin/personal-rules/main/dist/passwall/install.sh
sh /tmp/pws-install.sh                        # 默认 --core xray；节点全是 sing-box 就加 --core sing-box
```

**出口节点不在脚本里预设**：分流节点的 `default_node` 留 `_direct`（PassWall 对「未指定」的默认值，LuCI 的 Default 行同样显示「直连」），脚本不替用户选。装完到 LuCI「节点列表 → 编辑 `pws_shunt`」把 **Default** 行选成你自己的出口节点——代理类规则（`_default`）都用它，单条规则也能单独指定。重跑安装脚本会沿用你在 LuCI 里已经选好的节点；想安装时就预设（批量部署）：`sh /tmp/pws-install.sh --node <出口节点section>`，找 section 名：`uci show passwall | grep "=nodes" | cut -d. -f2 | cut -d= -f1`（PassWall2 把 `passwall` 换成 `passwall2`）。没选之前代理类规则会按直连走。

脚本会做这些事：

1. 备份 `/etc/config/<app>` 到 `/tmp/`；删除旧的 `PWS_*` 规则段与 `pws_shunt` 节点（可重复执行）
2. 追加 `shunt-rules.uci` 的 19 条规则（`option group 'PWS'`）
3. 按 `--core` 写入分流节点 `pws_shunt`：直连类 → `_direct`，拦截类 → `_blackhole`，代理类 → `_default`（跟随分流节点的 Default 行）；`default_node` 不预设（留 `_direct`），传了 `--node` 或之前已在 LuCI 选过才会写具体节点
4. 把 GeoIP/GeoSite 更新地址写成 MetaCubeX，并打开 `geoip_update` / `geosite_update`
5. `uci commit` 并重启服务

常用参数：

| 参数 | 说明 |
|---|---|
| `--node <section>` | 可选：预设出口节点（写入分流节点 `default_node`）。不传就留 `_direct`，装完到 LuCI「节点列表 → 编辑 `pws_shunt` → Default 行」自己选；重跑脚本时沿用已有选择 |
| `--core xray\|sing-box` | 分流节点核心类型，默认 `xray` |
| `--app passwall\|passwall2` | 同时装了二者时指定，默认自动探测 |
| `--geo-source github\|jsdelivr` | Geo 数据下载源，默认 `github`（release 最新版） |
| `--rules-only` | 只装/更新规则，不建分流节点（你在 LuCI 里自己建） |
| `--update-geo` | 安装后立刻调用 PassWall 的 `rule_update.lua` 拉取 geo 文件 |
| `--dry-run` | 只打印将要写入的内容 |
| `--no-restart` | 不重启 PassWall |
| `--uninstall` | 删除 `PWS_*` 规则与 `pws_shunt` 节点 |

安装/更新后首次需要让 PassWall 下载 Geo 文件：LuCI「规则管理 → 规则版本」点更新（或安装时加 `--update-geo`）。

### Geo 数据源（MetaCubeX）

| 源 | 地址 |
|---|---|
| GeoIP（github，默认） | `https://github.com/MetaCubeX/meta-rules-dat/releases/latest/download/geoip.dat` |
| GeoSite（github，默认） | `https://github.com/MetaCubeX/meta-rules-dat/releases/latest/download/geosite.dat` |
| GeoIP（jsdelivr 备用） | `https://cdn.jsdelivr.net/gh/MetaCubeX/meta-rules-dat@release/geoip.dat` |
| GeoSite（jsdelivr 备用） | `https://cdn.jsdelivr.net/gh/MetaCubeX/meta-rules-dat@release/geosite.dat` |

两个源都提供同名 `.sha256sum`，PassWall 的规则更新会做 sha256 校验；geo 文件落在 `v2ray_location_asset`（默认 `/usr/share/v2ray/`）。

## 手动安装（不用脚本）

1. 把 `shunt-rules.uci` 里的内容追加到 `/etc/config/passwall`（或 `/etc/config/passwall2`），执行 `uci commit passwall` 并重启 PassWall。
2. LuCI「节点列表 → 添加 → 分流（Sing-Box/Xray）」：分流规则组选 `PWS`，默认行选你的出口节点，代理类规则选「使用默认节点」，直连类选「直连」，拦截类选「黑洞」。
3. LuCI「规则管理」：GeoIP/GeoSite 更新地址改成 MetaCubeX（或直接先跑一遍 `install.sh --rules-only` 让它写 uci），然后点更新。

## 规则顺序与默认落点（越靠前优先级越高）

| # | 规则 ID | 说明 | 匹配（MetaCubeX 标签） | 默认落点 | 对应 Mihomo 规则集 |
|---:|---|---|---|---|---|
| 1 | `PWS_Private` | PWS·局域网直连 | `geosite:private`<br>`geoip:private` | `_direct` | `private` |
| 2 | `PWS_Ads` | PWS·广告拦截 | `geosite:category-ads-all`<br>`geosite:category-ads-and-telemetry` | `_blackhole` | `ads-lite` |
| 3 | `PWS_Adult` | PWS·成人内容 | `geosite:category-porn` | `_blackhole` | `adult` |
| 4 | `PWS_NetworkTest` | PWS·测速直连 | `geosite:category-speedtest`<br>`geosite:ookla-speedtest`<br>`geosite:speedtest`<br>`geosite:openspeedtest`<br>`geosite:test-ipv6`<br>`geosite:connectivity-check`<br>`geosite:category-ip-geo-detect` | `_direct` | `networktest` |
| 5 | `PWS_AI` | PWS·AI 服务 | `geosite:category-ai-!cn`<br>`geosite:openai`<br>`geosite:anthropic`<br>`geosite:google-gemini`<br>`geosite:google-deepmind`<br>`geosite:xai` | `_default` | `ai` |
| 6 | `PWS_Telegram` | PWS·Telegram | `geosite:telegram`<br>`geoip:telegram` | `_default` | `telegram` |
| 7 | `PWS_Media` | PWS·流媒体 | `geosite:netflix`<br>`geosite:disney`<br>`geosite:hbo`<br>`geosite:hulu`<br>`geosite:primevideo`<br>`geosite:youtube`<br>`geosite:spotify`<br>`geosite:twitch`<br>`geosite:apple-tvplus`<br>`geosite:apple-music`<br>`geosite:biliintl`<br>`geosite:abema`<br>`geosite:dailymotion`<br>`geosite:viu`<br>`geosite:tidal`<br>`geosite:soundcloud`<br>`geosite:deezer`<br>`geosite:bbc`<br>`geosite:iqiyi`<br>`geosite:hotstar`<br>`geosite:bahamut`<br>`geosite:tvb`<br>`geosite:kktv` | `_default` | `media` |
| 8 | `PWS_Social` | PWS·社交平台 | `geosite:meta`<br>`geosite:twitter`<br>`geosite:reddit`<br>`geosite:tiktok` | `_default` | `social` |
| 9 | `PWS_GamesCN` | PWS·国内游戏平台 | `geosite:steam@cn`<br>`geosite:category-games@cn`<br>`geosite:category-games-cn`<br>`geosite:category-game-platforms-download@cn`<br>`geosite:category-game-accelerator-cn`<br>`45.121.184.0/24`<br>`103.10.124.0/23`<br>`103.28.54.0/24`<br>`146.66.152.0/24`<br>`146.66.155.0/24`<br>`153.254.86.0/24`<br>`155.133.224.0/22`<br>`155.133.230.0/24`<br>`155.133.232.0/23`<br>`155.133.234.0/24`<br>`155.133.236.0/22`<br>`155.133.240.0/23`<br>`155.133.244.0/23`<br>`155.133.246.0/24`<br>`155.133.248.0/21`<br>`162.254.192.0/21`<br>`185.25.182.0/23`<br>`190.217.32.0/22`<br>`192.69.96.0/22`<br>`205.196.6.0/24`<br>`208.64.200.0/22`<br>`208.78.164.0/22`<br>`205.185.194.0/24` | `_direct` | `games` |
| 10 | `PWS_Games` | PWS·海外游戏平台 | `geosite:steam`<br>`geosite:category-games-!cn`<br>`geosite:category-game-platforms-download` | `_default` | `games` |
| 11 | `PWS_Payment` | PWS·支付/加密 | `geosite:paypal`<br>`geosite:binance`<br>`geosite:category-cryptocurrency` | `_default` | `payment` |
| 12 | `PWS_Google` | PWS·Google | `geosite:google` | `_default` | `google` |
| 13 | `PWS_Microsoft` | PWS·Microsoft | `geosite:microsoft`<br>`geosite:microsoft-dev`<br>`geosite:bing`<br>`geosite:azure`<br>`geosite:onedrive` | `_default` | `microsoft` |
| 14 | `PWS_Apple` | PWS·Apple | `geosite:apple`<br>`geosite:apple-tvplus`<br>`geosite:apple-music`<br>`geosite:apple-intelligence`<br>`geosite:icloudprivaterelay` | `_default` | `apple` |
| 15 | `PWS_CN` | PWS·国内直连 | `geosite:cn`<br>`geosite:google-cn`<br>`geosite:apple-cn` | `_direct` | `cn` |
| 16 | `PWS_Proxy` | PWS·GFW 代理 | `geosite:gfw` | `_default` | `proxy` |
| 17 | `PWS_ProxyExtra` | PWS·境外全量（可选）（可选） | `geosite:geolocation-!cn` | `_default` | `proxy-extra` |
| 18 | `PWS_CNIP` | PWS·国内 IP 直连 | `geoip:cn` | `_direct` | `cnip` |
| 19 | `PWS_BlockQUIC` | PWS·屏蔽 QUIC | `protocol=quic, udp/443` | `_blackhole` | `-` |

分流节点的 `default_node`（LuCI 里的 **Default** 行，兜底）= 你在 LuCI 里选的出口节点（或 `--node` 预设的那个），等价于 Mihomo 版 `MATCH → Proxies`。脚本不替用户选：没选之前它是 `_direct`，代理类规则（`_default`）会直连——所以装完第一件事是到 LuCI 的 Default 行选节点。
想让 AI / 流媒体 / 社交走不同地区的节点：LuCI「节点列表 → 编辑 `pws_shunt`」，在分流规则表里把对应规则从「使用默认节点」改成具体节点即可，不用改文件。

## 与 Mihomo / Shadowrocket 版的差异

- **匹配内容换成 geosite/geoip 分类**：不是把 21 个 list 逐条搬进 PassWall，而是引用 MetaCubeX 维护的分类标签；分类本身每天随 MetaCubeX 更新。
- **广告拦截弱一些**：MetaCubeX 的 `category-ads-all` + `category-ads-and-telemetry` 约 1 千余条，远小于 `ads-lite`（1.5 万条）。需要更狠的广告拦截：用 PassWall 自带广告拦截，或把 `ads-lite.list` 转成 `block_host` 放进 `/etc/passwall/rules/`。
- **没有 PROCESS-NAME / IP-ASN 规则**：PassWall 分流规则没有对应字段（Telegram 的机房段改用 `geoip:telegram`）。
- **Google / Apple 分类含中国可直连域名**：MetaCubeX 的 `geosite:google` 含 `google.cn` / `googleapis.cn` / `gstatic.cn`，`geosite:apple` 含 `apple.com.cn`；本规则与 Mihomo 版一样把 Google / Apple 排在 `cn` 之前，所以它们跟 Mihomo 版去向一致（走 Google / Apple 组）。
- **`@属性` 只用在游戏拆分**：`PWS_GamesCN` 用 `geosite:steam@cn` / `geosite:category-games@cn` / `geosite:category-game-platforms-download@cn` 挑出 MetaCubeX 标了 `cn` 属性的国内行（Steam 国内 CDN、蒸汽平台、国服游戏等），`PWS_Games` 再用全量标签把剩下的海外平台接走。geoview（Sing-Box）按 `@` 拆分属性；Xray 26.12.22 实测同样接受 `@` 写法，但**属性写错不会报错、只会匹配不到任何域名**，所以 `validate_passwall.py` 会核对 `@属性` 确实存在于该标签（`steam@cn` 通过，`steam@xx` 直接报错）。
- **游戏平台拆成国内 / 海外两条**：`PWS_GamesCN`（直连，含 23 个 Steam 下载/对局网段）排在 `PWS_Games`（代理）之前——单条规则里域名与 IP 在 Sing-Box / Xray 都是「或」关系，Steam 国内 CDN 域名或落在 Steam 网段的连接直连，商店 / 社区 / API 及海外平台走代理。Mihomo 版只有一条 `games → Game`。
- **屏蔽 QUIC**：`PWS_BlockQUIC` 放在 `PWS_CNIP` 之后、兜底之前，与 Mihomo 版位置一致（只拦会落到兜底的 UDP/443）。Xray 依赖分流节点的 sniffing（`_shunt` 节点默认开）；Sing-Box 内核本身还会在用户规则后追加一条 QUIC 拒绝。
- **Xray / sing-box 前缀语义差异已避开**：域名行一律显式写 `domain:` / `full:` / `geosite:`——PassWall 的 sing-box 实现会把裸域名当日志关键词（`domain_keyword`）而非后缀匹配，Xray 则当后缀匹配。

## 更新与卸载

```sh
# 更新（重跑即更新规则 + 刷新分流节点选项；会沿用你在 LuCI 里选好的出口节点）
sh /tmp/pws-install.sh

# 卸载
sh /tmp/pws-install.sh --uninstall
```

## 校验

仓库侧（开发机 / CI）：

```bash
python3 scripts/make_passwall.py            # 重新生成 dist/passwall/*
python3 scripts/validate_passwall.py --coverage   # 下载/复用 MetaCubeX dat，校验所有标签存在 + 行格式 + 与 list 的覆盖率
```

`validate_passwall.py` 会解析 `geosite.dat` / `geoip.dat` 的真实标签表，逐个核对本配置引用的每个 `geosite:` / `geoip:` 名称（含 `@属性`）；标签不存在会直接报错退出。
