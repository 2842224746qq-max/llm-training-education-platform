"""大模型接入层：默认走阿里云百炼（DashScope）的免费额度，其次本机 Ollama，都没有时走内置演示引擎。

百炼提供 OpenAI 兼容接口，新账号每个模型有免费 token 额度，教学演示足够用。
配置写在环境变量或 `backend/.env`（该文件已被 git 忽略），不需要改代码：

| 变量 | 作用 |
| --- | --- |
| `PLATFORM_LLM_PROVIDER` | `auto`（默认，按 本地模型→百炼→ollama→mock 降级）/ `local` / `openai` / `ollama` / `mock` |
| `PLATFORM_LOCAL_MODEL` | 服务器上的本地基座模型路径，默认 `Qwen2.5-3B-Instruct`（见 `app/local_llm.py`） |
| `PLATFORM_LOCAL_PORT` | 本地模型服务的回环端口，默认 8861 |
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
from typing import Any

from . import local_llm
from .config import LOCAL_LLM_WAIT, load_env as _load_env_file  # noqa: F401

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


def _local_ready() -> bool:
    """本地模型服务是否已经在跑（不阻塞，加载中就先不用它）。"""
    return bool(local_llm.status()["up"])


def _chat_local(messages: list[dict], temperature: float, max_tokens: int) -> ChatResult:
    result = local_llm.chat(messages, temperature, max_tokens)
    if not result.get("ok"):
        raise RuntimeError(result.get("message", "本地模型不可用"))
    usage = result.get("usage") or {}
    return ChatResult(
        reply=(result.get("reply") or "（模型返回空内容）").strip(),
        provider="local",
        model=result.get("model", "local"),
        latency_ms=int(result.get("latency_ms") or 0),
        prompt_tokens=int(usage.get("prompt_tokens") or 0),
        completion_tokens=int(usage.get("completion_tokens") or 0),
    )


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
        "当前没有检测到可用的模型服务（本地模型没起来，也没有配置阿里云百炼 API Key 或 Ollama），"
        "所以这条回复来自平台内置的演示引擎，用来说明一次大模型调用的完整链路：",
        f"① 拼装消息：system 提示 {len(system)} 字 + 历史 {rounds} 轮 + 本轮提问；",
        f"② 采样参数：temperature={temperature:.2f}，本次讲解风格{style}；",
        "③ 解码生成：逐 token 采样出候选词，再按上下文择优拼成句子；",
        "④ 返回前端：同时带回模型名、耗时与 token 用量。",
        "",
        "想看到真实模型输出：在「大模型开发平台」里点「推理」，或让服务器上的本地模型服务起来"
        "（backend/.env 的 PLATFORM_LOCAL_MODEL 指定权重）；也可以填 PLATFORM_OPENAI_KEY 走百炼免费额度。",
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
    if PROVIDER == "local":
        order = ["local"]
    elif PROVIDER == "ollama":
        order = ["ollama"]
    elif PROVIDER == "openai":
        order = ["openai"]
    elif PROVIDER == "mock":
        order = []
    else:
        # 服务器上的本地模型优先，其次是百炼的免费额度，最后才回退演示引擎
        order = ["local", "openai", "ollama"]

    for name in order:
        if name == "local":
            if not _local_ready():
                # 没加载就先在后台预热，这次请求走下一个后端，避免让学生干等模型加载
                if local_llm.status()["enabled"]:
                    local_llm.warmup()
                    if LOCAL_LLM_WAIT > 0:
                        local_llm.start(wait=LOCAL_LLM_WAIT)
                if not _local_ready():
                    continue
        elif name == "ollama" and not ollama_available():
            continue
        elif name == "openai" and not (OPENAI_BASE and OPENAI_KEY):
            continue
        try:
            if name == "local":
                return _chat_local(messages, temperature, max_tokens)
            if name == "ollama":
                return _chat_ollama(messages, temperature, max_tokens)
            return _chat_openai(messages, temperature, max_tokens, model)
        except (RuntimeError, urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError):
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
    """「模型自选」清单：本地模型排第一，后面接云端网关实际可用的模型。

    本地模型没加载出来（比如训练占着显卡）时，只列云端清单，学生照样能选。
    """
    items: list[str] = []
    local = local_llm.status()
    if local["enabled"] and local["up"]:
        items.append(local["model"])
    for name in _cloud_models(refresh):
        if name not in items:
            items.append(name)
    return items or [OPENAI_MODEL]


# 网关里混着画图 / 语音 / 向量模型，文本调试的下拉框里挑出来只会让人困惑
NON_TEXT_HINTS = (
    "-image", "image-", "tts", "asr", "realtime", "embedding", "rerank",
    "ocr", "livetranslate", "voice", "s2s", "wan", "video", "speech",
)


def _is_text_model(name: str) -> bool:
    lowered = name.lower()
    return not any(hint in lowered for hint in NON_TEXT_HINTS)


def _cloud_models(refresh: bool = False) -> list[str]:
    """阿里云百炼 / 兼容网关的模型清单，缓存 5 分钟；没配 Key 就返回空。

    只保留文本类模型（画图 / 语音 / 向量这些在「视觉模型」「语音模型」页签里用）。
    """
    if not (OPENAI_BASE and OPENAI_KEY):
        return []
    now = time.time()
    if not refresh and _MODELS_CACHE["ids"] and now - _MODELS_CACHE["ts"] < 300:
        return list(_MODELS_CACHE["ids"])

    url = f"{OPENAI_BASE}/models"
    req = urllib.request.Request(url, method="GET")
    req.add_header("Authorization", f"Bearer {OPENAI_KEY}")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        ids = sorted(str(m.get("id")) for m in data.get("data", []) if m.get("id"))
        text_ids = [i for i in ids if _is_text_model(i)]
        ids = text_ids or ids
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return [OPENAI_MODEL]

    _MODELS_CACHE["ids"] = ids or [OPENAI_MODEL]
    _MODELS_CACHE["ts"] = now
    return list(_MODELS_CACHE["ids"])


def _is_dashscope(base: str) -> bool:
    """百炼的公有地址与私有 MaaS 工作空间都落在 aliyuncs.com 域名下。"""
    return "dashscope.aliyuncs.com" in base or (
        "aliyuncs.com" in base and "maas" in base
    )


def status() -> dict:
    """前端据此显示当前后端与模型名，避免学生误以为演示引擎是真实模型。"""
    local = local_llm.status()
    if local["enabled"] and local["up"] and PROVIDER in ("auto", "local"):
        return {"provider": "local", "model": local["model"], "online": True}
    if PROVIDER == "ollama" and ollama_available():
        return {"provider": "ollama", "model": OLLAMA_MODEL, "online": True}
    if PROVIDER != "mock" and PROVIDER != "ollama" and OPENAI_BASE and OPENAI_KEY:
        label = "dashscope" if _is_dashscope(OPENAI_BASE) else "openai"
        return {"provider": label, "model": OPENAI_MODEL, "online": True}
    if ollama_available():
        return {"provider": "ollama", "model": OLLAMA_MODEL, "online": True}
    if local["enabled"] and local["starting"]:
        return {"provider": "local", "model": local["model"], "online": False}
    return {"provider": "mock", "model": "demo-engine", "online": False}
