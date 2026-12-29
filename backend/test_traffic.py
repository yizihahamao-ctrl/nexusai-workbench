import asyncio
import logging

from fastapi.testclient import TestClient
from starlette.responses import PlainTextResponse
from backend.traffic import Traffic, TrafficMiddleware


def test_window_and_privacy(caplog):
    now = [0]
    gate = Traffic(1, 1, lambda: now[0])
    app = TrafficMiddleware(PlainTextResponse("ok"), gate)
    client = TestClient(app)
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        first = client.post("/api/login?private-value", content="private-value")
        now[0] = 59.5
        busy = client.post("/api/register")
        assert busy.status_code == 429 and busy.headers["retry-after"] == "1"
        assert busy.headers["x-request-id"] != first.headers["x-request-id"]
        now[0] = 60
        assert client.post("/api/login").status_code == 200
    assert all("private-value" not in r.message for r in caplog.records if r.name == "uvicorn.error")


def test_stream_overload_cancel_and_recovery():
    async def run():
        gate = Traffic(max_active=1)
        waiting = asyncio.Event()
        scope = dict(type="http", path="/api/stream", method="POST")
        messages = []

        async def send(message):
            messages.append(message)

        async def stream(scope, receive, send):
            await send(dict(type="http.response.start", status=200, headers=[]))
            await send(dict(type="http.response.body", body=b"one", more_body=True))
            waiting.set()
            await asyncio.Event().wait()

        app = TrafficMiddleware(stream, gate)
        task = asyncio.create_task(app(scope, None, send))
        await asyncio.wait_for(waiting.wait(), 2)
        await app(scope, None, send)
        assert messages[2]["status"] == 429 and gate.snapshot()["active"] == 1
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert gate.snapshot()["active"] == 0
        assert gate.snapshot()["counts"]["incomplete"] == 1
        await TrafficMiddleware(PlainTextResponse("ok"), gate)(scope, None, send)
        assert gate.snapshot()["samples"] == 1
    asyncio.run(run())


def test_metrics_access(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "metrics.db"))
    from backend.main import app
    with TestClient(app) as client:
        monkeypatch.delenv("METRICS_TOKEN", raising=False)
        assert client.get("/api/metrics").status_code == 404
        monkeypatch.setenv("METRICS_TOKEN", "test-only")
        assert client.get("/api/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 404
        response = client.get("/api/metrics", headers={"Authorization": "Bearer test-only"})
        assert response.status_code == 200 and "work_p95_ms" in response.json()
