"""大模型接入层：本地 Ollama 优先，其次 OpenAI 兼容在线接口，都没有时走内置演示引擎。

配置通过环境变量覆盖，不需要改代码：

| 变量 | 作用 |
| --- | --- |
| `PLATFORM_LLM_PROVIDER` | `auto`（默认）/ `ollama` / `openai` / `mock` |
| `PLATFORM_OLLAMA_HOST` | 默认 `http://127.0.0.1:11434` |
| `PLATFORM_OLLAMA_MODEL` | 默认 `qwen2.5:7b` |
| `PLATFORM_OPENAI_BASE` | 形如 `https://dashscope.aliyuncs.com/compatible-mode/v1` |
| `PLATFORM_OPENAI_KEY` | 在线接口密钥 |
| `PLATFORM_OPENAI_MODEL` | 在线模型名，如 `qwen-plus` |

`mock` 保证没有显卡、没有外网时课堂演示仍然可用，回复会明确标注为演示数据。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass

OLLAMA_HOST = os.getenv("PLATFORM_OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("PLATFORM_OLLAMA_MODEL", "qwen2.5:7b")
OPENAI_BASE = os.getenv("PLATFORM_OPENAI_BASE", "").rstrip("/")
OPENAI_KEY = os.getenv("PLATFORM_OPENAI_KEY", "")
OPENAI_MODEL = os.getenv("PLATFORM_OPENAI_MODEL", "qwen-plus")
PROVIDER = os.getenv("PLATFORM_LLM_PROVIDER", "auto").lower()

TIMEOUT = float(os.getenv("PLATFORM_LLM_TIMEOUT", "60"))

TEXT_MODEL = "text-chat"
REASON_MODEL = "reason-chat"


@dataclass
class ChatResult:
    reply: str
    provider: str  # ollama / openai / mock
    model: str
    latency_ms: int
    prompt_tokens: int
    completion_tokens: int

    def as_dict(self, prompt: str) -> dict:
        """除 reply 之外的元信息，reply 由调用方显式传入。"""
        return {
            "provider": self.provider,
            "model": self.model,
            "latency_ms": self.latency_ms,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "prompt_chars": len(prompt),
        }


def _post_json(url: str, payload: dict, headers: dict[str, str] | None = None) -> dict:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def ollama_available() -> bool:
    if PROVIDER in ("mock", "openai"):
        return False
    try:
        with urllib.request.urlopen(f"{OLLAMA_HOST}/api/tags", timeout=2) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return bool(data.get("models"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return False


def _chat_ollama(messages: list[dict], temperature: float, max_tokens: int) -> ChatResult:
    payload = {
        "model": OLLAMA_MODEL,
        "messages": messages,
        "stream": False,
        "options": {"temperature": temperature, "num_predict": max_tokens},
    }
    data = _post_json(f"{OLLAMA_HOST}/api/chat", payload)
    message = (data.get("message") or {}).get("content", "")
    return ChatResult(
        reply=message.strip() or "（模型返回空内容）",
        provider="ollama",
        model=OLLAMA_MODEL,
        latency_ms=int((data.get("total_duration") or 0) / 1_000_000),
        prompt_tokens=int(data.get("prompt_eval_count") or 0),
        completion_tokens=int(data.get("eval_count") or 0),
    )


def _chat_openai(messages: list[dict], temperature: float, max_tokens: int) -> ChatResult:
    payload = {
        "model": OPENAI_MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    data = _post_json(
        f"{OPENAI_BASE}/chat/completions",
        payload,
        {"Authorization": f"Bearer {OPENAI_KEY}"},
    )
    choices = data.get("choices") or [{}]
    message = (choices[0].get("message") or {}).get("content", "")
    usage = data.get("usage") or {}
    return ChatResult(
        reply=(message or "（模型返回空内容）").strip(),
        provider="openai",
        model=OPENAI_MODEL,
        latency_ms=0,
        prompt_tokens=int(usage.get("prompt_tokens") or 0),
        completion_tokens=int(usage.get("completion_tokens") or 0),
    )


def _mock_reply(messages: list[dict], temperature: float) -> str:
    """离线演示引擎：把提示词结构、参数与思考链路摊开给学生看，而不是假装是模型输出。"""
    system = next((m["content"] for m in messages if m["role"] == "system"), "")
    user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
    rounds = sum(1 for m in messages if m["role"]) - 1
    style = "更发散，会给多个方向" if temperature >= 0.8 else "更收敛，只给主流答案"
    head = f"你问：“{user.strip()[:120]}”" if user.strip() else "你还没有输入问题。"
    lines = [
        f"{head}",
        "",
        "当前没有检测到可用的模型服务（本地 Ollama 未启动，也没有配置在线接口密钥），"
        "所以这条回复来自平台内置的演示引擎，用来说明一次大模型调用的完整链路：",
        f"① 拼装消息：system 提示 {len(system)} 字 + 历史 {rounds} 轮 + 本轮提问；",
        f"② 采样参数：temperature={temperature:.2f}，本次讲解风格{style}；",
        "③ 解码生成：逐 token 采样出候选词，再按上下文择优拼成句子；",
        "④ 返回前端：同时带回模型名、耗时与 token 用量。",
        "",
        "想看到真实模型输出，二选一：本机装 Ollama 后执行 `ollama pull qwen2.5:7b`，"
        "或设置环境变量 PLATFORM_OPENAI_BASE / PLATFORM_OPENAI_KEY 指向任意 OpenAI 兼容接口。",
    ]
    return "\n".join(lines)


def chat(
    messages: list[dict],
    temperature: float = 0.7,
    max_tokens: int = 1024,
) -> ChatResult:
    """按配置顺序选一个后端完成一次对话，调用失败时降级到演示引擎。"""
    order: list[str]
    if PROVIDER == "ollama":
        order = ["ollama"]
    elif PROVIDER == "openai":
        order = ["openai"]
    elif PROVIDER == "mock":
        order = []
    else:
        order = ["ollama", "openai"]

    for name in order:
        if name == "ollama" and not ollama_available():
            continue
        if name == "openai" and not (OPENAI_BASE and OPENAI_KEY):
            continue
        try:
            if name == "ollama":
                return _chat_ollama(messages, temperature, max_tokens)
            return _chat_openai(messages, temperature, max_tokens)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError):
            continue

    prompt = messages[-1]["content"] if messages else ""
    reply = _mock_reply(messages, temperature)
    return ChatResult(
        reply=reply,
        provider="mock",
        model="demo-engine",
        latency_ms=0,
        prompt_tokens=len(prompt) // 2,
        completion_tokens=len(reply) // 2,
    )


def status() -> dict:
    """前端据此显示当前后端与模型名，避免学生误以为演示引擎是真实模型。"""
    if ollama_available():
        return {"provider": "ollama", "model": OLLAMA_MODEL, "online": True}
    if OPENAI_BASE and OPENAI_KEY:
        return {"provider": "openai", "model": OPENAI_MODEL, "online": True}
    return {"provider": "mock", "model": "demo-engine", "online": False}
