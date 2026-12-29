"""Local and distributed admission control and end-to-end ASGI timing."""
import json
import logging
import math
import secrets
from collections import Counter, deque
from threading import Lock
from time import monotonic

from redis.exceptions import RedisError
from starlette.responses import JSONResponse

AUTH = {"/api/register", "/api/login"}
WORK = {"/api/docs", "/api/search", "/api/lab/search", "/api/chat",
        "/api/stream", "/api/agents/run", "/api/memories", "/api/memories/recall"}
log = logging.getLogger("uvicorn.error")


class Traffic:
    def __init__(self, auth_per_minute=30, max_active=4, clock=monotonic):
        if min(auth_per_minute, max_active) < 1:
            raise ValueError("Traffic limits must be positive")
        self.auth_limit = auth_per_minute
        self.max_active = max_active
        self.clock = clock
        self.lock = Lock()
        self.auth = deque()
        self.active = 0
        self.counts = Counter()
        self.times = deque(maxlen=256)

    def admit(self, group):
        with self.lock:
            if group == "auth":
                now = self.clock()
                while self.auth and now - self.auth[0] >= 60:
                    self.auth.popleft()
                if len(self.auth) >= self.auth_limit:
                    return max(1, math.ceil(60 - (now - self.auth[0])))
                self.auth.append(now)
            elif group == "work":
                if self.active >= self.max_active:
                    return 1
                self.active += 1
            return 0

    def finish(self, group, status, elapsed, retry, completed, admitted=True):
        with self.lock:
            if admitted and group == "work" and not retry:
                self.active -= 1
            self.counts[f"{group}.{status // 100}xx"] += 1
            if retry:
                self.counts["limited"] += 1
            if not completed:
                self.counts["incomplete"] += 1
            if admitted and group == "work" and not retry and completed:
                self.times.append(elapsed)

    def snapshot(self):
        with self.lock:
            ordered = sorted(self.times)
            return dict(active=self.active, counts=dict(self.counts), samples=len(ordered),
                        work_p95_ms=ordered[math.ceil(.95 * len(ordered))-1] if ordered else None)


class TrafficMiddleware:
    def __init__(self, app, traffic, cluster=None):
        self.cluster = cluster
        self.app = app
        self.traffic = traffic

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)
        path = scope["path"].rstrip("/")
        group = "other"
        if scope["method"] == "POST":
            group = "auth" if path in AUTH else "work" if path in WORK else "other"
        rid = secrets.token_hex(12)
        scope.setdefault("state", {})["request_id"] = rid
        started = monotonic()
        status, completed = 500, False

        async def observe(message):
            nonlocal status, completed
            if message["type"] == "http.response.start":
                status = message["status"]
                message.setdefault("headers", []).append((b"x-request-id", rid.encode()))
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                completed = True

        if self.cluster is not None:
            try:
                retry = await self.cluster.admit(group, rid)
            except RedisError:
                self.traffic.finish(group, 503, 0, False, True, admitted=False)
                response = JSONResponse({"detail": "共享限流暂不可用"}, 503,
                                        headers={"Retry-After": "5", "Cache-Control": "no-store"})
                return await response(scope, receive, observe)
            if not retry and group == "work":
                retry = self.traffic.admit(group)
        else:
            retry = self.traffic.admit(group)
        try:
            if retry:
                response = JSONResponse({"detail": "请求繁忙，请稍后重试"}, 429,
                                        headers={"Retry-After": str(retry), "Cache-Control": "no-store"})
                await response(scope, receive, observe)
            else:
                await self.app(scope, receive, observe)
        finally:
            ms = round((monotonic() - started) * 1000, 2)
            self.traffic.finish(group, status, ms, retry, completed)
            log.info(json.dumps(dict(request_id=rid, group=group, status=status,
                                     elapsed_ms=ms, completed=completed, limited=bool(retry))))
