"""大模型接入层：默认走阿里云百炼（DashScope）的免费额度，其次本机 Ollama，都没有时走内置演示引擎。

百炼提供 OpenAI 兼容接口，新账号每个模型有免费 token 额度，教学演示足够用。
配置写在环境变量或 `backend/.env`（该文件已被 git 忽略），不需要改代码：

| 变量 | 作用 |
| --- | --- |
| `PLATFORM_LLM_PROVIDER` | `auto`（默认，按 百炼→ollama→mock 降级）/ `openai` / `ollama` / `mock` |
| `PLATFORM_OPENAI_BASE` | 默认 `https://dashscope.aliyuncs.com/compatible-mode/v1` |
| `PLATFORM_OPENAI_KEY` | 百炼 API Key（`sk-` 开头），这是唯一需要自己填的 |
| `PLATFORM_OPENAI_MODEL` | 默认 `qwen-plus`，免费额度紧可换 `qwen-turbo` |
| `PLATFORM_OLLAMA_HOST` | 本机 Ollama 地址，默认 `http://127.0.0.1:11434` |
| `PLATFORM_OLLAMA_MODEL` | 默认 `qwen2.5:7b` |

`mock` 保证断网或额度用尽时课堂演示仍然可用，回复会明确标注为演示数据。
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def _load_env_file() -> None:
    """读取 backend/.env（KEY=VALUE 每行一条），已存在的环境变量优先。"""
    if not ENV_FILE.exists():
        return
    for raw in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file()

# 阿里云百炼（DashScope）的 OpenAI 兼容地址，新账号按模型发放免费额度
DEFAULT_DASHSCOPE_BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"

OLLAMA_HOST = os.getenv("PLATFORM_OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("PLATFORM_OLLAMA_MODEL", "qwen2.5:7b")
OPENAI_BASE = os.getenv("PLATFORM_OPENAI_BASE", DEFAULT_DASHSCOPE_BASE).rstrip("/")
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


def _chat_openai(
    messages: list[dict], temperature: float, max_tokens: int, model: str | None = None
) -> ChatResult:
    chosen = model or OPENAI_MODEL
    payload = {
        "model": chosen,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    started = time.time()
    data = _post_json(
        f"{OPENAI_BASE}/chat/completions",
        payload,
        {"Authorization": f"Bearer {OPENAI_KEY}"},
    )
    elapsed = int((time.time() - started) * 1000)
    choices = data.get("choices") or [{}]
    message = (choices[0].get("message") or {}).get("content", "")
    usage = data.get("usage") or {}
    return ChatResult(
        reply=(message or "（模型返回空内容）").strip(),
        provider="dashscope" if _is_dashscope(OPENAI_BASE) else "openai",
        model=chosen,
        latency_ms=elapsed,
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
        "当前没有检测到可用的模型服务（未配置阿里云百炼 API Key，本机也没有运行 Ollama），"
        "所以这条回复来自平台内置的演示引擎，用来说明一次大模型调用的完整链路：",
        f"① 拼装消息：system 提示 {len(system)} 字 + 历史 {rounds} 轮 + 本轮提问；",
        f"② 采样参数：temperature={temperature:.2f}，本次讲解风格{style}；",
        "③ 解码生成：逐 token 采样出候选词，再按上下文择优拼成句子；",
        "④ 返回前端：同时带回模型名、耗时与 token 用量。",
        "",
        "想看到真实模型输出：在 backend/.env 里填 PLATFORM_OPENAI_KEY=<阿里云百炼 API Key>，"
        "保存后重启服务即可，默认模型 qwen-plus 走免费额度。",
    ]
    return "\n".join(lines)


def chat(
    messages: list[dict],
    temperature: float = 0.7,
    max_tokens: int = 1024,
    model: str | None = None,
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
        # 阿里云百炼的免费额度最省事，优先；本机 Ollama 作为离线兜底
        order = ["openai", "ollama"]

    for name in order:
        if name == "ollama" and not ollama_available():
            continue
        if name == "openai" and not (OPENAI_BASE and OPENAI_KEY):
            continue
        try:
            if name == "ollama":
                return _chat_ollama(messages, temperature, max_tokens)
            return _chat_openai(messages, temperature, max_tokens, model)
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


_MODELS_CACHE: dict[str, Any] = {"ts": 0.0, "ids": []}


def list_models(refresh: bool = False) -> list[str]:
    """拉取当前网关实际可用的模型清单，供前端「模型自选」。缓存 5 分钟。"""
    if not (OPENAI_BASE and OPENAI_KEY):
        return [OPENAI_MODEL]
    now = time.time()
    if not refresh and _MODELS_CACHE["ids"] and now - _MODELS_CACHE["ts"] < 300:
        return _MODELS_CACHE["ids"]  # type: ignore[return-value]

    url = f"{OPENAI_BASE}/models"
    req = urllib.request.Request(url, method="GET")
    req.add_header("Authorization", f"Bearer {OPENAI_KEY}")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        ids = sorted(str(m.get("id")) for m in data.get("data", []) if m.get("id"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return [OPENAI_MODEL]

    _MODELS_CACHE["ids"] = ids or [OPENAI_MODEL]
    _MODELS_CACHE["ts"] = now
    return _MODELS_CACHE["ids"]  # type: ignore[return-value]


def _is_dashscope(base: str) -> bool:
    """百炼的公有地址与私有 MaaS 工作空间都落在 aliyuncs.com 域名下。"""
    return "dashscope.aliyuncs.com" in base or (
        "aliyuncs.com" in base and "maas" in base
    )


def status() -> dict:
    """前端据此显示当前后端与模型名，避免学生误以为演示引擎是真实模型。"""
    if PROVIDER == "ollama" and ollama_available():
        return {"provider": "ollama", "model": OLLAMA_MODEL, "online": True}
    if PROVIDER != "mock" and PROVIDER != "ollama" and OPENAI_BASE and OPENAI_KEY:
        label = "dashscope" if _is_dashscope(OPENAI_BASE) else "openai"
        return {"provider": label, "model": OPENAI_MODEL, "online": True}
    if ollama_available():
        return {"provider": "ollama", "model": OLLAMA_MODEL, "online": True}
    return {"provider": "mock", "model": "demo-engine", "online": False}
