"""在临时 SQLite 与私有回环服务上运行 python -m backend.benchmark。"""
import asyncio
import json
import logging
import math
import os
import platform
import secrets
import socket
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import uvicorn

# 每篇合成文档有两个单一目标问题。测试集固定，禁止从用户数据库采样。
DATA = [
    ("温度告警", "光伏逆变器温度超过限制时记录设备编号、采样时刻和温度曲线。", "温度曲线在哪记录", "机器过热时留下什么信息"),
    ("电池巡检", "储能电池每周检查端子松动、外壳鼓包和模组电压差。", "模组电压差检查", "蓄电池多久查看一次外观"),
    ("组件清洁", "光伏组件表面积灰影响发电量，清洁记录应附前后照片。", "组件积灰怎么记录", "太阳能板除尘需要留什么证明"),
    ("断网补传", "网关离线期间缓存测点数据，网络恢复后按时间戳补传。", "网关离线缓存", "断网期间采集的读数会丢失吗"),
    ("告警派单", "告警中心按设备所在区域为值班人员创建维修工单。", "维修工单如何创建", "故障通知发给哪个人"),
    ("工单关闭", "维修工单完成后，由主管复核维修结果并签字关闭。", "谁复核维修结果", "设备修好后如何结案"),
    ("月度统计", "月报列出各站点的累计发电量、上网电量和设备利用率。", "月报统计哪些指标", "每月产电总数去哪里看"),
    ("用电结算", "按峰谷分时电价计算账单，财务每月汇总费用。", "峰谷分时电价", "不同时段的电费怎么核算"),
    ("上传限制", "知识库可上传文字版 PDF、Markdown 和 TXT，单个文件限制为五兆。", "上传 PDF 限制", "能导入哪些格式的资料"),
    ("报告归档", "分析任务完成后可从历史报告中下载 Markdown 文件。", "历史报告怎么下载", "上次的数据分析结果怎么导出"),
    ("会话过期", "登录会话八小时后过期，服务重启时需要重新登录。", "登录会话有效期", "重启后为什么要再次输入密码"),
    ("账号注册", "创建账号需填写用户名并两次输入相同密码，密码至少十个字符。", "注册密码至少几个字符", "新用户怎么开通账户"),
    ("资料隔离", "用户只能查看和删除个人知识库中的文档，无权读取其他账号资料。", "文档查看权限", "同事能看到我保存的文件吗"),
    ("聊天留存", "删除知识库原文后，对话中的历史摘录仍会保留，需单独删除聊天记录。", "历史摘录会保留吗", "为什么删了文件还能看到之前的引用"),
    ("向量检索", "检索系统合并 BM25 关键词与稠密向量的候选片段，用余弦相似度辅助排序。", "BM25 和向量如何融合", "搜索能理解换一种说法的问题吗"),
    ("离线演示", "未配置模型密钥时可以离线播放预设回答，不产生模型调用费用。", "预设回答会计费吗", "没有 API Key 可以体验什么"),
]
NEGATIVE = ["番茄牛肉怎么炖", "长颈鹿吃什么", "火星的直径", "杭州周末下雨吗", "足球比赛几个人", "钢琴怎么调音"]


def quality(parts, rank):
    rows = []
    for strategy in ("bm25", "vector", "hybrid", "advanced"):
        cases = []
        for i, (title, _, *questions) in enumerate(DATA):
            for q in questions:
                hits = rank(q, parts, strategy=strategy, limit=5)
                names = [x["name"] for x in hits]
                cases.append(dict(question=q, expected=title, results=names,
                                  rank=names.index(title)+1 if title in names else None))
        rejected = [q for q in NEGATIVE if not rank(q, parts, strategy=strategy, limit=5)]
        n = len(cases)
        rows.append(dict(strategy=strategy, cases=cases, rejected=rejected,
                         top1=sum(x["rank"] == 1 for x in cases)/n,
                         recall=sum(bool(x["rank"]) for x in cases)/n,
                         mrr=sum(1/x["rank"] for x in cases if x["rank"])/n))
    return rows


async def measure(client, main, concurrency, cache, expected):
    main.app.state.cache_enabled = cache
    memo = main.retrieval.query_vector
    memo.cache_clear()
    main.retrieval.chunk_counts.cache_clear()
    main.advanced.batch_cache.clear()
    # 同一组 16 个问题循环 6 遍。预热只加载索引和模型，不计入时间。
    queries = [d[2] for d in DATA]
    times = [0.] * (len(queries)*6)
    failures = []
    async def worker(worker_id):
        for i in range(worker_id, len(queries)*6, concurrency):
            q = queries[i % len(queries)]
            start = time.perf_counter()
            try:
                response = await client.post("/api/search", json={"text":q})
                ok = response.status_code == 200 and response.json() == expected[q]
            except (httpx.HTTPError, ValueError):
                ok = False
            times[i] = (time.perf_counter()-start)*1000
            if not ok:
                failures.append(i)
    start = time.perf_counter()
    await asyncio.gather(*(worker(i) for i in range(concurrency)))
    elapsed = time.perf_counter()-start
    reranking = main.advanced.batch_cache.info()
    times = [round(t, 3) for t in times]
    n = len(times)
    return dict(concurrency=concurrency, cache=cache, requests=n, errors=len(failures),
                qps=round((n-len(failures))/elapsed, 2), seconds=round(elapsed, 4),
                p50=round(sorted(times)[math.ceil(n*.5)-1], 2), p95=round(sorted(times)[math.ceil(n*.95)-1], 2),
                hits=memo.cache_info().hits, lookups=memo.cache_info().hits + memo.cache_info().misses,
                rerank_hits=reranking["hits"], rerank_calls=reranking["misses"], latency_ms=times)


async def run_cases(main, client, transport_name):
    from sqlalchemy import insert, delete, select
    res = await client.post("/api/register", json=dict(username="benchmark", password="A1"+secrets.token_urlsafe()))
    res.raise_for_status()
    with main.engine.connect() as db:
        uid = db.scalar(select(main.users.c.id).where(main.users.c.username=="benchmark"))
    with main.engine.begin() as db:
        db.execute(delete(main.docs).where(main.docs.c.owner == uid))
        db.execute(insert(main.docs), [dict(owner=uid, name=t, content=b) for t,b,*_ in DATA])
    parts = main.retrieval.indexed(main.engine, main.chunks, main.docs, uid, None)
    scores = main.retrieval.rank
    expected = {}
    for _, _, question, _ in DATA:
        trace = main.advanced.retrieve(question, parts, cached=False, prune=False)
        if trace["warning"]:
            raise RuntimeError(trace["warning"])
        expected[question] = trace["results"]
    (await client.post("/api/search", json={"text":DATA[0][2]})).raise_for_status()
    perf = []
    for c in (1,4,8):
        groups = {False:[], True:[]}
        for order in [(False,True),(True,False),(False,True),(True,False)]:
            for cached in order:
                groups[cached].append(await measure(client, main, c, cached, expected))
        for cached, runs in groups.items():
            total = {k:sum(r[k] for r in runs) for k in ("requests","seconds","errors","hits","lookups","rerank_hits","rerank_calls")}
            latencies = sorted(t for r in runs for t in r["latency_ms"])
            first = sorted(t for r in runs for t in r["latency_ms"][:len(DATA)])
            repeated = sorted(t for r in runs for t in r["latency_ms"][len(DATA):])
            n = total["requests"]
            perf.append(dict(concurrency=c, cache=cached, **total,
                qps=round((n-total["errors"])/total["seconds"],2),
                p50=round(latencies[math.ceil(.50*n)-1],2), p95=round(latencies[math.ceil(.95*n)-1],2),
                first_p95=round(first[math.ceil(.95*len(first))-1],2),
                repeat_p95=round(repeated[math.ceil(.95*len(repeated))-1],2),
                runs=runs))
        print(f"concurrency {c} complete", flush=True)
    return dict(transport=transport_name, timestamp=datetime.now(timezone.utc).isoformat(), documents=len(DATA),
                negatives=NEGATIVE, quality=quality(parts, scores), perf=perf, performance_strategy="advanced",
                python=platform.python_version(), system=platform.system(), cpu_count=os.cpu_count())


async def benchmark(main, in_process=False):
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if in_process:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://testserver", trust_env=False) as client:
            return await run_cases(main, client, "asgi")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(main.app, log_level="error", access_log=False))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("服务启动失败")
                await asyncio.sleep(.02)
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=30) as client:
                return await run_cases(main, client, "uvicorn")
        finally:
            server.should_exit = True
            await task


def run(in_process=False):
    with tempfile.TemporaryDirectory() as folder:
        os.environ.pop("REDIS_URL", None)
        os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(folder)/"benchmark.db")
        from backend import main, advanced
        if Path(main.engine.url.database).resolve() != Path(folder).resolve()/"benchmark.db":
            raise RuntimeError("请在独立进程运行评测")
        try:
            advanced.cross_encoder()
            report = asyncio.run(benchmark(main, in_process))
            if any(p["errors"] for p in report["perf"]):
                raise RuntimeError("接口或结果一致性检查失败，保留旧快照")
        finally:
            main.engine.dispose()
    dest = Path(__file__).resolve().parents[1]/"benchmarks"
    dest.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest, delete=False, mode="w", encoding="utf-8") as f:
        json.dump(report,f,ensure_ascii=False,indent=2)
    Path(f.name).replace(dest/"api-v3.json")
    for row in report["quality"]:
        print(row["strategy"],row["top1"],row["recall"],row["mrr"],len(row["rejected"]))
    for row in report["perf"]:
        print({k:v for k,v in row.items() if k != "runs"})


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--in-process", action="store_true", help="使用进程内 ASGI 传输，不监听端口")
    run(parser.parse_args().in_process)
