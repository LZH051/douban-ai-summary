import copy
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1] / "evals"
sys.path.insert(0, str(HERE))
import quality
import retrieval
from run_retrieval import diff, evaluate, score


def test_metric_denominators():
    assert score([1, 2], [4, 1, 2], 2) == dict(recall=.5, precision=.5, hit_rate=1, mrr=.5)
    assert score([1], [2, 3, 1], 2)["mrr"] == 1/3
    assert score([], [], 5) == {"empty_ok": 1}


def test_catalog_regression():
    report = evaluate()
    baseline = json.loads((HERE / "retrieval_report.json").read_text("utf8"))
    assert len({r["case_id"] for r in report["cases"]}) == 30
    assert not diff(baseline, report)
    assert report["current"]["empty_ok"] == 1
    assert report["current"]["recall"] >= report["baseline"]["recall"]
    assert report["corpus_sha256"] == baseline["corpus_sha256"]


def test_diff_localizes_generation_change():
    old = json.loads((HERE/"retrieval_report.json").read_text("utf8"))
    new = copy.deepcopy(old)
    new["cases"][0]["trace"]["prompt"] += "!"
    assert diff(old, new) == {"Q01": ["prompt"]}


def test_year_and_distractor():
    row = dict(douban_id=1292052, title="肖申克的救赎", score=.1)
    other = dict(douban_id=1292722, title="泰坦尼克号", score=.9)
    assert retrieval.parse("2001太空漫游")[1] is None
    assert retrieval.parse("1990年代")[1] is None
    assert retrieval.rerank("1994年的电影", [row, other], 5)[0]["douban_id"] == 1292052
    assert retrieval.rerank("肖申克的救赎，顺便看泰坦尼克号", [other, row], 1)[0]["douban_id"] == 1292052


def test_mock_cannot_add_movie_or_invent_plot():
    row = dict(douban_id=12, title="样片", introduction="远行", score=.5)
    for raw in ('bad json', '[{"douban_id":13}]',
                '[{"douban_id":12,"title":"样片","quote":"编造"}]'):
        assert retrieval.snapshot("远行", [row], generate=lambda _: raw)["final_ids"] == []
    assert retrieval.snapshot("空集", [], generate=lambda _: pytest.fail())["final_ids"] == []


def test_quality_report_and_review_invalidation():
    result = quality.run()
    assert result == json.loads((HERE/"quality_report.json").read_text("utf8"))
    assert result["total"] == 50 and result["benchmark"] == 10
    row = dict(douban_id=1, title="电影", summary="山"*120)
    data = ([row], {"1":[["山"]]}, {"1":"电影"})
    digest = quality.review(*data, {})["items"][0]["sha256"]
    decision = {"1": dict(sha256=digest, evidence="测试依据", facts_ok=True, hallucination_free=True)}
    assert quality.review(*data, decision)["release_ready"]
    row["summary"] += "海"
    assert not quality.review(*data, decision)["release_ready"]
    row["douban_id"] = 2
    with pytest.raises(ValueError):
        quality.review(*data, decision)


def test_pgvector_rewrites_and_filters_before_cutoff(monkeypatch):
    from io import BytesIO
    from unittest.mock import MagicMock
    import web_app
    database = MagicMock()
    database.scalar.return_value = True
    database.execute.return_value.mappings.return_value.all.return_value = [
        dict(movie_id=4, douban_id=1292722, title="泰坦尼克号", score=.9),
        dict(movie_id=5, douban_id=1292052, title="肖申克的救赎", score=.5),
    ]
    monkeypatch.setenv("AI_API_KEY", "test-only")

    def fake_open(request, timeout):
        assert json.loads(request.data)["input"][0]["text"] == "犯罪电影"
        return BytesIO(json.dumps({"data": {"embedding": [1.0] * 2048}}).encode())

    monkeypatch.setattr(web_app, "urlopen", fake_open)
    state, rows = web_app.search_neon_movies(database, "1994年的犯罪电影，最好有爱情", 1)
    assert state == "ready" and [m["movie_id"] for m in rows] == [5]


def test_trace_logs_only_safe_fields(caplog):
    import logging
    with caplog.at_level(logging.INFO, logger="retrieval"):
        trace = retrieval.snapshot("私人查询", [dict(douban_id=12, title="样片", score=.4)])
    assert trace["trace_id"] in caplog.text
    assert "私人查询" not in caplog.text and "prompt" not in caplog.text


def test_preserve_main_intent_and_year_ranges():
    for query in ("推荐最好的科幻片", "1994年到1997年的电影", "1994至1997年的爱情片",
                  "1994年或1997年的电影", "1994年左右的影片", "1994年以来的电影"):
        assert retrieval.parse(query) == (query, None)
    assert retrieval.parse("1994年的电影，最好有爱情") == ("电影", 1994)
