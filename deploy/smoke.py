"""仅针对临时部署环境，创建独立测试账号。"""
import http.cookiejar
import json
import os
import secrets
import urllib.request


def check(port=8080):
    base = "http://127.0.0.1:" + str(port)
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                         urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(base + path, data, headers={"Content-Type":"application/json","Origin":base})
        with client.open(req, timeout=60) as response:
            return response.read().decode()

    assert "NexusAI" in request("/")
    health = json.loads(request("/api/health"))
    assert health == {"database":"postgresql","cache":"redis","status":"ok"}, health
    request("/api/register", {"username":"ci_" + secrets.token_hex(6), "password":"A1"+secrets.token_urlsafe()})
    assert len(json.loads(request("/api/state"))["docs"]) == 3
    data = json.loads(request("/api/search", {"text":"温度告警"}))
    assert "温度曲线" in data[0]["body"]
    assert '"id"' in request("/api/stream", {"mode":"demo","text":"hello"})
    events = request("/api/agents/run", {"goal":"测试", "csv_text":"t,v\na,5\nb,7","knowledge":False})
    assert json.loads(events.splitlines()[-1])["id"]
    assert json.loads(request("/api/benchmark"))["quality"]
    request("/api/logout", {})
    print("NGINX, PostgreSQL, Redis, search, stream and workflow passed")


if __name__ == "__main__":
    check(int(os.getenv("NEXUS_PORT", "8080")))
