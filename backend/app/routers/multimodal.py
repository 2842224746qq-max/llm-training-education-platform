"""视觉与全模态接口：前端先上传文件拿 `file_key`，这里再解析成模型能访问的地址。

解析顺序见 `multimodal` 模块说明：OSS 签名 URL → 本地 data URI → 直接给的 media_url。
库里只存对象名，每次调用现签，避免把过期地址交给模型。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from .. import multimodal, storage
from ..deps import CurrentUser
from ..schemas import MediaReply, MediaRequest

router = APIRouter(prefix="/api/multimodal", tags=["视觉与全模态"])


def _resolve(payload: MediaRequest) -> str:
    if payload.media_url:
        return payload.media_url
    if not payload.file_key:
        return ""
    if storage.oss_enabled():
        url = storage.url_for(payload.file_key)
        if not url:
            raise HTTPException(status_code=400, detail="生成 OSS 访问地址失败，请重新上传")
        return url

    path = storage.local_path(payload.file_key)
    if path is None:
        raise HTTPException(status_code=404, detail="文件不存在，请重新上传")
    try:
        return multimodal.data_uri(path)
    except ValueError as exc:
        raise HTTPException(
            status_code=413, detail=f"{exc}；或在 backend/.env 配置 OSS 后重试"
        ) from exc


@router.get("/status", response_model=dict)
def media_status(user: CurrentUser) -> dict:
    return {**multimodal.status(), "storage": storage.status()}


@router.post("/vision", response_model=MediaReply)
def vision(payload: MediaRequest, user: CurrentUser) -> MediaReply:
    """视觉理解：传 `file_key`（图片）或 `media_url`，再给一句提示词。"""
    url = _resolve(payload)
    if not url:
        raise HTTPException(status_code=422, detail="请先上传图片或提供图片地址")
    return MediaReply(**multimodal.describe_image(payload.prompt, url).as_dict())


@router.post("/omni", response_model=MediaReply)
def omni(payload: MediaRequest, user: CurrentUser) -> MediaReply:
    """全模态：图片 / 音频 / 视频 + 文本一起送进模型。"""
    kind = payload.media_kind if payload.media_kind in ("image", "audio", "video") else "image"
    url = _resolve(payload)
    if not url:
        raise HTTPException(status_code=422, detail="请先上传文件或提供地址")
    return MediaReply(**multimodal.omni_chat(payload.prompt, url, kind).as_dict())
