import json
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "initial.db"))
    from backend import main
    engine = create_engine("sqlite:///" + str(tmp_path / "agents.db"))
    main.meta.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "invite", "")
    monkeypatch.setattr(main.model, "configuration", lambda _: ("", "offline"))
    with TestClient(main.app) as a, TestClient(main.app) as b:
        for index, client in enumerate((a, b)):
            assert client.post("/api/register", json={"username": f"tester{index}",
                                                      "password": "Sample789"}).status_code == 201
        yield main, a, b
    engine.dispose()


JOB = dict(goal="查看温度趋势", csv_text="时间,温度\nprivate_label,20\nb,40", limit=30, knowledge=False)


def test_memory(service):
    main, a, b = service
    path = "/api/memories"
    saved = a.post(path, json=JOB).json()[0]
    assert saved["limit"] == 30 and "private_label" not in str(saved)
    assert a.get(path).json() == [saved]
    assert a.post(path+"/recall", json=JOB).json()[0]["similarity"] == 1
    assert a.post(path+"/recall", json=dict(JOB, csv_text="x,电流\na,1\nb,3")).json() == []
    assert not b.get(path).json() and not b.post(path+"/recall", json=JOB).json()
    url = path+"/"+str(saved["id"])
    assert b.delete(url).status_code == 404
    assert a.delete(url).status_code == 200
    a.post(path, json=JOB)
    with main.engine.begin() as db:
        db.execute(update(main.memories).values(created=int(time.time())-31*86400))
    assert a.get(path).json() == []


def test_spans(service, monkeypatch):
    main, a, b = service
    original = main.workflow.call_tool
    calls = []

    async def flaky(name, **kwargs):
        calls.append(name)
        if len(calls) == 1:
            raise TimeoutError("private_message")
        return await original(name, **kwargs)

    monkeypatch.setattr(main.workflow, "call_tool", flaky)
    result = a.post("/api/agents/run", json=JOB)
    row = a.get("/api/traces").json()[0]
    assert row["status"] == "ok" and row["request_id"] == result.headers["x-request-id"]
    assert row["report_id"] == json.loads(result.text.splitlines()[-1])["id"]
    assert not any(x in str(row) for x in ("private_label", "private_message", JOB["goal"]))
    attempts = [s for s in row["spans"] if s["name"] == "mcp.summarize_series"]
    assert [s["status"] for s in attempts] == ["error", "ok"]
    assert attempts[0]["parent"] == attempts[1]["parent"] == row["spans"][1]["id"]
    assert b.get("/api/traces").json() == []
    path = "/api/traces/"+str(row["id"])
    assert b.delete(path).status_code == 404
    assert a.delete(path).status_code == 200
    assert a.get("/api/traces").json() == []
    assert len(a.get("/api/reports").json()) == 1


def test_terminal_failure(service, monkeypatch):
    main, a, _ = service

    async def fail(*args, **kwargs):
        raise ValueError("invalid")

    monkeypatch.setattr(main.workflow, "call_tool", fail)
    a.post("/api/agents/run", json=JOB)
    assert a.get("/api/reports").json() == []
    row = a.get("/api/traces").json()[0]
    assert row["status"] == "error" and row["spans"][-1]["error"] == "ValueError"
