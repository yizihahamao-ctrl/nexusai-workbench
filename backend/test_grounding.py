import pytest

from backend.grounding import fact_slots, fill_summary


def test_valid_summary_uses_the_current_limit():
    stats = dict(count=3, mean=63, low=62, high=64, delta=2)
    for limit, count in [(60, 3), (63, 1)]:
        facts = fact_slots(stats, dict(limit=limit, count=count))
        result, check = fill_summary("本次{峰值}，{超限}，请核对记录 [1]。", facts, 1)
        assert check == {"status":"checked", "warnings":[]}
        assert f"本次峰值为 64，严格大于 {limit} 的记录有 {count} 条" in result


@pytest.mark.parametrize("text,n", [
    ("{均值}，参考 [2]", 1),
    ("{均值}，参考 [0]", 1),
    ("{均值}，参考 [1]", 0),
    ("{均值}，另有 99 条超限 [1]", 1),
    ("{均值}，另有 ９９ 条超限 [1]", 1),
    ("{均值}，{不存在} [1]", 1),
    ("{均值}", 1),
    ("仅根据资料 [1]。", 1),
])
def test_invalid_summary_is_not_saved(text, n):
    result, check = fill_summary(text, {"{均值}":"均值为 23"}, n)
    assert not result and check["status"] == "warning" and check["warnings"]
