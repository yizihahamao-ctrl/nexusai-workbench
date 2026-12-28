"""纯本地检索边界测试。仅使用合成文本、虚拟向量与内存数据库。"""
import numpy as np
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import Column, Integer, MetaData, Table, Text, create_engine

from backend import advanced, lab, retrieval


def test_split_prefers_heading_and_preserves_page_numbers():
    text = "甲" * 80 + "\n# 二级标题。正文" + "乙" * 55 + "\f\f下一页"
    parts = list(retrieval.split(text, size=120, overlap=0))
    assert parts[0] == (1, "甲" * 80)
    assert parts[1][1].startswith("# 二级标题")
    assert parts[-1] == (3, "下一页")
    with pytest.raises(ValueError):
        list(retrieval.split(text, size=120, overlap=120))


def test_normalize_removes_fillers_without_joining_neighbors():
    query = "请问太阳能板需要除尘吗？"
    rewritten, terms, removed = advanced.normalize(query, rewrite=True)
    assert "光伏组件" in rewritten and "清洁" in rewritten
    assert "需要" in removed and "需要" not in terms
    assert "板除" not in terms and "件清" not in terms
    assert "个人" not in advanced.normalize("足球比赛几个人", True)[1]


@pytest.fixture
def candidate(monkeypatch):
    monkeypatch.setattr(retrieval, "query_vector", lambda owner, text: np.array([1., 0.]))

    def make(cosine):
        embedding = np.array([cosine, np.sqrt(1 - cosine**2)], dtype="<f4")
        return dict(doc=1, name="测试", page=None, part=1, body="示例片段",
                    embedding=embedding.tobytes())
    return make


def test_strict_rejects_weak_evidence_but_keeps_trace(candidate):
    parts = [candidate(.55)]
    opts = advanced.Options(rerank=False, threshold=.50)
    assert advanced.retrieve("能源趋势", parts, opts)["results"]
    strict = opts.model_copy(update={"strict": True})
    trace = advanced.retrieve("能源趋势", parts, strict)
    assert not trace["results"] and trace["candidates"][0]["reason"]
    assert advanced.retrieve("能源趋势", [candidate(.8)], strict)["results"]


def test_missing_reranker_falls_back_without_losing_strong_hit(monkeypatch, candidate):
    def missing(*args):
        raise FileNotFoundError("missing model")
    monkeypatch.setattr(advanced, "cross_scores", missing)
    trace = advanced.retrieve("能源趋势", [candidate(.8)], advanced.Options(strict=True))
    assert trace["warning"] and trace["results"][0]["cross"] is None


@pytest.mark.parametrize("invalid", [{"weight": 1.1}, {"threshold": float("nan")},
                                     {"limit": 0}, {"overlap": 101}, {"chunk_size": 119}])
def test_experiment_rejects_out_of_bounds_parameters(invalid):
    with pytest.raises(ValidationError):
        lab.Experiment(text="测试", **invalid)


def test_chunk_limit_is_enforced_before_encoding(monkeypatch):
    monkeypatch.setattr(retrieval, "encode", lambda _: pytest.fail("意外触发编码"))
    with pytest.raises(HTTPException) as err:
        lab.temporary([(1, "测试", "甲\f" * 251)], owner=1)
    assert err.value.status_code == 400


def test_private_lab_limits_scope_to_owner_before_counting(monkeypatch):
    monkeypatch.setattr(retrieval, "encode", lambda _: pytest.fail("意外触发编码"))
    engine = create_engine("sqlite://")
    docs = Table("docs", MetaData(), Column("id", Integer, primary_key=True),
                 Column("owner", Integer), Column("name", Text), Column("content", Text))
    with engine.begin() as db:
        docs.create(db)
        db.execute(docs.insert().values(id=7, owner=1, name="测试", content="甲" * 25001))
    experiment = lab.Experiment(text="测试", corpus="mine", doc=7)
    for owner, status in [(1, 400), (2, 404)]:
        with pytest.raises(HTTPException) as err:
            lab.compare(experiment, engine, docs, owner)
        assert err.value.status_code == status
    engine.dispose()
