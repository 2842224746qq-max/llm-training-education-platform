"""语音接口：讯飞录音文件转写（ASR，标准版）+ 在线语音合成（TTS，带音色库）。

流程与界面对应：

1. 前端上传音频 → 这里落 OSS → 拿 `file_key`
2. `POST /api/voice/transcribe` 提交转写任务（讯飞异步），立刻返回任务 id
3. 前端轮询 `GET /api/voice/tasks/{id}`，完成时拿到文本
4. `POST /api/voice/tts` 把任意文本合成 mp3，结果同样落 OSS，前端直接用 <audio> 播放

未配置讯飞密钥时三个接口都不会 500，而是返回 `status=unconfigured` 与原因。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, UploadFile
from sqlalchemy import desc, select

from .. import storage, tts, voice
from ..deps import DB, CurrentUser
from ..models import VoiceTask, now
from ..schemas import TtsIn, TtsOut, VoiceTaskList, VoiceTaskOut

router = APIRouter(prefix="/api/voice", tags=["语音模型"])

FINISHED = {"4", "9", "error", "unconfigured"}


def _to_out(item: VoiceTask) -> VoiceTaskOut:
    return VoiceTaskOut(
        id=item.id,
        order_id=item.order_id,
        filename=item.filename,
        file_url=item.file_url,
        storage=item.storage,
        duration_ms=item.duration_ms,
        status=item.status,
        status_text=item.status_text,
        text=item.text,
        created_at=item.created_at,
    )


@router.get("/status", response_model=dict)
def asr_status(user: CurrentUser) -> dict:
    return {
        "asr": voice.status(),
        "tts": tts.status(),
        "storage": storage.status(),
    }


@router.get("/voices", response_model=dict)
def list_voices(user: CurrentUser) -> dict:
    """音色库：内置常用发音人；更多音色在讯飞控制台下载后按编码使用。"""
    return {
        "configured": tts.enabled(),
        "items": tts.voices(),
        "hint": "更多音色在讯飞控制台「音色库」下载/添加后，把发音人编码填入自定义项即可",
    }


@router.post("/transcribe", response_model=VoiceTaskOut)
async def transcribe(
    user: CurrentUser, db: DB, file: UploadFile, duration_ms: int = 0
) -> VoiceTaskOut:
    """上传音频并提交转写任务；音频同时落 OSS，便于回放与留档。"""
    name = file.filename or "audio.mp3"
    data = await file.read()
    if not data:
        raise HTTPException(status_code=422, detail="音频为空")
    if len(data) > 100 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="音频超过 100 MB，请先转成 mp3 或切片")

    stored = storage.put(name, data, "application/octet-stream")
    task = voice.submit(name, data, duration_ms)

    item = VoiceTask(
        user_id=user.id,
        order_id=task.order_id,
        filename=name,
        file_key=stored.key,
        file_url=stored.url,
        storage=stored.storage,
        duration_ms=max(0, duration_ms),
        status=task.status,
        status_text=task.status_text,
        text=str(task.raw.get("text") or ""),
        raw_json=str(task.raw)[:8000],
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return _to_out(item)


@router.get("/tasks", response_model=VoiceTaskList)
def list_tasks(user: CurrentUser, db: DB, limit: int = 20) -> VoiceTaskList:
    stmt = select(VoiceTask).order_by(desc(VoiceTask.id)).limit(max(1, min(limit, 100)))
    if user.role not in ("admin", "teacher"):
        stmt = (
            select(VoiceTask)
            .where(VoiceTask.user_id == user.id)
            .order_by(desc(VoiceTask.id))
            .limit(max(1, min(limit, 100)))
        )
    rows = db.scalars(stmt).all()
    return VoiceTaskList(items=[_to_out(r) for r in rows], total=len(rows))


@router.get("/tasks/{task_id}", response_model=VoiceTaskOut)
def get_task(task_id: int, user: CurrentUser, db: DB) -> VoiceTaskOut:
    """查任务；未完成时顺带向讯飞轮询一次并落库。"""
    item = db.get(VoiceTask, task_id)
    if item is None or (item.user_id != user.id and user.role not in ("admin", "teacher")):
        raise HTTPException(status_code=404, detail="任务不存在")

    if item.status not in FINISHED and voice.enabled():
        result = voice.fetch(item.order_id)
        if result.status == "4" or result.status in ("9", "error"):
            item.status = result.status
            item.status_text = result.status_text
            item.text = str(result.raw.get("text") or item.text)
            item.raw_json = str(result.raw)[:8000]
            item.updated_at = now()
            db.commit()
            db.refresh(item)
        elif result.status != item.status:
            item.status = result.status
            item.status_text = result.status_text
            item.updated_at = now()
            db.commit()
            db.refresh(item)
    return _to_out(item)


@router.post("/tts", response_model=TtsOut)
def synthesize(payload: TtsIn, user: CurrentUser) -> TtsOut:
    """文本转语音：合成结果上传 OSS（或本地），返回可直接播放的地址。"""
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="合成文本不能为空")
    if len(text) > 2000:
        raise HTTPException(status_code=422, detail="单次合成请控制在 2000 字以内（讯飞单次上限）")

    speech = tts.synthesize(
        text,
        vcn=payload.vcn or "xiaoyan",
        speed=payload.speed,
        volume=payload.volume,
        pitch=payload.pitch,
    )
    if speech.status != "ok":
        return TtsOut(
            status=speech.status,
            message=speech.message,
            vcn=speech.vcn,
            url="",
            size=0,
            storage="",
        )

    mime = "audio/wav" if speech.format == "wav" else "audio/mpeg"
    stored = storage.put(f"tts-{speech.vcn}.{speech.format}", speech.audio, mime)
    return TtsOut(
        status="ok",
        message="",
        vcn=speech.vcn,
        url=stored.url,
        size=stored.size,
        storage=stored.storage,
    )
