#!/usr/bin/env python3
"""校验 PassWall 分流规则引用的 GeoIP / GeoSite 标签与行格式。

做什么:
  1. 解析 MetaCubeX/meta-rules-dat 的 geosite.dat / geoip.dat（v2ray 二进制格式，纯标准库解析）
  2. 逐条核对 config/passwall.json 里每个 geosite:<tag>[@attr] / geoip:<tag> 是否真实存在
  3. 校验 domain: / full: / regexp: 行与 IP/CIDR 行格式，以及规则是否有可被 PassWall 生成的匹配条件
  4. 校验 dist/passwall/* 与 config/passwall.json 渲染结果一致（防止改了配置忘了重新生成）
  5. --coverage 时，对照 dist/rules/*.list 估算每个规则集被 geosite 标签覆盖的比例

用法:
  python3 scripts/validate_passwall.py                 # 自动下载/复用 .cache/metacubex 下的 dat
  python3 scripts/validate_passwall.py --refresh       # 强制重新下载
  python3 scripts/validate_passwall.py --geoip x.dat --geosite y.dat --offline
"""
from __future__ import annotations

import argparse
import importlib.util
import ipaddress
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "passwall.json"
DIST = ROOT / "dist" / "passwall"
RULES_DIR = ROOT / "dist" / "rules"
DEFAULT_CACHE = ROOT / ".cache" / "metacubex"

HOSTNAME_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$", re.I)
DOMAIN_PREFIX_RE = re.compile(r"^(geosite|domain|full|regexp):(.+)$")


# ---------------------------------------------------------------- protobuf 极简解析
def _read_varint(buf: bytes, pos: int):
    result = 0
    shift = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, pos
        shift += 7


def _iter_fields(buf: bytes):
    pos = 0
    n = len(buf)
    while pos < n:
        key, pos = _read_varint(buf, pos)
        field, wt = key >> 3, key & 7
        if wt == 0:
            val, pos = _read_varint(buf, pos)
            yield field, wt, val
        elif wt == 2:
            ln, pos = _read_varint(buf, pos)
            yield field, wt, buf[pos:pos + ln]
            pos += ln
        elif wt == 5:
            yield field, wt, buf[pos:pos + 4]
            pos += 4
        elif wt == 1:
            yield field, wt, buf[pos:pos + 8]
            pos += 8
        else:
            raise ValueError(f"unsupported protobuf wire type {wt}")


def parse_geosite(path: Path) -> dict:
    """geosite.dat -> {TAG: {"domains": [(type, value, (attr, ...))], "attrs": set()}}"""
    data = path.read_bytes()
    out = {}
    for field, wt, val in _iter_fields(data):
        if field != 1 or wt != 2:
            continue
        tag = None
        rows = []
        attr_keys = set()
        for f2, w2, v2 in _iter_fields(val):
            if f2 == 1 and w2 == 2:
                tag = v2.decode("utf-8", "replace")
            elif f2 == 2 and w2 == 2:
                dtype = 0
                value = None
                row_attrs = []
                for f3, w3, v3 in _iter_fields(v2):
                    if f3 == 1 and w3 == 0:
                        dtype = v3
                    elif f3 == 2 and w3 == 2:
                        value = v3.decode("utf-8", "replace")
                    elif f3 == 3 and w3 == 2:
                        for f4, w4, v4 in _iter_fields(v3):
                            if f4 == 1 and w4 == 2:
                                attr = v4.decode("utf-8", "replace").lower()
                                attr_keys.add(attr)
                                row_attrs.append(attr)
                if value is not None:
                    rows.append((dtype, value.lower(), tuple(row_attrs)))
        if tag:
            out[tag.upper()] = {"domains": rows, "attrs": attr_keys}
    return out


def parse_geoip(path: Path) -> dict:
    """geoip.dat -> {TAG: [cidr, ...]}"""
    data = path.read_bytes()
    out = {}
    for field, wt, val in _iter_fields(data):
        if field != 1 or wt != 2:
            continue
        tag = None
        cidrs = []
        for f2, w2, v2 in _iter_fields(val):
            if f2 == 1 and w2 == 2:
                tag = v2.decode("utf-8", "replace")
            elif f2 == 2 and w2 == 2:
                for f3, w3, v3 in _iter_fields(v2):
                    if f3 == 1 and w3 == 2:
                        cidrs.append(v3.decode("utf-8", "replace"))
        if tag:
            out[tag.upper()] = cidrs
    return out


# ---------------------------------------------------------------- 下载
def download(url: str, dest: Path):
    req = urllib.request.Request(url, headers={"User-Agent": "personal-rules-validator/1.0"})
    with urllib.request.urlopen(req, timeout=180) as resp, dest.open("wb") as f:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)


def ensure_geo_file(name: str, explicit: str | None, cache_dir: Path, refresh: bool, offline: bool, geo_cfg: dict) -> Path:
    if explicit:
        path = Path(explicit)
        if not path.exists():
            raise SystemExit(f"[validate] 找不到 {name}: {path}")
        return path
    cache_dir.mkdir(parents=True, exist_ok=True)
    dest = cache_dir / name
    if dest.exists() and not refresh:
        age_h = (time.time() - dest.stat().st_mtime) / 3600
        print(f"[validate] 复用缓存 {dest}（{dest.stat().st_size:,} bytes，{age_h:.1f}h 前下载）")
        return dest
    if offline:
        raise SystemExit(f"[validate] 离线模式但缓存不存在: {dest}")
    sources = geo_cfg["sources"]
    order = [geo_cfg["defaultSource"]] + [k for k in sources if k != geo_cfg["defaultSource"]]
    last_err = None
    for src_name in order:
        url = sources[src_name]["geoip_url" if name == "geoip.dat" else "geosite_url"]
        print(f"[validate] 下载 {name} ← {src_name}: {url}")
        try:
            tmp = dest.with_suffix(dest.suffix + ".tmp")
            download(url, tmp)
            tmp.replace(dest)
            print(f"[validate] 已保存 {dest}（{dest.stat().st_size:,} bytes）")
            return dest
        except Exception as exc:  # noqa: BLE001 - 换下一个源重试
            last_err = exc
            print(f"[validate]   下载失败: {exc}")
    raise SystemExit(f"[validate] 无法下载 {name}: {last_err}")


# ---------------------------------------------------------------- Geo 匹配（覆盖率用）
class GeoTags:
    def __init__(self, geosite: dict):
        self.geosite = geosite
        self._cache = {}

    def compile(self, tag: str, attrs: list[str] | None):
        """按 v2ray/geoview 语义编译：无属性标签取全部；带 @attr 时只取带全部指定属性的行。"""
        attrs = [a.lower() for a in (attrs or [])]
        key = (tag.upper(), tuple(attrs))
        if key in self._cache:
            return self._cache[key]
        entry = self.geosite.get(tag.upper())
        suffix, exact, keyword, regex = set(), set(), [], []
        if entry and (entry["domains"] or entry["attrs"]):
            if attrs and not all(a in entry["attrs"] for a in attrs):
                self._cache[key] = None
                return None
            for dtype, value, row_attrs in entry["domains"]:
                if attrs and not all(a in row_attrs for a in attrs):
                    continue
                if dtype == 2:
                    suffix.add(value)
                elif dtype == 3:
                    exact.add(value)
                elif dtype == 0:
                    keyword.append(value)
                elif dtype == 1:
                    try:
                        regex.append(re.compile(value))
                    except re.error:
                        pass
        self._cache[key] = (suffix, exact, keyword, regex)
        return self._cache[key]

    @staticmethod
    def match(compiled, domain: str) -> bool:
        if compiled is None:
            return False
        suffix, exact, keyword, regex = compiled
        if domain in exact:
            return True
        if suffix:
            parts = domain.split(".")
            for i in range(len(parts)):
                if ".".join(parts[i:]) in suffix:
                    return True
        if keyword and any(k in domain for k in keyword):
            return True
        if regex and any(r.search(domain) for r in regex):
            return True
        return False


def load_list_domains(path: Path):
    doms = []
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        parts = s.split(",", 1)
        if len(parts) == 2 and parts[0] in ("DOMAIN", "DOMAIN-SUFFIX"):
            doms.append(parts[1].lower())
    return doms


# ---------------------------------------------------------------- 校验
def validate_domain_entry(entry: str, geosite: dict, errors: list, rid: str):
    m = DOMAIN_PREFIX_RE.match(entry)
    if not m:
        errors.append(f"{rid}: 域名行格式非法（需要 geosite:/domain:/full:/regexp: 前缀）: {entry!r}")
        return
    prefix, value = m.group(1), m.group(2)
    if prefix == "geosite":
        parts = value.split("@")
        tag, attrs = parts[0], parts[1:]
        info = geosite.get(tag.upper())
        if not info:
            errors.append(f"{rid}: geosite 标签在 MetaCubeX geosite.dat 中不存在: {entry!r}")
            return
        for attr in attrs:
            if attr.lower() not in info["attrs"]:
                errors.append(f"{rid}: 标签 {tag} 不带属性 @{attr}（可用属性: {', '.join(sorted(info['attrs'])) or '无'}）")
    elif prefix in ("domain", "full"):
        if not HOSTNAME_RE.match(value):
            errors.append(f"{rid}: {prefix}: 后面的域名非法: {value!r}")
    elif prefix == "regexp":
        try:
            re.compile(value)
        except re.error as exc:
            errors.append(f"{rid}: regexp 无法编译: {value!r} ({exc})")


def validate_ip_entry(entry: str, geoip: dict, errors: list, rid: str):
    if entry.startswith("geoip:"):
        tag = entry.split(":", 1)[1]
        if tag.upper() not in geoip:
            errors.append(f"{rid}: geoip 标签在 MetaCubeX geoip.dat 中不存在: {entry!r}")
        return
    if entry.startswith(("geoip", "domain", "full", "regexp", "geosite:")):
        errors.append(f"{rid}: ip_list 里只能写 geoip:<tag> 或 IP/CIDR: {entry!r}")
        return
    try:
        if "/" in entry:
            ipaddress.ip_network(entry, strict=False)
        else:
            ipaddress.ip_address(entry)
    except ValueError:
        errors.append(f"{rid}: IP/CIDR 非法: {entry!r}")


def normalize_generated(name: str, text: str) -> str:
    """去掉生成时间戳，便于比较 dist 与当前渲染是否一致。"""
    text = re.sub(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC", "<STAMP>", text)
    if name == "MANIFEST.json":
        try:
            data = json.loads(text)
            data.pop("generated", None)
            data.pop("generated_label", None)
            return json.dumps(data, ensure_ascii=False, sort_keys=True)
        except json.JSONDecodeError:
            return text
    if name == "install.sh":
        text = re.sub(r"^GENERATED='[^']*'$", "GENERATED='<STAMP>'", text, flags=re.M)
        text = re.sub(r"生成于 [^）\n]*", "生成于 <STAMP>", text)
    return text


def main() -> int:
    ap = argparse.ArgumentParser(description="校验 PassWall 分流规则（MetaCubeX geosite/geoip 标签）")
    ap.add_argument("--geoip", help="本地 geoip.dat 路径（默认下载/复用缓存）")
    ap.add_argument("--geosite", help="本地 geosite.dat 路径（默认下载/复用缓存）")
    ap.add_argument("--cache-dir", default=str(DEFAULT_CACHE))
    ap.add_argument("--refresh", action="store_true", help="忽略缓存重新下载")
    ap.add_argument("--offline", action="store_true", help="不联网，只用缓存/指定文件")
    ap.add_argument("--coverage", action="store_true", help="对照 dist/rules/*.list 输出 geosite 覆盖率")
    ap.add_argument("--skip-sync", action="store_true", help="跳过 dist/passwall 与配置同步性检查")
    args = ap.parse_args()

    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    cache_dir = Path(args.cache_dir)
    geo_cfg = cfg["geo"]

    geoip_path = ensure_geo_file("geoip.dat", args.geoip, cache_dir, args.refresh, args.offline, geo_cfg)
    geosite_path = ensure_geo_file("geosite.dat", args.geosite, cache_dir, args.refresh, args.offline, geo_cfg)
    print(f"[validate] 解析 Geo data: {geoip_path.name} ({geoip_path.stat().st_size:,} bytes), {geosite_path.name} ({geosite_path.stat().st_size:,} bytes)")
    geosite = parse_geosite(geosite_path)
    geoip = parse_geoip(geoip_path)
    print(f"[validate] geosite 标签 {len(geosite)} 个；geoip 标签 {len(geoip)} 个")

    errors: list[str] = []
    used_site: dict[str, int] = {}
    used_ip: dict[str, int] = {}
    rules = cfg["rules"]
    for order, rule in enumerate(rules, 1):
        rid = rule["id"]
        if not rule.get("domain_list") and not rule.get("ip_list") and not rule.get("protocol"):
            errors.append(f"{rid}: 没有任何匹配条件（PassWall Xray 不会生成该路由）")
        for entry in rule.get("domain_list") or []:
            validate_domain_entry(entry, geosite, errors, rid)
            if entry.startswith("geosite:"):
                tag = entry.split(":", 1)[1].split("@", 1)[0].upper()
                used_site[tag] = used_site.get(tag, 0) + 1
        for entry in rule.get("ip_list") or []:
            validate_ip_entry(entry, geoip, errors, rid)
            if entry.startswith("geoip:"):
                tag = entry.split(":", 1)[1].upper()
                used_ip[tag] = used_ip.get(tag, 0) + 1
        if rule.get("protocol"):
            bad = [p for p in rule["protocol"] if p not in ("http", "tls", "quic", "bittorrent")]
            if bad:
                errors.append(f"{rid}: protocol 非法: {bad}")
            if rule.get("protocol") == ["quic"]:
                # PassWall 的 Xray 只有在 protocol 非空时才会单独生成"无域名/IP"的规则
                pass

    print(f"[validate] 规则 {len(rules)} 条，引用 geosite 标签 {len(used_site)} 个、geoip 标签 {len(used_ip)} 个")
    for tag in sorted(used_site):
        entry = geosite[tag]
        print(f"           geosite:{tag.lower():<28} {len(entry['domains']):>6} 条域名")
    for tag in sorted(used_ip):
        print(f"           geoip:{tag.lower():<30} {len(geoip[tag]):>6} 条 CIDR")

    # dist 同步性检查
    if not args.skip_sync:
        spec = importlib.util.spec_from_file_location("make_passwall", ROOT / "scripts" / "make_passwall.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _, _, files = mod.build_all()
        for name, content in files.items():
            path = DIST / name
            if not path.exists():
                errors.append(f"dist/passwall/{name} 不存在：请先运行 python3 scripts/make_passwall.py")
                continue
            existing = path.read_text(encoding="utf-8")
            if normalize_generated(name, existing) != normalize_generated(name, content):
                errors.append(f"dist/passwall/{name} 与 config/passwall.json 不同步：请运行 python3 scripts/make_passwall.py")
        if not errors:
            print("[validate] dist/passwall/* 与 config/passwall.json 同步 OK")

    # 覆盖率
    if args.coverage:
        gt = GeoTags(geosite)
        print("\n[validate] 覆盖率（仅比较域名；对照 dist/rules/*.list）：")
        for rule in rules:
            mirror = rule.get("mirror")
            list_path = RULES_DIR / f"{mirror}.list" if mirror else None
            if not list_path or not list_path.exists():
                continue
            doms = load_list_domains(list_path)
            if not doms:
                print(f"           {rule['id']:<16} vs {mirror}.list: 该规则集没有域名条目（IP/关键词），跳过")
                continue
            compiled = [gt.compile(e.split(":", 1)[1].split("@", 1)[0], e.split(":", 1)[1].split("@")[1:])
                        for e in (rule.get("domain_list") or []) if e.startswith("geosite:")]
            compiled = [c for c in compiled if c is not None]
            hit = sum(1 for d in doms if any(gt.match(c, d) for c in compiled))
            tag_text = ", ".join(e.split(":", 1)[1] for e in (rule.get("domain_list") or [])) or "-"
            print(f"           {rule['id']:<16} vs {mirror + '.list':<18} {hit:>6} / {len(doms):<6} ({100.0 * hit / len(doms):5.1f}%)  ← {tag_text}")

    if errors:
        print("\n[validate] 校验失败：")
        for err in errors:
            print("  ✗ " + err)
        return 1
    print("\n[validate] 全部通过 ✓")
    return 0


if __name__ == "__main__":
    sys.exit(main())
