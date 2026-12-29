"""Regression cases for the two controls, with deterministic local scorers."""
import numpy as np
import pytest
from pydantic import ValidationError

from backend import advanced, lab


@pytest.fixture
def corpus(monkeypatch):
    monkeypatch.setattr(advanced.base, "query_vector", lambda *_: np.array([1., 0.]))
    monkeypatch.setattr(advanced, "cross_scores",
        lambda q, texts: [8 if t == "part9" else -2 for t in texts])
    advanced.batch_cache.clear()
    return [dict(owner="test", name=str(i), doc=i, page=None, part=1, body=f"part{i}",
                 embedding=np.array([.8, .6], dtype="<f4").tobytes()) for i in range(12)]


def test_candidate_budget_does_not_increase_output(corpus):
    small, large = [advanced.retrieve("天气", corpus,
        advanced.Options(limit=3, candidate_limit=n)) for n in (8, 12)]
    assert [small["shortlisted"], large["shortlisted"]] == [8, 12]
    assert all(h["doc"] != 9 for h in small["results"])
    assert large["results"][0]["doc"] == 9
    assert large["results"][0]["fusion_rank"] == 10
    assert len(large["results"]) <= 3


def test_relative_threshold_and_minimum_budget(corpus):
    a, b = [advanced.retrieve("天气", corpus, advanced.Options(
        limit=10, candidate_limit=2, relative_floor=r)) for r in (1, 0)]
    assert a["shortlisted"] == 10
    assert len(a["results"]) == 1
    assert len(b["results"]) == 10
    assert b["before_strict"] == 10


@pytest.mark.parametrize("invalid", [dict(candidate_limit=21),dict(candidate_limit=0),
    dict(relative_floor=1.01),dict(relative_floor=-.1)])
def test_invalid(invalid):
    with pytest.raises(ValidationError):
        lab.Experiment(text="天气", **invalid)


def test_replay_cannot_request_private_doc():
    with pytest.raises(lab.HTTPException) as err:
        lab.compare(lab.Experiment(text="天气", corpus="replay", doc=1), None, None, 1)
    assert err.value.status_code == 400
