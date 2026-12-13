"""资源分配接口：系统所有资源 / 可用资源 / 用户资源。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select

from ..deps import AdminOnly, CurrentUser, DB
from ..models import Allocation, Resource, User
from ..schemas import AllocationCreate, AllocationList, AllocationOut, ResourceList, ResourceOut

router = APIRouter(prefix="/api/resources", tags=["资源分配"])


def _allocated_map(db: DB) -> dict[int, float]:
    rows = db.execute(
        select(Allocation.resource_id, func.sum(Allocation.amount)).group_by(
            Allocation.resource_id
        )
    ).all()
    return {int(rid): float(total or 0) for rid, total in rows}


def _to_out(resource: Resource, allocated: float) -> ResourceOut:
    total = float(resource.total)
    return ResourceOut(
        id=resource.id,
        name=resource.name,
        type=resource.type,
        total=total,
        unit=resource.unit,
        allocated=round(allocated, 2),
        available=round(max(total - allocated, 0.0), 2),
        total_text=resource.total_text,
        created_at=resource.created_at,
    )


@router.get("", response_model=ResourceList)
def list_resources(db: DB, _: CurrentUser) -> ResourceList:
    allocated = _allocated_map(db)
    rows = db.scalars(select(Resource).order_by(Resource.id)).all()
    items = [_to_out(r, allocated.get(r.id, 0.0)) for r in rows]
    return ResourceList(total=len(items), items=items)


@router.get("/available", response_model=ResourceList)
def available_resources(db: DB, _: CurrentUser) -> ResourceList:
    allocated = _allocated_map(db)
    rows = db.scalars(select(Resource).order_by(Resource.id)).all()
    items = [i for i in (_to_out(r, allocated.get(r.id, 0.0)) for r in rows) if i.available > 0]
    return ResourceList(total=len(items), items=items)


@router.get("/user", response_model=AllocationList)
def user_resources(db: DB, user: CurrentUser, user_id: int | None = None) -> AllocationList:
    target_id = user.id
    if user_id is not None:
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="只能查看本人的资源分配")
        target_id = user_id

    rows = db.execute(
        select(Allocation, Resource, User)
        .join(Resource, Resource.id == Allocation.resource_id)
        .join(User, User.id == Allocation.user_id)
        .where(Allocation.user_id == target_id)
        .order_by(Allocation.id)
    ).all()

    items = [
        AllocationOut(
            id=alloc.id,
            resource_id=res.id,
            resource_name=res.name,
            resource_type=res.type,
            user_id=owner.id,
            user_name=owner.name,
            amount=alloc.amount,
            unit=res.unit,
            amount_text=(
                f"{int(alloc.amount)} {res.unit}"
                if float(alloc.amount).is_integer()
                else f"{alloc.amount:.2f} {res.unit}"
            ),
            created_at=alloc.created_at,
        )
        for alloc, res, owner in rows
    ]
    return AllocationList(total=len(items), items=items)


@router.get("/allocations", response_model=AllocationList)
def all_allocations(db: DB, _: AdminOnly) -> AllocationList:
    """管理员查看全部资源分配记录（用户资源页签）。"""
    rows = db.execute(
        select(Allocation, Resource, User)
        .join(Resource, Resource.id == Allocation.resource_id)
        .join(User, User.id == Allocation.user_id)
        .order_by(Allocation.id.desc())
    ).all()

    def amount_text(amount: float, unit: str) -> str:
        return f"{int(amount)} {unit}" if float(amount).is_integer() else f"{amount:.2f} {unit}"

    items = [
        AllocationOut(
            id=alloc.id,
            resource_id=res.id,
            resource_name=res.name,
            resource_type=res.type,
            user_id=owner.id,
            user_name=owner.name,
            amount=alloc.amount,
            unit=res.unit,
            amount_text=amount_text(alloc.amount, res.unit),
            created_at=alloc.created_at,
        )
        for alloc, res, owner in rows
    ]
    return AllocationList(total=len(items), items=items)


@router.post("/assign", response_model=AllocationOut, status_code=201)
def assign(payload: AllocationCreate, db: DB, admin: AdminOnly) -> AllocationOut:
    resource = db.get(Resource, payload.resource_id)
    if resource is None:
        raise HTTPException(status_code=404, detail="资源不存在")
    target = db.get(User, payload.user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="用户不存在")

    allocated = _allocated_map(db).get(resource.id, 0.0)
    remaining = float(resource.total) - allocated
    if payload.amount > remaining:
        raise HTTPException(
            status_code=400,
            detail=f"可用资源不足，{resource.name} 剩余 {remaining:.2f} {resource.unit}",
        )

    alloc = Allocation(
        resource_id=resource.id, user_id=target.id, amount=payload.amount
    )
    db.add(alloc)
    db.commit()
    db.refresh(alloc)
    return AllocationOut(
        id=alloc.id,
        resource_id=resource.id,
        resource_name=resource.name,
        resource_type=resource.type,
        user_id=target.id,
        user_name=target.name,
        amount=alloc.amount,
        unit=resource.unit,
        amount_text=(
            f"{int(alloc.amount)} {resource.unit}"
            if float(alloc.amount).is_integer()
            else f"{alloc.amount:.2f} {resource.unit}"
        ),
        created_at=alloc.created_at,
    )
