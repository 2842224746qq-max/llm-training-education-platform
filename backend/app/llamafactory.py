"""LLaMA Factory 接入层：探测、数据集、基座模型、训练任务与推理服务。

平台后端与 LLaMA Factory 同机部署（默认 `/root/cjl/LlamaFactory`），所以这里
直接调它的 `llamafactory-cli`，不需要 HTTP 中转：

```
训练：  POST /api/dev/jobs → 写 config.yaml → setsid llamafactory-cli train cfg.yaml
                → 日志落 runs/job-N/train.log → 解析 loss / epoch / 进度
推理：  POST /api/dev/serve/{id} → llamafactory-cli api（OpenAI 兼容，仅监听回环）
                → 平台转发 /v1/chat/completions，用来体验微调后的模型
```

一块 24G 的 4090 只能同时干一件事，所以训练与推理互斥，由 `conflict()` 统一挡。

所有函数在 LLaMA Factory 缺失或命令失败时返回结构化的错误信息，不抛 500——
讲课时最容易出问题的就是环境，界面要能把「为什么跑不起来」说清楚。
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .config import (
    LF_CLI,
    LF_HOME,
    LF_VENV,
    LF_MODEL_DIRS,
    LF_MODEL_PRESETS,
    LF_RUNS_DIR,
    LF_SCAN_MODELS,
    LF_SERVE_PORT,
)

# 已打包的模型缓存目录里混着大量扩散模型，只挑出「能拿来做指令微调」的结构
LLM_ARCH_HINTS = (
    "ForCausalLM",
    "ForConditionalGeneration",
    "ForSeq2SeqLM",
    "Qwen2ForCausalLM",
    "ChatGLMForConditionalGeneration",
)
NON_LLM_MODEL_TYPES = {
    "stable-diffusion",
    "stable-diffusion-xl",
    "flux",
    "vae",
    "clip",
    "t5",
    "sdxl",
    "lora",
    "controlnet",
}

# 目录扫描比较费时，用「按需 + 短缓存」而不是每次请求都走一遍
_cache: dict[str, tuple[float, Any]] = {}
CACHE_TTL = 120.0


def _cached(key: str, builder, ttl: float = CACHE_TTL):
    now = time.time()
    hit = _cache.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    value = builder()
    _cache[key] = (now, value)
    return value


def invalidate_cache() -> None:
    _cache.clear()


# --------------------------------------------------------------------------- 基础执行


def _run(cmd: list[str], timeout: float = 20.0, cwd: Path | None = None) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(cwd) if cwd else None,
        )
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, f"{type(exc).__name__}: {exc}"


def home_ready() -> bool:
    return (LF_HOME / "src" / "llamafactory").exists() and Path(LF_CLI).exists()


# 入库时写下的上游版本标记（third_party/llamafactory/.upstream），
# 因为第三方源码目录里的 .git 被删掉了，不能再用 git describe
UPSTREAM_FILE = LF_HOME / ".upstream"


def version() -> str:
    """LLaMA Factory 版本：优先读入库时记录的上游版本，其次查包元数据。"""

    def build() -> str:
        try:
            text = UPSTREAM_FILE.read_text(encoding="utf-8").strip()
            if text:
                return text.splitlines()[0]
        except OSError:
            pass
        code, out = _run(
            [
                str(LF_VENV / "bin" / "python"),
                "-c",
                "import importlib.metadata as m; print(m.version('llamafactory'))",
            ],
            timeout=20,
        )
        if code == 0 and out.strip():
            return out.strip().splitlines()[-1]
        return "unknown"

    return _cached("version", build, ttl=600)


def gpu_stats() -> dict:
    """显存 / 利用率 / 温度，4090 上稳定可读；没有显卡时返回空结构。"""

    def build() -> dict:
        code, out = _run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            timeout=5,
        )
        if code != 0 or not out.strip():
            return {"available": False, "items": [], "used_mb": 0, "total_mb": 0, "util": 0}
        items = []
        for line in out.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 6:
                continue
            try:
                items.append(
                    {
                        "name": parts[0],
                        "total_mb": int(float(parts[1])),
                        "used_mb": int(float(parts[2])),
                        "free_mb": int(float(parts[3])),
                        "util": int(float(parts[4])),
                        "temp": int(float(parts[5])),
                    }
                )
            except ValueError:
                continue
        if not items:
            return {"available": False, "items": [], "used_mb": 0, "total_mb": 0, "util": 0}
        return {
            "available": True,
            "items": items,
            "used_mb": sum(i["used_mb"] for i in items),
            "total_mb": sum(i["total_mb"] for i in items),
            "util": round(sum(i["util"] for i in items) / len(items), 1),
            "name": items[0]["name"],
        }

    return _cached("gpu", build, ttl=4)


def disk_usage() -> dict:
    target = LF_RUNS_DIR if LF_RUNS_DIR.exists() else Path("/")

    def build() -> dict:
        try:
            usage = shutil.disk_usage(str(target))
        except OSError:
            return {"total_gb": 0, "used_gb": 0, "free_gb": 0, "mount": str(target)}
        return {
            "total_gb": round(usage.total / 1024**3, 1),
            "used_gb": round(usage.used / 1024**3, 1),
            "free_gb": round(usage.free / 1024**3, 1),
            "mount": str(target),
        }

    return _cached("disk", build, ttl=30)


def kill_stray_servers() -> list[int]:
    """清理残留的推理进程（平台重启后 pid 文件可能对不上），只动 api，不碰 train。"""
    killed: list[int] = []
    try:
        entries = list(Path("/proc").iterdir())
    except OSError:
        return killed
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            cmdline = (entry / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if "llamafactory" in cmdline and " api " in f" {cmdline} " and " train " not in f" {cmdline} ":
            try:
                os.killpg(os.getpgid(int(entry.name)), signal.SIGTERM)
                killed.append(int(entry.name))
            except OSError:
                try:
                    os.kill(int(entry.name), signal.SIGTERM)
                    killed.append(int(entry.name))
                except OSError:
                    pass
    if killed:
        time.sleep(2)
    return killed


def running_training() -> list[int]:
    """正在跑的 llamafactory train 进程（按 cmdline 认，避免误杀别的 python）。"""
    pids: list[int] = []
    try:
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                cmdline = (entry / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "replace")
            except OSError:
                continue
            if "llamafactory" in cmdline and " train " in f" {cmdline} ":
                pids.append(int(entry.name))
    except OSError:
        pass
    return pids


# --------------------------------------------------------------------------- 数据集


def _dataset_dir() -> Path:
    return LF_HOME / "data"


def _count_rows(path: Path) -> int:
    """粗略行数：用于界面展示规模，读不到就返回 0。"""
    try:
        if path.suffix == ".jsonl":
            with path.open("rb") as fh:
                return sum(1 for _ in fh)
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return len(data) if isinstance(data, list) else 1
    except (OSError, ValueError, UnicodeDecodeError):
        return 0


def list_datasets() -> list[dict]:
    def build() -> list[dict]:
        info_file = _dataset_dir() / "dataset_info.json"
        if not info_file.exists():
            return []
        try:
            info = json.loads(info_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        items: list[dict] = []
        for name, meta in info.items():
            meta = meta if isinstance(meta, dict) else {}
            file_name = meta.get("file_name", "")
            path = _dataset_dir() / file_name if file_name else None
            local = bool(path and path.exists())
            items.append(
                {
                    "name": name,
                    "file_name": file_name,
                    "rows": _count_rows(path) if local else 0,
                    "size_mb": round(path.stat().st_size / 1024**2, 2) if local else 0,
                    "columns": meta.get("columns", {}),
                    "format": "本地文件" if local else "在线数据集",
                    "local": local,
                    "demo": name.endswith("_demo"),
                }
            )
        items.sort(key=lambda x: (not x["local"], not x["demo"], x["name"]))
        return items

    return _cached("datasets", build, ttl=30)


def save_dataset(name: str, content: bytes, suffix: str = ".json") -> dict:
    """把学生上传的数据集登记成 LLaMA Factory 能认的数据集（alpaca 风格）。"""
    clean = "".join(ch for ch in name if ch.isalnum() or ch in "-_") or "custom"
    target_dir = _dataset_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    file_name = f"{clean}{suffix}"
    path = target_dir / file_name
    path.write_bytes(content)

    # 校验格式：LLaMA Factory 的 alpaca 数据集是 [{instruction, output, ...}]
    try:
        rows = json.loads(content.decode("utf-8"))
        if not isinstance(rows, list) or not rows:
            raise ValueError("数据集必须是非空 JSON 数组")
        first = rows[0]
        if not isinstance(first, dict) or not ({"instruction", "input", "output"} & set(first)):
            raise ValueError("每行需要 instruction / output 字段（alpaca 格式）")
    except (ValueError, UnicodeDecodeError) as exc:
        path.unlink(missing_ok=True)
        raise ValueError(f"数据集格式不对：{exc}") from exc

    info_file = target_dir / "dataset_info.json"
    try:
        info = json.loads(info_file.read_text(encoding="utf-8")) if info_file.exists() else {}
    except (OSError, ValueError):
        info = {}
    info[clean] = {"file_name": file_name}
    info_file.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    invalidate_cache()
    return {"name": clean, "file_name": file_name, "rows": len(rows)}


# --------------------------------------------------------------------------- 基座模型


def _model_meta(path: Path) -> dict | None:
    cfg_file = path / "config.json"
    if not cfg_file.exists():
        return None
    try:
        cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    archs = cfg.get("architectures") or []
    model_type = str(cfg.get("model_type", ""))
    if not any(hint in arch for arch in archs for hint in LLM_ARCH_HINTS):
        return None
    if model_type.lower() in NON_LLM_MODEL_TYPES:
        return None
    hidden = cfg.get("hidden_size") or cfg.get("n_embd") or 0
    layers = cfg.get("num_hidden_layers") or cfg.get("n_layer") or 0
    return {
        "path": str(path),
        "name": path.name,
        "org": path.parent.name,
        "model_type": model_type,
        "architectures": archs[:2],
        "hidden_size": hidden,
        "layers": layers,
        "is_adapter": (path / "adapter_config.json").exists(),
        "template": guess_template(path.name),
    }


def list_models(limit: int = 120) -> list[dict]:
    """能拿来微调的基座模型。

    默认只给 `/model` 盘里挑好的几个（预置清单，见 `PLATFORM_LF_MODEL_PRESETS`），
    这样界面简单、也不用每次扫 29T 的模型盘；确实需要全盘找的时候把
    `PLATFORM_LF_SCAN_MODELS=1` 打开，就会扫描 `PLATFORM_LF_MODEL_DIRS` 下的两层目录。
    """

    def build() -> list[dict]:
        found: list[dict] = []
        seen: set[str] = set()
        for raw in LF_MODEL_PRESETS:
            path = Path(raw)
            if not path.exists():
                continue
            meta = _model_meta(path)
            if meta and meta["path"] not in seen:
                seen.add(meta["path"])
                meta["preset"] = True
                found.append(meta)
        if LF_SCAN_MODELS:
            for meta in _scan_models(limit):
                if meta["path"] not in seen:
                    seen.add(meta["path"])
                    meta["preset"] = False
                    found.append(meta)
        return found

    return _cached("models", build, ttl=300)


def _scan_models(limit: int = 120) -> list[dict]:
    """全盘扫描（可选）：只看两层 org/model，按「像不像对话基座」排序。"""
    found: list[dict] = []
    for root in LF_MODEL_DIRS:
        root = Path(root)
        if not root.exists():
            continue
        candidates: list[Path] = []
        try:
            for org in sorted(root.iterdir()):
                if not org.is_dir() or org.name.startswith("."):
                    continue
                if (org / "config.json").exists():
                    candidates.append(org)
                    continue
                try:
                    for child in sorted(org.iterdir()):
                        if child.is_dir() and not child.name.startswith("."):
                            candidates.append(child)
                except OSError:
                    continue
        except OSError:
            continue
        for path in candidates:
            if len(found) >= limit * 3:
                break
            meta = _model_meta(path)
            if meta:
                found.append(meta)
    found.sort(key=lambda m: (-_recommend_score(m), m["name"].lower()))
    return found[:limit]


# 名字里这些词说明是对话/指令基座，适合教学内容
GOOD_HINTS = (
    "instruct", "chat", "coder", "qwen", "llama", "glm", "internlm", "minicpm",
    "smollm", "phi", "gemma", "mistral", "baichuan", "yi-", "deepseek",
)
# 这些是 OCR / 向量 / 图像 / 语音类模型，能加载但不适合做 SFT 课堂作业
BAD_HINTS = (
    "ocr", "embedding", "embed", "rerank", "caption", "image", "video", "audio",
    "tts", "asr", "voice", "diffus", "flux", "kandinsky", "cosyvoice", "sensevoice",
    "grounding", "sam", "clip", "vae", "gguf", "awq", "gptq",
)


def _recommend_score(meta: dict) -> int:
    name = meta["name"].lower()
    score = 0
    if meta.get("template") not in (None, "default"):
        score += 2
    if any(hint in name for hint in GOOD_HINTS):
        score += 3
    if any(hint in name for hint in BAD_HINTS):
        score -= 5
    if "instruct" in name or "chat" in name:
        score += 2
    return score


TEMPLATE_RULES = (
    ("qwen3.8", "qwen3_8"),
    ("qwen3.6", "qwen3_6"),
    ("qwen3.5", "qwen3_5"),
    ("qwen4", "qwen4"),
    ("qwen3", "qwen3"),
    ("qwen2.5-vl", "qwen2_vl"),
    ("qwen2.5", "qwen"),
    ("qwen2", "qwen"),
    ("llama-3", "llama3"),
    ("llama3", "llama3"),
    ("glm4", "glm4"),
    ("chatglm", "chatglm3"),
    ("deepseek-v3", "deepseek3"),
    ("deepseek", "deepseek"),
    ("internlm", "internlm2"),
    ("mistral", "mistral"),
    ("baichuan", "baichuan"),
    ("yi-", "yi"),
)


def guess_template(model_name: str) -> str:
    lowered = model_name.lower()
    for needle, template in TEMPLATE_RULES:
        if needle in lowered:
            return template
    return "default"


# --------------------------------------------------------------------------- 训练任务


def _yaml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if text == "" or any(ch in text for ch in ":#{}[],&*!|>'\"%@`"):
        return json.dumps(text, ensure_ascii=False)
    return text


def dump_yaml(config: dict[str, Any]) -> str:
    """只需要「一层字典」的 YAML，自己拼比引入 pyyaml 更省事。"""
    lines: list[str] = []
    for section, block in config.items():
        lines.append(f"### {section}")
        for key, value in block.items():
            lines.append(f"{key}: {_yaml_value(value)}")
        lines.append("")
    return "\n".join(lines)


def build_train_config(job) -> dict[str, Any]:
    model: dict[str, Any] = {
        "model_name_or_path": job.model_path,
        "trust_remote_code": True,
    }
    method: dict[str, Any] = {
        "stage": "sft",
        "do_train": True,
        "finetuning_type": "lora",
        "lora_rank": job.lora_rank or 8,
        "lora_target": "all",
    }
    if job.quantization_bit:
        method["quantization_bit"] = int(job.quantization_bit)
        method["quantization_method"] = "bnb"
    dataset: dict[str, Any] = {
        "dataset": job.dataset,
        "template": job.template or "default",
        "cutoff_len": job.cutoff_len or 1024,
        "preprocessing_num_workers": 8,
        "dataloader_num_workers": 0,
    }
    if job.max_samples:
        dataset["max_samples"] = int(job.max_samples)
    output: dict[str, Any] = {
        "output_dir": job.output_dir,
        "logging_steps": 1,
        "save_steps": 200,
        "save_total_limit": 1,
        "plot_loss": True,
        "overwrite_output_dir": True,
        "report_to": "none",
    }
    train: dict[str, Any] = {
        "per_device_train_batch_size": job.batch_size or 1,
        "gradient_accumulation_steps": job.grad_accum or 1,
        "learning_rate": job.learning_rate or 1e-4,
        "num_train_epochs": job.num_epochs or 3.0,
        "lr_scheduler_type": "cosine",
        "warmup_ratio": 0.1,
        "bf16": True,
        "logging_first_step": True,
    }
    return {
        "model": model,
        "method": method,
        "dataset": dataset,
        "output": output,
        "train": train,
    }


def start_job(job) -> dict:
    """写配置并拉起进程；返回 {ok, pid, config_path, message}。"""
    if not home_ready():
        return {"ok": False, "message": f"没找到 LLaMA Factory：{LF_HOME}"}
    run_dir = Path(job.run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    config_path = run_dir / "config.yaml"
    config_path.write_text(dump_yaml(build_train_config(job)), encoding="utf-8")
    log_path = run_dir / "train.log"
    log_path.write_text("", encoding="utf-8")

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["DISABLE_VERSION_CHECK"] = "1"  # 版本检查会把「能用但不完全匹配」的环境挡掉
    env.setdefault("NCCL_P2P_DISABLE", "0")
    with log_path.open("ab", buffering=0) as log_file:
        try:
            proc = subprocess.Popen(
                [str(LF_CLI), "train", str(config_path)],
                cwd=str(LF_HOME),
                stdout=log_file,
                stderr=subprocess.STDOUT,
                env=env,
                start_new_session=True,  # 独立进程组，停止时整组回收
            )
        except OSError as exc:
            return {"ok": False, "message": f"启动失败：{exc}"}
    return {
        "ok": True,
        "pid": proc.pid,
        "config_path": str(config_path),
        "log_path": str(log_path),
        "message": "训练已提交",
    }


def stop_job(job) -> dict:
    pid = job.pid or 0
    if not pid:
        return {"ok": False, "message": "任务没有进程号"}
    try:
        os.killpg(os.getpgid(pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError as exc:
            return {"ok": False, "message": f"进程已不存在（{exc}）"}
    # 给 8 秒优雅退出，之后强杀
    for _ in range(16):
        time.sleep(0.5)
        if not pid_alive(pid):
            return {"ok": True, "message": "已停止"}
    try:
        os.killpg(os.getpgid(pid), signal.SIGKILL)
    except OSError:
        pass
    return {"ok": True, "message": "已强制停止"}


def pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # 僵尸进程也算结束
    try:
        stat = Path(f"/proc/{int(pid)}/stat").read_text()
        return stat.split(")")[-1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


LOG_LINE_PREFIX = "{'loss':"


def read_log(log_path: str | Path, tail_lines: int = 200) -> str:
    path = Path(log_path)
    if not path.exists():
        return ""
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 96 * 1024))
            data = fh.read().decode("utf-8", "replace")
    except OSError:
        return ""
    lines = data.splitlines()
    if tail_lines and len(lines) > tail_lines:
        lines = lines[-tail_lines:]
    return "\n".join(lines)


def parse_metrics(log_path: str | Path, limit: int = 400) -> dict:
    """从训练日志里抽 loss / lr / epoch 序列，供前端画曲线。"""
    path = Path(log_path)
    if not path.exists():
        return {"series": [], "points": 0, "epoch": 0.0, "loss": None, "total_steps": 0}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {"series": [], "points": 0, "epoch": 0.0, "loss": None, "total_steps": 0}

    series: list[dict] = []
    total_steps = 0
    for line in text.splitlines():
        if "Total optimization steps" in line:
            digits = "".join(ch if ch.isdigit() else " " for ch in line).split()
            if digits:
                total_steps = int(digits[-1])
        stripped = line.strip()
        if not stripped.startswith(LOG_LINE_PREFIX):
            continue
        payload: dict = {}
        try:
            payload = json.loads(stripped.split("}")[0].replace("'", '"') + "}")
        except ValueError:
            payload = {}
        if not payload:
            continue
        series.append(
            {
                "loss": round(float(payload.get("loss", 0)), 4),
                "lr": float(payload.get("learning_rate", 0)),
                "epoch": round(float(payload.get("epoch", 0)), 3),
            }
        )
    if len(series) > limit:
        series = series[-limit:]
    for index, item in enumerate(series):
        item["step"] = index + 1
    last = series[-1] if series else {}
    return {
        "series": series,
        "points": len(series),
        "epoch": last.get("epoch", 0.0),
        "loss": last.get("loss"),
        "total_steps": total_steps,
    }


def job_status(job) -> dict:
    """把数据库里的任务与真实进程 / 产物对账，返回实时状态。"""
    metrics = parse_metrics(job.log_path)
    alive = pid_alive(job.pid)
    output_dir = Path(job.output_dir)
    done = (output_dir / "adapter_config.json").exists()
    log_tail = read_log(job.log_path, 40)
    if job.status in ("running", "stopping") and not alive:
        if done:
            status = "succeeded"
        elif "Traceback" in log_tail or "Error" in log_tail:
            status = "failed"
        else:
            status = "stopped"
    else:
        status = job.status
    progress = 0
    if job.num_epochs and metrics["epoch"]:
        progress = min(99, round(metrics["epoch"] / float(job.num_epochs) * 100))
    if status == "succeeded":
        progress = 100
    return {
        "alive": alive,
        "status": status,
        "progress": progress,
        "epoch": metrics["epoch"],
        "loss": metrics["loss"],
        "points": metrics["points"],
        "has_adapter": done,
        "total_steps": metrics["total_steps"],
    }


OOM_HINT = (
    "显存不够（CUDA out of memory）：把 batch size 调小、截断长度降到 512 左右，"
    "或改用 QLoRA（4bit）；训练前也要确认没有推理服务在占显存"
)


def error_message(log_path: str | Path) -> str:
    tail = read_log(log_path, 120)
    if "out of memory" in tail.lower():
        return OOM_HINT
    for line in reversed(tail.splitlines()):
        stripped = line.strip()
        if stripped.startswith(("ValueError:", "RuntimeError:", "ImportError:", "ModuleNotFoundError:", "TypeError:")):
            return stripped[:240]
    for line in reversed(tail.splitlines()):
        if line.strip():
            return line.strip()[:240]
    return ""


# --------------------------------------------------------------------------- 推理服务

SERVE_FILE = LF_RUNS_DIR / "serve.json"


def _serve_state() -> dict:
    try:
        return json.loads(SERVE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_serve_state(state: dict) -> None:
    LF_RUNS_DIR.mkdir(parents=True, exist_ok=True)
    SERVE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def serve_health(port: int | None = None, timeout: float = 2.0) -> dict:
    state = _serve_state()
    port = port or int(state.get("port") or LF_SERVE_PORT)
    url = f"http://127.0.0.1:{port}/v1/models"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {"up": True, "port": port, "models": [m.get("id") for m in data.get("data", [])]}
    except (urllib.error.URLError, OSError, ValueError):
        return {"up": False, "port": port, "models": []}


def serve_status() -> dict:
    state = _serve_state()
    if not state:
        return {"up": False, "job_id": None, "port": LF_SERVE_PORT, "pid": None}
    alive = pid_alive(state.get("pid"))
    health = serve_health(state.get("port"))
    return {
        "up": bool(alive and health["up"]),
        "starting": bool(alive and not health["up"]),
        "job_id": state.get("job_id"),
        "model": state.get("model", ""),
        "adapter": state.get("adapter", ""),
        "port": int(state.get("port") or LF_SERVE_PORT),
        "pid": state.get("pid"),
        "started_at": state.get("started_at"),
        "models": health["models"],
    }


def start_serve(job) -> dict:
    if not home_ready():
        return {"ok": False, "message": f"没找到 LLaMA Factory：{LF_HOME}"}
    stop_serve()
    serve_dir = LF_RUNS_DIR / "serve"
    serve_dir.mkdir(parents=True, exist_ok=True)
    config = {
        "model": {"model_name_or_path": job.model_path, "trust_remote_code": True},
        "adapter": {
            "adapter_name_or_path": job.output_dir,
            "template": job.template or "default",
            "finetuning_type": "lora",
            "infer_backend": "huggingface",
        },
    }
    config_path = serve_dir / "config.yaml"
    config_path.write_text(dump_yaml(config), encoding="utf-8")
    log_path = serve_dir / "serve.log"
    log_path.write_text("", encoding="utf-8")

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["DISABLE_VERSION_CHECK"] = "1"
    env["API_HOST"] = "127.0.0.1"
    env["API_PORT"] = str(LF_SERVE_PORT)
    env["API_MODEL_NAME"] = f"ft-{job.id}"
    with log_path.open("ab", buffering=0) as log_file:
        try:
            proc = subprocess.Popen(
                [str(LF_CLI), "api", str(config_path)],
                cwd=str(LF_HOME),
                stdout=log_file,
                stderr=subprocess.STDOUT,
                env=env,
                start_new_session=True,
            )
        except OSError as exc:
            return {"ok": False, "message": f"启动失败：{exc}"}

    _write_serve_state(
        {
            "job_id": job.id,
            "pid": proc.pid,
            "port": LF_SERVE_PORT,
            "model": job.name,
            "adapter": job.output_dir,
            "log_path": str(log_path),
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
    )
    # 等模型加载（4090 上 0.5B~7B 通常 15~60 秒）
    for _ in range(60):
        time.sleep(1)
        health = serve_health()
        if health["up"]:
            return {"ok": True, "port": LF_SERVE_PORT, "message": "推理服务已就绪"}
        if not pid_alive(proc.pid):
            return {"ok": False, "message": f"推理服务启动失败：{error_message(log_path)}"}
    return {"ok": False, "message": "推理服务启动超时，请看服务日志"}


def stop_serve() -> dict:
    state = _serve_state()
    pid = state.get("pid")
    if pid and pid_alive(pid):
        try:
            os.killpg(os.getpgid(int(pid)), signal.SIGTERM)
        except OSError:
            try:
                os.kill(int(pid), signal.SIGTERM)
            except OSError:
                pass
        for _ in range(20):
            time.sleep(0.5)
            if not pid_alive(int(pid)):
                break
        else:
            try:
                os.killpg(os.getpgid(int(pid)), signal.SIGKILL)
            except OSError:
                pass
    if SERVE_FILE.exists():
        SERVE_FILE.unlink()
    return {"ok": True}


def serve_log_path() -> str:
    return _serve_state().get("log_path", "")


def chat(messages: list[dict], temperature: float = 0.7, max_tokens: int = 512) -> dict:
    """转发到刚启动的 OpenAI 兼容服务；失败时给出可读的原因。"""
    state = _serve_state()
    if not state:
        return {"ok": False, "message": "还没有启动推理服务，先在任务列表点「推理体验」"}
    port = int(state.get("port") or LF_SERVE_PORT)
    payload = {
        "model": f"ft-{state.get('job_id')}",
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
    )
    request.add_header("Content-Type", "application/json")
    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:200]
        return {"ok": False, "message": f"推理服务返回 {exc.code}：{detail}"}
    except (urllib.error.URLError, OSError) as exc:
        return {"ok": False, "message": f"连不上推理服务：{exc}"}
    choice = (data.get("choices") or [{}])[0]
    return {
        "ok": True,
        "reply": (choice.get("message") or {}).get("content", ""),
        "usage": data.get("usage", {}),
        "latency_ms": int((time.time() - started) * 1000),
    }
