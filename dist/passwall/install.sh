#!/bin/sh
# personal-rules · OpenWrt PassWall / PassWall2 分流规则安装脚本
# 在路由器上以 root 运行：sh install.sh --node <出口节点section>
# 本文件是模板：@@...@@ 占位符由 scripts/make_passwall.py 替换后输出到 dist/passwall/install.sh
set -eu

REPO_BASE="${PWS_BASE_URL:-https://raw.githubusercontent.com/Njryadmin/personal-rules/main/dist/passwall}"
GROUP='PWS'
NODE_ID='pws_shunt'
DEFAULT_GEO_SOURCE='github'
GENERATED='2026-12-24 10:36 UTC'

APP=''
NODE=''
CORE='xray'
GEO_SOURCE="$DEFAULT_GEO_SOURCE"
RULES_FILE=''
NODE_FILE=''
RULES_ONLY=0
DRY_RUN=0
NO_RESTART=0
UNINSTALL=0
UPDATE_GEO=0

usage() {
	cat <<EOF
personal-rules · PassWall / PassWall2 分流规则安装脚本（生成于 $GENERATED）

用法: sh install.sh [--node <出口节点section>] [选项]

  --node <section>          可选：预设出口节点（写入分流节点 default_node）。不传则不替用户选：
                            default_node 留 _direct（PassWall 对「未指定」的默认值），装完到
                            LuCI「节点列表 → 编辑 $NODE_ID → Default 行」自己选；
                            重跑脚本时沿用你在 LuCI 里已经选好的节点
  --core xray|sing-box      分流节点核心类型（默认 xray）
  --app passwall|passwall2  同时装了二者时指定（默认自动探测）
  --geo-source github|jsdelivr   GeoIP/GeoSite 下载源（默认 $DEFAULT_GEO_SOURCE）
  --rules-only              只安装/更新分流规则，不创建/修改分流节点
  --file <path>             使用本地 shunt-rules.uci（默认从仓库下载）
  --node-file <path>        使用本地 shunt-node.template.uci（默认从仓库下载）
  --update-geo              安装后调用 rule_update.lua 立刻更新 GeoIP/GeoSite
  --dry-run                 只打印将要写入的内容，不修改配置
  --no-restart              不重启 PassWall
  --uninstall               删除 $GROUP 组的 PWS_* 规则与 $NODE_ID 分流节点
  -h, --help                显示本帮助

环境变量:
  PWS_BASE_URL              规则文件下载基地址（默认 GitHub raw，可换成自建镜像）
EOF
}

die() {
	echo "错误: $*" >&2
	exit 1
}

need_arg() {
	[ "$2" -ge 2 ] || die "$1 需要一个参数"
}

while [ $# -gt 0 ]; do
	case "$1" in
		--node) need_arg "$1" $#; NODE="$2"; shift 2 ;;
		--node=*) NODE="${1#*=}"; shift ;;
		--core) need_arg "$1" $#; CORE="$2"; shift 2 ;;
		--core=*) CORE="${1#*=}"; shift ;;
		--app) need_arg "$1" $#; APP="$2"; shift 2 ;;
		--app=*) APP="${1#*=}"; shift ;;
		--geo-source) need_arg "$1" $#; GEO_SOURCE="$2"; shift 2 ;;
		--geo-source=*) GEO_SOURCE="${1#*=}"; shift ;;
		--rules-only) RULES_ONLY=1; shift ;;
		--file) need_arg "$1" $#; RULES_FILE="$2"; shift 2 ;;
		--file=*) RULES_FILE="${1#*=}"; shift ;;
		--node-file) need_arg "$1" $#; NODE_FILE="$2"; shift 2 ;;
		--node-file=*) NODE_FILE="${1#*=}"; shift ;;
		--update-geo) UPDATE_GEO=1; shift ;;
		--dry-run) DRY_RUN=1; shift ;;
		--no-restart) NO_RESTART=1; shift ;;
		--uninstall) UNINSTALL=1; shift ;;
		-h|--help) usage; exit 0 ;;
		*) usage >&2; die "未知参数: $1" ;;
	esac
done

[ "$(id -u)" = "0" ] || die "请用 root 运行（SSH 登录路由器后执行）"
command -v uci >/dev/null 2>&1 || die "找不到 uci 命令，这不是 OpenWrt 环境？"

case "$CORE" in
	xray|Xray) CORE_TYPE='Xray' ;;
	sing-box|singbox) CORE_TYPE='sing-box' ;;
	*) die "--core 只能是 xray 或 sing-box" ;;
esac

case "$GEO_SOURCE" in
	github)
		GEOIP_URL='https://github.com/MetaCubeX/meta-rules-dat/releases/latest/download/geoip.dat'
		GEOSITE_URL='https://github.com/MetaCubeX/meta-rules-dat/releases/latest/download/geosite.dat'
		;;
	jsdelivr)
		GEOIP_URL='https://cdn.jsdelivr.net/gh/MetaCubeX/meta-rules-dat@release/geoip.dat'
		GEOSITE_URL='https://cdn.jsdelivr.net/gh/MetaCubeX/meta-rules-dat@release/geosite.dat'
		;;
	*) die "--geo-source 只能是 github 或 jsdelivr" ;;
esac

if [ -z "$APP" ]; then
	if [ -f /etc/config/passwall ] && [ -x /etc/init.d/passwall ]; then
		APP='passwall'
	elif [ -f /etc/config/passwall2 ] && [ -x /etc/init.d/passwall2 ]; then
		APP='passwall2'
	else
		die "没找到 /etc/config/passwall 或 /etc/config/passwall2，请确认已安装 PassWall"
	fi
fi
case "$APP" in
	passwall|passwall2) ;;
	*) die "--app 只能是 passwall 或 passwall2" ;;
esac
CONFIG_FILE="/etc/config/$APP"
SHARE_DIR="/usr/share/$APP"
[ -f "$CONFIG_FILE" ] || die "缺少 $CONFIG_FILE"
[ -n "$(uci -q get "$APP.@global_rules[0]" 2>/dev/null || true)" ] || die "$APP 配置里没有 @global_rules 段，无法设置 Geo 源与分流规则"

TMP_DIR="/tmp/pws-install.$$"
mkdir -p "$TMP_DIR"
cleanup() { rm -rf "$TMP_DIR"; }
trap cleanup EXIT INT TERM

fetch() {
	# fetch <url> <dest>
	if command -v wget >/dev/null 2>&1; then
		wget -q -O "$2" "$1" 2>/dev/null && return 0
		wget -q --no-check-certificate -O "$2" "$1" && return 0
		return 1
	elif command -v curl >/dev/null 2>&1; then
		curl -fsSL -o "$2" "$1" && return 0
		curl -kfsSL -o "$2" "$1" && return 0
		return 1
	fi
	echo "错误: 系统里既没有 wget 也没有 curl，无法下载；请先安装或改用 --file 指定本地文件" >&2
	return 1
}

list_nodes() {
	for s in $(uci show "$APP" 2>/dev/null | sed -n "s/^${APP}\.\([^=]*\)=nodes\$/\1/p"); do
		if [ "$s" = "$NODE_ID" ]; then continue; fi
		proto="$(uci -q get "$APP.$s.protocol" 2>/dev/null || true)"
		case "$proto" in _shunt|_balancing|_urltest|_iface) continue ;; esac
		rem="$(uci -q get "$APP.$s.remarks" 2>/dev/null || true)"
		echo "  $s  ${rem:+($rem)}"
	done
}

delete_ours() {
	for sec in $(uci show "$APP" 2>/dev/null | sed -n "s/^${APP}\.\([^=]*\)=shunt_rules\$/\1/p"); do
		case "$sec" in
			PWS_*) uci -q delete "$APP.$sec" || true ;;
		esac
	done
	# --rules-only 时不动分流节点（由用户在 LuCI 里建/管）
	if [ "$RULES_ONLY" != "1" ]; then
		uci -q delete "$APP.$NODE_ID" || true
	fi
}

echo "目标: $APP（配置文件 $CONFIG_FILE）"

# ---------------------------------------------------------------- 卸载
if [ "$UNINSTALL" = "1" ]; then
	MAIN_NODE="$(uci -q get "$APP.@global[0].node" 2>/dev/null || true)"
	if [ "$MAIN_NODE" = "$NODE_ID" ]; then
		die "当前主节点（@global[0].node）就是 $NODE_ID；请先在 LuCI「基本设置 → 主节点」切回别的节点，再执行 --uninstall"
	fi
	ACL_REF="$(uci show "$APP" 2>/dev/null | sed -n "s/^${APP}\.\([^=]*\)\.node='${NODE_ID}'\$/\1/p" | head -n 1)"
	if [ -n "$ACL_REF" ]; then
		die "访问控制（ACL）规则 $ACL_REF 正在使用 $NODE_ID；请先在 LuCI「访问控制」里把它改成别的节点，再执行 --uninstall"
	fi
	echo "将删除 $GROUP 组规则（PWS_*）与分流节点 $NODE_ID："
	uci show "$APP" 2>/dev/null | sed -n "s/^${APP}\.\([^=]*\)=shunt_rules\$/\1/p" | while read -r sec; do
		case "$sec" in PWS_*) echo "  - shunt_rules $sec" ;; esac
	done
	if [ "$DRY_RUN" = "1" ]; then
		echo "[dry-run] 未做修改"
		exit 0
	fi
	BACKUP="/tmp/${APP}.pws.bak.$(date +%Y%m%d%H%M%S)"
	cp -a "$CONFIG_FILE" "$BACKUP"
	delete_ours
	uci commit "$APP"
	if [ "$NO_RESTART" != "1" ] && [ -x "/etc/init.d/$APP" ]; then
		/etc/init.d/"$APP" restart >/dev/null 2>&1 || echo "警告: /etc/init.d/$APP restart 返回非零，请到 LuCI 手动重启"
	fi
	echo "已卸载。备份在 $BACKUP（不可用时请到 LuCI 确认分流节点已消失）"
	exit 0
fi

# ---------------------------------------------------------------- 准备规则文件
if [ -n "$RULES_FILE" ]; then
	[ -f "$RULES_FILE" ] || die "找不到 $RULES_FILE"
	RULES_SRC="$RULES_FILE"
else
	RULES_SRC="$TMP_DIR/shunt-rules.uci"
	echo "下载规则: $REPO_BASE/shunt-rules.uci"
	fetch "$REPO_BASE/shunt-rules.uci" "$RULES_SRC" || die "规则下载失败（可用 --file 指定本地 shunt-rules.uci，或设置 PWS_BASE_URL 走镜像）"
fi
grep -q "^config shunt_rules 'PWS_" "$RULES_SRC" || die "$RULES_SRC 看起来不是本仓库的 shunt-rules.uci"
RULE_COUNT="$(grep -c "^config shunt_rules 'PWS_" "$RULES_SRC" || true)"

# ---------------------------------------------------------------- 参数检查
if [ "$RULES_ONLY" != "1" ]; then
	# 出口节点不强制：--node 只是可选预设。都不传时 default_node 用 _direct（PassWall 对「未指定」的默认），
	# 由用户装完在 LuCI「节点列表 → 编辑 $NODE_ID → Default 行」自己选；重跑脚本要沿用已有选择。
	if [ -n "$NODE" ]; then
		case "$NODE" in
			_default|_direct|_blackhole|"$NODE_ID") die "--node 需要是你的代理出口节点 section，不能用 $NODE" ;;
			*[!A-Za-z0-9_.-]*) die "--node 只能是节点 section 名（字母、数字、_ . -）：$NODE" ;;
		esac
		NTYPE="$(uci -q get "$APP.$NODE" 2>/dev/null || true)"
		[ -n "$NTYPE" ] || {
			echo "错误: 节点 section '$NODE' 不存在。当前可选节点：" >&2
			list_nodes >&2
			exit 1
		}
		EFFECTIVE_DEFAULT="$NODE"
	else
		PREV_DEFAULT="$(uci -q get "$APP.$NODE_ID.default_node" 2>/dev/null || true)"
		# 之前选的节点已经不在了（被删）就回到未指定，避免 default_node 指向空节点
		if [ -n "$PREV_DEFAULT" ] && [ -z "$(uci -q get "$APP.$PREV_DEFAULT" 2>/dev/null || true)" ]; then
			PREV_DEFAULT=''
		fi
		case "$PREV_DEFAULT" in
			""|_default|_direct) EFFECTIVE_DEFAULT='_direct' ;;
			*) EFFECTIVE_DEFAULT="$PREV_DEFAULT" ;;
		esac
	fi
	if [ -n "$NODE_FILE" ]; then
		[ -f "$NODE_FILE" ] || die "找不到 $NODE_FILE"
		NODE_TPL="$NODE_FILE"
	else
		NODE_TPL="$TMP_DIR/node.tpl"
		echo "下载分流节点模板: $REPO_BASE/shunt-node.template.uci"
		fetch "$REPO_BASE/shunt-node.template.uci" "$NODE_TPL" || die "分流节点模板下载失败（可用 --node-file 指定本地文件）"
	fi
	# 模板里 default_node 是字面量 '_direct'（旧版模板是占位符 __PROXY_NODE__），两种都兼容
	sed -e "s|__CORE__|$CORE_TYPE|g" -e "s|__PROXY_NODE__|$EFFECTIVE_DEFAULT|g" "$NODE_TPL" > "$TMP_DIR/node.raw"
	sed -e "s|option default_node '_direct'|option default_node '$EFFECTIVE_DEFAULT'|" "$TMP_DIR/node.raw" > "$TMP_DIR/node.uci"
	grep -q "^config nodes '$NODE_ID'" "$TMP_DIR/node.uci" || die "$NODE_TPL 看起来不是本仓库的 shunt-node.template.uci"
fi

# ---------------------------------------------------------------- 预览
if [ "$DRY_RUN" = "1" ]; then
	echo "===== [dry-run] 将写入 $CONFIG_FILE 的规则段（$RULE_COUNT 条）====="
	cat "$RULES_SRC"
	if [ "$RULES_ONLY" != "1" ]; then
		echo "===== [dry-run] 分流节点 $NODE_ID（core=$CORE_TYPE, default_node=$EFFECTIVE_DEFAULT）====="
		cat "$TMP_DIR/node.uci"
	fi
	echo "===== [dry-run] Geo 源（$GEO_SOURCE）====="
	echo "  geoip_url   = $GEOIP_URL"
	echo "  geosite_url = $GEOSITE_URL"
	echo "  geoip_update / geosite_update = 1"
	echo "[dry-run] 未做任何修改"
	exit 0
fi

# ---------------------------------------------------------------- 应用
BACKUP="/tmp/${APP}.pws.bak.$(date +%Y%m%d%H%M%S)"
cp -a "$CONFIG_FILE" "$BACKUP" || die "备份 $CONFIG_FILE 失败"
echo "已备份: $BACKUP"

# 1) 删除旧的 PWS_* 规则与分流节点（先 commit，避免之后的原文追加被回滚覆盖）
delete_ours
uci commit "$APP" || { cp -a "$BACKUP" "$CONFIG_FILE"; die "uci commit 失败，已恢复备份"; }

# 2) 追加规则段与分流节点段（UCI 允许把 config 段直接拼在文件尾部；
#    uci 每次调用都会重新解析整个文件，所以随后的 commit / get 同时起到语法校验作用）
{
	echo ""
	echo "# >>> ${GROUP} shunt rules · personal-rules (managed by install.sh) >>>"
	cat "$RULES_SRC"
	echo "# <<< ${GROUP} shunt rules <<<"
} >> "$CONFIG_FILE"
if [ "$RULES_ONLY" != "1" ]; then
	echo "" >> "$CONFIG_FILE"
	cat "$TMP_DIR/node.uci" >> "$CONFIG_FILE"
fi
uci commit "$APP" || { cp -a "$BACKUP" "$CONFIG_FILE"; die "uci commit 失败（规则段可能有语法问题），已恢复备份"; }

# 3) 冒烟校验：确认 uci 真的读到了规则与节点
if [ -z "$(uci -q get "$APP.PWS_Private" 2>/dev/null || true)" ]; then
	cp -a "$BACKUP" "$CONFIG_FILE"
	uci commit "$APP" >/dev/null 2>&1 || true
	die "写入后读不到 PWS_Private 规则段，已恢复备份"
fi
GOT_RULES="$(uci show "$APP" 2>/dev/null | grep -c "^${APP}\.PWS_[^=]*=shunt_rules\$" || true)"
if [ "$GOT_RULES" != "$RULE_COUNT" ]; then
	cp -a "$BACKUP" "$CONFIG_FILE"
	uci commit "$APP" >/dev/null 2>&1 || true
	die "规则段数量不符（期望 $RULE_COUNT，实际 $GOT_RULES），已恢复备份"
fi
if [ "$RULES_ONLY" != "1" ]; then
	P_NODE="$(uci -q get "$APP.$NODE_ID.protocol" 2>/dev/null || true)"
	P_GROUP="$(uci -q get "$APP.$NODE_ID.shunt_group" 2>/dev/null || true)"
	if [ "$P_NODE" != "_shunt" ] || [ "$P_GROUP" != "$GROUP" ]; then
		cp -a "$BACKUP" "$CONFIG_FILE"
		uci commit "$APP" >/dev/null 2>&1 || true
		die "分流节点写入校验失败（protocol=$P_NODE, shunt_group=$P_GROUP），已恢复备份"
	fi
fi

# 4) Geo 数据源指向 MetaCubeX，并打开自动更新
uci set "$APP.@global_rules[0].geoip_url=$GEOIP_URL"
uci set "$APP.@global_rules[0].geosite_url=$GEOSITE_URL"
uci set "$APP.@global_rules[0].geoip_update=1"
uci set "$APP.@global_rules[0].geosite_update=1"
if [ -z "$(uci -q get "$APP.@global_rules[0].v2ray_location_asset" 2>/dev/null || true)" ]; then
	uci set "$APP.@global_rules[0].v2ray_location_asset=/usr/share/v2ray/"
fi
uci commit "$APP" || { cp -a "$BACKUP" "$CONFIG_FILE"; die "Geo 源设置 commit 失败，已恢复备份"; }

# 5) 可选：立刻触发 Geo 文件更新
if [ "$UPDATE_GEO" = "1" ]; then
	if [ -f "$SHARE_DIR/rule_update.lua" ] && command -v lua >/dev/null 2>&1; then
		echo "触发 GeoIP/GeoSite 更新: lua $SHARE_DIR/rule_update.lua log geosite,geoip"
		( lua "$SHARE_DIR/rule_update.lua" log geosite,geoip >/dev/null 2>&1 & ) || true
	else
		echo "提示: 未找到 lua 或 $SHARE_DIR/rule_update.lua，请在 LuCI「规则管理」里手动更新规则"
	fi
fi

# 6) 重启
if [ "$NO_RESTART" != "1" ] && [ -x "/etc/init.d/$APP" ]; then
	echo "重启 $APP ..."
	/etc/init.d/"$APP" restart >/dev/null 2>&1 || echo "警告: /etc/init.d/$APP restart 返回非零，请到 LuCI 手动重启"
fi

echo ""
echo "完成："
echo "  - 规则: $GROUP 组 PWS_* 共 $RULE_COUNT 条（按优先级顺序写入）"
if [ "$RULES_ONLY" != "1" ]; then
	echo "  - 分流节点: $NODE_ID（$CORE_TYPE，shunt_group=$GROUP，default_node=$EFFECTIVE_DEFAULT）"
	if [ "$EFFECTIVE_DEFAULT" = "_direct" ]; then
		echo "  - 出口节点未指定（default_node=_direct）：代理类规则现在按直连走；请到 LuCI「节点列表 → 编辑 $NODE_ID → Default 行」选你自己的出口节点"
	elif [ -n "$NODE" ]; then
		echo "  - 兜底（default_node）→ $NODE（--node 预设）；代理类规则用 _default 跟随它"
	else
		echo "  - 兜底（default_node）→ $EFFECTIVE_DEFAULT（沿用你在 LuCI 里选好的出口节点）；代理类规则用 _default 跟随它"
	fi
else
	echo "  - 未创建分流节点（--rules-only）：请在 LuCI 新建分流节点，分流规则组选 $GROUP"
fi
echo "  - Geo 源（$GEO_SOURCE）: $GEOIP_URL"
echo "                         $GEOSITE_URL"
echo ""
echo "后续："
echo "  1) 首次安装请在 LuCI「规则管理 → 规则版本」里更新 GeoSite/GeoIP（或重跑并加 --update-geo）"
echo "  2) 在「基本设置 → 主节点」把 $NODE_ID 设为当前主节点；再在「节点列表 → 编辑 $NODE_ID」的 Default 行选出口节点（代理类规则都用它；AI/流媒体等单条规则也能单独指定）"
echo "  3) 更新规则：重跑本脚本即可（幂等，会沿用你在 LuCI 里选好的出口节点；--node 只是可选预设）；卸载：sh install.sh --uninstall"
