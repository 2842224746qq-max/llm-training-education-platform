"""依赖注入：数据库会话、当前登录用户与角色校验。"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from .db import get_db
from .models import User
from .security import decode_token

DB = Annotated[Session, Depends(get_db)]


def _extract_token(request: Request) -> str | None:
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.cookies.get("access_token")


def get_current_user(request: Request, db: DB) -> User:
    token = _extract_token(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="未登录或登录已过期",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_token(token)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录凭证无效",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = db.get(User, int(payload["sub"]))
    if user is None:
        raise HTTPException(status_code=401, detail="用户不存在")
    if user.status != "active":
        raise HTTPException(status_code=403, detail="账号已停用，请联系管理员")
    # 记录活跃时间，用于在线教师 / 学生统计（30 秒内不重复写库）
    moment = datetime.now().replace(microsecond=0)
    if user.last_seen is None or (moment - user.last_seen).total_seconds() > 30:
        user.last_seen = moment
        db.commit()
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def optional_user(request: Request, db: DB) -> User | None:
    """公开接口的可选登录态：带有效 token 时返回用户，否则返回 None。"""
    token = _extract_token(request)
    if not token:
        return None
    payload = decode_token(token)
    if payload is None:
        return None
    user = db.get(User, int(payload["sub"]))
    if user is None or user.status != "active":
        return None
    return user


OptionalUser = Annotated[User | None, Depends(optional_user)]


def require_roles(*roles: str):
    def checker(user: CurrentUser) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="无权执行该操作")
        return user

    return checker


AdminOnly = Annotated[User, Depends(require_roles("admin"))]
Staff = Annotated[User, Depends(require_roles("admin", "teacher"))]
