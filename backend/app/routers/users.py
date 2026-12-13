"""用户管理接口：教师 / 学生 / 管理员账号的查询、新增、修改与删除。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import delete as sa_delete
from sqlalchemy import func, or_, select

from ..deps import AdminOnly, CurrentUser, DB
from ..models import Allocation, TeamMember, User
from ..schemas import UserCreate, UserList, UserOut, UserUpdate
from ..security import hash_password

router = APIRouter(prefix="/api/users", tags=["用户管理"])


@router.get("", response_model=UserList)
def list_users(
    db: DB,
    _: AdminOnly,
    role: str | None = None,
    status: str | None = None,
    q: str | None = None,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> UserList:
    stmt = select(User)
    if role:
        stmt = stmt.where(User.role == role)
    if status:
        stmt = stmt.where(User.status == status)
    if q:
        kw = f"%{q.strip()}%"
        stmt = stmt.where(or_(User.username.like(kw), User.name.like(kw)))

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(User.id).offset((page - 1) * size).limit(size)
    ).all()
    return UserList(total=total, items=[UserOut.model_validate(u) for u in rows])


@router.get("/options")
def user_options(
    db: DB,
    _: CurrentUser,
    role: str = "student",
    q: str | None = None,
) -> dict:
    """供队长邀请队员、管理员分配资源时选择账号，只返回最小字段。"""
    stmt = select(User).where(User.status == "active")
    if role:
        stmt = stmt.where(User.role == role)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        stmt = stmt.where(or_(User.username.like(kw), User.name.like(kw)))
    rows = db.scalars(stmt.order_by(User.id).limit(100)).all()
    return {
        "items": [
            {"id": u.id, "username": u.username, "name": u.name, "school": u.school}
            for u in rows
        ]
    }


@router.get("/{user_id}", response_model=UserOut)
def get_user(user_id: int, db: DB, _: AdminOnly) -> UserOut:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    return UserOut.model_validate(user)


@router.post("", response_model=UserOut, status_code=201)
def create_user(payload: UserCreate, db: DB, admin: AdminOnly) -> UserOut:
    if db.scalar(select(User).where(User.username == payload.username)):
        raise HTTPException(status_code=409, detail="用户名已存在")
    user = User(
        username=payload.username,
        name=payload.name,
        role=payload.role,
        email=payload.email,
        phone=payload.phone,
        school=payload.school,
        status="active",
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: int, payload: UserUpdate, db: DB, admin: AdminOnly) -> UserOut:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")

    data = payload.model_dump(exclude_unset=True)
    password = data.pop("password", None)
    if data.get("role") and user.role == "admin" and data["role"] != "admin":
        _ensure_not_last_admin(db, user)
    for field, value in data.items():
        setattr(user, field, value)
    if password:
        user.password_hash = hash_password(password)
    db.commit()
    db.refresh(user)
    return UserOut.model_validate(user)


@router.delete("/{user_id}", status_code=204)
def delete_user(user_id: int, db: DB, admin: AdminOnly) -> Response:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="不能删除当前登录账号")
    if user.role == "admin":
        _ensure_not_last_admin(db, user)

    # 一并清理配额与队伍成员关系，避免留下孤儿数据
    db.execute(sa_delete(Allocation).where(Allocation.user_id == user.id))
    db.execute(sa_delete(TeamMember).where(TeamMember.user_id == user.id))
    db.delete(user)
    db.commit()
    return Response(status_code=204)


def _ensure_not_last_admin(db: DB, user: User) -> None:
    admins = db.scalar(
        select(func.count()).select_from(User).where(User.role == "admin")
    ) or 0
    if admins <= 1:
        raise HTTPException(status_code=400, detail="系统至少保留一个管理员账号")
