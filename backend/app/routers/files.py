"""文件接口：上传到 OSS（未配置则落本地），再供视觉 / 语音 / 全模态模型取用。

云端模型只能吃 URL，所以这里统一返回 `key` 与 `url`：
前端把 `key` 交给后端，后端用 `storage.url_for()` 重新签名，避免签名过期和任意 URL 注入。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse

from .. import storage
from ..deps import CurrentUser
from ..schemas import FileOut

router = APIRouter(prefix="/api/files", tags=["文件存储"])

MAX_BYTES = 100 * 1024 * 1024  # 单文件 100 MB，够放一段教学录屏

ALLOWED_SUFFIX = {
    # 图片
    ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif",
    # 音频
    ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".webm", ".pcm",
    # 视频
    ".mp4", ".mov", ".mkv",
    # 文档（智能体 / 教材上传预留）
    ".pdf", ".ppt", ".pptx", ".doc", ".docx", ".txt", ".md",
}

CONTENT_TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".webp": "image/webp", ".bmp": "image/bmp", ".gif": "image/gif",
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4",
    ".aac": "audio/aac", ".flac": "audio/flac", ".ogg": "audio/ogg",
    ".webm": "audio/webm", ".pcm": "audio/L16",
    ".mp4": "video/mp4", ".mov": "video/quicktime", ".mkv": "video/x-matroska",
    ".pdf": "application/pdf",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain", ".md": "text/markdown",
}


def _content_type(filename: str) -> str:
    from pathlib import Path

    return CONTENT_TYPES.get(Path(filename).suffix.lower(), "application/octet-stream")


@router.get("/status", response_model=dict)
def file_status(user: CurrentUser) -> dict:
    """前端据此显示文件去向：OSS 还是本地落盘。"""
    return storage.status()


@router.post("/upload", response_model=FileOut)
async def upload(user: CurrentUser, file: UploadFile) -> FileOut:
    from pathlib import Path

    name = file.filename or "file"
    suffix = Path(name).suffix.lower()
    if suffix not in ALLOWED_SUFFIX:
        raise HTTPException(status_code=422, detail=f"不支持的文件类型：{suffix or '未知'}")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=422, detail="文件为空")
    if len(data) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="文件超过 100 MB，请先压缩或切片")

    stored = storage.put(name, data, _content_type(name))
    return FileOut(key=stored.key, url=stored.url, size=stored.size, storage=stored.storage)


@router.get("/local/{key:path}", include_in_schema=False)
def serve_local(key: str):
    """本地兜底存储的读取入口；OSS 模式下不会走到这里。"""
    path = storage.local_path(key)
    if path is None:
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(path)
