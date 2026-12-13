"""文件存储：默认走阿里云 OSS，未配置时落本地磁盘，保证离线也能演示。

配置写在环境变量或 `backend/.env`：

| 变量 | 说明 |
| --- | --- |
| `PLATFORM_OSS_ENDPOINT` | 如 `oss-cn-hangzhou.aliyuncs.com` |
| `PLATFORM_OSS_BUCKET` | 存储桶名 |
| `PLATFORM_OSS_KEY_ID` | AccessKey ID |
| `PLATFORM_OSS_KEY_SECRET` | AccessKey Secret |
| `PLATFORM_OSS_PREFIX` | 对象前缀，默认 `uploads/` |
| `PLATFORM_OSS_STS_TOKEN` | 使用 STS 临时凭证时填写（可选） |
| `PLATFORM_OSS_SIGNED_TTL` | 私有桶签名 URL 有效期（秒），默认 3600 |

私有桶下返回的是带签名的临时地址，不依赖桶的读权限；公开桶直接拼接 URL。
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import DATA_DIR, load_env

load_env()

OSS_ENDPOINT = os.getenv("PLATFORM_OSS_ENDPOINT", "").strip()
OSS_BUCKET = os.getenv("PLATFORM_OSS_BUCKET", "").strip()
OSS_KEY_ID = os.getenv("PLATFORM_OSS_KEY_ID", "").strip()
OSS_KEY_SECRET = os.getenv("PLATFORM_OSS_KEY_SECRET", "").strip()
OSS_PREFIX = os.getenv("PLATFORM_OSS_PREFIX", "uploads/").strip()
OSS_STS_TOKEN = os.getenv("PLATFORM_OSS_STS_TOKEN", "").strip()
OSS_SIGNED_TTL = int(os.getenv("PLATFORM_OSS_SIGNED_TTL", "3600"))

LOCAL_DIR = DATA_DIR / "uploads"


@dataclass
class StoredFile:
    key: str
    url: str
    size: int
    storage: str  # oss / local

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "url": self.url, "size": self.size, "storage": self.storage}


def oss_enabled() -> bool:
    return bool(OSS_ENDPOINT and OSS_BUCKET and OSS_KEY_ID and OSS_KEY_SECRET)


def _bucket():
    """延迟导入 oss2，未装依赖或未配置时不拖慢应用启动。"""
    import oss2

    auth = (
        oss2.StsAuth(OSS_KEY_ID, OSS_KEY_SECRET, OSS_STS_TOKEN)
        if OSS_STS_TOKEN
        else oss2.Auth(OSS_KEY_ID, OSS_KEY_SECRET)
    )
    endpoint = OSS_ENDPOINT
    if not endpoint.startswith("http"):
        endpoint = f"https://{endpoint}"
    return oss2.Bucket(auth, endpoint, OSS_BUCKET)


def build_key(filename: str) -> str:
    """对象名带上随机前缀，避免同名覆盖，也便于按日期归档。"""
    from datetime import datetime

    suffix = Path(filename or "file").suffix.lower() or ".bin"
    return f"{OSS_PREFIX}{datetime.now():%Y%m%d}/{uuid.uuid4().hex}{suffix}"


def put(filename: str, data: bytes, content_type: str = "application/octet-stream") -> StoredFile:
    key = build_key(filename)
    if oss_enabled():
        try:
            bucket = _bucket()
            bucket.put_object(key, data, headers={"Content-Type": content_type})
            # 私有桶用签名地址；公开桶签名地址同样可用，所以统一走签名
            # slash_safe=True：对象名里的 / 不能编码成 %2F，否则 OSS 按字面量找 key 会 404
            url = bucket.sign_url("GET", key, OSS_SIGNED_TTL, slash_safe=True)
            return StoredFile(key=key, url=url, size=len(data), storage="oss")
        except Exception as exc:  # 上传失败不应让业务请求 500，退回本地并保留原因
            local = _put_local(key, data)
            local.storage = f"local(oss-failed: {type(exc).__name__})"
            return local
    return _put_local(key, data)


def _put_local(key: str, data: bytes) -> StoredFile:
    target = LOCAL_DIR / key
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return StoredFile(key=key, url=f"/api/files/local/{key}", size=len(data), storage="local")


def url_for(key: str) -> str:
    """把对象名换成可访问地址：OSS 走签名 URL，本地走静态路由。"""
    if not key:
        return ""
    if oss_enabled():
        try:
            return _bucket().sign_url("GET", key, OSS_SIGNED_TTL, slash_safe=True)
        except Exception:
            return ""
    return f"/api/files/local/{key}"


def local_path(key: str) -> Path | None:
    """仅允许读取上传目录内的文件，防止 `..` 穿越。"""
    root = LOCAL_DIR.resolve()
    target = (LOCAL_DIR / key).resolve()
    if root not in target.parents and target != root:
        return None
    return target if target.is_file() else None


def status() -> dict:
    return {
        "storage": "oss" if oss_enabled() else "local",
        "bucket": OSS_BUCKET if oss_enabled() else "",
        "endpoint": OSS_ENDPOINT if oss_enabled() else "",
        "prefix": OSS_PREFIX,
    }
