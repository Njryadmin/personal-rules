"""把 dist/mihomo/profile*.yaml 改写成离线可校验版本：

远程 rule-provider / proxy-provider 全部换成本地文件，
这样 mihomo -t 不依赖网络，也能校验 YAML、规则语法与规则集文件。

对每个模板各输出一份离线配置（规则文件共用 test/rules/）：
  profile.yaml          -> test/config.yaml
  profile.full.yaml     -> test/config.full.yaml
  profile.fallback.yaml -> test/config.fallback.yaml

注意：mihomo 的 path 是相对于 home 目录（-d 参数）解析的，
因此这里统一写成 ./rules/xxx.list 与 ./dummy-provider.yaml，
调用方式：mihomo -t -f test/config.yaml -d test
"""
import os
import re
import shutil

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
test = os.path.join(root, "test")
rules_out = os.path.join(test, "rules")

TEMPLATES = [
    ("profile.yaml", "config.yaml"),
    ("profile.full.yaml", "config.full.yaml"),
    ("profile.fallback.yaml", "config.fallback.yaml"),
]


def convert(src):
    out = []
    skip = False
    for line in src.splitlines():
        if line.startswith("proxy-providers:"):
            out += ["proxy-providers:", "  Subscribe:", "    type: file",
                    "    path: ./dummy-provider.yaml"]
            skip = True
            continue
        if skip:
            if line and not line[0].isspace():
                skip = False
            else:
                continue
        if line == "    type: http":
            out.append("    type: file")
            continue
        if line.startswith('    url: "https://'):
            continue
        if line.strip() == "interval: 86400":
            continue
        m = re.match(r"^    path: \./ruleset/(.+)\.list$", line)
        if m:
            out.append("    path: ./rules/%s.list" % m.group(1).replace("-cdn", ""))
            continue
        out.append(line)
    return out


os.makedirs(rules_out, exist_ok=True)
for name in os.listdir(os.path.join(root, "dist", "rules")):
    if name.endswith(".list"):
        shutil.copyfile(os.path.join(root, "dist", "rules", name), os.path.join(rules_out, name))

with open(os.path.join(test, "dummy-provider.yaml"), "w", encoding="utf-8") as f:
    f.write("proxies:\n")
    f.write("  - name: \"HK 01\"\n    type: socks5\n    server: 127.0.0.1\n    port: 1080\n")
    f.write("  - name: \"JP 01\"\n    type: socks5\n    server: 127.0.0.1\n    port: 1081\n")

for src_name, out_name in TEMPLATES:
    src_path = os.path.join(root, "dist", "mihomo", src_name)
    if not os.path.exists(src_path):
        print("skip missing template: %s" % src_name)
        continue
    src = open(src_path, encoding="utf-8").read()
    out_path = os.path.join(test, out_name)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(convert(src)) + "\n")
    print("test config written: %s" % out_path)
