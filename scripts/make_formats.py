#!/usr/bin/env python3
"""把 dist/rules/*.list 转换成多格式产物（.yaml / .mrs / SHA256SUMS）。

读:
  dist/rules/*.list      classical 文本规则集（唯一事实来源，由 scripts/sync.ps1 生成）

写:
  dist/rules/<name>.yaml    classical 行为 YAML 规则集（payload 列表），全部规则集
  dist/rules/<name>.mrs     纯域名规则集的 domain 行为 MRS 二进制（由 mihomo 生成）
  dist/rules/SHA256SUMS     以上 prod 文件的 SHA256 清单（sha256sum -c 兼容；.list/.yaml 按 LF 归一后哈希）

MRS 只支持 domain / ipcidr 两种行为（mihomo convert-ruleset 对 classical 会 panic），
所以只有「全部条目为 DOMAIN / DOMAIN-SUFFIX」的规则集才生成 .mrs，混合规则集只有 .yaml。
domain 文本语法：DOMAIN-SUFFIX,x -> +.x；DOMAIN,x -> x（mihomo 把裸域当精确匹配）。

用法:
  python3 scripts/make_formats.py --mihomo /usr/local/bin/mihomo
  python3 scripts/make_formats.py --mihomo /usr/local/bin/mihomo --check

--check 不写任何文件：逐条比对已提交的 .yaml 是否等于由 .list 派生的文本，
并用 mihomo 把 .mrs 导出回文本后做集合比对（不依赖压缩字节，mihomo 版本升级也不会误报）。
未提供 mihomo 时 --check 只检查 .mrs 是否存在且非空。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULES_DIR = ROOT / "dist" / "rules"
SUM_FILE = "SHA256SUMS"
RULE_EXTS = (".list", ".yaml", ".mrs")


def read_entries(path: Path) -> list[str]:
    """读取 classical .list 的规则行（去空行与注释）。"""
    out: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            out.append(s)
    return out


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


def rule_names() -> list[str]:
    return sorted(p.stem for p in RULES_DIR.glob("*.list"))


def file_sha256(path: Path) -> str:
    """对文本产物（.list / .yaml）按 LF 归一后再哈希。

    Windows 上 core.autocrlf=true 会把工作区的 .list / .yaml 检出成 CRLF，而仓库索引、
    GitHub raw、Release 资产都是 LF；归一后本地与 CI 得到的哈希一致。
    """
    data = path.read_bytes()
    if path.suffix in (".list", ".yaml"):
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def sha256sums_text() -> str:
    files = sorted(
        p for p in RULES_DIR.iterdir() if p.is_file() and p.suffix in RULE_EXTS
    )
    lines = ["%s  %s" % (file_sha256(p), p.name) for p in files]
    return "\n".join(lines) + "\n"


def find_mihomo(explicit: str | None) -> str | None:
    if explicit:
        return explicit
    env = os.environ.get("MIHOMO")
    if env:
        return env
    return shutil.which("mihomo")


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


def do_build(mihomo: str | None) -> int:
    names = rule_names()
    if not names:
        print("[make_formats] dist/rules 下没有 .list 文件")
        return 1

    needed_mrs = {n for n in names if domain_mrs_source(read_entries(RULES_DIR / (n + ".list")))}
    if needed_mrs and not mihomo:
        print("[make_formats] 生成 .mrs 需要 mihomo：请用 --mihomo <path> 或把 mihomo 放进 PATH")
        return 1

    yaml_n = mrs_n = 0
    for name in names:
        entries = read_entries(RULES_DIR / (name + ".list"))
        (RULES_DIR / (name + ".yaml")).write_text(yaml_text(entries), encoding="utf-8", newline="\n")
        yaml_n += 1

        mrs_path = RULES_DIR / (name + ".mrs")
        src_lines = domain_mrs_source(entries)
        if src_lines:
            build_mrs(mihomo, name, src_lines, mrs_path)
            mrs_n += 1
        elif mrs_path.exists():
            mrs_path.unlink()
            print("[make_formats] 删除不再适用的 %s.mrs（该集不是纯域名规则集）" % name)

    (RULES_DIR / SUM_FILE).write_text(sha256sums_text(), encoding="utf-8", newline="\n")
    print(
        "[make_formats] 写出 %d 个 .yaml、%d 个 .mrs、1 个 %s（%d 个规则集）"
        % (yaml_n, mrs_n, SUM_FILE, len(names))
    )
    return 0


def do_check(mihomo: str | None) -> int:
    errors: list[str] = []
    names = rule_names()
    if not names:
        print("[make_formats] dist/rules 下没有 .list 文件")
        return 1

    yaml_n = mrs_n = 0
    for name in names:
        entries = read_entries(RULES_DIR / (name + ".list"))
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
                continue
            if mrs_path.stat().st_size == 0:
                errors.append("%s.mrs 为空文件" % name)
                continue
            if mihomo:
                try:
                    exported = export_mrs(mihomo, mrs_path)
                except RuntimeError as exc:
                    errors.append("%s.mrs 无法被 mihomo 解析: %s" % (name, exc))
                    continue
                if set(exported) != set(src_lines):
                    errors.append(
                        "%s.mrs 与 %s.list 不一致（源 %d 条，mrs 导出 %d 条）"
                        % (name, name, len(src_lines), len(exported))
                    )
                    continue
            mrs_n += 1
        elif mrs_path.exists():
            errors.append("%s.mrs 不应存在（该集不是纯域名规则集）" % name)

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
        "[make_formats] 校验通过 ✓ (yaml=%d, mrs=%d%s)"
        % (yaml_n, mrs_n, ", mihomo" if mihomo else ", 未提供 mihomo 仅做存在性检查")
    )
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="生成/校验多格式规则集产物")
    ap.add_argument("--mihomo", help="mihomo 可执行文件路径（默认取 PATH 里的 mihomo 或环境变量 MIHOMO）")
    ap.add_argument("--check", action="store_true", help="只校验已提交产物，不写文件")
    args = ap.parse_args()
    mihomo = find_mihomo(args.mihomo)
    return do_check(mihomo) if args.check else do_build(mihomo)


if __name__ == "__main__":
    sys.exit(main())
