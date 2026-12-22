"""电影检索的共享查询处理、排序和可追踪的证据选择。"""
import json
import logging
import re
from pathlib import Path
from uuid import uuid4

CATALOG = json.loads(Path(__file__).with_name("movie_metadata.json").read_text("utf8"))
YEAR = re.compile(r"(?<!\d)((?:18|19|20|21)\d{2})年(?!代|左右|以来|以前|以后|之前|之后|前|后|至|到)")
WEAK = re.compile(r"(?:[,，。；;]|\s)\s*(?:顺便|其次|最好|如果有|附带|可以带点).*$")


def parse(query):
    primary = WEAK.sub("", query).strip() or query
    match = YEAR.search(primary)
    # 只处理单个明确年份，保留区间、多年份和年代描述的原始意图。
    if not match or len(re.findall(r"(?<!\d)(?:18|19|20|21)\d{2}(?!\d)", primary)) != 1:
        return primary, None
    return YEAR.sub("", primary).strip(" 的，,") or "电影", int(match[1])


def rerank(query, rows, k):
    primary, year = parse(query)
    candidates = []
    for row in rows:
        meta = CATALOG.get(str(row["douban_id"]), {})
        if year and meta.get("year") != year:
            continue
        title = row["title"]
        exact = len(title) >= 2 and title in primary
        genres = sum(g in primary for g in meta.get("genres", "").split())
        boost = (2 if exact else 0) + 0.12 * genres
        candidates.append(dict(row, rank_score=round(row["score"] + boost, 6)))
    return sorted(candidates, key=lambda m: (-m["rank_score"], m["douban_id"]))[:k]


def snapshot(query, rows, *, generate=None, trace_id=None, signature=None):
    """生成器只能原样引用检索证据。异常输出保留在离线快照中。"""
    primary, year = parse(query)
    evidence = [{"douban_id": m["douban_id"], "title": m["title"],
                 "quote": m.get("introduction", "")} for m in rows]
    prompt = ("依据问题从候选中选片，只输出 JSON 数组，逐项原样复制证据，禁止编造。\n"
              + json.dumps({"query": query, "evidence": evidence}, ensure_ascii=False))
    raw = None
    chosen = evidence
    if generate is not None:
        raw = generate(prompt) if rows else "[]"
        try:
            chosen = json.loads(raw)
            if (not isinstance(chosen, list) or any(m not in evidence for m in chosen)
                    or len({m["douban_id"] for m in chosen}) != len(chosen)):
                raise ValueError("invalid evidence")
        except (ValueError, TypeError):
            chosen = []
    trace = dict(trace_id=trace_id or uuid4().hex, embedder=signature, query=query,
                 rewritten=primary, year=year, candidates=rows, prompt=prompt,
                 model_output=raw, final_ids=[m["douban_id"] for m in chosen])
    # 线上只记录非文本字段。完整问题、提示和输出仅限可控离线数据。
    logging.getLogger(__name__).info("retrieval %s", json.dumps({
        "trace_id": trace["trace_id"], "year": year, "embedder": signature,
        "rewritten": primary != query, "ids": trace["final_ids"],
        "scores": [m["score"] for m in rows]}))
    return trace
