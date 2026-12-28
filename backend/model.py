import asyncio
import json
import os
from pathlib import Path

import httpx
from dotenv import dotenv_values


def configuration(username):
    env = dotenv_values(Path(__file__).resolve().parents[1] / ".env", encoding="utf-8-sig", interpolate=False)

    def setting(key):
        return (os.getenv(key) or env.get(key) or "").strip()

    enabled = setting("DEEPSEEK_USER").lower() == username
    return (setting("DEEPSEEK_API_KEY") if enabled else "", setting("DEEPSEEK_MODEL") or "deepseek-flash")


def context(history, text):
    # 只传同一对话中的模型问答，不带本地摘录、演示内容或上传文档。
    messages = [{"role": "system", "content": "你是 NexusAI 助手。用清晰的 Markdown 回答。你无法访问本地文档。"}]
    for item in [m for m in history if m.get("mode") == "deepseek"][-6:]:
        messages.extend([{"role": "user", "content": item["question"]},
                         {"role": "assistant", "content": item["answer"][:6000]}])
    messages.append({"role": "user", "content": text})
    return messages


async def stream(key, model, messages, transport=None):
    if not key:
        for piece in ["### 离线演示\n\n", "这是预设的流式回复，**没有调用模型**。\n\n",
                      "- 支持多段文字和列表\n", "- 支持代码块\n\n", "```python\n", 'print("NexusAI")\n', "```"]:
            await asyncio.sleep(.16)
            yield {"delta": piece}
        return
    body = {"model": model, "messages": messages, "stream": True,
            "stream_options": {"include_usage": True}, "thinking": {"type": "disabled"}, "max_tokens": 4096}
    async with httpx.AsyncClient(transport=transport, timeout=90) as client:
        async with client.stream("POST", "https://api.deepseek.com/chat/completions",
                                 headers={"Authorization": "Bearer " + key}, json=body) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                value = line[5:].strip()
                if value == "[DONE]":
                    return
                data = json.loads(value)
                if "error" in data:
                    raise ValueError()
                for choice in data.get("choices", []):
                    if choice.get("finish_reason") not in (None, "stop"):
                        raise ValueError()
                    text = choice.get("delta", {}).get("content")
                    if text:
                        yield {"delta": text}
                usage = data.get("usage")
                if usage:
                    yield {"usage": {k: int(usage[k]) for k in ("prompt_tokens", "completion_tokens", "total_tokens")}}
    raise ValueError("incomplete stream")
