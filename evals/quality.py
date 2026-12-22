"""独立的剧情版摘要检查。规则不能代替事实核查。"""
import csv
import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent


def review(rows, rubric, titles, decisions):
    items = []
    seen = set()
    for row in rows:
        key = str(row["douban_id"])
        if key in seen or titles.get(key) != row["title"]:
            raise ValueError("重复 ID 或片名不一致: " + key)
        seen.add(key)
        text = row["summary"].strip()
        digest = hashlib.sha256(text.encode()).hexdigest()
        checks = {"length": 120 <= len(text) <= 150, "single_paragraph": "\n" not in text,
                  "no_metadata": not re.search(r"导演[:：]|评分|主演[:：]|\d{4}年上映", text)}
        groups = rubric.get(key, [])
        missing = [g for g in groups if not any(word in text for word in g)]
        decision = decisions.get(key, {})
        if decision.get("sha256") != digest:
            decision = {}
        items.append(dict(douban_id=int(key), title=row["title"], sha256=digest,
                          length=len(text), checks=checks, instruction_ok=all(checks.values()),
                          missing_terms=missing, coverage_ok=not missing if groups else None,
                          facts_ok=decision.get("facts_ok"), hallucination_free=decision.get("hallucination_free"),
                          evidence=decision.get("evidence", "")))
    reviewed = [x for x in items if x["evidence"].strip()
                and type(x["facts_ok"]) is bool and type(x["hallucination_free"]) is bool]
    benchmark = [x for x in items if x["coverage_ok"] is not None]
    ready = (bool(rubric) and set(rubric) <= seen and len(reviewed) == len(items)
             and all(x["facts_ok"] and x["hallucination_free"] and x["instruction_ok"]
                     and x["coverage_ok"] is not False for x in items))
    return dict(total=len(items), rule_pass=sum(x["instruction_ok"] for x in items),
                benchmark=len(benchmark), coverage_pass=sum(x["coverage_ok"] for x in benchmark),
                reviewed=len(reviewed), release_ready=ready, items=items)


def run():
    with (HERE.parent / "data/douban_movies_cleaned.csv").open(encoding="utf-8-sig") as f:
        titles = {m["douban_id"]: m["title"] for m in csv.DictReader(f)}
    rows = [json.loads(s) for s in (HERE/"plot_outputs.jsonl").read_text("utf8").splitlines()]
    return review(rows, json.loads((HERE/"plot_rubric.json").read_text("utf8")), titles,
                  json.loads((HERE/"reviews.json").read_text("utf8")))


if __name__ == "__main__":
    result = run()
    (HERE/"quality_report.json").write_text(json.dumps(result, indent=2, ensure_ascii=False)+"\n", "utf8")
    print({k: v for k, v in result.items() if k != "items"})
