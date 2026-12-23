import json

with open("dist/MANIFEST.json", encoding="utf-8") as f:
    m = json.load(f)

t = m["totals"]
print("### 上游规则同步结果")
print("")
print("- 上游源：%d 个，失败 %d 个" % (t["sources"], t["failed"]))
print("- 规则集：%d 个，合计 %d 条" % (len(m["rulesets"]), t["entries"]))
print("- 生成时间：%s" % m["generated"])
print("- 仓库：%s" % m["repository"])
print("")
print("| 规则集 | 条目数 | 说明 |")
print("| --- | ---: | --- |")
for r in m["rulesets"]:
    print("| `%s` | %d | %s |" % (r["name"], r["entries"], r["desc"]))
