"""重排与批缓存测试。固定查询方向，候选向量首维即余弦相似度。"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import Mock

import numpy as np
import pytest

from backend import advanced


def parts(cosines=(.8,) * 4, owner=1):
    return [
        dict(owner=owner, doc=1, name="测试", page=None, part=i, body=f"片段{i}",
             embedding=np.array([c, np.sqrt(1 - c*c)], dtype="<f4").tobytes())
        for i, c in enumerate(cosines)
    ]


@pytest.fixture
def scorer(monkeypatch):
    advanced.batch_cache.clear()
    monkeypatch.setattr(advanced.base, "query_vector", lambda *_: np.array([1., 0.]))
    monkeypatch.setattr(advanced.base, "encode", lambda texts: np.array([[1., 0.]] * len(texts)))
    infer = Mock(side_effect=lambda q, texts: [float(i) for i in range(len(texts))])
    monkeypatch.setattr(advanced, "cross_scores", infer)
    yield infer
    advanced.batch_cache.clear()


def test_key_includes_owner_raw_question_and_ordered_texts(scorer):
    rows = parts()
    first = advanced.retrieve("设备", rows)
    repeat = advanced.retrieve("设备", rows)
    assert repeat["results"] == first["results"]
    assert repeat["rerank_stats"]["hits"] == 1
    advanced.retrieve("设备", parts(owner=2))
    advanced.retrieve("请问设备", rows)  # 改写后相同，原问题不同
    advanced.retrieve("设备", rows[::-1])
    advanced.retrieve("设备", rows[:-1] + [dict(rows[-1], body="更新后的片段")])
    assert scorer.call_count == 5


def test_uncached_search_neither_reads_nor_populates(scorer):
    rows = parts()
    for cached in (False, True, False, True):
        advanced.retrieve("设备", rows, cached=cached)
    assert scorer.call_count == 3


@pytest.mark.parametrize("bad", [RuntimeError("offline"), [float("nan")] * 4,
                                 [float("inf")] * 4, [1.] * 3])
def test_invalid_second_batch_falls_back_atomically_and_retries(scorer, bad):
    scorer.side_effect = [[1.] * 4, bad, [2.] * 4]
    rows = parts((.8,) * 8)
    failed = advanced.retrieve("设备", rows)
    assert failed["warning"] and all(h["cross"] is None for h in failed["candidates"])
    recovered = advanced.retrieve("设备", rows)
    assert not recovered["warning"]
    assert {h["cross"] for h in recovered["candidates"]} == {1., 2.}
    assert scorer.call_count == 3


def test_pruning_keeps_mixed_batch_intact_and_preserves_hits(scorer):
    # RRF 优先排入四个有词项匹配但极弱的候选。后一批中 .46 需要重排奖励才达标。
    rows = parts((.1, .1, .1, .1, .7, .46, .3, .2))
    for row in rows[:4]:
        row["body"] += "季度"
    full = advanced.retrieve("季度电耗", rows, cached=False, prune=False)
    assert scorer.call_count == 2
    second = scorer.call_args_list[1]
    assert second.args[1] == [r["body"] for r in rows[4:]]
    scorer.reset_mock()
    pruned = advanced.retrieve("季度电耗", rows, cached=False)
    assert scorer.call_args_list == [second]
    assert pruned["rerank_stats"]["skipped"] == 1
    assert pruned["results"] == full["results"]
    assert {h["part"] for h in pruned["results"]} == {4, 5}


def test_exact_hit_prevents_batch_skip(scorer):
    rows = parts((.1,) * 4)
    rows[0]["body"] = "设备"
    trace = advanced.retrieve("设备", rows)
    assert scorer.call_count == 1 and trace["results"][0]["exact"]


def test_simultaneous_requests_share_one_inference(scorer):
    start = Barrier(4, timeout=5)
    rows = parts()

    def search(_):
        start.wait()
        return advanced.retrieve("设备", rows)

    with ThreadPoolExecutor(max_workers=4) as pool:
        traces = list(pool.map(search, range(4)))
    assert scorer.call_count == 1
    assert sum(t["rerank_stats"]["hits"] for t in traces) == 3
    assert all(t["results"] == traces[0]["results"] for t in traces)


def test_clear_during_inference_prevents_stale_writeback(scorer):
    started, release = Event(), Event()

    def infer(question, texts):
        started.set()
        assert release.wait(timeout=5)
        return [1.] * len(texts)

    scorer.side_effect = infer
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(advanced.retrieve, "设备", parts())
        assert started.wait(timeout=5)
        advanced.batch_cache.clear(owner=1)
        release.set()
        assert not pending.result()["warning"]
    advanced.retrieve("设备", parts())
    assert scorer.call_count == 2
