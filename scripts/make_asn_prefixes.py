#!/usr/bin/env python3
"""刷新 config/asn-prefixes.json：把规则集引用的 IP-ASN 展开成 CIDR 前缀表。

读:
  dist/rules/*.list                      需要展开的 ASN 集合（所有 IP-ASN 条目）
  数据源（默认 https://iptoasn.com/data/ip2asn-combined.tsv.gz，PDDL v1.0 公有领域）

写:
  config/asn-prefixes.json               {"version": 1, "source": ..., "asns": {"<asn>": ["<cidr>", ...]}}

只保留 dist/rules/*.list 里出现的 ASN；每个 ASN 的地址区间先汇总成 CIDR，再折叠相邻/重叠前缀
（IPv4、IPv6 分开）。ASN 当前没有 BGP 公告时写空数组（仍然保留键，供 make_formats / 校验区分
「无公告」和「缺数据」）。输出不含时间戳：内容不变时不重写文件，避免无意义的提交。

数据源不可用时（网络错误/解析失败）：若现有 config/asn-prefixes.json 已覆盖全部所需 ASN，
沿用旧表并打印警告（exit 0）；否则报错（exit 1）。

用法:
  python3 scripts/make_asn_prefixes.py
  python3 scripts/make_asn_prefixes.py --source C:/path/ip2asn-combined.tsv.gz
"""
from __future__ import annotations

import argparse
import gzip
import io
import ipaddress
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULES_DIR = ROOT / "dist" / "rules"
ASN_FILE = ROOT / "config" / "asn-prefixes.json"
SOURCE_URL = "https://iptoasn.com/data/ip2asn-combined.tsv.gz"
USER_AGENT = "personal-rules-make-asn-prefixes (+https://github.com/Njryadmin/personal-rules)"


def needed_asns(rules_dir: Path) -> set[str]:
    """收集 dist/rules/*.list 中所有 IP-ASN 条目引用的 ASN。"""
    need: set[str] = set()
    for path in sorted(rules_dir.glob("*.list")):
        for line in path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s.startswith("IP-ASN,"):
                continue
            parts = s.split(",")
            if len(parts) > 1 and parts[1].strip():
                need.add(parts[1].strip())
    return need


def fetch_source(source: str) -> bytes:
    """读取数据源：http(s) URL 下载，其它按本地文件路径读取。"""
    if source.startswith(("http://", "https://")):
        req = urllib.request.Request(source, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=90) as resp:
            return resp.read()
    return Path(source).read_bytes()


def build_table(need: set[str], gz_bytes: bytes) -> dict[str, list[str]]:
    """由 IPtoASN combined TSV（gz）生成 ASN -> 折叠后的 CIDR 列表。"""
    ranges: dict[str, list[tuple[str, str]]] = {asn: [] for asn in need}
    with gzip.GzipFile(fileobj=io.BytesIO(gz_bytes)) as fh:
        for raw in fh:
            parts = raw.decode("utf-8").rstrip("\r\n").split("\t")
            if len(parts) < 3:
                continue
            asn = parts[2].strip()
            if asn in ranges:
                ranges[asn].append((parts[0].strip(), parts[1].strip()))

    table: dict[str, list[str]] = {}
    for asn in sorted(need, key=lambda a: (not a.isdigit(), int(a) if a.isdigit() else 0, a)):
        nets4: list = []
        nets6: list = []
        for start, end in ranges[asn]:
            first = ipaddress.ip_address(start)
            last = ipaddress.ip_address(end)
            target = nets4 if first.version == 4 else nets6
            target.extend(ipaddress.summarize_address_range(first, last))
        cidrs: list[str] = []
        for nets in (nets4, nets6):
            cidrs.extend(str(n) for n in ipaddress.collapse_addresses(nets))
        table[asn] = cidrs
    return table


def render(table: dict[str, list[str]]) -> str:
    obj = {
        "version": 1,
        "source": SOURCE_URL,
        "license": "PDDL v1.0 (public domain)",
        "asns": table,
    }
    return json.dumps(obj, ensure_ascii=False, indent=1) + "\n"


def existing_keys(path: Path) -> set[str] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        asns = data.get("asns")
        return set(asns) if isinstance(asns, dict) else None
    except (OSError, ValueError):
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description="刷新 ASN→CIDR 前缀表（config/asn-prefixes.json）")
    ap.add_argument("--source", default=SOURCE_URL, help="IPtoASN combined TSV gz 的 URL 或本地路径")
    ap.add_argument("--rules-dir", default=str(RULES_DIR), help="读取 IP-ASN 的规则集目录")
    ap.add_argument("--output", default=str(ASN_FILE), help="输出文件（默认 config/asn-prefixes.json）")
    args = ap.parse_args()

    out_path = Path(args.output)
    need = needed_asns(Path(args.rules_dir))
    if not need:
        print("[make_asn_prefixes] 规则集里没有 IP-ASN 条目，无需生成")
        return 0

    try:
        gz_bytes = fetch_source(args.source)
        table = build_table(need, gz_bytes)
    except Exception as exc:  # 网络/解析失败统一回退
        have = existing_keys(out_path)
        if have is not None and need <= have:
            print(
                "[make_asn_prefixes] 数据源不可用（%s），沿用现有 %s（已覆盖所需 %d 个 ASN）"
                % (exc, out_path.name, len(need))
            )
            return 0
        missing = sorted(need - (have or set()))
        print(
            "[make_asn_prefixes] 数据源不可用（%s），现有 %s 缺失 %d 个 ASN（如 %s）"
            % (exc, out_path.name, len(missing), ", ".join(missing[:5]))
        )
        return 1

    text = render(table)
    old = None
    if out_path.exists():
        old = out_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if old == text:
        print("[make_asn_prefixes] 无变化（%d 个 ASN）" % len(table))
        return 0

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8", newline="\n")
    with_prefixes = sum(1 for cidrs in table.values() if cidrs)
    total = sum(len(cidrs) for cidrs in table.values())
    print(
        "[make_asn_prefixes] 写出 %s：%d 个 ASN（%d 个有前缀、%d 个无 BGP 公告），共 %d 条 CIDR"
        % (out_path.name, len(table), with_prefixes, len(table) - with_prefixes, total)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
