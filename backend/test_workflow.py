import asyncio

import pytest

from backend import workflow as wf
from backend.analysis_tools import analyze_changes, summarize_series

SAMPLE = "时间,温度\nA,10\nB,5\nC,10\nD,12"


def test_planner_and_first_tie():
    assert analyze_changes(SAMPLE) == dict(start="A", end="B", first=10, last=5, delta=-5, absolute=5)
    job = wf.Job(goal="分析最大变化", csv_text=SAMPLE, knowledge=False)
    assert wf.plan_steps(job)[0] == ["plan", "analyze", "changes", "write"]
    job.goal = "分析趋势，不用计算相邻变化"
    assert wf.plan_steps(job)[0] == ["plan", "analyze", "write"]


def test_transient_error_then_success(monkeypatch):
    calls = []
    async def tool(name, **args):
        calls.append(name)
        if len(calls) == 1:
            raise ExceptionGroup("transport", [ConnectionError()])
        return analyze_changes(**args)
    monkeypatch.setattr(wf, "call_tool", tool)
    result, attempts = asyncio.run(wf.run_tool("analyze_changes", csv_text=SAMPLE))
    assert result["delta"] == -5 and attempts == len(calls) == 2


def test_optional_failures_keep_stats(monkeypatch):
    calls = []
    async def tool(name, **args):
        calls.append(name)
        if name == "summarize_series":
            return summarize_series(**args)
        if name == "analyze_changes":
            raise ValueError("internal detail")
        raise TimeoutError("internal detail")
    monkeypatch.setattr(wf, "call_tool", tool)
    job = wf.Job(goal="核对相邻变化", csv_text=SAMPLE, limit=7, knowledge=False)
    async def execute():
        return [row async for row in wf.execute(job, None)]
    events = asyncio.run(execute())
    assert [e["step"] for e in events] == events[0]["plan_steps"]
    assert calls == ["summarize_series", "analyze_changes", "check_limit", "check_limit"]
    assert events[2]["attempts"] == 1 and events[3]["attempts"] == 2
    assert events[-1]["status"] == "warning"
    assert "共 4 条记录" in events[-1]["report"] and "部分分析未完成" in events[-1]["report"]
    assert "internal detail" not in str(events)


def test_malformed_stats_are_not_retried(monkeypatch):
    async def malformed(*args, **kwargs):
        return {"low": 3}
    monkeypatch.setattr(wf, "call_tool", malformed)
    with pytest.raises(wf.ToolFailure) as err:
        asyncio.run(wf.run_tool("summarize_series", csv_text=SAMPLE))
    assert err.value.attempts == 1


def test_timeout_is_bounded(monkeypatch):
    async def hanging(*args, **kwargs):
        await asyncio.sleep(10)
    monkeypatch.setattr(wf, "TOOL_TIMEOUT", .01)
    monkeypatch.setattr(wf, "call_tool", hanging)
    with pytest.raises(wf.ToolFailure) as err:
        asyncio.run(wf.run_tool("summarize_series", csv_text=SAMPLE))
    assert err.value.attempts == 2


def test_task_cancellation_never_retries(monkeypatch):
    async def cancelled(*args, **kwargs):
        raise asyncio.CancelledError
    monkeypatch.setattr(wf, "call_tool", cancelled)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(wf.run_tool("check_limit", csv_text=SAMPLE, limit=4))
