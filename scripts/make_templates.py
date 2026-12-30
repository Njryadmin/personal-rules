#!/usr/bin/env python3
"""从主模板 dist/mihomo/profile.yaml 派生两个额外的 Mihomo（Clash）模板。

  dist/mihomo/profile.full.yaml      全量地区版：在 Korea 之后追加
                                     Canada / United Kingdom / France / Germany /
                                     Netherlands / Turkey / Russia 七个地区组，把这些组
                                     加入 Proxies 的候选项，并把 Other 的排除正则扩展到
                                     全部 13 个地区组。
  dist/mihomo/profile.fallback.yaml  故障转移版：首项为 Proxies 的业务组
                                     （AI / Telegram / Streaming / Social / Payment /
                                     Google）由 select 改为 fallback：去掉 Proxies 与
                                     Select 后按地区组顺序自动选用第一个可用项，
                                     DIRECT 保留在末尾（若原来有）。

两份模板只替换 proxy-groups 段；dns / tun / proxy-providers / rule-providers / rules 与
主模板完全一致，策略组名称不变（rules 引用的组名不变），业务组沿用 policy.json 里的定义。
地区组正则取自 Aethersailor/Custom_OpenClash_Rules 上游模板。

用法: python3 scripts/make_templates.py
"""
from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from validate_mihomo import POLICY_PATH, PROFILE_PATH, REPO_PATH, render_group  # noqa: E402

# 全量地区版追加的 7 个地区组：名称 -> (filter, desc)；正则为上游 Custom_OpenClash_Rules 模板原文
EXTRA_REGIONS = [
    ("Canada",
     r"(?i)(🇨🇦|加拿大|\bCA(?:[-_ ]?\d+(?:[-_ ]?[A-Za-z]{2,})?)?\b|Canada|CANADA|CAN|渥太华|温哥华|卡尔加里|蒙特利尔|Montreal|YVR|YYZ|YUL)",
     "加拿大节点自动测速"),
    ("United Kingdom",
     r"(?i)(🇬🇧|英国|Britain|United Kingdom|UNITED KINGDOM|England|伦敦|曼彻斯特|Manchester|\bUK(?:[-_ ]?\d+(?:[-_ ]?[A-Za-z]{2,})?)?\b|GBR|LHR|MAN)",
     "英国节点自动测速"),
    ("France",
     r"(?i)(🇫🇷|法国|\bFR(?:[-_ ]?\d+(?:[-_ ]?[A-Za-z]{2,})?)?\b|France|FRANCE|FRA|巴黎|马赛|Marseille|CDG|MRS)",
     "法国节点自动测速"),
    ("Germany",
     r"(?i)(🇩🇪|德国|Germany|GERMANY|\bDE(?:[-_ ]?\d+(?:[-_ ]?[A-Za-z]{2,})?)?\b|DEU|柏林|法兰克福|慕尼黑|Munich|MUC)",
     "德国节点自动测速"),
    ("Netherlands",
     r"(?i)(🇳🇱|荷兰|Netherlands|NETHERLANDS|\bNL(?:[-_ ]?\d+(?:[-_ ]?[A-Za-z]{2,})?)?\b|NLD|阿姆斯特丹|AMS)",
     "荷兰节点自动测速"),
    ("Turkey",
     r"(?i)(🇹🇷|土耳其|Turkey|TURKEY|Türkiye|\bTR(?:[-_ ]?\d+(?:[-_ ]?[A-Za-z]{2,})?)?\b|TUR|IST|ANK)",
     "土耳其节点自动测速"),
    ("Russia",
     r"(?i)(🇷🇺|(?<!白)俄罗斯|(?<!白)俄|莫斯科|圣彼得堡|新西伯利亚|海参崴|符拉迪沃斯托克|哈巴罗夫斯克|伯力|\bRU(?:[-_ ]?\d+)?\b|Russia)",
     "俄罗斯节点自动测速"),
]

# 地区组的固定顺序（用于拼接 Other 的排除正则；主模板里缺少的组会被跳过）
REGION_ORDER = [
    "HongKong", "Taiwan", "Japan", "Singapore", "United States", "Korea",
    "Canada", "United Kingdom", "France", "Germany", "Netherlands", "Turkey", "Russia",
]

# 故障转移版里保持 select 的组（Proxies / Select 是聚合入口，Game 首项是 DIRECT，NonstandardPort 默认直连，
# Adult 要保留 REJECT / DIRECT 的切换能力，改成 fallback 会把 REJECT 当成候选出口自动选中）
FALLBACK_SKIP = {"Proxies", "Select", "Game", "NonstandardPort", "Adult"}

VARIANTS = {
    "profile.full.yaml": "full",
    "profile.fallback.yaml": "fallback",
}


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _inner(pattern: str) -> str:
    """取出 (?i)(...) 里的交替分支文本。"""
    m = re.match(r"^\(\?i\)\((.*)\)$", pattern, re.S)
    if not m:
        raise ValueError("无法解析地区 filter: " + pattern[:60])
    return m.group(1)


def build_other_filter(groups: dict) -> str:
    """按当前地区组 + 家宽/低倍率组重建 Other 的负向 lookahead 排除正则。"""
    parts: list[str] = []
    for name in REGION_ORDER:
        grp = groups.get(name)
        if grp and grp.get("filter"):
            parts.append(_inner(grp["filter"]))
    for name in ("HomeBroadband", "LowRate"):
        grp = groups.get(name)
        if grp and grp.get("filter"):
            parts.append(_inner(grp["filter"]))
    if not parts:
        raise ValueError("policy.json 缺少地区 filter，无法生成 Other")
    return "(?i)(^(?!.*(" + "|".join(parts) + ")).*)"


def build_full_groups(policy: dict) -> dict:
    """全量地区版：在 Korea 之后追加 7 个地区组。"""
    groups = copy.deepcopy(policy["groups"])
    added: list[str] = []
    out: dict = {}
    for name, grp in groups.items():
        out[name] = grp
        if name == "Korea":
            for extra_name, flt, desc in EXTRA_REGIONS:
                if extra_name in groups:
                    continue
                out[extra_name] = {"type": "url-test", "filter": flt, "desc": desc}
                added.append(extra_name)
    if not added:
        return groups
    proxies = groups.get("Proxies", {}).get("proxies")
    if proxies:
        idx = proxies.index("Korea") + 1 if "Korea" in proxies else len(proxies)
        proxies[idx:idx] = added
    out["Other"]["filter"] = build_other_filter(out)
    return out


def build_fallback_groups(policy: dict) -> dict:
    """故障转移版：首项为 Proxies 的业务/兜底组改成 fallback。"""
    groups = copy.deepcopy(policy["groups"])
    for name, grp in groups.items():
        if name in FALLBACK_SKIP or grp.get("type") != "select":
            continue
        proxies = grp.get("proxies") or []
        if not proxies or proxies[0] != "Proxies":
            continue
        rest = [p for p in proxies if p not in ("Proxies", "Select", "DIRECT")]
        if not rest:
            continue
        grp["type"] = "fallback"
        grp["proxies"] = rest + (["DIRECT"] if "DIRECT" in proxies else [])
    return groups


def build_groups(variant: str, policy: dict) -> dict:
    if variant == "full":
        return build_full_groups(policy)
    if variant == "fallback":
        return build_fallback_groups(policy)
    raise ValueError("未知变体: " + variant)


def render_groups(groups: dict, repo: dict) -> list[str]:
    lines: list[str] = []
    for name, grp in groups.items():
        lines += render_group(name, grp, repo)
    return lines


def _splice(profile_lines: list[str], groups_lines: list[str]) -> list[str]:
    """只替换 proxy-groups 段的内容，其余行原样保留。"""
    try:
        start = profile_lines.index("proxy-groups:")
    except ValueError as exc:  # pragma: no cover
        raise ValueError("主模板缺少 proxy-groups: 段") from exc
    out = list(profile_lines[: start + 1])
    out += groups_lines
    out.append("")
    i = start + 1
    while i < len(profile_lines) and (profile_lines[i] == "" or profile_lines[i].startswith("  ")):
        i += 1
    out += profile_lines[i:]
    return out


def build_variant_texts(policy: dict, repo: dict, profile_text: str) -> dict[str, str]:
    lines = profile_text.replace("\r\n", "\n").split("\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]
    texts: dict[str, str] = {}
    for filename, variant in VARIANTS.items():
        groups = build_groups(variant, policy)
        texts[filename] = "\n".join(_splice(lines, render_groups(groups, repo))) + "\n"
    return texts


def main() -> int:
    policy = load_json(POLICY_PATH)
    repo = load_json(REPO_PATH)
    profile_text = PROFILE_PATH.read_text(encoding="utf-8")
    texts = build_variant_texts(policy, repo, profile_text)
    for filename, content in texts.items():
        path = PROFILE_PATH.parent / filename
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        groups = build_groups(VARIANTS[filename], policy)
        fallback = sum(1 for g in groups.values() if g.get("type") == "fallback")
        extra = f"，其中 fallback {fallback} 个" if fallback else ""
        print(f"[make_templates] {filename}: {len(groups)} 个策略组{extra}，{len(content.splitlines())} 行")
    return 0


if __name__ == "__main__":
    sys.exit(main())
