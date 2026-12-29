#!/usr/bin/env python3
"""校验已提交的 Mihomo / Shadowrocket 产物是否与 config 一致（离线、只读）。

读:
  config/policy.json, config/repo.json
  dist/mihomo/profile.yaml
  dist/mihomo/profile.full.yaml, dist/mihomo/profile.fallback.yaml（由 make_templates.py 派生）
  dist/shadowrocket/mozzie-Rules.sgmodule
  dist/shadowrocket/mozzie-Rules-mini.sgmodule

校验内容:
  1. profile.yaml 的 proxy-groups：组名/顺序/type/include-all/use/filter/proxies/url/interval/tolerance
  2. profile.yaml 的 rule-providers：集合与字段（raw + -cdn）
  3. profile.yaml 的 rules：顺序、策略与注释
  4. 两个 sgmodule：除 #!version 日期行外逐行一致
  5. sgmodule 的 FINAL 策略名 == policy.json 的 MATCH 策略名；#!notice 分组列表与规则引用一致
  6. profile.full.yaml / profile.fallback.yaml == make_templates.build_variant_texts() 的派生结果；
     policy.json 里 Other 的排除正则 == build_other_filter(groups)（防止地区组与 Other 脱节）
  7. 多格式产物：dist/rules/<name>.yaml == 由 <name>.list 派生的 classical YAML；
     纯域名集必须有非空 <name>.mrs、其余集不得有 .mrs；
     全部规则集必须有 <name>.json == 由 <name>.list（IP-ASN 经 config/asn-prefixes.json 展开）
     派生的 sing-box 源格式（version 2）与非空 <name>.srs（文件头为 SRS）；
     config/asn-prefixes.json 覆盖所有引用的 IP-ASN；dist/rules/SHA256SUMS == 当前文件哈希

不联网、只读；不触碰 dist/passwall。用法: python3 scripts/validate_mihomo.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POLICY_PATH = ROOT / "config" / "policy.json"
REPO_PATH = ROOT / "config" / "repo.json"
PROFILE_PATH = ROOT / "dist" / "mihomo" / "profile.yaml"
SG_FULL_PATH = ROOT / "dist" / "shadowrocket" / "mozzie-Rules.sgmodule"
SG_MINI_PATH = ROOT / "dist" / "shadowrocket" / "mozzie-Rules-mini.sgmodule"

HEALTH_URL = "http://www.gstatic.com/generate_204"
VERSION_RE = re.compile(r"^#!version=\d{4}\.\d{2}\.\d{2}$")
SKIP_POLICIES = {"DIRECT", "REJECT", "N/A"}


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def is_match_rule(raw: str) -> bool:
    return raw.upper().startswith("MATCH")


def final_policy(rules: list) -> str:
    final = "DIRECT"
    for rule in rules:
        raw = rule.get("raw")
        if raw and raw.upper().startswith("MATCH,"):
            return re.sub(r"(?i)^MATCH,", "", raw).strip()
    return final


def sr_policies(rules: list, final: str) -> list[str]:
    out: list[str] = []
    for rule in rules:
        raw = rule.get("raw")
        if raw and raw.upper().startswith("MATCH"):
            policy = final
        else:
            policy = rule.get("policy")
        if policy and policy not in SKIP_POLICIES and policy not in out:
            out.append(policy)
    return out


def raw_base(repo: dict) -> str:
    return f"https://raw.githubusercontent.com/{repo['owner']}/{repo['repo']}/{repo['branch']}/{repo['rulesPath']}/"


def jsd_base(repo: dict) -> str:
    return f"https://cdn.jsdelivr.net/gh/{repo['owner']}/{repo['repo']}@{repo['branch']}/{repo['rulesPath']}/"


def render_group(name: str, group: dict, repo: dict) -> list[str]:
    lines = [f'  - name: "{name}"', f"    type: {group['type']}"]
    if group.get("includeAll"):
        lines.append("    include-all: true")
    # mihomo 会把 `use` 指向的 provider 全部节点追加进该组；只有需要从订阅取节点的组
    # （url-test/fallback 等非 select 组、include-all 的 Select、带 filter 的组）才渲染 use，
    # 普通 select 组只列 proxies 候选，不展开节点。
    if repo.get("proxyProvider") and (group["type"] != "select" or group.get("includeAll") or group.get("filter")):
        lines += ["    use:", f'      - "{repo["proxyProvider"]}"']
    if group.get("filter"):
        # YAML 单引号标量：正则里的 \b / \. 保持字面量（双引号会把 \b 解析成退格符）
        lines.append("    filter: '" + group["filter"].replace("'", "''") + "'")
    if group.get("proxies"):
        lines.append("    proxies: [" + ", ".join('"' + p + '"' for p in group["proxies"]) + "]")
    if group["type"] != "select":
        lines += [f'    url: "{HEALTH_URL}"', "    interval: 300", "    tolerance: 150"]
    return lines


def render_provider(name: str, url: str) -> list[str]:
    return [
        f"  {name}:",
        "    type: http",
        "    behavior: classical",
        "    format: text",
        "    interval: 86400",
        f"    path: ./ruleset/{name}.list",
        f'    url: "{url}"',
    ]


def render_rules(policy: dict, repo: dict) -> list[str]:
    provider_map = {p["name"]: p for p in policy.get("providers", [])}
    lines: list[str] = []
    for rule in policy.get("rules", []):
        why = rule.get("why", "")
        raw = rule.get("raw")
        if raw:
            if is_match_rule(raw):
                lines.append("  - " + raw)
            else:
                lines.append("  - " + raw + "   # " + why)
            continue
        if rule.get("geoip"):
            lines.append("  - GEOIP," + rule["geoip"] + "," + rule["policy"] + "   # " + why)
            continue
        pdef = provider_map.get(rule["provider"])
        if pdef and pdef.get("optional"):
            lines.append("  # - RULE-SET," + rule["provider"] + "," + rule["policy"] + "   # 可选：" + why)
            continue
        lines.append("  - RULE-SET," + rule["provider"] + "," + rule["policy"] + "   # " + why)
        if repo.get("cdnFallback"):
            lines.append("  - RULE-SET," + rule["provider"] + "-cdn," + rule["policy"])
    return lines


def render_sg_full(policy: dict, repo: dict) -> list[str]:
    owner, name = repo["owner"], repo["repo"]
    rules = policy.get("rules", [])
    final = final_policy(rules)
    lines = [
        f"#!name={owner} 个人分流规则集",
        "#!desc=中国大陆用户优化 · 上游 appshubcc/bett-rules（+ DustinWin fakeip-filter）· 每日自动同步",
        f"#!author={owner}",
        f"#!homepage=https://github.com/{owner}/{name}",
        "__VERSION__",
        "#!notice=需要自行创建同名策略组：" + " / ".join(sr_policies(rules, final)),
        "[General]",
        "skip-proxy = 127.0.0.1, 192.168.0.0/16, 10.0.0.0/8, 172.16.0.0/12, 100.64.0.0/10, 17.0.0.0/8, localhost, *.local",
        "bypass-system = true",
        "[Rule]",
    ]
    base = raw_base(repo)
    for rule in rules:
        raw = rule.get("raw")
        if raw:
            if is_match_rule(raw):
                lines.append("FINAL," + final)
            continue
        if rule.get("geoip"):
            lines.append("GEOIP," + rule["geoip"] + "," + rule["policy"])
            continue
        pdef = next((p for p in policy.get("providers", []) if p["name"] == rule["provider"]), None)
        if pdef and pdef.get("optional"):
            continue
        sr_provider = rule["provider"]
        if sr_provider == "ads" and repo.get("shadowrocketAds"):
            sr_provider = repo["shadowrocketAds"]
        lines.append("RULE-SET," + base + sr_provider + ".list," + rule["policy"])
    lines.append("")
    return lines


def render_sg_mini(policy: dict, repo: dict) -> list[str]:
    owner = repo["owner"]
    sr_ads = repo.get("shadowrocketAds") or "ads"
    base = raw_base(repo)
    final = final_policy(policy.get("rules", []))
    return [
        f"#!name={owner} 个人分流规则集（精简版）",
        "#!desc=只保留 广告 / 国内直连 / 境外兜底 三层，规则体积极小",
        f"#!author={owner}",
        "__VERSION__",
        "[Rule]",
        "RULE-SET," + base + sr_ads + ".list,REJECT",
        "RULE-SET," + base + "cn.list,DIRECT",
        "RULE-SET," + base + "proxy.list,Proxy",
        "RULE-SET," + base + "cnip.list,DIRECT",
        "GEOIP,CN,DIRECT",
        "FINAL," + final,
        "",
    ]


def extract_section(lines: list[str], key: str):
    """取出顶层 key（如 proxy-groups:）下缩进两格的内容，遇到顶层非空行或顶层注释结束。"""
    start = None
    for idx, ln in enumerate(lines):
        if ln == key + ":":
            start = idx + 1
            break
    if start is None:
        return None
    out: list[str] = []
    for ln in lines[start:]:
        if ln.strip() == "" or ln.startswith("  "):
            out.append(ln)
            continue
        break
    while out and out[-1].strip() == "":
        out.pop()
    return out


def split_blocks(section: list[str], header_re: re.Pattern):
    blocks: list[list[str]] = []
    cur = None
    for ln in section:
        if header_re.match(ln):
            if cur is not None:
                blocks.append(cur)
            cur = [ln]
        elif cur is not None:
            cur.append(ln)
    if cur is not None:
        blocks.append(cur)
    for block in blocks:
        while block and block[-1].strip() == "":
            block.pop()
    return blocks


def diff_hint(expected: list[str], actual: list[str]) -> str:
    for i in range(max(len(expected), len(actual))):
        e = expected[i] if i < len(expected) else "<缺失>"
        a = actual[i] if i < len(actual) else "<缺失>"
        if e != a:
            return f"第一处差异在第 {i + 1} 行: 期望 {e!r}, 实际 {a!r}"
    return "长度一致但内容不同"


def compare_sg(path: Path, expected: list[str], label: str, errors: list[str]):
    if not path.exists():
        errors.append(f"{label}: 缺少文件 {path.relative_to(ROOT)}")
        return
    actual = path.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")
    if actual and actual[-1] == "":
        actual = actual[:-1]
    if len(actual) != len(expected):
        errors.append(f"{label}: 行数不一致（期望 {len(expected)} 行, 实际 {len(actual)} 行）；{diff_hint(expected, actual)}")
        return
    for i, (e, a) in enumerate(zip(expected, actual)):
        if e == "__VERSION__":
            if not VERSION_RE.match(a):
                errors.append(f"{label}: 第 {i + 1} 行不是合法的 #!version=YYYY.MM.DD: {a!r}")
            continue
        if e != a:
            errors.append(f"{label}: 第 {i + 1} 行不一致: 期望 {e!r}, 实际 {a!r}")
            return


def main() -> int:
    policy = load_json(POLICY_PATH)
    repo = load_json(REPO_PATH)
    errors: list[str] = []

    if not PROFILE_PATH.exists():
        print(f"[validate_mihomo] 缺少 {PROFILE_PATH.relative_to(ROOT)}")
        return 1
    profile_lines = PROFILE_PATH.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")

    # 1) proxy-groups
    groups_section = extract_section(profile_lines, "proxy-groups")
    expected_groups: list[str] = []
    expected_group_names: list[str] = []
    for name, group in (policy.get("groups") or {}).items():
        expected_group_names.append(name)
        expected_groups += render_group(name, group, repo)
    if groups_section is None:
        errors.append("profile.yaml: 找不到 proxy-groups 段")
    else:
        blocks = split_blocks(groups_section, re.compile(r'^  - name: "(.*)"$'))
        actual_groups: list[str] = []
        actual_names: list[str] = []
        for block in blocks:
            m = re.match(r'^  - name: "(.*)"$', block[0])
            if m:
                actual_names.append(m.group(1))
            actual_groups += block
        if actual_names != expected_group_names:
            errors.append(f"profile.yaml proxy-groups 组名/顺序不一致: 期望 {expected_group_names}, 实际 {actual_names}")
        if actual_groups != expected_groups:
            errors.append("profile.yaml proxy-groups 字段与 policy.json 不一致；" + diff_hint(expected_groups, actual_groups))

    # 2) rule-providers
    providers_section = extract_section(profile_lines, "rule-providers")
    expected_providers: list[str] = []
    expected_provider_names: list[str] = []
    for p in policy.get("providers", []):
        if p.get("optional"):
            continue
        expected_provider_names.append(p["name"])
        expected_providers += render_provider(p["name"], raw_base(repo) + p["name"] + ".list")
        if repo.get("cdnFallback"):
            expected_provider_names.append(p["name"] + "-cdn")
            expected_providers += render_provider(p["name"] + "-cdn", jsd_base(repo) + p["name"] + ".list")
    if providers_section is None:
        errors.append("profile.yaml: 找不到 rule-providers 段")
    else:
        blocks = split_blocks(providers_section, re.compile(r"^  ([A-Za-z0-9_-]+):$"))
        actual_provider_names: list[str] = []
        actual_providers: list[str] = []
        for block in blocks:
            m = re.match(r"^  ([A-Za-z0-9_-]+):$", block[0])
            if m:
                actual_provider_names.append(m.group(1))
            actual_providers += block
        if set(actual_provider_names) != set(expected_provider_names):
            errors.append(
                f"profile.yaml rule-providers 集合不一致: 期望 {len(expected_provider_names)} 个, 实际 {len(actual_provider_names)} 个；"
                f"缺少 {sorted(set(expected_provider_names) - set(actual_provider_names))}, "
                f"多出 {sorted(set(actual_provider_names) - set(expected_provider_names))}"
            )
        if actual_providers != expected_providers:
            errors.append("profile.yaml rule-providers 字段与 policy.json/repo.json 不一致；" + diff_hint(expected_providers, actual_providers))

    # 3) rules
    rules_section = extract_section(profile_lines, "rules")
    expected_rules = render_rules(policy, repo)
    if rules_section is None:
        errors.append("profile.yaml: 找不到 rules 段")
    else:
        actual_rules = [ln for ln in rules_section if ln.strip() != ""]
        if actual_rules != expected_rules:
            errors.append(f"profile.yaml rules 与 policy.json 不一致（期望 {len(expected_rules)} 行, 实际 {len(actual_rules)} 行）；" + diff_hint(expected_rules, actual_rules))

    # 4) Shadowrocket 模块
    compare_sg(SG_FULL_PATH, render_sg_full(policy, repo), "mozzie-Rules.sgmodule", errors)
    compare_sg(SG_MINI_PATH, render_sg_mini(policy, repo), "mozzie-Rules-mini.sgmodule", errors)

    # 5) 显式断言：FINAL 策略名 == MATCH 策略名；notice 列表
    final = final_policy(policy.get("rules", []))
    if SG_FULL_PATH.exists():
        sg_lines = [ln.strip() for ln in SG_FULL_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
        final_lines = [ln for ln in sg_lines if ln.startswith("FINAL,")]
        if final_lines != ["FINAL," + final]:
            errors.append(f"mozzie-Rules.sgmodule: FINAL 策略应为 FINAL,{final}，实际 {final_lines}")
        notice = [ln for ln in sg_lines if ln.startswith("#!notice=")]
        expected_notice = "#!notice=需要自行创建同名策略组：" + " / ".join(sr_policies(policy.get("rules", []), final))
        if notice != [expected_notice]:
            errors.append(f"mozzie-Rules.sgmodule: notice 不一致，期望 {expected_notice!r}，实际 {notice}")
    if SG_MINI_PATH.exists():
        sg_lines = [ln.strip() for ln in SG_MINI_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
        final_lines = [ln for ln in sg_lines if ln.startswith("FINAL,")]
        if final_lines != ["FINAL," + final]:
            errors.append(f"mozzie-Rules-mini.sgmodule: FINAL 策略应为 FINAL,{final}，实际 {final_lines}")

    # 6) 变体模板 + Other 排除正则不变量
    from make_templates import build_other_filter, build_variant_texts  # 延迟导入，避免循环依赖

    policy_groups = policy.get("groups") or {}
    if "Other" in policy_groups:
        expected_other = build_other_filter(policy_groups)
        if policy_groups["Other"].get("filter") != expected_other:
            errors.append(
                "config/policy.json: groups.Other.filter 与各地区组/家宽/低倍率 filter 不同步；"
                "请用 make_templates.build_other_filter(groups) 的输出替换"
            )
    profile_text = PROFILE_PATH.read_text(encoding="utf-8")
    variant_texts = build_variant_texts(policy, repo, profile_text)
    for fname, expected_text in variant_texts.items():
        path = PROFILE_PATH.parent / fname
        if not path.exists():
            errors.append(f"缺少 {path.relative_to(ROOT)}（应运行 scripts/make_templates.py）")
            continue
        actual_text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        if actual_text != expected_text:
            exp_lines = expected_text.split("\n")
            act_lines = actual_text.split("\n")
            errors.append(
                f"{path.relative_to(ROOT)} 与 policy.json + 主模板的派生结果不一致"
                f"（应运行 scripts/make_templates.py）；" + diff_hint(exp_lines, act_lines)
            )

    # 7) 多格式产物：dist/rules/<name>.yaml / <name>.mrs / <name>.json / <name>.srs / SHA256SUMS
    from make_formats import (  # 延迟导入
        domain_mrs_source,
        load_asn_prefixes,
        missing_asns,
        read_entries,
        sha256sums_text,
        singbox_json_text,
        yaml_text,
    )

    asn_path = ROOT / "config" / "asn-prefixes.json"
    if not asn_path.exists():
        errors.append("config/asn-prefixes.json 缺失（应运行 scripts/make_asn_prefixes.py）")
    try:
        asn_prefixes = load_asn_prefixes(asn_path)
    except (OSError, ValueError) as exc:
        errors.append(f"config/asn-prefixes.json 无法读取: {exc}")
        asn_prefixes = {}

    rules_dir = ROOT / "dist" / "rules"
    for p in policy.get("providers", []):
        rname = p["name"]
        list_path = rules_dir / (rname + ".list")
        if not list_path.exists():
            errors.append(f"dist/rules/{rname}.list 缺失")
            continue
        entries = read_entries(list_path)
        miss = missing_asns(entries, asn_prefixes)
        if miss:
            errors.append(
                f"dist/rules/{rname}.list 有 {len(miss)} 个 IP-ASN 不在 config/asn-prefixes.json 中"
                f"（应运行 scripts/make_asn_prefixes.py；如 {', '.join(miss[:5])}）"
            )
        yaml_path = rules_dir / (rname + ".yaml")
        if not yaml_path.exists():
            errors.append(f"dist/rules/{rname}.yaml 缺失（应运行 scripts/make_formats.py）")
        elif yaml_path.read_text(encoding="utf-8") != yaml_text(entries):
            errors.append(f"dist/rules/{rname}.yaml 与 {rname}.list 不一致（应运行 scripts/make_formats.py）")
        mrs_path = rules_dir / (rname + ".mrs")
        is_domain_only = domain_mrs_source(entries) is not None
        if is_domain_only and (not mrs_path.exists() or mrs_path.stat().st_size == 0):
            errors.append(f"dist/rules/{rname}.mrs 缺失或为空（应运行 scripts/make_formats.py）")
        if not is_domain_only and mrs_path.exists():
            errors.append(f"dist/rules/{rname}.mrs 不应存在（{rname} 不是纯域名规则集）")

        json_path = rules_dir / (rname + ".json")
        if not json_path.exists():
            errors.append(f"dist/rules/{rname}.json 缺失（应运行 scripts/make_formats.py）")
        elif json_path.read_text(encoding="utf-8") != singbox_json_text(entries, asn_prefixes):
            errors.append(
                f"dist/rules/{rname}.json 与 {rname}.list 不一致（应运行 scripts/make_formats.py）"
            )
        srs_path = rules_dir / (rname + ".srs")
        if not srs_path.exists() or srs_path.stat().st_size == 0:
            errors.append(f"dist/rules/{rname}.srs 缺失或为空（应运行 scripts/make_formats.py）")
        elif not srs_path.read_bytes().startswith(b"SRS"):
            errors.append(f"dist/rules/{rname}.srs 文件头不是 SRS（应运行 scripts/make_formats.py）")

    sums_path = rules_dir / "SHA256SUMS"
    if not sums_path.exists():
        errors.append("dist/rules/SHA256SUMS 缺失（应运行 scripts/make_formats.py）")
    elif sums_path.read_text(encoding="utf-8") != sha256sums_text():
        errors.append("dist/rules/SHA256SUMS 与规则集文件不一致（应运行 scripts/make_formats.py）")

    if errors:
        print("[validate_mihomo] 校验失败：")
        for err in errors:
            print("  ✗ " + err)
        return 1
    print(
        f"[validate_mihomo] 全部通过 ✓ "
        f"(groups={len(expected_group_names)}, rule-providers={len(expected_provider_names)}, "
        f"rules={len(expected_rules)}, templates={len(variant_texts)}, MATCH→{final})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
