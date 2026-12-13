"""语音转写：对接讯飞「录音文件转写（标准版）」HTTP 接口。

标准版是「先上传、再轮询」的异步模式，两步走：

1. `POST {base}/v2/api/upload` —— 参数放 query，音频作为**裸 body** 上传，拿到 `orderId`
2. `POST {base}/v2/api/getResult` —— 带 `orderId` 轮询，转写完成后取文本

签名规则（与讯飞文档一致）：

    signa = base64( HmacSHA1( MD5(appId + ts), secretKey ) )
    ts    = 10 位秒级时间戳

配置写在环境变量或 `backend/.env`：

| 变量 | 说明 |
| --- | --- |
| `PLATFORM_XFYUN_APP_ID` | 应用 AppID |
| `PLATFORM_XFYUN_API_SECRET` | 控制台的 APISecret（签名密钥，不是 APIKey）；兼容旧名 `PLATFORM_XFYUN_SECRET_KEY` |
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
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .config import load_env

load_env()
from typing import Any

APP_ID = os.getenv("PLATFORM_XFYUN_APP_ID", "").strip()
# 标准版只需要 APP_ID + APISecret 两个值，两个名字都认，避免用户照着控制台找不到变量
SECRET_KEY = (
    os.getenv("PLATFORM_XFYUN_API_SECRET", "").strip()
    or os.getenv("PLATFORM_XFYUN_SECRET_KEY", "").strip()
)
BASE = os.getenv("PLATFORM_XFYUN_LFASR_BASE", "https://raasr.xfyun.cn").rstrip("/")
LANGUAGE = os.getenv("PLATFORM_XFYUN_LANGUAGE", "cn").strip() or "cn"
TIMEOUT = float(os.getenv("PLATFORM_XFYUN_TIMEOUT", "60"))

# 讯飞文档中的任务状态：1 上传中 / 2 处理中 / 3 转写中 / 4 转写完成 / 9 转写失败
STATUS_TEXT = {
    "0": "排队中",
    "1": "上传中",
    "2": "转写中",
    "3": "转写中",
    "4": "完成",
    "9": "失败",
}

# 讯飞 task 的 failType，只列常见的几种，其余原样显示数字
FAIL_TYPES = {
    1: "音频格式不支持",
    2: "音频时长或大小超限",
    3: "上传文件为空",
    4: "转写引擎异常",
    6: "音频中没有有效语音",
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


def _post_audio(url: str, fields: dict[str, str], data: bytes) -> dict:
    """讯飞标准版要求：参数走 query string，音频直接当请求体（不是 multipart），
    否则服务端会回 `fileSize ... is not match actual size:0`（错误码 100003）。"""
    full = f"{url}?{urllib.parse.urlencode(fields)}"
    req = urllib.request.Request(full, data=data, method="POST")
    req.add_header("Content-Type", "application/octet-stream")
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


def _desc(resp: dict) -> str:
    """讯飞的错误描述在 descInfo，早期版本叫 desc/message。"""
    return str(resp.get("descInfo") or resp.get("desc") or resp.get("message") or "")


def submit(filename: str, data: bytes, duration_ms: int = 0) -> Task:
    """上传音频并提交转写任务。未配置密钥时返回 unconfigured，不抛异常。"""
    if not enabled():
        return Task(
            order_id="",
            status="unconfigured",
            status_text="未配置讯飞密钥",
            raw={"hint": "在 backend/.env 填 PLATFORM_XFYUN_APP_ID 与 PLATFORM_XFYUN_API_SECRET"},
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
        resp = _post_audio(f"{BASE}/v2/api/upload", fields, data)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return Task("", "error", f"提交失败：{type(exc).__name__}", {"error": str(exc)})

    code = str(resp.get("code", ""))
    # 讯飞把业务数据放在 content 里（早期文档写的是 data），两个都认
    payload = resp.get("content") or resp.get("data") or {}
    order_id = str(payload.get("orderId") or "")
    if code != "000000" or not order_id:
        return Task(
            order_id="",
            status="error",
            status_text=f"提交失败：{_desc(resp) or code or '未知错误'}",
            raw=resp,
        )
    return Task(order_id, "submitted", "已提交，等待转写", resp)


def fetch(order_id: str) -> Task:
    """轮询任务；完成时文本放在 raw["text"]。

    与 upload 一样，参数必须走 query string，放 JSON body 会回 `appId illegal`。
    返回结构：{"code":"000000","content":{"orderInfo":{"status":..,"failType":..},"orderResult":"..."}}
    """
    if not enabled():
        return Task(order_id, "unconfigured", "未配置讯飞密钥", {})

    ts = str(int(time.time()))
    query = urllib.parse.urlencode(
        {
            "appId": APP_ID,
            "signa": _signa(ts),
            "ts": ts,
            "orderId": order_id,
            "resultType": "transfer",
        }
    )
    req = urllib.request.Request(f"{BASE}/v2/api/getResult?{query}", data=b"", method="POST")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "ignore")[:120]
        except Exception:
            pass
        return Task(order_id, "error", f"查询失败：HTTP {exc.code} {detail}", {})
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return Task(order_id, "error", f"查询失败：{type(exc).__name__} {exc}", {})

    code = str(data.get("code", ""))
    if code != "000000":
        return Task(order_id, "error", f"查询失败：{_desc(data) or code}", data)

    payload = data.get("content") or data.get("data") or {}
    info = payload.get("orderInfo") or {}
    state = str(info.get("status", ""))
    fail_type = info.get("failType")
    text = extract_text(payload.get("orderResult"))

    if text:
        return Task(order_id, "4", "完成", {"text": text, "raw": data})
    if state == "9" or (fail_type not in (None, 0, "0")):
        reason = FAIL_TYPES.get(int(fail_type), f"转写失败（failType={fail_type}）") if fail_type is not None else "转写失败"
        return Task(order_id, "9", reason, {"raw": data})
    return Task(order_id, state or "3", STATUS_TEXT.get(state, "转写中"), {"raw": data})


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
