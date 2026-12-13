"""系统健康监控接口：CPU / GPU 曲线、仪表盘数据、存储使用率。"""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from ..config import ONLINE_WINDOW_SECONDS
from ..deps import CurrentUser, DB
from ..models import User
from .. import monitoring

router = APIRouter(prefix="/api/system", tags=["系统监控"])


def _online_condition(db: DB) -> tuple[int, int]:
    threshold = datetime.now() - timedelta(seconds=ONLINE_WINDOW_SECONDS)
    online_teachers = db.scalar(
        select(func.count())
        .select_from(User)
        .where(User.role == "teacher", User.last_seen >= threshold)
    ) or 0
    online_students = db.scalar(
        select(func.count())
        .select_from(User)
        .where(User.role == "student", User.last_seen >= threshold)
    ) or 0
    return online_teachers, online_students


@router.get("/overview")
def overview(db: DB, _: CurrentUser) -> dict:
    _, cpu, gpu = monitoring.sample()
    teachers = db.scalar(
        select(func.count()).select_from(User).where(User.role == "teacher")
    ) or 0
    students = db.scalar(
        select(func.count()).select_from(User).where(User.role == "student")
    ) or 0
    online_teachers, online_students = _online_condition(db)
    return {
        "teachers": teachers,
        "students": students,
        "online_teachers": online_teachers,
        "online_students": online_students,
        "cpu": cpu,
        "gpu": gpu,
        "storage": monitoring.storage(),
        "sampled_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


@router.get("/history")
def history(_: CurrentUser, points: int = Query(default=30, ge=2, le=180)) -> dict:
    return monitoring.history(points)


@router.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "llm-teaching-platform", "cpu": monitoring.cpu_percent()}
