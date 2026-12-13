"""语音合成（TTS）：默认走阿里云百炼 `qwen3-tts-flash`，同时保留讯飞在线合成（流式版）作为可选后端。

**为什么默认是百炼**：讯飞账号若只开通了「录音文件转写（标准版）」，是拿不到 TTS 所需的
APIKey/APISecret 的；百炼与文本模型共用同一把 Key，配好文本就能直接出声。
配了讯飞的 TTS 三件套时可以用 `PLATFORM_TTS_PROVIDER=xfyun` 切回去。

| 变量 | 说明 |
| --- | --- |
| `PLATFORM_TTS_PROVIDER` | `auto`（默认：讯飞配了就用讯飞，否则百炼）/ `xfyun` / `dashscope` |
| `PLATFORM_TTS_MODEL` | 百炼合成模型，默认 `qwen3-tts-flash` |
| `PLATFORM_OPENAI_KEY` | 百炼 Key（与文本模型共用） |
| `PLATFORM_XFYUN_APP_ID` / `API_KEY` / `API_SECRET` | 讯飞 TTS 三件套（可选） |

讯飞接口部分：

与 ASR 一样是异步长连接，但讯飞的实时合成只开放 WebSocket：

    wss://tts-api.xfyun.cn/v2/tts?authorization=...&date=...&host=...

鉴权用 APIKey / APISecret 做 HMAC-SHA256 签名，请求体里带 base64 后的文本，
服务端分片返回 base64 音频，拼起来就是完整 mp3。

配置（环境变量或 `backend/.env`）：

| 变量 | 说明 |
| --- | --- |
| `PLATFORM_XFYUN_APP_ID` | 与 ASR 共用 |
| `PLATFORM_XFYUN_API_KEY` | 控制台的 APIKey（TTS 签名要用） |
| `PLATFORM_XFYUN_API_SECRET` | 控制台的 APISecret，缺省时回退到 `PLATFORM_XFYUN_SECRET_KEY` |
| `PLATFORM_TTS_TTL` | 合成结果缓存有效期（秒），默认 86400 |

音色库：`VOICES` 是讯飞控制台自带发音人的常用子集；在控制台「音色库」下载更多音色后，
把对应的发音人编码填进前端下拉框的自定义项即可，不用改代码。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import urllib.parse
from dataclasses import dataclass

from .config import load_env

load_env()
from datetime import datetime, timezone
from email.utils import format_datetime

APP_ID = os.getenv("PLATFORM_XFYUN_APP_ID", "").strip()
API_KEY = os.getenv("PLATFORM_XFYUN_API_KEY", "").strip()
API_SECRET = (
    os.getenv("PLATFORM_XFYUN_API_SECRET", "").strip()
    or os.getenv("PLATFORM_XFYUN_SECRET_KEY", "").strip()
)
PROVIDER = os.getenv("PLATFORM_TTS_PROVIDER", "auto").lower()
TTS_MODEL = os.getenv("PLATFORM_TTS_MODEL", "qwen3-tts-flash")
TIMEOUT = float(os.getenv("PLATFORM_XFYUN_TTS_TIMEOUT", "30"))
TTS_TTL = int(os.getenv("PLATFORM_TTS_TTL", "86400"))

HOST = "tts-api.xfyun.cn"
PATH = "/v2/tts"

# 百炼 qwen3-tts-flash 的常用音色（voice 字段直接填名字，也支持自定义）
DASHSCOPE_VOICES: list[dict] = [
    {"vcn": "Cherry", "name": "Cherry", "style": "女声 · 温柔标准", "scene": "通用讲解"},
    {"vcn": "Serena", "name": "Serena", "style": "女声 · 清亮", "scene": "课堂旁白"},
    {"vcn": "Ethan", "name": "Ethan", "style": "男声 · 沉稳", "scene": "课程讲解"},
    {"vcn": "Chelsie", "name": "Chelsie", "style": "女声 · 活泼", "scene": "互动问答"},
    {"vcn": "Dylan", "name": "Dylan", "style": "男声 · 北京话", "scene": "方言演示"},
    {"vcn": "Jada", "name": "Jada", "style": "女声 · 吴语", "scene": "方言演示"},
    {"vcn": "Sunny", "name": "Sunny", "style": "女声 · 四川话", "scene": "方言演示"},
    {"vcn": "Nofish", "name": "Nofish", "style": "男声 · 口语化", "scene": "对话式讲解"},
]

# 讯飞音色库：编码 -> (名称, 语言/风格, 适用场景)。更多音色在讯飞控制台“音色库”下载后按编码使用。
XFYUN_VOICES: list[dict] = [
    {"vcn": "xiaoyan", "name": "讯飞小燕", "style": "青年女声 · 标准", "scene": "通用讲解"},
    {"vcn": "aisjiuxu", "name": "讯飞许久", "style": "男声 · 沉稳", "scene": "课程旁白"},
    {"vcn": "aisxping", "name": "讯飞小萍", "style": "女声 · 温和", "scene": "儿童/科普"},
    {"vcn": "aisjinger", "name": "讯飞小婧", "style": "女声 · 活泼", "scene": "互动问答"},
    {"vcn": "aisbabyxu", "name": "讯飞许小宝", "style": "童声", "scene": "低龄教学"},
    {"vcn": "x4_lingxiaoxuan_oral", "name": "聆小璇", "style": "女声 · 口语化", "scene": "对话式讲解"},
    {"vcn": "x4_yezi", "name": "叶子", "style": "女声 · 温柔", "scene": "有声读物"},
    {"vcn": "x4_lingfeizhe_oral", "name": "聆飞哲", "style": "男声 · 口语化", "scene": "对话式讲解"},
]


def xfyun_enabled() -> bool:
    return bool(APP_ID and API_KEY and API_SECRET)


def dashscope_enabled() -> bool:
    from .ai import OPENAI_KEY

    return bool(OPENAI_KEY)


def active_provider() -> str:
    """auto：讯飞配齐了用讯飞，否则退回百炼；都没有则返回空串。"""
    if PROVIDER == "xfyun":
        return "xfyun" if xfyun_enabled() else ""
    if PROVIDER == "dashscope":
        return "dashscope" if dashscope_enabled() else ""
    if xfyun_enabled():
        return "xfyun"
    if dashscope_enabled():
        return "dashscope"
    return ""


def enabled() -> bool:
    return bool(active_provider())


def status() -> dict:
    provider = active_provider()
    return {
        "provider": "dashscope-tts" if provider == "dashscope" else ("xfyun-tts" if provider == "xfyun" else ""),
        "configured": bool(provider),
        "model": TTS_MODEL if provider == "dashscope" else "",
        "host": HOST if provider == "xfyun" else "",
        "voices": len(DASHSCOPE_VOICES if provider == "dashscope" else XFYUN_VOICES),
    }


def voices() -> list[dict]:
    provider = active_provider()
    if provider == "dashscope":
        return DASHSCOPE_VOICES
    if provider == "xfyun":
        return XFYUN_VOICES
    return DASHSCOPE_VOICES  # 都没配置时先展示百炼的，配好 Key 就能用


def _auth_url() -> str:
    date = format_datetime(datetime.now(timezone.utc), usegmt=True)
    origin = f"host: {HOST}\ndate: {date}\nGET {PATH} HTTP/1.1"
    signed = hmac.new(
        API_SECRET.encode("utf-8"), origin.encode("utf-8"), hashlib.sha256
    ).digest()
    signature = base64.b64encode(signed).decode("utf-8")
    authorization_origin = (
        f'api_key="{API_KEY}", algorithm="hmac-sha256", '
        f'headers="host date request-line", signature="{signature}"'
    )
    authorization = base64.b64encode(authorization_origin.encode("utf-8")).decode("utf-8")
    query = urllib.parse.urlencode(
        {"authorization": authorization, "date": date, "host": HOST}
    )
    return f"wss://{HOST}{PATH}?{query}"


@dataclass
class Speech:
    audio: bytes
    vcn: str
    format: str = "mp3"
    status: str = "ok"  # ok / unconfigured / error
    message: str = ""

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "message": self.message,
            "vcn": self.vcn,
            "format": self.format,
            "bytes": len(self.audio),
        }


def synthesize(
    text: str,
    vcn: str = "",
    speed: int = 50,
    volume: int = 50,
    pitch: int = 50,
) -> Speech:
    """把文本合成为音频字节。未配置任何后端时返回 status=unconfigured，不抛异常。"""
    provider = active_provider()
    if provider == "dashscope":
        return _dashscope_synthesize(text, vcn or "Cherry")
    if provider == "xfyun":
        return _xfyun_synthesize(text, vcn or "xiaoyan", speed, volume, pitch)
    return Speech(
        audio=b"",
        vcn=vcn,
        status="unconfigured",
        message="未配置语音合成后端：填 PLATFORM_OPENAI_KEY（百炼）或讯飞 TTS 三件套",
    )


def _dashscope_synthesize(text: str, voice: str) -> Speech:
    """百炼 qwen3-tts-flash：先拿音频 URL，再把字节取回来交给调用方存 OSS。"""
    import json
    import urllib.parse
    import urllib.request

    from .ai import OPENAI_BASE, OPENAI_KEY

    origin = "{0.scheme}://{0.netloc}".format(urllib.parse.urlparse(OPENAI_BASE))
    url = f"{origin}/api/v1/services/aigc/multimodal-generation/generation"
    payload = {"model": TTS_MODEL, "input": {"text": text, "voice": voice}}
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", f"Bearer {OPENAI_KEY}")

    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "ignore")[:160]
        except Exception:
            pass
        return Speech(b"", voice, status="error", message=f"合成失败：HTTP {exc.code} {detail}")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return Speech(b"", voice, status="error", message=f"合成失败：{type(exc).__name__} {exc}")

    audio = (data.get("output") or {}).get("audio") or {}
    audio_url = audio.get("url") or ""
    if not audio_url:
        return Speech(b"", voice, status="error", message="合成结果为空")

    try:
        with urllib.request.urlopen(audio_url, timeout=TIMEOUT) as resp:
            blob = resp.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return Speech(b"", voice, status="error", message=f"下载音频失败：{type(exc).__name__}")
    if not blob:
        return Speech(b"", voice, status="error", message="音频内容为空")
    return Speech(audio=blob, vcn=voice, format="wav", status="ok")


def _xfyun_synthesize(
    text: str,
    vcn: str,
    speed: int,
    volume: int,
    pitch: int,
) -> Speech:
    """讯飞在线合成（WebSocket 流式）。未配置三件套时返回 unconfigured。"""
    if not xfyun_enabled():
        return Speech(
            audio=b"",
            vcn=vcn,
            status="unconfigured",
            message="未配置讯飞 TTS 密钥（PLATFORM_XFYUN_APP_ID / API_KEY / API_SECRET）",
        )
    payload = {
        "common": {"app_id": APP_ID},
        "business": {
            "aue": "lame",  # mp3
            "sfl": 1,
            "auf": "audio/L16;rate=16000",
            "vcn": vcn,
            "tte": "UTF8",
            "speed": max(0, min(100, speed)),
            "volume": max(0, min(100, volume)),
            "pitch": max(0, min(100, pitch)),
        },
        "data": {
            "status": 2,
            "text": base64.b64encode(text.encode("utf-8")).decode("utf-8"),
        },
    }

    try:
        from websockets.sync.client import connect
    except ImportError:
        return Speech(audio=b"", vcn=vcn, status="error", message="缺少 websockets 依赖")

    chunks: list[bytes] = []
    try:
        with connect(_auth_url(), open_timeout=TIMEOUT, close_timeout=5) as ws:
            ws.send(json.dumps(payload))
            while True:
                raw = ws.recv(timeout=TIMEOUT)
                frame = json.loads(raw)
                if frame.get("code") != 0:
                    return Speech(
                        audio=b"",
                        vcn=vcn,
                        status="error",
                        message=f"合成失败：{frame.get('message') or frame.get('code')}",
                    )
                data = frame.get("data") or {}
                if data.get("audio"):
                    chunks.append(base64.b64decode(data["audio"]))
                if data.get("status") == 2:
                    break
    except Exception as exc:  # 网络、鉴权、协议异常统一落到可读错误
        return Speech(audio=b"", vcn=vcn, status="error", message=f"合成失败：{type(exc).__name__} {exc}")

    if not chunks:
        return Speech(audio=b"", vcn=vcn, status="error", message="合成结果为空")
    return Speech(audio=b"".join(chunks), vcn=vcn)
