from tempfile import TemporaryDirectory
from pathlib import Path
from fastapi.testclient import TestClient

def test_workspace(monkeypatch):
    with TemporaryDirectory() as folder:
        monkeypatch.delenv("REDIS_URL", raising=False)
        monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(Path(folder)/"test.db"))
        from backend import retrieval
        monkeypatch.setattr(retrieval, "shared", None)
        from backend.main import app, engine, model, workflow
        monkeypatch.setattr(model, "configuration", lambda _: ("", "offline"))
        client = TestClient(app)
        assert client.get("/api/health").json() == {"status":"ok","database":"sqlite","cache":"local"}
        credentials = {"username":"test_a","password":"Abcd1234"}
        for invalid in ("abc1234", "12345678", "abcdefgh", "1234567!", "abcDEF!?", "a"*128+"1"):
            assert client.post("/api/register",json=dict(credentials,password=invalid)).status_code == 400
        assert client.get("/api/state").status_code == 401
        lab = "/api/lab/search"
        assert client.post(lab,json={"text":"离线"}).status_code == 401
        assert client.post("/api/register",json=credentials).status_code == 201
        assert client.post("/api/register",json=credentials).status_code == 409
        def state():
            return client.get("/api/state").json()
        assert len(state()["docs"]) == 3
        assert client.post("/api/docs",files={"file":("bad.exe",b"x")}).status_code == 400
        d = client.post("/api/docs",files={"file":("notes.txt","月度目标是六次回访".encode())}).json()["id"]
        assert "六次" in client.get(f"/api/docs/{d}").json()["content"]
        c = client.post("/api/chat",json={"text":"月度目标","doc":d}).json()["id"]
        client.post("/api/chat",json={"text":"温度告警","doc":d,"chat":c})
        found = client.post("/api/search",json={"text":"月度目标","doc":d})
        assert found.json()[0]["doc"] == d
        assert client.post("/api/search", json={"text":"月度目标","doc":d}).json() == found.json()
        assert client.post("/api/search", json={"text":" "}).status_code == 400
        benchmark = client.get("/api/benchmark").json()
        assert benchmark["quality"]
        if "validation" in benchmark:
            assert {s["name"] for s in benchmark["validation"]["sets"]} == {"dev","holdout"}
        experiment = dict(text="月度目标", corpus="mine", doc=d, strict=True)
        before = state()
        comparison = client.post(lab,json=experiment).json()
        assert comparison["baseline"][0]["doc"] == comparison["results"][0]["doc"] == d
        assert comparison["candidates"][0]["body"] == "月度目标是六次回访"
        assert state() == before
        assert client.post(lab,json=dict(experiment,corpus="demo")).status_code == 400
        assert client.post(lab,json=dict(experiment,text=" ")).status_code == 400
        assert client.post(lab,json=dict(experiment,chunk_size=100)).status_code == 422
        assert client.post(lab,json=dict(experiment,limit=11)).status_code == 422
        first,second = state()["chats"][0]["messages"]
        assert "六次" in first["answer"] and "没有匹配" in second["answer"]
        assert first["sources"][0]["doc"] == d and not second["sources"]
        other = TestClient(app)
        assert other.post("/api/register", json=dict(credentials,username="test_b")).status_code == 201
        data = other.get("/api/state").json()
        assert len(data["docs"]) == 3 and not data["chats"]
        assert other.post("/api/search",json={"text":"月度目标","doc":d}).status_code == 404
        assert other.post(lab,json=experiment).status_code == 404
        assert "六次" not in other.post(lab,json=dict(experiment,doc=None)).text
        assert other.get(f"/api/docs/{d}").status_code == 404
        assert other.post("/api/chat",json={"text":"月度目标","doc":d}).status_code == 404
        assert other.post("/api/chat",json={"text":"hello","chat":c}).status_code == 404
        assert other.delete(f"/api/docs/{d}").status_code == 404
        assert other.delete(f"/api/chats/{c}").status_code == 404
        assert "六次" not in other.get("/api/state").text
        assert other.post("/api/chat",json={"text":"月度目标"}).is_success
        assert "六次" not in other.get("/api/state").text
        assert len(state()["chats"][0]["messages"]) == 2
        assert client.delete(f"/api/chats/{c}").is_success
        assert client.delete(f"/api/docs/{d}").is_success
        assert client.post("/api/search",json={"text":"月度目标","doc":d}).status_code == 404
        assert not state()["chats"] and len(state()["docs"])==3
        import httpx
        import json
        monkeypatch.setattr(model, "configuration", lambda username: ("dummy" if username == "test_a" else "", "test-model"))
        payload = {"text":"示例问题", "mode":"deepseek"}
        assert other.post("/api/stream",json=payload).status_code == 403
        requests = []
        reply = "**中文**"
        complete = True
        def fake(request):
            requests.append(json.loads(request.content))
            body = 'data: ' + json.dumps({"choices":[{"delta":{"content":reply}}]}) + '\n\n'
            if complete:
                body += 'data: {"choices":[],"usage":{"prompt_tokens":5,"completion_tokens":2,"total_tokens":7}}\n\ndata: [DONE]\n\n'
            return httpx.Response(200, text=body)
        original = model.stream
        monkeypatch.setattr(model, "stream", lambda *args: original(*args, transport=httpx.MockTransport(fake)))
        assert "**中文**" in client.post("/api/stream",json=payload).text
        chat = state()["chats"][0]
        assert chat["messages"][0]["usage"]["total_tokens"] == 7
        payload["chat"] = chat["id"]
        assert other.post("/api/stream",json=dict(payload, mode="demo")).status_code == 404
        client.post("/api/stream",json=payload)
        assert requests[1]["messages"][-2] == {"role":"assistant","content":"**中文**"}
        complete = False
        assert "error" in client.post("/api/stream",json=payload).text
        complete = True
        assert len(state()["chats"][0]["messages"]) == 2
        assert len(model.context(chat["messages"]*10 + [{"answer":"private"}], "test")) == 14
        requests.clear()
        pv = next(x["id"] for x in state()["docs"] if "AgentPV" in x["name"])
        rag = dict(text="温度告警", doc=pv, mode="rag")
        assert client.post("/api/stream",json=dict(rag,doc=data["docs"][0]["id"])).status_code == 404
        assert client.post("/api/stream",json=dict(rag,text="番茄牛肉怎么煮")).status_code == 422
        assert not requests
        assert "**中文**" in client.post("/api/stream",json=rag).text
        assert "温度曲线" in requests[0]["messages"][-1]["content"]
        assert state()["chats"][0]["messages"][0]["sources"][0]["doc"] == pv
        assert "未标注" in state()["chats"][0]["messages"][0]["citation_warning"]
        for reply, warning in [("参考 [1] [99]", True), ("参考 [1]", False)]:
            requests.clear()
            assert client.post("/api/stream",json=rag).is_success
            message = state()["chats"][0]["messages"][0]
            assert message["answer"] == reply
            assert ("citation_warning" in message) == warning
        reply = "**中文**"
        from backend.retrieval import split
        pieces = list(split("甲"*400+"\f第二页\f"))
        assert [p[0] for p in pieces] == [1,1,2]
        assert len(pieces[1][1]) == 120
        job = dict(goal="温度告警", csv_text="时刻,温度\n上午,60\n下午,64", limit=60)
        run = "/api/agents/run"
        assert client.post(run,json=dict(job,csv_text="t,v\na,NaN\nb,3")).status_code == 400
        assert other.post(run,json=dict(job,cloud=True)).status_code == 403
        events = [json.loads(line) for line in client.post(run,json=job).iter_lines()]
        assert [e["step"] for e in events[:-1]] == ["plan","analyze","check","retrieve","write"]
        assert events[1]["stats"]["mean"] == 62
        assert events[2]["alerts"]["labels"] == ["下午"]
        assert events[3]["sources"][0]["doc"] == pv
        assert events[4]["verification"]["status"] == "local"
        url = f"/api/reports/{events[-1]['id']}"
        assert other.get("/api/reports").json() == []
        assert other.get(url).status_code == other.delete(url).status_code == 404
        assert client.get(url).json() == events[:-1]
        assert client.delete(url).is_success and client.get(url).status_code == 404
        requests.clear()
        short = client.post(run,json=dict(job,knowledge=False,limit=None,cloud=True))
        events = [json.loads(line) for line in short.iter_lines()]
        assert [e["step"] for e in events[:-1]] == ["plan","analyze","write"]
        assert len(requests) == 2 and "模型解读" in events[2]["report"]
        assert events[2]["verification"]["status"] == "warning"
        assert "**中文**" not in events[2]["report"]
        assert "csv_text" not in str(requests)
        requests.clear()
        replies = iter(["温度告警", "检查峰值", "本次{峰值}，{超限}，建议记录温度曲线 [1]。"])
        def scripted(request):
            nonlocal reply
            reply = next(replies)
            return fake(request)
        monkeypatch.setattr(model, "stream", lambda *a: original(*a, transport=httpx.MockTransport(scripted)))
        response = client.post(run,json=dict(job,cloud=True))
        events = [json.loads(line) for line in response.iter_lines()]
        editor = json.loads(requests[-1]["messages"][-1]["content"])
        assert editor["alerts"]["count"] == 1 and editor["sources"][0]["编号"] == 1
        assert "温度曲线" in editor["sources"][0]["原文"]
        written = events[-2]
        assert written["verification"]["status"] == "checked"
        assert "本次峰值为 64，严格大于 60 的记录有 1 条" in written["report"]
        assert client.get(f"/api/reports/{events[-1]['id']}").json()[-1] == written
        saved = client.get("/api/reports").json()
        async def unavailable(name, **kwargs):
            raise workflow.ToolFailure(name, 2, "工具响应超时或连接中断")
        with monkeypatch.context() as patch:
            patch.setattr(workflow, "run_tool", unavailable)
            failed = [json.loads(line) for line in client.post(run,json=job).iter_lines()]
        assert "未保存报告" in failed[-1]["error"] and failed[-1]["attempts"] == 2
        assert client.get("/api/reports").json() == saved
        token = client.cookies.get("nexus_session")
        assert client.post("/api/logout").is_success
        assert client.get("/api/state").status_code == 401
        assert client.get("/api/state",headers={"Cookie":"nexus_session="+token}).status_code == 401
        assert client.post("/api/login",json=dict(credentials,password="incorrect")).status_code == 401
        assert client.post("/api/login",json=credentials).is_success
        assert state()["user"]["username"] == "test_a"
        engine.dispose()
