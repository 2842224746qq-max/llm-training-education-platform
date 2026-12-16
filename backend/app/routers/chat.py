"""大模型应用接口：文本对话、模型清单、调用记录、会话反馈。

调用链：前端 → 本路由 → `app.ai`（Ollama / OpenAI 兼容接口 / 演示引擎）。
每次调用都落一条 `ChatLog`，既供「调用记录」页面展示，也支撑课程中的参数对比实验。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from sqlalchemy import desc, select

from .. import ai
from ..deps import DB, CurrentUser
from ..models import ChatLog, ChatMessage, ChatSession, now
from ..schemas import (
    ChatLogList,
    ChatLogOut,
    ChatReply,
    ChatRequest,
    FeedbackIn,
    ModelCard,
    ModelList,
    SessionCreate,
    SessionList,
    SessionOut,
)

router = APIRouter(prefix="/api/chat", tags=["大模型应用"])

# 模型广场里展示的模型。真实调用统一走 `app.ai` 的后端，这里只负责描述与推荐场景。
MODELS: list[ModelCard] = [
    ModelCard(
        id="text-chat",
        name="通用对话模型",
        kind="text",
        provider="本地 / 在线",
        params="7B 级别",
        summary="文本问答、写作润色、概念讲解，适合通识课课堂演示与课后练习。",
        scenes=["课堂问答", "概念讲解", "课后练习"],
        priority="优先级 1",
    ),
    ModelCard(
        id="reason-chat",
        name="推理增强模型",
        kind="text",
        provider="本地 / 在线",
        params="7B 级别",
        summary="带思考链路，适合数学推理、代码解释等需要分步推导的任务。",
        scenes=["数学推理", "代码解释"],
        priority="优先级 1",
    ),
    ModelCard(
        id="vision-chat",
        name="视觉理解模型",
        kind="vision",
        provider="在线接口",
        params="多模态",
        summary="上传图片后描述画面、提取图表数据、讲解神经网络结构图。",
        scenes=["图表识别", "结构图讲解"],
        priority="优先级 1",
    ),
    ModelCard(
        id="agent-course",
        name="课程问答智能体",
        kind="agent",
        provider="RAG",
        params="内置模板",
        summary="上传教材 PDF/PPT 后检索作答，用于对比有 RAG 与无 RAG 的回答差异。",
        scenes=["教材问答", "RAG 对比"],
        priority="优先级 3",
    ),
]


# 模型广场里的卡片 id 是展示用的抽象名，不能直接当模型名发给网关
CARD_IDS = {"text-chat", "reason-chat", "vision-chat", "agent-course"}


def _resolve_model(name: str) -> str | None:
    name = (name or "").strip()
    return None if not name or name in CARD_IDS else name


def _to_log(item: ChatLog) -> ChatLogOut:
    return ChatLogOut(
        id=item.id,
        model=item.model,
        provider=item.provider,
        temperature=item.temperature,
        prompt_chars=item.prompt_chars,
        reply_chars=item.reply_chars,
        latency_ms=item.latency_ms,
        prompt_tokens=item.prompt_tokens,
        completion_tokens=item.completion_tokens,
        created_at=item.created_at,
    )


def _to_session(item: ChatSession) -> SessionOut:
    return SessionOut(
        id=item.id,
        title=item.title,
        model=item.model,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


@router.get("/models", response_model=ModelList)
def list_models(user: CurrentUser) -> ModelList:
    """模型广场：能力卡片 + 当前实际生效的后端。"""
    backend = ai.status()
    return ModelList(
        backend_provider=backend["provider"],
        backend_model=backend["model"],
        backend_online=backend["online"],
        items=MODELS,
    )


@router.get("/models/available", response_model=dict)
def available_models(user: CurrentUser) -> dict:
    """当前网关实际可用的模型清单，供「模型自选」下拉框使用。"""
    items = ai.list_models()
    backend = ai.status()
    return {
        # 默认选中当前真正在用的后端（本地模型起来时就是本地模型）
        "default": backend["model"],
        "provider": backend["provider"],
        "total": len(items),
        "items": items,
    }


@router.get("/sessions", response_model=SessionList)
def list_sessions(user: CurrentUser, db: DB) -> SessionList:
    rows = db.scalars(
        select(ChatSession)
        .where(ChatSession.user_id == user.id)
        .order_by(desc(ChatSession.updated_at))
        .limit(50)
    ).all()
    return SessionList(items=[_to_session(r) for r in rows])


@router.post("/sessions", response_model=SessionOut)
def create_session(payload: SessionCreate, user: CurrentUser, db: DB) -> SessionOut:
    title = payload.title.strip() or "新的对话"
    item = ChatSession(user_id=user.id, title=title[:64], model=payload.model)
    db.add(item)
    db.commit()
    db.refresh(item)
    return _to_session(item)


@router.delete("/sessions/{session_id}", response_model=dict)
def delete_session(session_id: int, user: CurrentUser, db: DB) -> dict:
    item = db.get(ChatSession, session_id)
    if item is None or item.user_id != user.id:
        raise HTTPException(status_code=404, detail="会话不存在")
    db.delete(item)
    db.commit()
    return {"ok": True}


@router.get("/sessions/{session_id}/messages", response_model=dict)
def list_messages(session_id: int, user: CurrentUser, db: DB) -> dict:
    item = db.get(ChatSession, session_id)
    if item is None or item.user_id != user.id:
        raise HTTPException(status_code=404, detail="会话不存在")
    rows = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id)
    ).all()
    return {
        "items": [
            {
                "id": r.id,
                "role": r.role,
                "content": r.content,
                "provider": r.provider,
                "model": r.model,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }


@router.post("", response_model=ChatReply)
def send_message(payload: ChatRequest, user: CurrentUser, db: DB) -> ChatReply:
    """一次对话请求：可带会话 id 以续接上下文，不带则自动新建会话。"""
    prompt = payload.message.strip()
    if not prompt:
        raise HTTPException(status_code=422, detail="问题不能为空")
    if len(prompt) > 4000:
        raise HTTPException(status_code=422, detail="单次提问请控制在 4000 字以内")

    session: ChatSession | None = None
    if payload.session_id:
        session = db.get(ChatSession, payload.session_id)
        if session is None or session.user_id != user.id:
            raise HTTPException(status_code=404, detail="会话不存在")
    else:
        session = ChatSession(user_id=user.id, title=prompt[:24], model=payload.model)
        db.add(session)
        db.flush()

    history = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.session_id == session.id)
        .order_by(desc(ChatMessage.id))
        .limit(12)
    ).all()

    messages: list[dict] = []
    system = payload.system.strip() or "你是面向院校学生的助教，用简洁中文回答，必要时给出示例。"
    messages.append({"role": "system", "content": system})
    for row in reversed(history):
        messages.append({"role": row.role, "content": row.content})
    messages.append({"role": "user", "content": prompt})

    result = ai.chat(
        messages,
        temperature=payload.temperature,
        max_tokens=payload.max_tokens,
        model=_resolve_model(payload.model),
    )

    db.add(ChatMessage(session_id=session.id, role="user", content=prompt))
    db.add(
        ChatMessage(
            session_id=session.id,
            role="assistant",
            content=result.reply,
            provider=result.provider,
            model=result.model,
        )
    )
    session.updated_at = now()
    session.model = payload.model or session.model
    if session.title == "新的对话":
        session.title = prompt[:24]

    log = ChatLog(
        user_id=user.id,
        session_id=session.id,
        model=payload.model,
        provider=result.provider,
        temperature=payload.temperature,
        max_tokens=payload.max_tokens,
        prompt_chars=len(prompt),
        reply_chars=len(result.reply),
        latency_ms=result.latency_ms,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
    )
    db.add(log)
    db.commit()
    db.refresh(log)

    return ChatReply(
        session_id=session.id,
        log_id=log.id,
        reply=result.reply,
        feedback=0,
        **result.as_dict(prompt),
    )


@router.post("/{log_id}/feedback", response_model=dict)
def set_feedback(log_id: int, payload: FeedbackIn, user: CurrentUser, db: DB) -> dict:
    """回答评分 👍/👎：对应课程里“评分构成反馈数据集”的环节。"""
    log = db.get(ChatLog, log_id)
    if log is None or log.user_id != user.id:
        raise HTTPException(status_code=404, detail="调用记录不存在")
    log.feedback = payload.value
    db.commit()
    return {"ok": True, "feedback": log.feedback}


@router.get("/logs", response_model=ChatLogList)
def list_logs(user: CurrentUser, db: DB, limit: int = 20) -> ChatLogList:
    """调用记录：学生看自己的，管理员与教师看全部。"""
    stmt = select(ChatLog).order_by(desc(ChatLog.id)).limit(max(1, min(limit, 100)))
    if user.role not in ("admin", "teacher"):
        stmt = (
            select(ChatLog)
            .where(ChatLog.user_id == user.id)
            .order_by(desc(ChatLog.id))
            .limit(max(1, min(limit, 100)))
        )
    rows = db.scalars(stmt).all()
    return ChatLogList(items=[_to_log(r) for r in rows], total=len(rows))
