"""视觉与全模态模型：复用百炼（或其私有 MaaS 工作空间）的 Key，走 OpenAI 兼容接口。

云端模型读不到本机路径，所以文件必须先变成「模型能取到的地址」，这里按顺序降级：

1. 已配置 OSS → `storage.url_for()` 生成签名 URL（生产环境走这条，符合"文件经 OSS 中转"的约定）
2. 未配置 OSS → 读本地文件拼成 `data:` URI（小文件可用，方便没有 OSS 的机器做演示）
3. 调用方直接给 `media_url` → 原样使用

| 变量 | 说明 |
| --- | --- |
| `PLATFORM_OPENAI_KEY` | 与文本模型共用的 Key |
| `PLATFORM_VISION_MODEL` | 默认 `qwen3-vl-plus` |
| `PLATFORM_OMNI_MODEL` | 默认 `qwen3-omni-flash` |

两个模型都通过 `{PLATFORM_OPENAI_BASE}/chat/completions` 调用，实测百炼私有网关同样支持。
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

VISION_MODEL = os.getenv("PLATFORM_VISION_MODEL", "qwen3-vl-plus")
OMNI_MODEL = os.getenv("PLATFORM_OMNI_MODEL", "qwen3-omni-flash")
TIMEOUT = float(os.getenv("PLATFORM_MULTIMODAL_TIMEOUT", "90"))
MAX_INLINE_BYTES = 10 * 1024 * 1024  # data URI 体积上限，超了会拖慢请求


@dataclass
class MediaReply:
    reply: str
    model: str
    provider: str  # dashscope / unconfigured / error
    latency_ms: int
    message: str = ""

    def as_dict(self) -> dict:
        return {
            "reply": self.reply,
            "model": self.model,
            "provider": self.provider,
            "latency_ms": self.latency_ms,
            "message": self.message,
        }


def _key() -> str:
    from .ai import OPENAI_KEY

    return OPENAI_KEY


def _base() -> str:
    from .ai import OPENAI_BASE

    return OPENAI_BASE


def configured() -> bool:
    return bool(_key())


def data_uri(path: Path) -> str:
    """把本地文件转成 data URI，供没有 OSS 的环境直接喂给云端模型。"""
    size = path.stat().st_size
    if size > MAX_INLINE_BYTES:
        raise ValueError(f"文件 {size} 字节，超过内联上限 {MAX_INLINE_BYTES}，请配置 OSS")
    mime = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def _post(model: str, content: list[dict], extra: dict | None = None) -> MediaReply:
    key = _key()
    if not key:
        return MediaReply(
            reply="",
            model=model,
            provider="unconfigured",
            latency_ms=0,
            message="未配置阿里云百炼 Key（PLATFORM_OPENAI_KEY），视觉与全模态模块暂不可用",
        )

    payload = {"model": model, "messages": [{"role": "user", "content": content}], "max_tokens": 1024}
    if extra:
        payload.update(extra)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(f"{_base()}/chat/completions", data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", f"Bearer {key}")

    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "ignore")[:200]
        except Exception:
            pass
        return MediaReply("", model, "error", 0, f"调用失败：HTTP {exc.code} {detail}")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return MediaReply("", model, "error", 0, f"调用失败：{type(exc).__name__} {exc}")

    content_out = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
    if isinstance(content_out, list):
        content_out = "".join(
            part.get("text", "") for part in content_out if isinstance(part, dict)
        )
    return MediaReply(
        reply=str(content_out).strip(),
        model=model,
        provider="dashscope",
        latency_ms=int((time.time() - started) * 1000),
    )


def describe_image(prompt: str, image_url: str) -> MediaReply:
    """视觉理解：看一张图回答问题。"""
    if not image_url:
        return MediaReply("", VISION_MODEL, "error", 0, "缺少图片地址")
    return _post(
        VISION_MODEL,
        [
            {"type": "image_url", "image_url": {"url": image_url}},
            {"type": "text", "text": prompt or "请描述这张图片的内容。"},
        ],
    )


def omni_chat(prompt: str, media_url: str = "", media_kind: str = "image") -> MediaReply:
    """全模态：图片 / 音频 / 视频 + 文本一起送进模型。"""
    content: list[dict] = []
    if media_url:
        if media_kind == "audio":
            content.append({"type": "input_audio", "input_audio": {"data": media_url}})
        elif media_kind == "video":
            content.append({"type": "video_url", "video_url": {"url": media_url}})
        else:
            content.append({"type": "image_url", "image_url": {"url": media_url}})
    content.append({"type": "text", "text": prompt or "请描述你看到或听到的内容。"})
    return _post(OMNI_MODEL, content, {"modalities": ["text"]})


def status() -> dict:
    return {
        "configured": configured(),
        "vision_model": VISION_MODEL,
        "omni_model": OMNI_MODEL,
        "base": _base(),
    }
