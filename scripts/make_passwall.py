#!/usr/bin/env python3
"""生成 OpenWrt PassWall / PassWall2 分流规则产物。

输入:
  config/passwall.json   规则定义（顺序即优先级；geo 源为 MetaCubeX/meta-rules-dat）
  config/repo.json       仓库信息（拼安装脚本里的下载地址）
  scripts/install-passwall.sh   安装脚本模板（@@GEO...@@ 占位符由本脚本替换）

输出（dist/passwall/）:
  shunt-rules.uci           可直接追加到 /etc/config/passwall(2) 的 config shunt_rules 段
  shunt-node.template.uci   Sing-Box/Xray 分流节点模板（__PROXY_NODE__ / __CORE__ 由安装脚本替换）
  install.sh                路由器上的安装脚本（幂等：重跑即更新）
  README.md                 安装与分流顺序说明
  MANIFEST.json             机器可读清单（规则、标签、geo 地址）

只依赖 Python 3 标准库；不访问网络。标签是否真实存在由 scripts/validate_passwall.py 校验。
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
OUT_DIR = ROOT / "dist" / "passwall"
TEMPLATE_INSTALL = ROOT / "scripts" / "install-passwall.sh"

ID_RE = re.compile(r"^[A-Za-z0-9_]+$")
VALID_TARGETS = {"_direct", "_blackhole", "_default"}
VALID_PROTOCOLS = {"http", "tls", "quic", "bittorrent"}
VALID_NETWORKS = {"tcp", "udp", "tcp,udp"}


def load_json(path: Path):
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def assert_uci_safe(value: str, where: str):
    if not isinstance(value, str) or not value.strip():
        raise SystemExit(f"[passwall] {where}: 值不能为空")
    if "'" in value or "\n" in value or "\r" in value:
        raise SystemExit(f"[passwall] {where}: UCI 单引号值里不能含单引号/换行: {value!r}")


def validate_config(cfg: dict, repo: dict):
    group = cfg.get("group")
    if not isinstance(group, str) or not ID_RE.match(group):
        raise SystemExit("[passwall] group 必须是 [A-Za-z0-9_]+")
    node = cfg.get("node") or {}
    for key in ("id", "remarks", "protocol", "shunt_group", "domainStrategy"):
        assert_uci_safe(str(node.get(key, "")), f"node.{key}")
    if not ID_RE.match(node.get("id", "")):
        raise SystemExit(f"[passwall] node.id 必须是合法的 UCI section 名（只能 [A-Za-z0-9_]，不能带连字符）: {node.get('id')!r}")
    if node["shunt_group"] != group:
        raise SystemExit("[passwall] node.shunt_group 必须等于 group（否则分流节点选不到规则）")

    geo = cfg.get("geo") or {}
    default_source = geo.get("defaultSource")
    if default_source not in (geo.get("sources") or {}):
        raise SystemExit(f"[passwall] geo.defaultSource 无效: {default_source}")

    rules = cfg.get("rules") or []
    if not rules:
        raise SystemExit("[passwall] rules 为空")
    seen = set()
    for index, rule in enumerate(rules, 1):
        rid = rule.get("id", "")
        if not ID_RE.match(rid):
            raise SystemExit(f"[passwall] 第 {index} 条规则 id 非法: {rid!r}")
        if rid in seen:
            raise SystemExit(f"[passwall] 规则 id 重复: {rid}")
        seen.add(rid)
        assert_uci_safe(rule.get("remarks", ""), f"{rid}.remarks")
        target = rule.get("target", "")
        if not target or (target not in VALID_TARGETS and not ID_RE.match(target)):
            raise SystemExit(f"[passwall] {rid}: target 非法: {target!r}")
        has_match = bool(rule.get("domain_list")) or bool(rule.get("ip_list")) or bool(rule.get("protocol"))
        if not has_match:
            raise SystemExit(f"[passwall] {rid}: domain_list / ip_list / protocol 至少要有一项（否则 PassWall 不会生成路由）")
        for entry in rule.get("domain_list") or []:
            assert_uci_safe(entry, f"{rid}.domain_list")
            if not re.match(r"^(geosite|domain|full|regexp):", entry):
                raise SystemExit(f"[passwall] {rid}: 域名行需要显式前缀（geosite:/domain:/full:/regexp:），不要写裸域名: {entry!r}")
        for entry in rule.get("ip_list") or []:
            assert_uci_safe(entry, f"{rid}.ip_list")
        if rule.get("protocol"):
            bad = [p for p in rule["protocol"] if p not in VALID_PROTOCOLS]
            if bad:
                raise SystemExit(f"[passwall] {rid}: protocol 只能是 {sorted(VALID_PROTOCOLS)}: {bad}")
        if rule.get("network") and rule["network"] not in VALID_NETWORKS:
            raise SystemExit(f"[passwall] {rid}: network 只能是 {sorted(VALID_NETWORKS)}")
        if rule.get("port") and not re.match(r"^\d+(-\d+)?(,\d+(-\d+)?)*$", str(rule["port"])):
            raise SystemExit(f"[passwall] {rid}: port 格式非法: {rule['port']!r}")

    for key in ("owner", "repo", "branch"):
        if not repo.get(key):
            raise SystemExit(f"[passwall] config/repo.json 缺少 {key}")
    return group, node, geo, rules


def rule_block(rule: dict, group: str) -> str:
    lines = [f"config shunt_rules '{rule['id']}'"]
    lines.append(f"\toption remarks '{rule['remarks']}'")
    lines.append(f"\toption group '{group}'")
    lines.append(f"\toption network '{rule.get('network', 'tcp,udp')}'")
    if rule.get("port"):
        lines.append(f"\toption port '{rule['port']}'")
    if rule.get("protocol"):
        lines.append(f"\toption protocol '{' '.join(rule['protocol'])}'")
    if rule.get("domain_list"):
        lines.append("\toption domain_list '" + "\n".join(rule["domain_list"]) + "'")
    if rule.get("ip_list"):
        lines.append("\toption ip_list '" + "\n".join(rule["ip_list"]) + "'")
    return "\n".join(lines)


def render_uci(cfg: dict, rules: list, stamp: str) -> str:
    group = cfg["group"]
    geo = cfg["geo"]
    active = sum(1 for r in rules if not r.get("optional"))
    header = [
        "# ============================================================",
        "# personal-rules · OpenWrt PassWall / PassWall2 分流规则（Sing-Box / Xray）",
        f"# 规则组(group): {group}    规则数: {len(rules)}（启用 {active}，可选 {len(rules) - active}）",
        "# GeoIP / GeoSite 上游: MetaCubeX/meta-rules-dat",
        f"#   geoip_url   : {geo['sources'][geo['defaultSource']]['geoip_url']}",
        f"#   geosite_url : {geo['sources'][geo['defaultSource']]['geosite_url']}",
        f"# 生成: scripts/make_passwall.py ← config/passwall.json    {stamp}",
        "# 用法: 安装脚本 dist/passwall/install.sh（推荐），或把本文件追加到 /etc/config/passwall(2) 后 uci commit",
        "# 规则顺序即优先级：越靠前越先匹配（与 Mihomo profile.yaml 的 rules 顺序一致）",
        "# ============================================================",
        "",
    ]
    blocks = []
    for index, rule in enumerate(rules, 1):
        head = f"# [{index:02d}] {rule['remarks']}  →  {rule['target']}" + ("（可选，默认不启用）" if rule.get("optional") else "")
        blocks.append(head)
        if rule.get("why"):
            blocks.append("# " + rule["why"])
        blocks.append(rule_block(rule, group))
        blocks.append("")
    return "\n".join(header + blocks).rstrip() + "\n"


def render_node_template(cfg: dict, rules: list, stamp: str) -> str:
    node = cfg["node"]
    lines = [
        "# ============================================================",
        "# personal-rules · PassWall / PassWall2 分流节点模板（type: _shunt）",
        "# 由安装脚本 install.sh 替换 __CORE__（Xray / sing-box）后写入 uci",
        "# 出口节点故意不预设：default_node 保持 '_direct'（PassWall 对「未指定」的默认值，LuCI 的 Default 行也显示「直连」）。",
        "# 装完到 LuCI「节点列表 → 编辑 " + node["id"] + " → Default 行」选你自己的出口节点（代理类规则都用它，单条规则也能单独选）；",
        "# 安装脚本 --node <section> 只作可选预设，重跑脚本会沿用你在 LuCI 里已经选好的节点。",
        f"# 生成: scripts/make_passwall.py ← config/passwall.json    {stamp}",
        "# 规则组 shunt_group = " + node["shunt_group"] + "：只应用 group 相同的 PWS_* 规则",
        "# ============================================================",
        "",
        f"config nodes '{node['id']}'",
        f"\toption remarks '{node['remarks']}'",
        "\toption type '__CORE__'",
        f"\toption protocol '{node['protocol']}'",
        f"\toption shunt_group '{node['shunt_group']}'",
        "\toption default_node '_direct'",
        f"\toption domainStrategy '{node['domainStrategy']}'",
    ]
    for rule in rules:
        if rule.get("optional"):
            continue
        lines.append(f"\toption {rule['id']} '{rule['target']}'")
    return "\n".join(lines) + "\n"


def render_install(cfg: dict, repo: dict, stamp: str) -> str:
    if not TEMPLATE_INSTALL.exists():
        raise SystemExit(f"[passwall] 缺少安装脚本模板: {TEMPLATE_INSTALL}")
    text = TEMPLATE_INSTALL.read_text(encoding="utf-8")
    sources = cfg["geo"]["sources"]
    replacements = {
        "@@GEOIP_GITHUB@@": sources["github"]["geoip_url"],
        "@@GEOSITE_GITHUB@@": sources["github"]["geosite_url"],
        "@@GEOIP_JSDELIVR@@": sources["jsdelivr"]["geoip_url"],
        "@@GEOSITE_JSDELIVR@@": sources["jsdelivr"]["geosite_url"],
        "@@DEFAULT_GEO_SOURCE@@": cfg["geo"]["defaultSource"],
        "@@OWNER@@": repo["owner"],
        "@@REPO@@": repo["repo"],
        "@@BRANCH@@": repo["branch"],
        "@@GROUP@@": cfg["group"],
        "@@NODE_ID@@": cfg["node"]["id"],
        "@@GENERATED@@": stamp,
    }
    for key, value in replacements.items():
        text = text.replace(key, value)
    leftover = re.findall(r"@@[A-Z0-9_]+@@", text)
    if leftover:
        raise SystemExit(f"[passwall] 安装脚本模板仍有未替换占位符: {sorted(set(leftover))}")
    return text


def render_readme(cfg: dict, repo: dict, rules: list, stamp: str) -> str:
    group = cfg["group"]
    node = cfg["node"]
    geo = cfg["geo"]
    active_rules = [r for r in rules if not r.get("optional")]
    raw_base = f"https://raw.githubusercontent.com/{repo['owner']}/{repo['repo']}/{repo['branch']}/dist/passwall"
    geo_src = geo["sources"][geo["defaultSource"]]

    out = []
    a = out.append
    a("# PassWall / PassWall2 分流规则（MetaCubeX Geo 数据源）")
    a("")
    a("> 由 `scripts/make_passwall.py` 从 `config/passwall.json` 生成，勿手改。")
    a(f"> 生成时间（UTC）：{stamp}")
    a("")
    a(f"面向 OpenWrt **PassWall / PassWall2** 的 Sing-Box / Xray 分流规则：{len(rules)} 条 `config shunt_rules`（启用 {len(active_rules)} 条，可选 {len(rules) - len(active_rules)} 条），"
      f"全部挂在规则组 `{group}` 下；匹配内容引用 **MetaCubeX/meta-rules-dat** 维护的 `geosite:` / `geoip:` 分类。")
    a("")
    a("## 文件")
    a("")
    a("| 文件 | 作用 |")
    a("|---|---|")
    a("| `install.sh` | 路由器上运行的安装脚本（幂等，重跑即更新；支持卸载 / dry-run） |")
    a("| `shunt-rules.uci` | 纯规则段：`config shunt_rules` × " + str(len(rules)) + "，可直接追加到 `/etc/config/passwall(2)` |")
    a("| `shunt-node.template.uci` | 分流节点（`protocol '_shunt'`）模板，含每条规则的默认落点；安装脚本替换 `__CORE__` 后写入。出口节点不预设：`default_node` 留 `_direct`，装完在 LuCI 的 Default 行选 |")
    a("| `MANIFEST.json` | 规则、引用标签、geo 地址的机器可读清单 |")
    a("")
    a("## 一键安装（推荐）")
    a("")
    a("在路由器 SSH 里执行（出口节点不用写死，装完到 LuCI 里选）：")
    a("")
    a("```sh")
    a(f"wget -qO /tmp/pws-install.sh {raw_base}/install.sh")
    a("sh /tmp/pws-install.sh                        # 默认 --core xray；节点全是 sing-box 就加 --core sing-box")
    a("```")
    a("")
    a("**出口节点不在脚本里预设**：分流节点的 `default_node` 留 `_direct`（PassWall 对「未指定」的默认值，LuCI 的 Default 行同样显示「直连」），脚本不替用户选。装完到 LuCI「节点列表 → 编辑 `" + node["id"] + "`」把 **Default** 行选成你自己的出口节点——代理类规则（`_default`）都用它，单条规则也能单独指定。重跑安装脚本会沿用你在 LuCI 里已经选好的节点；想安装时就预设（批量部署）：`sh /tmp/pws-install.sh --node <出口节点section>`，找 section 名：`uci show passwall | grep \"=nodes\" | cut -d. -f2 | cut -d= -f1`（PassWall2 把 `passwall` 换成 `passwall2`）。没选之前代理类规则会按直连走。")
    a("")
    a("脚本会做这些事：")
    a("")
    a("1. 备份 `/etc/config/<app>` 到 `/tmp/`；删除旧的 `PWS_*` 规则段与 `" + node["id"] + "` 节点（可重复执行）")
    a("2. 追加 `shunt-rules.uci` 的 " + str(len(rules)) + " 条规则（`option group '" + group + "'`）")
    a("3. 按 `--core` 写入分流节点 `" + node["id"] + "`：直连类 → `_direct`，拦截类 → `_blackhole`，代理类 → `_default`（跟随分流节点的 Default 行）；`default_node` 不预设（留 `_direct`），传了 `--node` 或之前已在 LuCI 选过才会写具体节点")
    a("4. 把 GeoIP/GeoSite 更新地址写成 MetaCubeX，并打开 `geoip_update` / `geosite_update`")
    a("5. `uci commit` 并重启服务")
    a("")
    a("常用参数：")
    a("")
    a("| 参数 | 说明 |")
    a("|---|---|")
    a("| `--node <section>` | 可选：预设出口节点（写入分流节点 `default_node`）。不传就留 `_direct`，装完到 LuCI「节点列表 → 编辑 `" + node["id"] + "` → Default 行」自己选；重跑脚本时沿用已有选择 |")
    a("| `--core xray\\|sing-box` | 分流节点核心类型，默认 `xray` |")
    a("| `--app passwall\\|passwall2` | 同时装了二者时指定，默认自动探测 |")
    a("| `--geo-source github\\|jsdelivr` | Geo 数据下载源，默认 `github`（release 最新版） |")
    a("| `--rules-only` | 只装/更新规则，不建分流节点（你在 LuCI 里自己建） |")
    a("| `--update-geo` | 安装后立刻调用 PassWall 的 `rule_update.lua` 拉取 geo 文件 |")
    a("| `--dry-run` | 只打印将要写入的内容 |")
    a("| `--no-restart` | 不重启 PassWall |")
    a("| `--uninstall` | 删除 `PWS_*` 规则与 `" + node["id"] + "` 节点 |")
    a("")
    a("安装/更新后首次需要让 PassWall 下载 Geo 文件：LuCI「规则管理 → 规则版本」点更新（或安装时加 `--update-geo`）。")
    a("")
    a("### Geo 数据源（MetaCubeX）")
    a("")
    a("| 源 | 地址 |")
    a("|---|---|")
    a(f"| GeoIP（{geo['defaultSource']}，默认） | `{geo_src['geoip_url']}` |")
    a(f"| GeoSite（{geo['defaultSource']}，默认） | `{geo_src['geosite_url']}` |")
    a(f"| GeoIP（jsdelivr 备用） | `{geo['sources']['jsdelivr']['geoip_url']}` |")
    a(f"| GeoSite（jsdelivr 备用） | `{geo['sources']['jsdelivr']['geosite_url']}` |")
    a("")
    a("两个源都提供同名 `.sha256sum`，PassWall 的规则更新会做 sha256 校验；geo 文件落在 `v2ray_location_asset`（默认 `/usr/share/v2ray/`）。")
    a("")
    a("## 手动安装（不用脚本）")
    a("")
    a("1. 把 `shunt-rules.uci` 里的内容追加到 `/etc/config/passwall`（或 `/etc/config/passwall2`），执行 `uci commit passwall` 并重启 PassWall。")
    a(f"2. LuCI「节点列表 → 添加 → 分流（Sing-Box/Xray）」：分流规则组选 `{group}`，默认行选你的出口节点，"
      "代理类规则选「使用默认节点」，直连类选「直连」，拦截类选「黑洞」。")
    a("3. LuCI「规则管理」：GeoIP/GeoSite 更新地址改成 MetaCubeX（或直接先跑一遍 `install.sh --rules-only` 让它写 uci），然后点更新。")
    a("")
    a("## 规则顺序与默认落点（越靠前优先级越高）")
    a("")
    a("| # | 规则 ID | 说明 | 匹配（MetaCubeX 标签） | 默认落点 | 对应 Mihomo 规则集 |")
    a("|---:|---|---|---|---|---|")
    for index, rule in enumerate(rules, 1):
        parts = []
        for d in rule.get("domain_list") or []:
            parts.append("`" + d + "`")
        for p in rule.get("ip_list") or []:
            parts.append("`" + p + "`")
        if rule.get("protocol"):
            cond = f"protocol={'/'.join(rule['protocol'])}"
            if rule.get("network"):
                cond += f", {rule['network']}"
            if rule.get("port"):
                cond += f"/{rule['port']}"
            parts.append("`" + cond + "`")
        mirror = rule.get("mirror", "-")
        note = rule["remarks"] + ("（可选）" if rule.get("optional") else "")
        a(f"| {index} | `{rule['id']}` | {note} | {'<br>'.join(parts)} | `{rule['target']}` | `{mirror}` |")
    a("")
    a("分流节点的 `default_node`（LuCI 里的 **Default** 行，兜底）= 你在 LuCI 里选的出口节点（或 `--node` 预设的那个），等价于 Mihomo 版 `MATCH → Proxies`。脚本不替用户选：没选之前它是 `_direct`，代理类规则（`_default`）会直连——所以装完第一件事是到 LuCI 的 Default 行选节点。")
    a("想让 AI / 流媒体 / 社交走不同地区的节点：LuCI「节点列表 → 编辑 `" + node["id"] + "`」，在分流规则表里把对应规则从「使用默认节点」改成具体节点即可，不用改文件。")
    a("")
    a("## 与 Mihomo / Shadowrocket 版的差异")
    a("")
    a("- **匹配内容换成 geosite/geoip 分类**：不是把 21 个 list 逐条搬进 PassWall，而是引用 MetaCubeX 维护的分类标签；分类本身每天随 MetaCubeX 更新。")
    a("- **广告拦截弱一些**：MetaCubeX 的 `category-ads-all` + `category-ads-and-telemetry` 约 1 千余条，远小于 `ads-lite`（1.5 万条）。需要更狠的广告拦截：用 PassWall 自带广告拦截，或把 `ads-lite.list` 转成 `block_host` 放进 `/etc/passwall/rules/`。")
    a("- **没有 PROCESS-NAME / IP-ASN 规则**：PassWall 分流规则没有对应字段（Telegram 的机房段改用 `geoip:telegram`）。")
    a("- **Google / Apple 分类含中国可直连域名**：MetaCubeX 的 `geosite:google` 含 `google.cn` / `googleapis.cn` / `gstatic.cn`，`geosite:apple` 含 `apple.com.cn`；本规则与 Mihomo 版一样把 Google / Apple 排在 `cn` 之前，所以它们跟 Mihomo 版去向一致（走 Google / Apple 组）。")
    a("- **`@属性` 只用在游戏拆分**：`PWS_GamesCN` 用 `geosite:steam@cn` / `geosite:category-games@cn` / `geosite:category-game-platforms-download@cn` 挑出 MetaCubeX 标了 `cn` 属性的国内行（Steam 国内 CDN、蒸汽平台、国服游戏等），`PWS_Games` 再用全量标签把剩下的海外平台接走。geoview（Sing-Box）按 `@` 拆分属性；Xray 26.12.22 实测同样接受 `@` 写法，但**属性写错不会报错、只会匹配不到任何域名**，所以 `validate_passwall.py` 会核对 `@属性` 确实存在于该标签（`steam@cn` 通过，`steam@xx` 直接报错）。")
    a("- **游戏平台拆成国内 / 海外两条**：`PWS_GamesCN`（直连，含 23 个 Steam 下载/对局网段）排在 `PWS_Games`（代理）之前——单条规则里域名与 IP 在 Sing-Box / Xray 都是「或」关系，Steam 国内 CDN 域名或落在 Steam 网段的连接直连，商店 / 社区 / API 及海外平台走代理。Mihomo 版只有一条 `games → Game`。")
    a("- **屏蔽 QUIC**：`PWS_BlockQUIC` 放在 `PWS_CNIP` 之后、兜底之前，与 Mihomo 版位置一致（只拦会落到兜底的 UDP/443）。Xray 依赖分流节点的 sniffing（`_shunt` 节点默认开）；Sing-Box 内核本身还会在用户规则后追加一条 QUIC 拒绝。")
    a("- **Xray / sing-box 前缀语义差异已避开**：域名行一律显式写 `domain:` / `full:` / `geosite:`——PassWall 的 sing-box 实现会把裸域名当日志关键词（`domain_keyword`）而非后缀匹配，Xray 则当后缀匹配。")
    a("")
    a("## 更新与卸载")
    a("")
    a("```sh")
    a("# 更新（重跑即更新规则 + 刷新分流节点选项；会沿用你在 LuCI 里选好的出口节点）")
    a("sh /tmp/pws-install.sh")
    a("")
    a("# 卸载")
    a("sh /tmp/pws-install.sh --uninstall")
    a("```")
    a("")
    a("## 校验")
    a("")
    a("仓库侧（开发机 / CI）：")
    a("")
    a("```bash")
    a("python3 scripts/make_passwall.py            # 重新生成 dist/passwall/*")
    a("python3 scripts/validate_passwall.py --coverage   # 下载/复用 MetaCubeX dat，校验所有标签存在 + 行格式 + 与 list 的覆盖率")
    a("```")
    a("")
    a("`validate_passwall.py` 会解析 `geosite.dat` / `geoip.dat` 的真实标签表，逐个核对本配置引用的每个 `geosite:` / `geoip:` 名称（含 `@属性`）；标签不存在会直接报错退出。")
    return "\n".join(out) + "\n"


def render_manifest(cfg: dict, repo: dict, rules: list, stamp: str) -> str:
    geo = cfg["geo"]
    src = geo["sources"][geo["defaultSource"]]
    geosite_tags, geoip_tags = [], []
    for rule in rules:
        for entry in rule.get("domain_list") or []:
            if entry.startswith("geosite:"):
                tag = entry.split(":", 1)[1]
                if tag not in geosite_tags:
                    geosite_tags.append(tag)
        for entry in rule.get("ip_list") or []:
            if entry.startswith("geoip:"):
                tag = entry.split(":", 1)[1]
                if tag not in geoip_tags:
                    geoip_tags.append(tag)
    manifest = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generated_label": stamp,
        "repository": f"{repo['owner']}/{repo['repo']}@{repo['branch']}",
        "target": "OpenWrt PassWall / PassWall2 (Sing-Box / Xray shunt_rules)",
        "group": cfg["group"],
        "node": cfg["node"],
        "geo": {
            "provider": geo["provider"],
            "homepage": geo["homepage"],
            "defaultSource": geo["defaultSource"],
            "geoip_url": src["geoip_url"],
            "geosite_url": src["geosite_url"],
            "sources": geo["sources"],
        },
        "rules": [
            {
                "order": index,
                "id": rule["id"],
                "remarks": rule["remarks"],
                "target": rule["target"],
                "optional": bool(rule.get("optional")),
                "mirror": rule.get("mirror"),
                "domain_list": rule.get("domain_list") or [],
                "ip_list": rule.get("ip_list") or [],
                "protocol": rule.get("protocol") or [],
                "network": rule.get("network", "tcp,udp"),
                "port": rule.get("port"),
                "why": rule.get("why", ""),
            }
            for index, rule in enumerate(rules, 1)
        ],
        "totals": {
            "rules": len(rules),
            "active_rules": sum(1 for r in rules if not r.get("optional")),
            "optional_rules": sum(1 for r in rules if r.get("optional")),
            "geosite_tags": len(geosite_tags),
            "geoip_tags": len(geoip_tags),
        },
        "tags": {"geosite": geosite_tags, "geoip": geoip_tags},
    }
    return json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"


def build_all():
    cfg = load_json(CONFIG_DIR / "passwall.json")
    repo = load_json(CONFIG_DIR / "repo.json")
    group, node, geo, rules = validate_config(cfg, repo)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    files = {
        "shunt-rules.uci": render_uci(cfg, rules, stamp),
        "shunt-node.template.uci": render_node_template(cfg, rules, stamp),
        "install.sh": render_install(cfg, repo, stamp),
        "README.md": render_readme(cfg, repo, rules, stamp),
        "MANIFEST.json": render_manifest(cfg, repo, rules, stamp),
    }
    return cfg, rules, files


def main() -> int:
    cfg, rules, files = build_all()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        path = OUT_DIR / name
        path.write_text(content, encoding="utf-8", newline="\n")
    # install.sh 在 Linux/macOS 上应可执行；Windows 上无意义，忽略失败
    try:
        (OUT_DIR / "install.sh").chmod(0o755)
    except OSError:
        pass
    active = sum(1 for r in rules if not r.get("optional"))
    tags_site = len({e.split(":", 1)[1] for r in rules for e in (r.get("domain_list") or []) if e.startswith("geosite:")})
    tags_ip = len({e.split(":", 1)[1] for r in rules for e in (r.get("ip_list") or []) if e.startswith("geoip:")})
    print(f"[passwall] 规则 {len(rules)} 条（启用 {active}，可选 {len(rules) - active}）；"
          f"引用 geosite 标签 {tags_site} 个、geoip 标签 {tags_ip} 个")
    print(f"[passwall] geo 上游: {cfg['geo']['provider']}（{cfg['geo']['defaultSource']}）")
    for name in files:
        print(f"[passwall] 写出 {OUT_DIR.relative_to(ROOT) / name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
