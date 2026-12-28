"""在同一进程中关闭测试服务和数据库连接，再清理临时目录。"""
import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn


async def run(app):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8766, log_level="warning"))
    task = asyncio.create_task(server.serve())
    try:
        while not server.started:
            if task.done():
                await task
                raise RuntimeError("测试服务启动失败")
            await asyncio.sleep(.05)
        proc = await asyncio.create_subprocess_exec("node", "check.mjs", cwd=Path(__file__).resolve().parent/"frontend")
        if await proc.wait():
            raise RuntimeError("浏览器测试失败")
    finally:
        server.should_exit = True
        await task


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        os.environ.pop("REDIS_URL", None)
        os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(tmp)/"browser.db")
        from backend.main import app, engine, model
        model.configuration = lambda _: ("", "offline")
        try:
            asyncio.run(run(app))
        finally:
            engine.dispose()
