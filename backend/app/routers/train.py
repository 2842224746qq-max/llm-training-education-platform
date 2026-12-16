"""大模型开发平台接口：LLaMA Factory 探活、数据集、基座模型、训练任务与推理体验。

调用链：前端（#/dev）→ 本路由 → `app.llamafactory` → 服务器上的 llamafactory-cli。
一块 4090 同时只能跑一件事，所以「训练」与「推理服务」互斥，后面用 `_ensure_idle` 挡。
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import desc, select

from .. import llamafactory as lf
from .. import local_llm
from ..config import LF_MODEL_DIRS, LF_RUNS_DIR, LF_SERVE_PORT
from ..deps import DB, CurrentUser, Staff
from ..models import TrainingJob, now
from ..schemas import TrainChatRequest, TrainJobCreate

router = APIRouter(prefix="/api/dev", tags=["大模型开发平台"])

RUNNING = ("starting", "running", "stopping")


# --------------------------------------------------------------------------- 工具


def _sync(job: TrainingJob, db: DB) -> dict:
    """把数据库里的任务与真实进程 / 产物对账，必要时回写状态。"""
    live = lf.job_status(job)
    changed = False
    if live["status"] != job.status and job.status in RUNNING:
        job.status = live["status"]
        job.finished_at = now()
        if live["status"] == "failed":
            job.message = lf.error_message(job.log_path) or "训练异常退出"
        changed = True
    if changed:
        db.commit()
    return live


def _job_dict(job: TrainingJob, live: dict | None = None) -> dict:
    live = live or {"status": job.status, "progress": 0, "epoch": 0.0, "loss": None, "alive": False}
    return {
        "id": job.id,
        "name": job.name,
        "user_id": job.user_id,
        "base_model": job.base_model,
        "model_path": job.model_path,
        "dataset": job.dataset,
        "template": job.template,
        "finetuning_type": job.finetuning_type,
        "quantization_bit": job.quantization_bit,
        "lora_rank": job.lora_rank,
        "cutoff_len": job.cutoff_len,
        "batch_size": job.batch_size,
        "grad_accum": job.grad_accum,
        "learning_rate": job.learning_rate,
        "num_epochs": job.num_epochs,
        "max_samples": job.max_samples,
        "status": live.get("status", job.status),
        "progress": live.get("progress", 0),
        "epoch": live.get("epoch", 0.0),
        "loss": live.get("loss"),
        "alive": live.get("alive", False),
        "has_adapter": live.get("has_adapter", False),
        "message": job.message,
        "pid": job.pid,
        "output_dir": job.output_dir,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
    }


def _ensure_idle(db: DB, ignore_id: int = 0) -> None:
    """GPU 只有一块：训练与推理服务不能同时占用。"""
    serve = lf.serve_status()
    if serve["up"] or serve.get("starting"):
        raise HTTPException(status_code=409, detail="有推理服务在跑，先在「推理体验」里停掉它")
    running = db.scalars(
        select(TrainingJob).where(TrainingJob.status.in_(RUNNING), TrainingJob.id != ignore_id)
    ).all()
    alive = [job for job in running if lf.pid_alive(job.pid)]
    if alive:
        raise HTTPException(status_code=409, detail=f"已有训练任务在跑（{alive[0].name}），先停掉它")


def _get_job(db: DB, job_id: int) -> TrainingJob:
    job = db.get(TrainingJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return job


def _check_owner(job: TrainingJob, user) -> None:
    if user.role != "admin" and job.user_id != user.id:
        raise HTTPException(status_code=403, detail="只能操作自己创建的任务")


# --------------------------------------------------------------------------- 概览


@router.get("/overview")
def overview(db: DB, _: CurrentUser) -> dict:
    jobs = db.scalars(select(TrainingJob)).all()
    counts = {"total": len(jobs), "running": 0, "succeeded": 0, "failed": 0}
    for job in jobs:
        live = _sync(job, db)
        if live["status"] in RUNNING:
            counts["running"] += 1
        elif live["status"] == "succeeded":
            counts["succeeded"] += 1
        elif live["status"] in ("failed", "stopped"):
            counts["failed"] += 1

    datasets = lf.list_datasets()
    models = lf.list_models()
    gpu = lf.gpu_stats()
    return {
        "llamafactory": {
            "home": str(lf.LF_HOME),
            "cli": str(lf.LF_CLI),
            "ready": lf.home_ready(),
            "version": lf.version() if lf.home_ready() else "",
            "runs_dir": str(LF_RUNS_DIR),
            "model_dirs": [str(p) for p in LF_MODEL_DIRS],
        },
        "gpu": gpu,
        "disk": lf.disk_usage(),
        "datasets": {"total": len(datasets), "local": sum(1 for d in datasets if d["local"])},
        "models": {"total": len(models)},
        "jobs": counts,
        "serve": lf.serve_status(),
        "local_llm": local_llm.status(),
        "sampled_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


# --------------------------------------------------------------------------- 数据集与模型


@router.get("/datasets")
def datasets(_: CurrentUser) -> list[dict]:
    return lf.list_datasets()


@router.post("/datasets")
async def upload_dataset(
    _: Staff,
    file: UploadFile = File(...),
    name: str = Form(""),
) -> dict:
    """上传 alpaca 格式数据集（JSON 数组），登记进 LLaMA Factory 的 dataset_info.json。"""
    raw = await file.read()
    if len(raw) > 20 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="数据集不超过 20 MB，更大的请直接放到服务器 data 目录")
    label = name.strip() or (file.filename or "custom").rsplit(".", 1)[0]
    try:
        return lf.save_dataset(label, raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/models")
def models(_: CurrentUser) -> list[dict]:
    return lf.list_models()


# --------------------------------------------------------------------------- 训练任务


@router.get("/jobs")
def list_jobs(
    db: DB,
    user: CurrentUser,
    mine: bool = Query(default=False),
    limit: int = Query(default=30, ge=1, le=100),
) -> list[dict]:
    stmt = select(TrainingJob).order_by(desc(TrainingJob.id)).limit(limit)
    if mine and user.role != "admin":
        stmt = stmt.where(TrainingJob.user_id == user.id)
    jobs = db.scalars(stmt).all()
    return [_job_dict(job, _sync(job, db)) for job in jobs]


@router.post("/jobs", status_code=201)
def create_job(payload: TrainJobCreate, db: DB, user: Staff) -> dict:
    """建任务并立刻开跑：写 yaml → 起进程 → 落库。"""
    if not lf.home_ready():
        raise HTTPException(status_code=503, detail=f"没找到 LLaMA Factory：{lf.LF_HOME}")

    model_path = payload.base_model.strip()
    if not model_path.startswith("/"):
        raise HTTPException(status_code=400, detail="基座模型要填服务器上的绝对路径")
    dataset_names = {item["name"] for item in lf.list_datasets()}
    if payload.dataset not in dataset_names:
        raise HTTPException(status_code=400, detail=f"数据集 {payload.dataset} 不存在")
    _ensure_idle(db)
    # 一块 4090 装不下「常驻本地模型 + 训练」，训练优先：
    # 先停本地模型、再清掉可能残留的推理进程（平台重启后 pid 文件可能对不上）
    local_llm.stop()
    lf.kill_stray_servers()

    job = TrainingJob(
        user_id=user.id,
        name=payload.name.strip(),
        base_model=model_path.rstrip("/").split("/")[-1],
        model_path=model_path,
        dataset=payload.dataset,
        template=payload.template or lf.guess_template(model_path),
        finetuning_type=payload.finetuning_type,
        quantization_bit=4 if payload.finetuning_type == "qlora" else 0,
        lora_rank=payload.lora_rank,
        cutoff_len=payload.cutoff_len,
        batch_size=payload.batch_size,
        grad_accum=payload.grad_accum,
        learning_rate=payload.learning_rate,
        num_epochs=payload.num_epochs,
        max_samples=payload.max_samples,
        status="starting",
    )
    db.add(job)
    db.flush()  # 先拿到 id，用 id 命名运行目录

    run_dir = LF_RUNS_DIR / f"job-{job.id}"
    job.run_dir = str(run_dir)
    job.log_path = str(run_dir / "train.log")
    job.output_dir = str(run_dir / "out")
    db.commit()

    started = lf.start_job(job)
    if not started.get("ok"):
        job.status = "failed"
        job.message = started.get("message", "启动失败")[:500]
        job.finished_at = now()
        db.commit()
        raise HTTPException(status_code=500, detail=job.message)

    job.pid = int(started.get("pid") or 0)
    job.status = "running"
    job.started_at = now()
    job.message = started.get("message", "")
    db.commit()
    lf.invalidate_cache()
    return _job_dict(job, _sync(job, db))


@router.get("/jobs/{job_id}")
def job_detail(job_id: int, db: DB, _: CurrentUser) -> dict:
    job = _get_job(db, job_id)
    live = _sync(job, db)
    data = _job_dict(job, live)
    data["metrics"] = lf.parse_metrics(job.log_path)
    return data


@router.get("/jobs/{job_id}/log")
def job_log(job_id: int, db: DB, _: CurrentUser, tail: int = Query(default=200, ge=20, le=2000)) -> dict:
    job = _get_job(db, job_id)
    return {"id": job.id, "log": lf.read_log(job.log_path, tail), "path": job.log_path}


@router.post("/jobs/{job_id}/stop")
def stop_job(job_id: int, db: DB, user: Staff) -> dict:
    job = _get_job(db, job_id)
    _check_owner(job, user)
    result = lf.stop_job(job)
    job.status = "stopped"
    job.finished_at = now()
    job.message = result.get("message", "")
    db.commit()
    return {"ok": result.get("ok", False), "message": job.message, "job": _job_dict(job)}


@router.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: int, db: DB, user: Staff) -> None:
    job = _get_job(db, job_id)
    _check_owner(job, user)
    if job.pid and lf.pid_alive(job.pid):
        raise HTTPException(status_code=409, detail="任务还在跑，先停止再删除")
    db.delete(job)
    db.commit()


# --------------------------------------------------------------------------- 推理体验


@router.get("/serve")
def serve_status(_: CurrentUser) -> dict:
    return lf.serve_status()


@router.post("/serve/stop")
def stop_serve(_: Staff) -> dict:
    """必须写在 /serve/{job_id} 前面，否则 stop 会被当成 job_id。"""
    lf.stop_serve()
    return {"ok": True, "serve": lf.serve_status()}


@router.post("/serve/{job_id}")
def start_serve(job_id: int, db: DB, user: Staff) -> dict:
    job = _get_job(db, job_id)
    _check_owner(job, user)
    live = _sync(job, db)
    if live["status"] != "succeeded":
        raise HTTPException(status_code=409, detail="训练还没成功，暂时没有可加载的适配器")
    _ensure_idle(db, ignore_id=job.id)
    local_llm.stop()  # 同上：适配器推理要独占显存
    result = lf.start_serve(job)
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("message", "推理服务启动失败"))
    return {"ok": True, "message": result.get("message"), "serve": lf.serve_status()}


@router.get("/serve/log")
def serve_log(_: Staff, tail: int = Query(default=120, ge=20, le=1000)) -> dict:
    path = lf.serve_log_path()
    return {"log": lf.read_log(path, tail) if path else "", "path": path}


@router.post("/chat")
def dev_chat(payload: TrainChatRequest, _: CurrentUser) -> dict:
    """用微调后的模型对话：转发到本机 llamafactory-cli api。"""
    messages = [m.model_dump() for m in payload.messages]
    result = lf.chat(messages, payload.temperature, payload.max_tokens)
    if not result.get("ok"):
        raise HTTPException(status_code=503, detail=result.get("message", "推理服务不可用"))
    return {
        "reply": result["reply"],
        "usage": result.get("usage", {}),
        "latency_ms": result.get("latency_ms", 0),
        "serve": lf.serve_status(),
    }
