"""语音转写：对接讯飞「录音文件转写（标准版）」HTTP 接口。

标准版是「先上传、再轮询」的异步模式，两步走：

1. `POST {base}/v2/api/upload` —— multipart 上传音频，拿到 `orderId`
2. `POST {base}/v2/api/getResult` —— 带 `orderId` 轮询，转写完成后取文本

签名规则（与讯飞文档一致）：

    signa = base64( HmacSHA1( MD5(appId + ts), secretKey ) )
    ts    = 10 位秒级时间戳

配置写在环境变量或 `backend/.env`：

| 变量 | 说明 |
| --- | --- |
| `PLATFORM_XFYUN_APP_ID` | 应用 AppID |
| `PLATFORM_XFYUN_SECRET_KEY` | API Secret（签名密钥，不是 APIKey） |
| `PLATFORM_XFYUN_LFASR_BASE` | 默认 `https://raasr.xfyun.cn` |
| `PLATFORM_XFYUN_LANGUAGE` | 默认 `cn`，可填 `autodialect` 自动语种 |

未配置密钥时不报错，返回 `status="unconfigured"`，前端提示去填 .env，
这样没有讯飞账号的机器也能把整套流程点一遍。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any

APP_ID = os.getenv("PLATFORM_XFYUN_APP_ID", "").strip()
SECRET_KEY = os.getenv("PLATFORM_XFYUN_SECRET_KEY", "").strip()
BASE = os.getenv("PLATFORM_XFYUN_LFASR_BASE", "https://raasr.xfyun.cn").rstrip("/")
LANGUAGE = os.getenv("PLATFORM_XFYUN_LANGUAGE", "cn").strip() or "cn"
TIMEOUT = float(os.getenv("PLATFORM_XFYUN_TIMEOUT", "60"))

# 讯飞文档中的任务状态：1 上传中 / 2 处理中 / 3 转写中 / 4 转写完成 / 9 转写失败
STATUS_TEXT = {
    "0": "已创建",
    "1": "上传中",
    "2": "排队中",
    "3": "转写中",
    "4": "完成",
    "9": "失败",
}
FINISHED = {"4", "9"}


def enabled() -> bool:
    return bool(APP_ID and SECRET_KEY)


def status() -> dict:
    return {
        "provider": "xfyun-lfasr",
        "configured": enabled(),
        "language": LANGUAGE,
        "base": BASE,
    }


def _signa(ts: str) -> str:
    digest = hashlib.md5((APP_ID + ts).encode("utf-8")).hexdigest()
    mac = hmac.new(SECRET_KEY.encode("utf-8"), digest.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(mac).decode("utf-8")


def _post_json(url: str, payload: dict) -> dict:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _post_multipart(url: str, fields: dict[str, str], filename: str, data: bytes) -> dict:
    boundary = f"----lpt{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        chunks.append(f"{value}\r\n".encode())
    chunks.append(f"--{boundary}\r\n".encode())
    chunks.append(
        f'Content-Disposition: form-data; name="content"; filename="{filename}"\r\n'.encode()
    )
    chunks.append(b"Content-Type: application/octet-stream\r\n\r\n")
    chunks.append(data)
    chunks.append(f"\r\n--{boundary}--\r\n".encode())

    req = urllib.request.Request(url, data=b"".join(chunks), method="POST")
    req.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


@dataclass
class Task:
    order_id: str
    status: str  # unconfigured / submitted / 1..4 / 9 / error
    status_text: str
    raw: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "order_id": self.order_id,
            "status": self.status,
            "status_text": self.status_text,
            "raw": self.raw,
        }


def submit(filename: str, data: bytes, duration_ms: int = 0) -> Task:
    """上传音频并提交转写任务。未配置密钥时返回 unconfigured，不抛异常。"""
    if not enabled():
        return Task(
            order_id="",
            status="unconfigured",
            status_text="未配置讯飞密钥",
            raw={"hint": "在 backend/.env 填 PLATFORM_XFYUN_APP_ID 与 PLATFORM_XFYUN_SECRET_KEY"},
        )

    ts = str(int(time.time()))
    fields = {
        "appId": APP_ID,
        "signa": _signa(ts),
        "ts": ts,
        "fileSize": str(len(data)),
        "fileName": filename,
        "duration": str(max(0, int(duration_ms))),
        "language": LANGUAGE,
    }
    try:
        resp = _post_multipart(f"{BASE}/v2/api/upload", fields, filename, data)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return Task("", "error", f"提交失败：{type(exc).__name__}", {"error": str(exc)})

    code = str(resp.get("code", ""))
    payload = resp.get("data") or {}
    order_id = str(payload.get("orderId") or "")
    if code != "000000" or not order_id:
        return Task(
            order_id="",
            status="error",
            status_text=f"提交失败：{resp.get('desc') or resp.get('message') or code or '未知错误'}",
            raw=resp,
        )
    return Task(order_id, "submitted", "已提交，等待转写", resp)


def fetch(order_id: str) -> Task:
    """轮询一次任务状态；已完成时把文本放在 raw["text"] 里返回。"""
    if not enabled():
        return Task(order_id, "unconfigured", "未配置讯飞密钥", {})

    ts = str(int(time.time()))
    payload = {
        "appId": APP_ID,
        "signa": _signa(ts),
        "ts": ts,
        "orderId": order_id,
        "resultType": "transfer",
    }
    try:
        resp = _post_json(f"{BASE}/v2/api/getResult", payload)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return Task(order_id, "error", f"查询失败：{type(exc).__name__}", {"error": str(exc)})

    code = str(resp.get("code", ""))
    payload = resp.get("data") or {}
    state = str(payload.get("status") or "")
    text = extract_text(payload.get("result"))
    if code != "000000":
        return Task(
            order_id,
            "error",
            f"查询失败：{resp.get('desc') or resp.get('message') or code or '未知错误'}",
            resp,
        )
    if text:
        return Task(order_id, "4", "完成", {**resp, "text": text})
    return Task(order_id, state or "3", STATUS_TEXT.get(state, "处理中"), resp)


def extract_text(result: Any) -> str:
    """讯飞把转写结果塞在 `result` 这个"字符串里的 JSON"里，层级较深，逐层取。

    形如：{"lattice":[{"json_1best":"{\\"st\\":{\\"rt\\":[{\\"ws\\":[{\\"cw\\":[{\\"w\\":\\"你好\\"}]}]}]}}"}]}
    """
    if not result:
        return ""
    data = result
    if isinstance(result, str):
        try:
            data = json.loads(result)
        except (ValueError, TypeError):
            return str(result).strip()

    # 简化格式：{"sentences":[{"text":"..."}]}
    sentences = data.get("sentences") if isinstance(data, dict) else None
    if isinstance(sentences, list):
        joined = "".join(str(s.get("text") or s.get("sentence") or "") for s in sentences)
        if joined.strip():
            return joined.strip()

    parts: list[str] = []
    lattice = data.get("lattice") if isinstance(data, dict) else None
    for item in lattice or []:
        best = item.get("json_1best") if isinstance(item, dict) else None
        if isinstance(best, str):
            try:
                best = json.loads(best)
            except (ValueError, TypeError):
                continue
        if not isinstance(best, dict):
            continue
        for rt in (best.get("st") or {}).get("rt") or []:
            for ws in rt.get("ws") or []:
                for cw in ws.get("cw") or []:
                    word = cw.get("w")
                    if word:
                        parts.append(str(word))
    return "".join(parts).strip()
