"""在线编程接口：题目、提交运行、运行记录。

代码永远不在 Web 进程里执行：交给 `app.coding`，它优先送远端 Docker 沙箱
（`PLATFORM_SANDBOX_URL`，经 SSH 隧道），沙箱不可达时降级为本机受限子进程。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import desc, select

from .. import coding
from ..deps import DB, CurrentUser
from ..models import CodeProblem, CodeRun, now
from ..schemas import CodeRunRequest

router = APIRouter(prefix="/api/code", tags=["在线编程"])


def _problem_dict(item: CodeProblem) -> dict:
    return {
        "id": item.id,
        "title": item.title,
        "description": item.description,
        "difficulty": item.difficulty,
        "template": item.template,
        "stdin": item.stdin,
        "expected": item.expected,
    }


@router.get("/status")
def sandbox_status(_: CurrentUser) -> dict:
    """界面用它显示“容器隔离中 / 已降级本机执行”。"""
    return coding.sandbox_health()


@router.get("/problems")
def list_problems(db: DB, _: CurrentUser) -> list[dict]:
    rows = db.scalars(select(CodeProblem).order_by(CodeProblem.id)).all()
    return [_problem_dict(item) for item in rows]


@router.get("/problems/{problem_id}")
def problem_detail(problem_id: int, db: DB, _: CurrentUser) -> dict:
    item = db.get(CodeProblem, problem_id)
    if item is None:
        raise HTTPException(status_code=404, detail="题目不存在")
    return _problem_dict(item)


@router.post("/run")
def run_code(payload: CodeRunRequest, db: DB, user: CurrentUser) -> dict:
    problem = db.get(CodeProblem, payload.problem_id)
    if problem is None:
        raise HTTPException(status_code=404, detail="题目不存在")
    result = coding.run(
        code=payload.code,
        stdin_text=payload.stdin if payload.stdin is not None else problem.stdin,
        expected=problem.expected,
        timeout_sec=payload.timeout_sec or None,
        mode=payload.mode,
        retry=payload.retry,
    )
    record = CodeRun(
        problem_id=problem.id,
        user_id=user.id,
        code=payload.code[:20000],
        status=result["status"],
        stdout=result["stdout"],
        stderr=result["stderr"],
        passed=1 if result["passed"] else 0,
        backend=result["backend"],
        duration_ms=result["duration_ms"],
        created_at=now(),
    )
    db.add(record)
    db.commit()
    return {
        "id": record.id,
        "status": result["status"],
        "passed": result["passed"],
        "stdout": result["stdout"],
        "stderr": result["stderr"],
        "duration_ms": result["duration_ms"],
        "backend": result["backend"],
        "degraded": bool(result.get("degraded")),
        "remote_failed": bool(result.get("remote_failed")),
        "expected": problem.expected,
    }


@router.get("/runs")
def list_runs(db: DB, user: CurrentUser, limit: int = Query(default=20, ge=1, le=100)) -> list[dict]:
    stmt = select(CodeRun).order_by(desc(CodeRun.id)).limit(limit)
    if user.role == "student":
        stmt = stmt.where(CodeRun.user_id == user.id)
    rows = db.scalars(stmt).all()
    return [
        {
            "id": r.id,
            "problem_id": r.problem_id,
            "user_id": r.user_id,
            "status": r.status,
            "passed": bool(r.passed),
            "backend": r.backend,
            "duration_ms": r.duration_ms,
            "created_at": r.created_at,
        }
        for r in rows
    ]
