#!/usr/bin/env python3
"""把 dist/rules/*.list 转换成多格式产物（.yaml / .mrs / .json / .srs / SHA256SUMS）。

读:
  dist/rules/*.list      classical 文本规则集（唯一事实来源，由 scripts/sync.ps1 生成）
  config/asn-prefixes.json  IP-ASN -> CIDR 前缀表（由 scripts/make_asn_prefixes.py 刷新）

写:
  dist/rules/<name>.yaml    classical 行为的 YAML 规则集（payload 列表），全部规则集
  dist/rules/<name>.mrs     纯域名规则集的 domain 行为 MRS 二进制（由 mihomo 生成）
  dist/rules/<name>.json    sing-box rule-set 源格式（version 2，sing-box >= 1.10），全部规则集
  dist/rules/<name>.srs     sing-box rule-set 二进制（由 sing-box rule-set compile 生成同名 .json）
  dist/rules/parts/<name>.domain.mrs     拆分产物：域名部分（domain 行为）
  dist/rules/parts/<name>.ipcidr.mrs     拆分产物：网段部分，匹配前解析（ipcidr 行为）
  dist/rules/parts/<name>.ipcidr-nr.mrs  拆分产物：网段部分，不解析（ipcidr 行为）
  dist/rules/parts/<name>.rest.list      拆分产物：其余条目（classical 文本）
  dist/rules/SHA256SUMS     以上全部文件的 SHA256 清单（sha256sum -c 兼容；.list/.yaml/.json 按 LF 归一后哈希）

MRS 只支持 domain / ipcidr 两种行为（mihomo convert-ruleset 对 classical 会 panic），
所以只有「全部条目为 DOMAIN / DOMAIN-SUFFIX」的规则集才生成 .mrs，混合规则集只有 .yaml。
domain 文本语法：DOMAIN-SUFFIX,x -> +.x；DOMAIN,x -> x（mihomo 把裸域当精确匹配）。

sing-box 的 headless rule 字段与 classical 类型的对应关系见 SINGBOX_FIELDS：
  DOMAIN -> domain，DOMAIN-SUFFIX -> domain_suffix，DOMAIN-KEYWORD -> domain_keyword，
  IP-CIDR / IP-CIDR6 -> ip_cidr，PROCESS-NAME -> process_name。
  IP-ASN -> 用 config/asn-prefixes.json 展开为 ip_cidr（当前无 BGP 公告的 ASN 展开为空）；
  GEOIP 无法用 rule-set 表达，会被跳过并在构建时打印每集跳过数。
ip_cidr 会规范化并折叠相邻/重叠前缀（v4、v6 分开）：覆盖的 IP 集合不变，条目更少。

用法:
  python3 scripts/make_formats.py --mihomo /usr/local/bin/mihomo --sing-box /usr/local/bin/sing-box
  python3 scripts/make_formats.py --mihomo /usr/local/bin/mihomo --sing-box /usr/local/bin/sing-box --check

--check 不写任何文件：逐条比对已提交的 .yaml / .json 是否等于由 .list 派生的文本，
用 mihomo 把 .mrs 导出回文本做集合比对、用 sing-box 把 .srs 反编译后与 .json 的规则集合比对
（都不依赖压缩字节，内核版本升级也不会误报）。未提供内核时只检查对应二进制产物存在且文件头正确。
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import ipaddress
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULES_DIR = ROOT / "dist" / "rules"
# mihomo 专用的拆分产物（domain / ipcidr / rest），放在子目录里以免被
# rule_names() 的 *.list 通配当成新的规则集
PARTS_DIR = RULES_DIR / "parts"
ASN_FILE = ROOT / "config" / "asn-prefixes.json"
SUM_FILE = "SHA256SUMS"
RULE_EXTS = (".list", ".yaml", ".mrs", ".json", ".srs")

# sing-box 源格式版本：2 = sing-box 1.10 引入（本仓库只用具版本 1 起就有的字段，取 2 兼容 1.10+）
SINGBOX_VERSION = 2
# classical 类型 -> sing-box headless rule 字段（不在表里且不是 IP-ASN 的类型无法表达，跳过）
SINGBOX_FIELDS = {
    "DOMAIN": "domain",
    "DOMAIN-SUFFIX": "domain_suffix",
    "DOMAIN-KEYWORD": "domain_keyword",
    "IP-CIDR": "ip_cidr",
    "IP-CIDR6": "ip_cidr",
    "PROCESS-NAME": "process_name",
}
# 输出时每个字段一条 rule，顺序固定，保证本地与 CI 产出完全一致
SINGBOX_FIELD_ORDER = ("domain", "domain_suffix", "domain_keyword", "ip_cidr", "process_name")


def read_entries(path: Path) -> list[str]:
    """读取 classical .list 的规则行（去空行与注释）。"""
    out: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            out.append(s)
    return out


def split_entry(entry: str) -> tuple[str, str]:
    """拆分 classical 规则行：'TYPE,VALUE[,no-resolve]' -> ('TYPE', 'VALUE')。"""
    parts = entry.split(",")
    tp = parts[0].strip()
    val = parts[1].strip() if len(parts) > 1 else ""
    return tp, val


def yaml_text(entries: list[str]) -> str:
    """classical 行为的 YAML 规则集：payload 列表（每条规则一个字符串）。"""
    lines = ["payload:"]
    for e in entries:
        # JSON 字符串即合法的 YAML 双引号标量，可安全承载 % * : 等字符
        lines.append("  - " + json.dumps(e, ensure_ascii=False))
    return "\n".join(lines) + "\n"


def domain_mrs_source(entries: list[str]) -> list[str] | None:
    """全部条目都是 DOMAIN / DOMAIN-SUFFIX 时返回 domain 文本行，否则返回 None。"""
    out: list[str] = []
    for e in entries:
        tp, sep, val = e.partition(",")
        if not sep or not val:
            return None
        if tp == "DOMAIN-SUFFIX":
            out.append("+." + val)
        elif tp == "DOMAIN":
            out.append(val)
        else:
            return None
    return out or None


# ---------------------------------------------------------------------------
# 拆分产物（mihomo 专用）：domain / ipcidr / ipcidr-nr / rest
#
# MRS 只支持 domain 与 ipcidr 两种行为，而 classical 规则集里混着语义不同的条目，
# 所以把混合规则集拆成四份，四份条目数之和恒等于原条目数（任何条目都不会被丢掉）：
#
#   parts/<name>.domain.mrs     DOMAIN / DOMAIN-SUFFIX（能被 MRS 表达的）
#                               domain 行为只有两种键：精确域（'x'）与后缀域（'+.x'）。
#                               classical 的 DOMAIN-SUFFIX,x 表示「x 本身 + 所有子域」，
#                               等价于 '+.x'；DOMAIN,x 是精确匹配，等价于 'x'。
#                               DOMAIN-KEYWORD 是子串匹配，MRS 没有对应键，退回 rest。
#   parts/<name>.ipcidr.mrs     不带 no-resolve 的 IP-CIDR / IP-CIDR6
#                               对应 RULE-SET 不带 no-resolve：匹配前解析目的 IP，
#                               与 classical 的 IP-CIDR,x 同义。
#   parts/<name>.ipcidr-nr.mrs  带 no-resolve 的 IP-CIDR / IP-CIDR6
#                               对应 RULE-SET 必须带 no-resolve：只按已知目的 IP 匹配、
#                               不触发解析，与 classical 的 IP-CIDR,x,no-resolve 同义。
#   parts/<name>.rest.list      其余条目：DOMAIN-KEYWORD、IP-ASN、PROCESS-NAME、GEOIP
#                               以及 MRS 不接受的域名，保持 classical 文本。
#
# 纯域名规则集（条目全是 DOMAIN / DOMAIN-SUFFIX）不拆：它们已有整集的
# dist/rules/<name>.mrs，行为同样是 domain，不需要再拆一份。
# ---------------------------------------------------------------------------

DOMAIN_TYPES = ("DOMAIN", "DOMAIN-SUFFIX")
IPCIDR_TYPES = ("IP-CIDR", "IP-CIDR6")
# 拆分产物的名字与文件后缀（客户端按这些名字拼 RULE-SET 与 provider URL）
PART_SUFFIXES = {
    "domain": ".domain.mrs",
    "ipcidr": ".ipcidr.mrs",
    "ipcidr-nr": ".ipcidr-nr.mrs",
    "rest": ".rest.list",
}


def valid_mrs_domain(value: str) -> bool:
    """按 mihomo 的 ValidAndSplitDomain 判断域名能否进 MRS。

    mihomo 会拒绝空域名、结尾带点、首尾空白、空标签、位置不对的通配符；
    convert-ruleset 遇到非法域名会直接 panic，所以必须提前挡掉。
    """
    if not value or value != value.strip():
        return False
    lowered = value.lower()
    if lowered.startswith(".") or lowered.endswith("."):
        return False
    parts = lowered.split(".")
    if len(parts) == 1:
        if not parts[0]:
            return False
    else:
        if any(not p for p in parts[1:]):
            return False
    for index, part in enumerate(parts):
        if "+" in part and (part != "+" or index != 0 or len(parts) == 1):
            return False
        if "*" in part and part != "*":
            return False
    return True


def mrs_domain_key(rule_type: str, value: str) -> str | None:
    """classical 域名条目 -> MRS domain 文本行；无法等价表达时返回 None。

    MRS 的 domain 行为只有精确域与后缀域两种键，所以：
    - DOMAIN-SUFFIX,x -> '+.x'（x 本身 + 所有子域，与 classical 同义）
    - DOMAIN,x       -> 'x'（精确匹配，与 classical 同义）
    - DOMAIN-KEYWORD,k -> 无对应键（MRS 不支持子串匹配），返回 None 退回 classical
    """
    if rule_type == "DOMAIN-SUFFIX":
        prefix = "+."
    elif rule_type == "DOMAIN":
        prefix = ""
    else:
        return None
    if not valid_mrs_domain(value):
        return None
    return prefix + value.lower()


def split_entries(entries: list[str]) -> dict[str, list[tuple[str, str]]]:
    """把 classical 条目拆成 domain / ipcidr / ipcidr-nr / rest 四份。

    每份是 (原始行, 值) 列表：domain 份的值是 MRS 文本行（'x' / '+.x'），
    ipcidr 两份的值是网段，rest 份的值不参与使用。
    四份条目数之和恒等于原始条目数，任何条目都不会被静默丢掉
    （表达不了的条目留在 rest）。
    """
    buckets: dict[str, list[tuple[str, str]]] = {key: [] for key in PART_SUFFIXES}
    for e in entries:
        parts = e.split(",")
        tp = parts[0].strip()
        val = parts[1].strip() if len(parts) > 1 else ""
        no_resolve = len(parts) >= 3 and parts[2].strip() == "no-resolve"
        if tp in DOMAIN_TYPES:
            key = mrs_domain_key(tp, val)
            if key is not None:
                buckets["domain"].append((e, key))
                continue
        elif tp in IPCIDR_TYPES:
            buckets["ipcidr-nr" if no_resolve else "ipcidr"].append((e, val))
            continue
        buckets["rest"].append((e, val))
    total = sum(len(v) for v in buckets.values())
    if total != len(entries):
        raise RuntimeError("拆分条目数不守恒：%d != %d" % (total, len(entries)))
    return buckets


def domain_key_covered(key: str, accepted: set[str]) -> bool:
    """导出键集合是否覆盖某个源键。

    mihomo 导出时会把「精确域 x」与「后缀域 .x」合并成一条 '+.x'，
    所以源键 'x' 被 '+.x' 覆盖也算通过；反过来 '+.x' 不会被 'x' 覆盖。
    """
    if key in accepted:
        return True
    return not key.startswith("+.") and ("+." + key) in accepted


def build_domain_mrs(mihomo: str, name: str, keys: list[str], dst: Path) -> set[str]:
    """由 MRS domain 文本行（'x' / '+.x'）生成 domain 行为 .mrs。

    返回 mihomo 实际接受的键集合（导出后的形式）；被内核判为非法的条目不在其中，
    调用方要把它们退回 rest，避免静默丢失规则。
    """
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "domain.txt"
        src.write_text("\n".join(keys) + "\n", encoding="utf-8", newline="\n")
        tmp_mrs = Path(td) / "out.mrs"
        run_convert(mihomo, "domain", "text", src, tmp_mrs)
        if not tmp_mrs.exists() or tmp_mrs.stat().st_size == 0:
            raise RuntimeError("mihomo 没有产出 %s" % dst.name)
        exported = set(export_mrs(mihomo, tmp_mrs))
        dst.write_bytes(tmp_mrs.read_bytes())
        return exported


def export_ipcidr_mrs(mihomo: str, mrs: Path) -> list[str]:
    """把 ipcidr 行为的 .mrs 导出为网段文本行（mihomo convert-ruleset ipcidr mrs）。"""
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "export.txt"
        run_convert(mihomo, "ipcidr", "mrs", mrs, out)
        return [ln.strip() for ln in out.read_text(encoding="utf-8").splitlines() if ln.strip()]


def cidr_index(values) -> tuple:
    """网段集合 -> 每个地址族一份 (起始地址列表, 区间列表)。

    区间按地址排序、互不相邻也互不重叠，方便用二分查找判断某个网段是否被覆盖。
    """
    buckets: dict[int, list] = {4: [], 6: []}
    for v in values:
        net = ipaddress.ip_network(v, strict=False)
        buckets[net.version].append((int(net.network_address), int(net.broadcast_address)))
    out = []
    for version in (4, 6):
        items = sorted(buckets[version])
        merged: list[tuple[int, int]] = []
        for start, end in items:
            if merged and start <= merged[-1][1] + 1:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        out.append(([item[0] for item in merged], merged))
    return tuple(out)


def cidr_missing(source_values, exported_values) -> list[str]:
    """返回没有被导出网段覆盖的源网段。

    mihomo 写 .mrs 时会合并相邻前缀，所以导出的条目数可能比源少；只要地址空间
    没变就等价。这里按地址区间 + 二分查找比较，避免逐条扫描的平方级开销。
    """
    index = cidr_index(exported_values)
    missing: list[str] = []
    for value in source_values:
        net = ipaddress.ip_network(value, strict=False)
        start = int(net.network_address)
        end = int(net.broadcast_address)
        starts, intervals = index[0] if net.version == 4 else index[1]
        pos = bisect.bisect_right(starts, start) - 1
        if pos < 0 or intervals[pos][1] < end:
            missing.append(value)
    return missing


def build_ipcidr_mrs(mihomo: str, name: str, cidrs: list[str], dst: Path) -> set[str]:
    """由网段列表生成 ipcidr 行为 .mrs。

    返回 mihomo 实际覆盖的网段集合；内核没能接受的网段不在其中，调用方退回 rest。
    """
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "cidr.txt"
        src.write_text("\n".join(cidrs) + "\n", encoding="utf-8", newline="\n")
        tmp_mrs = Path(td) / "out.mrs"
        run_convert(mihomo, "ipcidr", "text", src, tmp_mrs)
        if not tmp_mrs.exists() or tmp_mrs.stat().st_size == 0:
            raise RuntimeError("mihomo 没有产出 %s" % dst.name)
        exported = export_ipcidr_mrs(mihomo, tmp_mrs)
        dst.write_bytes(tmp_mrs.read_bytes())
        return set(exported)


def load_asn_prefixes(path: Path = ASN_FILE) -> dict[str, list[str]]:
    """读取 ASN→CIDR 前缀表（config/asn-prefixes.json）。文件不存在时返回空表。"""
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    asns = data.get("asns")
    if not isinstance(asns, dict):
        raise ValueError("%s 缺少 asns 对象" % path)
    return {str(k): list(v) for k, v in asns.items()}


def missing_asns(entries: list[str], asn_prefixes: dict[str, list[str]]) -> list[str]:
    """列出 entries 引用了、但前缀表里没有对应键的 ASN（去重，保持出现顺序）。"""
    out: list[str] = []
    seen: set[str] = set()
    for e in entries:
        tp, val = split_entry(e)
        if tp == "IP-ASN" and val and val not in asn_prefixes and val not in seen:
            seen.add(val)
            out.append(val)
    return out


def collapse_networks(values) -> list[str]:
    """把一组 CIDR 规范化并折叠相邻/重叠前缀（v4、v6 分开，结果按地址排序）。

    sing-box 编译 .srs 时本身就会合并相邻 CIDR，且对主机位非零的 CIDR 按掩码匹配
    （实测 104.244.42.0/21 匹配 104.244.40.0/21），因此按 strict=False 规范化后折叠，
    覆盖的 IP 集合不变、条目更少。
    """
    v4: list = []
    v6: list = []
    for v in values:
        net = ipaddress.ip_network(v, strict=False)
        (v4 if net.version == 4 else v6).append(net)
    out: list[str] = []
    for nets in (v4, v6):
        out.extend(str(n) for n in ipaddress.collapse_addresses(nets))
    return out


def singbox_groups(
    entries: list[str], asn_prefixes: dict[str, list[str]] | None = None
) -> tuple[list[tuple[str, list[str]]], dict]:
    """把 classical 条目归类成 sing-box headless rule 字段。

    返回 (groups, stats)：
      groups: [(字段, 取值列表)]，按 SINGBOX_FIELD_ORDER
      stats: {"unsupported": {类型: 条数}, "asn_expanded": n, "asn_empty": n, "asn_missing": n}
    注意 sing-box 同一 rule 内多字段是 AND、rules 数组之间才是 OR，所以每个字段单独一条 rule。
    IP-ASN 用 asn_prefixes 展开为 ip_cidr：表里有前缀计入 asn_expanded，空数组计入 asn_empty，
    表里没有这个 ASN 计入 asn_missing（被跳过，构建/校验会拦下，避免静默丢规则）。
    """
    buckets: dict[str, set[str]] = {f: set() for f in SINGBOX_FIELD_ORDER}
    unsupported: dict[str, int] = {}
    asn_expanded = asn_empty = asn_missing = 0
    table = asn_prefixes or {}
    for e in entries:
        tp, val = split_entry(e)
        if tp == "IP-ASN":
            prefixes = table.get(val)
            if prefixes is None:
                asn_missing += 1
            elif prefixes:
                buckets["ip_cidr"].update(prefixes)
                asn_expanded += 1
            else:
                asn_empty += 1
            continue
        field = SINGBOX_FIELDS.get(tp)
        if field is None or not val:
            unsupported[tp] = unsupported.get(tp, 0) + 1
            continue
        buckets[field].add(val)
    groups: list[tuple[str, list[str]]] = []
    for field in SINGBOX_FIELD_ORDER:
        vals = buckets[field]
        if not vals:
            continue
        groups.append((field, collapse_networks(vals) if field == "ip_cidr" else sorted(vals)))
    stats = {
        "unsupported": unsupported,
        "asn_expanded": asn_expanded,
        "asn_empty": asn_empty,
        "asn_missing": asn_missing,
    }
    return groups, stats


def singbox_json_text(entries: list[str], asn_prefixes: dict[str, list[str]] | None = None) -> str:
    """sing-box 源格式 rule-set JSON（version 2）。字段与取值都排序，输出字节稳定。"""
    groups, _ = singbox_groups(entries, asn_prefixes)
    obj = {
        "version": SINGBOX_VERSION,
        "rules": [{field: values} for field, values in groups],
    }
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


def collapse_cidrs(values) -> tuple:
    """把一组 CIDR 折叠成最小等价网络列表（合并相邻/重叠前缀）。

    sing-box 编译 .srs 时会把相邻 CIDR 合并（例如 .96/32 + .97/32 -> .96/31），
    反编译得到的字符串集合因此与源 JSON 不同，但覆盖的 IP 完全一致。
    """
    v4, v6 = [], []
    for v in values:
        net = ipaddress.ip_network(v, strict=False)
        (v4 if net.version == 4 else v6).append(net)
    return (
        tuple(str(n) for n in ipaddress.collapse_addresses(v4)),
        tuple(str(n) for n in ipaddress.collapse_addresses(v6)),
    )


def canonical_rule_set(rs: dict) -> tuple:
    """把规则集规范化为可比较结构（忽略单值数组/标量、顺序、默认 invert 与 CIDR 合并）。

    sing-box 反编译会把单值数组写成标量、重新排序数组元素并合并相邻 CIDR，
    所以不能直接比文本；这里按字段归并后：ip_cidr 比较等价网络集合，其余字段比较取值集合。
    多字段规则（AND 语义）原样保留为字符串，避免把 AND 误当 OR。
    """
    fields: dict[str, set[str]] = {}
    multi: list[str] = []
    for rule in rs.get("rules") or []:
        if not isinstance(rule, dict):
            multi.append(json.dumps(rule, sort_keys=True, ensure_ascii=False))
            continue
        keys = sorted(k for k in rule if not (k == "invert" and rule[k] is False))
        if len(keys) != 1:
            multi.append(json.dumps(rule, sort_keys=True, ensure_ascii=False))
            continue
        key = keys[0]
        raw = rule[key]
        vals = raw if isinstance(raw, list) else [raw]
        fields.setdefault(key, set()).update(str(x) for x in vals)
    out = {}
    for key, vals in fields.items():
        out[key] = collapse_cidrs(sorted(vals)) if key == "ip_cidr" else tuple(sorted(vals))
    return (str(rs.get("version")), tuple(sorted(out.items())), tuple(sorted(multi)))


def rule_names() -> list[str]:
    return sorted(p.stem for p in RULES_DIR.glob("*.list"))


def file_sha256(path: Path) -> str:
    """对文本产物（.list / .yaml / .json）按 LF 归一后再哈希。

    Windows 上 core.autocrlf=true 会把工作区的 .list / .yaml / .json 检出成 CRLF，而仓库索引、
    GitHub raw、Release 资产都是 LF；归一后本地与 CI 得到的哈希一致。
    """
    data = path.read_bytes()
    if path.suffix in (".list", ".yaml", ".json"):
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def sha256sums_text() -> str:
    files = sorted(
        p for p in RULES_DIR.iterdir() if p.is_file() and p.suffix in RULE_EXTS
    )
    parts = sorted(
        p for p in PARTS_DIR.iterdir() if p.is_file()
    ) if PARTS_DIR.is_dir() else []
    lines = ["%s  %s" % (file_sha256(p), p.name) for p in files]
    lines += ["%s  parts/%s" % (file_sha256(p), p.name) for p in parts]
    return "\n".join(lines) + "\n"


def remove_parts(name: str) -> None:
    """删除某个规则集的拆分产物（改用整集 .mrs 时清理旧的）。"""
    if not PARTS_DIR.is_dir():
        return
    for suffix in PART_SUFFIXES.values():
        stale = PARTS_DIR / (name + suffix)
        if stale.exists():
            stale.unlink()


def write_parts(mihomo: str, name: str, entries: list[str]) -> dict:
    """写出一个规则集的拆分产物，返回 {part: 文件名}（只含实际写出的部分）。

    mihomo 判为非法的条目（带通配符的域名等）会退回 classical 的 rest 部分，
    保证 .list 的每一条规则都仍然存在于某个产物里，不静默丢失。
    """
    buckets = split_entries(entries)
    PARTS_DIR.mkdir(parents=True, exist_ok=True)
    for suffix in PART_SUFFIXES.values():
        stale = PARTS_DIR / (name + suffix)
        if stale.exists():
            stale.unlink()

    written: dict[str, str] = {}
    rejected: set[str] = set()

    # --- domain：DOMAIN / DOMAIN-SUFFIX ---
    domain = buckets["domain"]
    if domain:
        dst = PARTS_DIR / (name + PART_SUFFIXES["domain"])
        for _ in range(3):
            accepted = build_domain_mrs(mihomo, name, [key for _, key in domain], dst)
            uncovered = [line for line, key in domain if not domain_key_covered(key, accepted)]
            if not uncovered:
                break
            for line in uncovered:
                rejected.add(line)
                buckets["rest"].append((line, ""))
            domain = [(line, key) for line, key in domain if line not in rejected]
        else:
            raise RuntimeError(
                "%s.domain.mrs 仍有 %d 条无法表达" % (name, len(uncovered))
            )
        written["domain"] = dst.name

    # --- ipcidr / ipcidr-nr：网段 ---
    for part in ("ipcidr", "ipcidr-nr"):
        items = buckets[part]
        if not items:
            continue
        dst = PARTS_DIR / (name + PART_SUFFIXES[part])
        for _ in range(3):
            exported = build_ipcidr_mrs(mihomo, name, [val for _, val in items], dst)
            missing = set(cidr_missing([val for _, val in items], exported))
            uncovered = [line for line, val in items if val in missing]
            if not uncovered:
                break
            for line in uncovered:
                rejected.add(line)
                buckets["rest"].append((line, ""))
            items = [(line, val) for line, val in items if line not in rejected]
        else:
            raise RuntimeError(
                "%s%s 仍有 %d 条无法表达" % (name, PART_SUFFIXES[part], len(uncovered))
            )
        written[part] = dst.name

    # --- rest：按 .list 原始顺序重建 ---
    rest_lines = [line for line, _ in buckets["rest"]]
    if rest_lines:
        order = {line: i for i, line in enumerate(entries)}
        rest_lines.sort(key=lambda line: order.get(line, len(order)))
        dst = PARTS_DIR / (name + PART_SUFFIXES["rest"])
        dst.write_text("\n".join(rest_lines) + "\n", encoding="utf-8", newline="\n")
        written["rest"] = dst.name

    if rejected:
        print(
            "[make_formats] %s: %d 条 mihomo 不接受，已退回 parts/%s.rest.list（如 %s）"
            % (name, len(rejected), name, sorted(rejected)[0])
        )
    return written


def find_mihomo(explicit: str | None) -> str | None:
    if explicit:
        return explicit
    env = os.environ.get("MIHOMO")
    if env:
        return env
    return shutil.which("mihomo")


def find_sing_box(explicit: str | None) -> str | None:
    if explicit:
        return explicit
    env = os.environ.get("SING_BOX")
    if env:
        return env
    return shutil.which("sing-box")


def run_convert(mihomo: str, behavior: str, fmt: str, src: Path, dst: Path) -> None:
    proc = subprocess.run(
        [mihomo, "convert-ruleset", behavior, fmt, str(src), str(dst)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            "mihomo convert-ruleset %s %s 失败: %s"
            % (behavior, fmt, (proc.stderr or proc.stdout or "").strip()[:400])
        )


def export_mrs(mihomo: str, mrs: Path) -> list[str]:
    """把 .mrs 导出为 domain 文本行（mihomo convert-ruleset domain mrs）。"""
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "export.txt"
        run_convert(mihomo, "domain", "mrs", mrs, out)
        return [ln.strip() for ln in out.read_text(encoding="utf-8").splitlines() if ln.strip()]


def build_mrs(mihomo: str, name: str, src_lines: list[str], dst: Path) -> None:
    """由 domain 文本行生成 .mrs，并导出校验收敛性。"""
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "domain.txt"
        src.write_text("\n".join(src_lines) + "\n", encoding="utf-8", newline="\n")
        tmp_mrs = Path(td) / "out.mrs"
        run_convert(mihomo, "domain", "text", src, tmp_mrs)
        if not tmp_mrs.exists() or tmp_mrs.stat().st_size == 0:
            raise RuntimeError("mihomo 没有产出 %s.mrs" % name)
        exported = export_mrs(mihomo, tmp_mrs)
        if set(exported) != set(src_lines):
            raise RuntimeError(
                "%s.mrs 导出后与源域列表不一致（源 %d 条，导出 %d 条）"
                % (name, len(src_lines), len(exported))
            )
        dst.write_bytes(tmp_mrs.read_bytes())


def run_sing_box(sing_box: str, args: list[str]) -> None:
    proc = subprocess.run(
        [sing_box, "rule-set", *args],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            "sing-box rule-set %s 失败: %s"
            % (args[0], (proc.stderr or proc.stdout or "").strip()[:400])
        )


def compile_srs(sing_box: str, name: str, json_text: str, dst: Path) -> None:
    """把源格式 JSON 编译成 .srs，并反编译回读校验规则集合一致。"""
    expected = canonical_rule_set(json.loads(json_text))
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "source.json"
        src.write_text(json_text, encoding="utf-8", newline="\n")
        tmp_srs = Path(td) / "out.srs"
        run_sing_box(sing_box, ["compile", "--output", str(tmp_srs), str(src)])
        if not tmp_srs.exists() or tmp_srs.stat().st_size == 0:
            raise RuntimeError("sing-box 没有产出 %s.srs" % name)
        actual = canonical_rule_set(decompile_srs(sing_box, tmp_srs))
        if actual != expected:
            raise RuntimeError("%s.srs 反编译后与同名 .json 的规则集合不一致" % name)
        dst.write_bytes(tmp_srs.read_bytes())


def decompile_srs(sing_box: str, srs: Path) -> dict:
    """把 .srs 反编译成源格式 JSON 对象（sing-box rule-set decompile）。"""
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "decompiled.json"
        run_sing_box(sing_box, ["decompile", "--output", str(out), str(srs)])
        if not out.exists():
            raise RuntimeError("sing-box 没有反编译出 %s 的内容" % srs.name)
        return json.loads(out.read_text(encoding="utf-8"))


def do_build(mihomo: str | None, sing_box: str | None, asn_path: Path = ASN_FILE) -> int:
    names = rule_names()
    if not names:
        print("[make_formats] dist/rules 下没有 .list 文件")
        return 1

    needed_mrs = {n for n in names if domain_mrs_source(read_entries(RULES_DIR / (n + ".list")))}
    if names and not mihomo:
        print("[make_formats] 生成 .mrs 与拆分产物需要 mihomo：请用 --mihomo <path> 或把 mihomo 放进 PATH")
        return 1
    if not sing_box:
        print("[make_formats] 生成 .json / .srs 需要 sing-box：请用 --sing-box <path> 或把 sing-box 放进 PATH")
        return 1

    try:
        asn_prefixes = load_asn_prefixes(asn_path)
    except (OSError, ValueError) as exc:
        print("[make_formats] 无法读取 ASN 前缀表 %s: %s" % (asn_path, exc))
        return 1
    all_entries = {n: read_entries(RULES_DIR / (n + ".list")) for n in names}
    missing = {n: m for n, e in all_entries.items() if (m := missing_asns(e, asn_prefixes))}
    if missing:
        print(
            "[make_formats] ASN 前缀表 %s 缺少以下规则集引用的 IP-ASN，"
            "请先运行 python3 scripts/make_asn_prefixes.py：" % asn_path
        )
        for n, asns in sorted(missing.items()):
            print("  %s: %d 个（如 %s）" % (n, len(asns), ", ".join(asns[:5])))
        return 1

    yaml_n = mrs_n = srs_n = parts_n = 0
    asn_expanded_total = asn_empty_total = unsupported_total = 0
    for name in names:
        entries = all_entries[name]
        (RULES_DIR / (name + ".yaml")).write_text(yaml_text(entries), encoding="utf-8", newline="\n")
        yaml_n += 1

        mrs_path = RULES_DIR / (name + ".mrs")
        src_lines = domain_mrs_source(entries)
        if src_lines:
            build_mrs(mihomo, name, src_lines, mrs_path)
            mrs_n += 1
            # 纯域名集用整集 .mrs 就够了，不再拆一份
            remove_parts(name)
            parts = {}
        else:
            if mrs_path.exists():
                mrs_path.unlink()
                print("[make_formats] 删除不再适用的 %s.mrs（该集不是纯域名规则集）" % name)
            parts = write_parts(mihomo, name, entries)
        parts_n += len(parts)

        json_text = singbox_json_text(entries, asn_prefixes)
        (RULES_DIR / (name + ".json")).write_text(json_text, encoding="utf-8", newline="\n")
        compile_srs(sing_box, name, json_text, RULES_DIR / (name + ".srs"))
        srs_n += 1

        _, stats = singbox_groups(entries, asn_prefixes)
        asn_expanded_total += stats["asn_expanded"]
        asn_empty_total += stats["asn_empty"]
        unsupported_total += sum(stats["unsupported"].values())
        notes: list[str] = []
        if stats["asn_expanded"] or stats["asn_empty"]:
            notes.append(
                "IP-ASN 展开 %d 个 ASN%s"
                % (
                    stats["asn_expanded"],
                    "，%d 个当前无 BGP 公告前缀" % stats["asn_empty"] if stats["asn_empty"] else "",
                )
            )
        for tp, cnt in sorted(stats["unsupported"].items()):
            notes.append("%s %d 条无法用 rule-set 表达，已跳过" % (tp, cnt))
        if notes:
            print("[make_formats] %s: %s" % (name, "；".join(notes)))

    (RULES_DIR / SUM_FILE).write_text(sha256sums_text(), encoding="utf-8", newline="\n")
    extra: list[str] = []
    if asn_expanded_total or asn_empty_total:
        extra.append(
            "IP-ASN 展开 %d 个 ASN（%d 个无 BGP 公告）" % (asn_expanded_total, asn_empty_total)
        )
    if unsupported_total:
        extra.append("跳过 %d 条 rule-set 无法表达的条目" % unsupported_total)
    print(
        "[make_formats] 写出 %d 个 .yaml、%d 个 .mrs、%d 个 .json、%d 个 .srs、%d 个拆分产物、1 个 %s（%d 个规则集%s）"
        % (
            yaml_n,
            mrs_n,
            srs_n,
            srs_n,
            parts_n,
            SUM_FILE,
            len(names),
            "；" + "；".join(extra) if extra else "",
        )
    )
    return 0


def do_check(mihomo: str | None, sing_box: str | None, asn_path: Path = ASN_FILE) -> int:
    errors: list[str] = []
    names = rule_names()
    if not names:
        print("[make_formats] dist/rules 下没有 .list 文件")
        return 1

    try:
        asn_prefixes = load_asn_prefixes(asn_path)
    except (OSError, ValueError) as exc:
        errors.append("无法读取 ASN 前缀表 %s: %s" % (asn_path, exc))
        asn_prefixes = {}
    if not asn_path.exists():
        errors.append("%s 缺失（应运行 scripts/make_asn_prefixes.py）" % asn_path)

    yaml_n = mrs_n = srs_n = parts_n = 0
    for name in names:
        entries = read_entries(RULES_DIR / (name + ".list"))
        miss = missing_asns(entries, asn_prefixes)
        if miss:
            errors.append(
                "%s.list 有 %d 个 IP-ASN 不在 %s 中（应运行 scripts/make_asn_prefixes.py；如 %s）"
                % (name, len(miss), asn_path.name, ", ".join(miss[:5]))
            )
        # 拆分产物：domain / ipcidr / ipcidr-nr / rest，四部分条目数之和必须等于 .list 条目数
        try:
            buckets = split_entries(entries)
        except RuntimeError as exc:
            errors.append("%s.list 拆分失败：%s" % (name, exc))
            buckets = {key: [] for key in PART_SUFFIXES}
        if domain_mrs_source(entries):
            # 纯域名集用整集 .mrs，不产出拆分产物
            buckets = {key: [] for key in PART_SUFFIXES}
            for suffix in PART_SUFFIXES.values():
                if (PARTS_DIR / (name + suffix)).exists():
                    errors.append(
                        "parts/%s%s 不应存在（纯域名集用整集 %s.mrs）" % (name, suffix, name)
                    )

        accepted_domain: set[str] = set()
        domain_path = PARTS_DIR / (name + PART_SUFFIXES["domain"])
        if buckets["domain"]:
            if not domain_path.exists():
                errors.append("parts/%s.domain.mrs 缺失（应运行 scripts/make_formats.py）" % name)
            elif domain_path.stat().st_size == 0:
                errors.append("parts/%s.domain.mrs 为空文件" % name)
            elif mihomo:
                try:
                    accepted_domain = set(export_mrs(mihomo, domain_path))
                except RuntimeError as exc:
                    errors.append("parts/%s.domain.mrs 无法被 mihomo 解析: %s" % (name, exc))
                else:
                    for line, key in buckets["domain"]:
                        if not domain_key_covered(key, accepted_domain):
                            errors.append(
                                "parts/%s.domain.mrs 缺少 %s（源行 %s）" % (name, key, line)
                            )
                    parts_n += 1
            else:
                parts_n += 1
        elif domain_path.exists():
            errors.append("parts/%s.domain.mrs 不应存在（该集没有域名条目）" % name)

        for part in ("ipcidr", "ipcidr-nr"):
            items = buckets[part]
            path = PARTS_DIR / (name + PART_SUFFIXES[part])
            if items:
                if not path.exists():
                    errors.append(
                        "parts/%s%s 缺失（应运行 scripts/make_formats.py）" % (name, PART_SUFFIXES[part])
                    )
                elif path.stat().st_size == 0:
                    errors.append("parts/%s%s 为空文件" % (name, PART_SUFFIXES[part]))
                elif mihomo:
                    try:
                        exported = export_ipcidr_mrs(mihomo, path)
                    except RuntimeError as exc:
                        errors.append(
                            "parts/%s%s 无法被 mihomo 解析: %s" % (name, PART_SUFFIXES[part], exc)
                        )
                    else:
                        missing = set(cidr_missing([val for _, val in items], exported))
                        for line, val in items:
                            if val in missing:
                                errors.append(
                                    "parts/%s%s 缺少 %s（源行 %s）"
                                    % (name, PART_SUFFIXES[part], val, line)
                                )
                        parts_n += 1
                else:
                    parts_n += 1
            elif path.exists():
                errors.append("parts/%s%s 不应存在（该集没有这类网段）" % (name, PART_SUFFIXES[part]))

        # rest = 原始剩余条目 + 被 mihomo 退回的条目，按 .list 原始顺序
        demoted: list[str] = []
        for line, key in buckets["domain"]:
            if accepted_domain and not domain_key_covered(key, accepted_domain):
                demoted.append(line)
        for part in ("ipcidr", "ipcidr-nr"):
            path = PARTS_DIR / (name + PART_SUFFIXES[part])
            if not buckets[part] or not path.exists() or not mihomo:
                continue
            try:
                exported = export_ipcidr_mrs(mihomo, path)
            except RuntimeError:
                continue
            missing = set(cidr_missing([val for _, val in buckets[part]], exported))
            for line, val in buckets[part]:
                if val in missing:
                    demoted.append(line)
        rest_lines = [line for line, _ in buckets["rest"]] + demoted
        order = {line: i for i, line in enumerate(entries)}
        rest_lines.sort(key=lambda line: order.get(line, len(order)))
        rest_path = PARTS_DIR / (name + PART_SUFFIXES["rest"])
        if rest_lines:
            if not rest_path.exists():
                errors.append("parts/%s.rest.list 缺失（应运行 scripts/make_formats.py）" % name)
            elif mihomo:
                actual = [ln for ln in rest_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
                if actual != rest_lines:
                    errors.append("parts/%s.rest.list 与 %s.list 的剩余条目不一致" % (name, name))
                else:
                    parts_n += 1
            else:
                parts_n += 1
        elif rest_path.exists():
            errors.append("parts/%s.rest.list 不应存在（该集没有剩余条目）" % name)
        yaml_path = RULES_DIR / (name + ".yaml")
        expected = yaml_text(entries)
        if not yaml_path.exists():
            errors.append("%s.yaml 缺失" % name)
        elif yaml_path.read_text(encoding="utf-8") != expected:
            errors.append("%s.yaml 与 %s.list 不一致（需重跑 make_formats.py）" % (name, name))
        else:
            yaml_n += 1

        mrs_path = RULES_DIR / (name + ".mrs")
        src_lines = domain_mrs_source(entries)
        if src_lines:
            if not mrs_path.exists():
                errors.append("%s.mrs 缺失（纯域名集应由 make_formats.py 生成）" % name)
            elif mrs_path.stat().st_size == 0:
                errors.append("%s.mrs 为空文件" % name)
            elif mihomo:
                try:
                    exported = export_mrs(mihomo, mrs_path)
                except RuntimeError as exc:
                    errors.append("%s.mrs 无法被 mihomo 解析: %s" % (name, exc))
                else:
                    if set(exported) != set(src_lines):
                        errors.append(
                            "%s.mrs 与 %s.list 不一致（源 %d 条，mrs 导出 %d 条）"
                            % (name, name, len(src_lines), len(exported))
                        )
                    else:
                        mrs_n += 1
            else:
                mrs_n += 1
        elif mrs_path.exists():
            errors.append("%s.mrs 不应存在（该集不是纯域名规则集）" % name)

        json_path = RULES_DIR / (name + ".json")
        expected_json = singbox_json_text(entries, asn_prefixes)
        if not json_path.exists():
            errors.append("%s.json 缺失（应由 make_formats.py 生成）" % name)
        elif json_path.read_text(encoding="utf-8") != expected_json:
            errors.append("%s.json 与 %s.list 不一致（需重跑 make_formats.py）" % (name, name))
        elif not sing_box:
            srs_path = RULES_DIR / (name + ".srs")
            if not srs_path.exists():
                errors.append("%s.srs 缺失（应由 make_formats.py 生成）" % name)
            elif srs_path.stat().st_size == 0:
                errors.append("%s.srs 为空文件" % name)
            elif not srs_path.read_bytes().startswith(b"SRS"):
                errors.append("%s.srs 文件头不是 SRS" % name)
            else:
                srs_n += 1
        else:
            srs_path = RULES_DIR / (name + ".srs")
            if not srs_path.exists():
                errors.append("%s.srs 缺失（应由 make_formats.py 生成）" % name)
            elif srs_path.stat().st_size == 0:
                errors.append("%s.srs 为空文件" % name)
            else:
                try:
                    actual = canonical_rule_set(decompile_srs(sing_box, srs_path))
                except RuntimeError as exc:
                    errors.append("%s.srs 无法被 sing-box 解析: %s" % (name, exc))
                else:
                    if actual != canonical_rule_set(json.loads(expected_json)):
                        errors.append("%s.srs 与 %s.json 的规则集合不一致" % (name, name))
                    else:
                        srs_n += 1

    expected_sums = sha256sums_text()
    sums_path = RULES_DIR / SUM_FILE
    # 注意：sync.ps1 每次会重写 .list 的 generated 时间戳，所以 --check 不比对 SHA256SUMS；
    # SHA256SUMS 的时效性由 validate_mihomo.py 在同步前的产物校验里把关。
    if not sums_path.exists():
        errors.append("%s 缺失" % SUM_FILE)
    elif not errors and os.environ.get("FORMATS_CHECK_SUMS") == "1":
        if sums_path.read_text(encoding="utf-8") != expected_sums:
            errors.append("%s 与当前文件不一致" % SUM_FILE)

    if errors:
        print("[make_formats] 校验失败：")
        for e in errors:
            print("  ✗ " + e)
        return 1
    print(
        "[make_formats] 校验通过 ✓ (yaml=%d, mrs=%d, srs=%d, 拆分产物=%d%s)"
        % (
            yaml_n,
            mrs_n,
            srs_n,
            parts_n,
            "" if (mihomo and sing_box) else ", 部分内核未提供仅做存在性检查",
        )
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="生成/校验多格式规则集产物")
    ap.add_argument("--mihomo", help="mihomo 可执行文件路径（默认取 PATH 里的 mihomo 或环境变量 MIHOMO）")
    ap.add_argument("--sing-box", help="sing-box 可执行文件路径（默认取 PATH 里的 sing-box 或环境变量 SING_BOX）")
    ap.add_argument(
        "--asn-prefixes",
        default=str(ASN_FILE),
        help="ASN→CIDR 前缀表路径（默认 config/asn-prefixes.json）",
    )
    ap.add_argument("--check", action="store_true", help="只校验已提交产物，不写文件")
    args = ap.parse_args()
    mihomo = find_mihomo(args.mihomo)
    sing_box = find_sing_box(args.sing_box)
    asn_path = Path(args.asn_prefixes)
    return do_check(mihomo, sing_box, asn_path) if args.check else do_build(mihomo, sing_box, asn_path)


if __name__ == "__main__":
    sys.exit(main())
