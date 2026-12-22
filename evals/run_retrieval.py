"""Offline exact cosine search over the frozen catalog. No network or database."""
import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))
from embeddings import HashingEmbedder
from retrieval import CATALOG, parse, rerank, snapshot


def load(name):
    return [json.loads(s) for s in (HERE / name).read_text("utf8").splitlines() if s]


def score(expected, ids, k):
    if not expected:
        return {"empty_ok": float(not ids)}
    hits = set(expected).intersection(ids[:k])
    first = next((i for i, item in enumerate(ids, 1) if item in expected), None)
    return {"recall": len(hits)/len(set(expected)), "precision": len(hits)/k,
            "hit_rate": float(bool(hits)), "mrr": 1/first if first else 0.0}


def aggregate(records):
    return {key: round(mean(row[key] for row in records if key in row), 6)
            for key in sorted(set().union(*records))}


def mock_select(prompt):
    return json.dumps(json.loads(prompt.split("\n", 1)[1])["evidence"], ensure_ascii=False)


def evaluate(k=5):
    if k <= 0:
        raise ValueError("k must be positive")
    cases = load("retrieval_cases.jsonl")
    plots = {p["douban_id"]: p["summary"] for p in load("plot_outputs.jsonl")}
    with (ROOT / "data/douban_movies_cleaned.csv").open(encoding="utf-8-sig") as f:
        movies = [dict(douban_id=int(m["douban_id"]), title=m["title"],
                       introduction=m["introduction"]) for m in csv.DictReader(f)]
    ids = {m["douban_id"] for m in movies}
    assert len(ids) == len(movies) == 250 and ids == set(map(int, CATALOG))
    assert plots.keys() <= ids and all(set(c["expected"]) <= ids for c in cases)
    encoder = HashingEmbedder()
    docs = ["。".join(filter(None, [m["title"], m["introduction"], plots.get(m["douban_id"])]))
            for m in movies]
    vectors = encoder.embed(docs)

    def retrieve(query):
        vec = [(i, x) for i, x in enumerate(encoder.embed([query])[0]) if x]
        return [dict(m, score=round(sum(x*v[i] for i, x in vec), 4))
                for m, v in zip(movies, vectors)]

    report = dict(k=k, movies=len(ids), plots=len(plots), encoder=encoder.signature,
                  corpus_sha256=hashlib.sha256(json.dumps(docs).encode()).hexdigest(),
                  generator="mock-copy", cases=[])
    for case in cases:
        q = case["query"]
        before = sorted(retrieve(q), key=lambda r: (-r["score"], r["douban_id"]))
        after = rerank(q, retrieve(parse(q)[0]), len(movies))
        row = case.copy()
        for name, ranked in [("baseline", before), ("current", after)]:
            ranked_ids = [r["douban_id"] for r in ranked]
            row[name] = dict(ids=ranked_ids[:k], metrics=score(case["expected"], ranked_ids, k))
        row["trace"] = snapshot(q, after[:k], generate=mock_select,
                                trace_id="offline-" + case["case_id"], signature=encoder.signature)
        report["cases"].append(row)
    for name in ("baseline", "current"):
        report[name] = aggregate([r[name]["metrics"] for r in report["cases"]])
    return report


def diff(old, new):
    if old["k"] != new["k"]:
        raise ValueError("K changed")
    a, b = ({r["case_id"]: r for r in report["cases"]} for report in (old, new))
    changes = {}
    for key in sorted(a.keys() | b.keys()):
        if key not in a or key not in b:
            changes[key] = ["added" if key in b else "removed"]
            continue
        fields = [f for f in ("query", "expected", "current") if a[key][f] != b[key][f]]
        fields += [f for f in a[key]["trace"] if f != "trace_id"
                   and a[key]["trace"][f] != b[key]["trace"].get(f)]
        if fields:
            changes[key] = fields
    return changes


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = evaluate(args.k)
    print("baseline", report["baseline"], "current", report["current"])
    if args.compare:
        print("diff", diff(json.loads(args.compare.read_text("utf8")), report))
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", "utf8")
