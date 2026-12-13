"""认证接口：登录、当前用户、退出。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from ..deps import CurrentUser, DB
from ..models import User
from ..schemas import LoginRequest, LoginResponse, UserOut
from ..security import create_token, verify_password

router = APIRouter(prefix="/api/auth", tags=["认证"])


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, db: DB) -> LoginResponse:
    username = payload.username.strip()
    user = db.scalar(select(User).where(User.username == username))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    if user.status != "active":
        raise HTTPException(status_code=403, detail="账号已停用，请联系管理员")

    from ..models import now

    user.last_seen = now()
    db.commit()
    token = create_token(user.id, user.username, user.role)
    return LoginResponse(access_token=token, user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.post("/logout")
def logout(user: CurrentUser) -> dict[str, bool]:
    # 无状态 JWT：前端丢弃 token 即可；这里保留接口用于记录与前端统一调用
    return {"ok": True}
