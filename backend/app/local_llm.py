"""本地大模型服务：把服务器上的基座模型常驻成 OpenAI 兼容接口。

平台默认的对话后端就是它（见 `app/ai.py` 的后端顺序），不依赖外网。

几个刻意的设计：

- **只监听 127.0.0.1**：模型端口不暴露到公网，浏览器统一走 `/api/chat` 转发。
- **训练优先**：单卡 24G 装不下「基座模型常驻 + 训练」两件事，所以训练/适配器推理
  一开始就 `stop()` 让出显存，训练结束后的第一次对话再懒加载回来。
- **状态落盘**：`runs/local-llm.json` 记住 pid，平台重启不会把模型进程弄丢。
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import (
    LF_CLI,
    LF_HOME,
    LF_RUNS_DIR,
    LOCAL_LLM_ENABLED,
    LOCAL_LLM_MODEL_NAME,
    LOCAL_LLM_MODEL_PATH,
    LOCAL_LLM_PORT,
    LOCAL_LLM_TEMPLATE,
)
from .llamafactory import dump_yaml, home_ready, pid_alive, read_log

STATE_FILE = LF_RUNS_DIR / "local-llm.json"
LOG_FILE_NAME = "local-llm.log"

_lock = threading.Lock()
_starting = {"at": 0.0}


def _state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_state(state: dict) -> None:
    LF_RUNS_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def health(timeout: float = 2.0) -> dict:
    url = f"http://127.0.0.1:{LOCAL_LLM_PORT}/v1/models"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {"up": True, "models": [m.get("id") for m in data.get("data", [])]}
    except (urllib.error.URLError, OSError, ValueError):
        return {"up": False, "models": []}


def status() -> dict:
    state = _state()
    alive = pid_alive(state.get("pid"))
    started = time.time() - _starting["at"] < 180 if _starting["at"] else False
    return {
        "enabled": LOCAL_LLM_ENABLED,
        "model": LOCAL_LLM_MODEL_NAME,
        "model_path": LOCAL_LLM_MODEL_PATH,
        "port": LOCAL_LLM_PORT,
        "up": bool(alive and health()["up"]),
        "starting": bool(alive and (not health()["up"] or started)),
        "pid": state.get("pid"),
        "started_at": state.get("started_at"),
        "log_path": state.get("log_path", str(LF_RUNS_DIR / LOG_FILE_NAME)),
    }


def _config_yaml() -> str:
    return dump_yaml(
        {
            "model": {"model_name_or_path": LOCAL_LLM_MODEL_PATH, "trust_remote_code": True},
            "serving": {
                "template": LOCAL_LLM_TEMPLATE,
                "infer_backend": "huggingface",
                "finetuning_type": "lora",
            },
        }
    )


def start(wait: float = 0.0) -> dict:
    """拉起本地模型服务；`wait` 秒内等它就绪（0 表示只提交不等待）。"""
    if not LOCAL_LLM_ENABLED:
        return {"ok": False, "message": "本地模型服务未启用（PLATFORM_LOCAL_ENABLED=0）"}
    if health()["up"]:
        return {"ok": True, "message": "本地模型已经在跑"}
    if not home_ready():
        return {"ok": False, "message": f"没找到 LLaMA Factory：{LF_HOME}"}
    if not Path(LOCAL_LLM_MODEL_PATH).exists():
        return {"ok": False, "message": f"模型目录不存在：{LOCAL_LLM_MODEL_PATH}"}

    with _lock:
        state = _state()
        if pid_alive(state.get("pid")):  # 已经在启动中，等它就好
            started = True
        else:
            run_dir = LF_RUNS_DIR / "local-llm"
            run_dir.mkdir(parents=True, exist_ok=True)
            config_path = run_dir / "config.yaml"
            config_path.write_text(_config_yaml(), encoding="utf-8")
            log_path = LF_RUNS_DIR / LOG_FILE_NAME
            log_path.write_text("", encoding="utf-8")

            env = os.environ.copy()
            env["PYTHONUNBUFFERED"] = "1"
            env["DISABLE_VERSION_CHECK"] = "1"
            env["API_HOST"] = "127.0.0.1"
            env["API_PORT"] = str(LOCAL_LLM_PORT)
            env["API_MODEL_NAME"] = LOCAL_LLM_MODEL_NAME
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
            _starting["at"] = time.time()
            _write_state(
                {
                    "pid": proc.pid,
                    "port": LOCAL_LLM_PORT,
                    "model": LOCAL_LLM_MODEL_NAME,
                    "log_path": str(log_path),
                    "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
            )
            started = True

    if not started:
        return {"ok": False, "message": "启动失败"}
    if wait <= 0:
        return {"ok": True, "message": "本地模型正在加载"}

    for _ in range(int(wait)):
        time.sleep(1)
        if health()["up"]:
            _starting["at"] = 0.0
            return {"ok": True, "message": "本地模型已就绪"}
        if not pid_alive(_state().get("pid")):
            return {"ok": False, "message": f"本地模型启动失败：{read_log(LF_RUNS_DIR / LOG_FILE_NAME, 40)[-300:]}"}
    return {"ok": False, "message": "本地模型加载超时，请稍后再试"}


def warmup() -> None:
    """后台预热：不阻塞请求线程。"""

    def worker() -> None:
        try:
            start(wait=0)
        except Exception:  # noqa: BLE001 - 预热失败不应该影响主流程
            pass

    threading.Thread(target=worker, daemon=True).start()


def stop() -> dict:
    state = _state()
    pid = state.get("pid")
    if pid and pid_alive(int(pid)):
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
    _starting["at"] = 0.0
    if STATE_FILE.exists():
        STATE_FILE.unlink()
    return {"ok": True}


def chat(messages: list[dict], temperature: float = 0.7, max_tokens: int = 512) -> dict:
    """调本机模型服务；失败时返回 ok=False，由 `app.ai` 决定降级到谁。"""
    payload = {
        "model": LOCAL_LLM_MODEL_NAME,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }
    request = urllib.request.Request(
        f"http://127.0.0.1:{LOCAL_LLM_PORT}/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
    )
    request.add_header("Content-Type", "application/json")
    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return {"ok": False, "message": f"本地模型返回 {exc.code}", "detail": exc.read().decode("utf-8", "replace")[:200]}
    except (urllib.error.URLError, OSError) as exc:
        return {"ok": False, "message": f"连不上本地模型：{exc}"}

    choice = (data.get("choices") or [{}])[0]
    return {
        "ok": True,
        "reply": (choice.get("message") or {}).get("content", ""),
        "usage": data.get("usage") or {},
        "latency_ms": int((time.time() - started) * 1000),
        "model": LOCAL_LLM_MODEL_NAME,
    }
