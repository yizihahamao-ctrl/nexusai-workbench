"""Run only against an isolated test database and Redis. Starts two local workers."""
import concurrent.futures
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from contextlib import ExitStack

import httpx

ROOT = Path(__file__).resolve().parents[1]


def check():
    assert os.environ.get("NEXUS_DISPOSABLE_TEST") == "1"
    assert "@127.0.0.1:" in os.environ["DATABASE_URL"]
    assert os.environ["REDIS_URL"].startswith("redis://127.0.0.1:")
    code, token = secrets.token_hex(18), secrets.token_hex(24)
    env = dict(os.environ, SESSION_SECRET=secrets.token_hex(32), METRICS_TOKEN=token,
               REGISTRATION_CODE=code, PUBLIC_HOST="test.example", AUTH_PER_MINUTE="4",
               CLUSTER_REDIS_URL=os.environ["REDIS_URL"], WORK_PER_MINUTE="2",
               DEEPSEEK_USER="", DEEPSEEK_API_KEY="")
    urls = ["http://127.0.0.1:18091/api/", "http://127.0.0.1:18092/api/"]
    a, b = urls
    with ExitStack() as stack:
        procs = []
        for u in urls:
            port = u.split(":")[-1].split("/")[0]
            proc = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "backend.main:app",
                                     "--port", port, "--host", "127.0.0.1", "--log-level", "warning"],
                                    env=env, cwd=ROOT)
            stack.callback(proc.wait, 10)
            stack.callback(proc.terminate)
            procs.append(proc)
        client = stack.enter_context(httpx.Client(timeout=60, trust_env=False,
                                     headers={"Host": "test.example", "Origin": "https://test.example"}))
        for u, proc in zip(urls, procs):
            for _ in range(160):
                assert proc.poll() is None
                try:
                    if client.get(u+"health").status_code == 200:
                        break
                except httpx.ConnectError:
                    pass
                time.sleep(.25)
            else:
                raise RuntimeError("worker did not start")
        creds = {"username": "test"+secrets.token_hex(4), "password": "Test"+secrets.token_hex(12)+"2"}
        assert client.post(a+"register", json=creds).status_code == 403
        registered = client.post(b+"register", json=dict(creds, invite=code))
        assert registered.status_code == 201 and "secure" in registered.headers["set-cookie"].lower()
        # Loopback test uses HTTP. Explicitly relay the Secure cookie between local workers.
        client.headers["Cookie"] = registered.headers["set-cookie"].split(";")[0]
        assert client.get(a+"state").json()["user"]["username"] == creds["username"]
        assert client.get(b+"metrics").status_code == 404
        auth = {"Authorization": "Bearer " + token}
        info = client.get(a+"metrics", headers=auth).json()
        assert info["instances"] == 2 and len(info["workers"]) == 2
        sys.path.insert(0, str(ROOT))
        from deploy.monitor import report
        assert "Workers 2" in report(info)
        doc = client.get(a+"state").json()["docs"][0]["id"]

        def search(u):
            res = client.post(u+"search", json={"text": "文档", "doc": doc})
            assert res.status_code == 200, res.status_code
            return res.json()

        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            left, right = pool.map(search, urls)
        assert left == right
        assert client.post(b+"search", json={"text": "文档"}).status_code == 429
        assert client.post(a+"logout").status_code == 200
        assert client.get(b+"state").status_code == 401
        for u in urls:
            assert client.post(u+"login", json=creds).status_code == 200
        assert client.post(a+"login", json=creds).status_code == 429
        print("PASS: 2 workers, invitation, shared session and revocation, concurrent indexing, "
              "shared auth/work windows and protected monitoring", flush=True)


if __name__ == "__main__":
    check()
