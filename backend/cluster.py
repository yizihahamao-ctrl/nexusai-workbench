"""Shared minute budgets and short-lived per-worker snapshots."""
import asyncio
import json
import os
import secrets
from contextlib import suppress

from redis.asyncio import Redis
from redis.exceptions import RedisError
from redis.retry import Retry
from redis.backoff import NoBackoff


# Redis time avoids disagreement between worker clocks. One script per admission.
WINDOW = """
local t = redis.call('TIME')
local now = t[1]*1000 + math.floor(t[2]/1000)
local k = KEYS[1]
redis.call('ZREMRANGEBYSCORE', k, '-inf', now-60000)
if redis.call('ZCARD', k) >= tonumber(ARGV[1]) then
    local first = redis.call('ZRANGE', k, 0, 0, 'WITHSCORES')
    return math.max(1, math.ceil((first[2]+60000-now)/1000))
end
redis.call('ZADD', k, now, ARGV[2])
redis.call('PEXPIRE', k, 61000)
return 0
"""


class Cluster:
    def __init__(self, url, auth_limit, work_limit):
        if min(auth_limit, work_limit) <= 0:
            raise ValueError("Cluster limits must be positive")
        self.redis = Redis.from_url(url, decode_responses=True, socket_timeout=1,
                                    socket_connect_timeout=1, retry=Retry(NoBackoff(), 0))
        self.limits = {"auth": auth_limit, "work": work_limit}
        self.worker = secrets.token_hex(8)
        self.prefix = "nexus:cluster:v1:"
        self.key = self.prefix + "worker:" + self.worker

    async def admit(self, group, rid):
        if group not in self.limits:
            return 0
        return await self.redis.eval(WINDOW, 1, self.prefix + group, self.limits[group], rid)

    async def publish(self, traffic):
        await self.redis.set(self.key, json.dumps(traffic.snapshot()), ex=20)

    async def heartbeat(self, traffic):
        while True:
            with suppress(RedisError):
                await self.publish(traffic)
            await asyncio.sleep(5)

    async def snapshot(self, traffic):
        await self.publish(traffic)
        keys = {key async for key in self.redis.scan_iter(match=self.prefix + "worker:*")}
        workers = {}
        if keys:
            names = sorted(keys)
            for key, value in zip(names, await self.redis.mget(names)):
                if value:
                    workers[key.split(":")[-1]] = json.loads(value)
        return dict(worker=self.worker, workers=workers, instances=len(workers),
                    active=sum(w["active"] for w in workers.values()),
                    limits_per_minute=self.limits)

    async def close(self):
        with suppress(RedisError):
            await self.redis.delete(self.key)
        await self.redis.aclose()


def build_cluster(traffic):
    url = os.getenv("CLUSTER_REDIS_URL")
    if url:
        return Cluster(url, traffic.auth_limit, int(os.getenv("WORK_PER_MINUTE", "120")))
