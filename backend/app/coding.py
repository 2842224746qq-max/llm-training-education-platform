"""在线编程执行层：把提交的代码送进远端 Docker 沙箱跑，本机没有容器能力时降级。

调用链：

```
平台后端 → app.coding.run() → 远端沙箱（127.0.0.1:8901，SSH 隧道到无卡 Docker 机）
                                  └─ docker run --rm -i --network none -m 256m --cpus 1
```

沙箱机与本机之间有一条 supervisor 常驻的 SSH 隧道，所以这里用回环地址即可，
端口和 token 都在 `.env`（`PLATFORM_SANDBOX_URL` / `PLATFORM_SANDBOX_TOKEN`）。
沙箱不可达时**不报 500**：降级成本机子进程执行（带 rlimit 与超时），并在结果里
标出 `backend=local`，界面上会提示“当前未使用容器隔离”。
"""

from __future__ import annotations

import json
import os
try:
    import resource
except ImportError:  # Windows 本地调试：没有 resource，只能走远端沙箱
    resource = None  # type: ignore[assignment]
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from .config import SANDBOX_TIMEOUT, SANDBOX_TOKEN, SANDBOX_URL

MAX_TIMEOUT = 30


def sandbox_health(timeout: float = 3.0) -> dict:
    """沙箱是否可用：界面用它显示“容器隔离 / 本机降级”。"""
    if not SANDBOX_URL:
        return {"ok": False, "reason": "未配置 PLATFORM_SANDBOX_URL", "backend": "local"}
    try:
        with urllib.request.urlopen(f"{SANDBOX_URL.rstrip('/')}/health", timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {"ok": bool(data.get("ok")), "docker": data.get("docker", ""),
                "image": data.get("image", ""), "image_ready": data.get("image_ready", False),
                "backend": "docker" if data.get("ok") else "local"}
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return {"ok": False, "reason": f"沙箱不可达：{exc}", "backend": "local"}


def _normalize(text: str) -> str:
    return "\n".join(line.rstrip() for line in str(text).strip("\n").splitlines())


def judge(passed_expected: str, stdout: str) -> bool:
    if not passed_expected:
        return False
    return _normalize(stdout) == _normalize(passed_expected)


def _run_remote(code: str, stdin_text: str, expected: str, timeout_sec: int, memory_mb: int) -> dict:
    payload = {
        "code": code,
        "stdin": stdin_text,
        "expected": expected or "",
        "timeout_sec": timeout_sec,
        "memory_mb": memory_mb,
    }
    request = urllib.request.Request(
        f"{SANDBOX_URL.rstrip('/')}/run",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
    )
    request.add_header("Content-Type", "application/json")
    request.add_header("X-Sandbox-Token", SANDBOX_TOKEN)
    with urllib.request.urlopen(request, timeout=timeout_sec + 20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    data.setdefault("backend", "docker")
    return data


def _run_local(code: str, stdin_text: str, expected: str, timeout_sec: int, memory_mb: int) -> dict:
    """降级：本机子进程 + rlimit（独立临时目录、限制内存/CPU/文件大小、超时 kill）。"""
    started = time.time()
    with tempfile.TemporaryDirectory(prefix="code-local-") as tmp:
        script = Path(tmp) / "main.py"
        script.write_text(code, encoding="utf-8")
        limit_bytes = memory_mb * 1024 * 1024

        def preexec() -> None:  # 子进程里生效
            if resource is None:
                return
            resource.setrlimit(resource.RLIMIT_AS, (limit_bytes, limit_bytes))
            resource.setrlimit(resource.RLIMIT_CPU, (timeout_sec, timeout_sec))
            resource.setrlimit(resource.RLIMIT_FSIZE, (2 * 1024 * 1024, 2 * 1024 * 1024))
            resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
            os.setsid()

        try:
            proc = subprocess.run(
                [sys.executable, "-I", str(script)],
                input=stdin_text,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                cwd=tmp,
                preexec_fn=preexec,
                env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": tmp},
            )
            stdout, stderr, status = proc.stdout, proc.stderr, ("ok" if proc.returncode == 0 else "failed")
        except subprocess.TimeoutExpired:
            stdout, stderr, status = "", f"超时：超过 {timeout_sec}s 被终止", "timeout"
        except (OSError, subprocess.SubprocessError) as exc:
            stdout, stderr, status = "", f"执行失败：{exc}", "error"
    return {
        "status": status,
        "stdout": stdout[-8000:],
        "stderr": stderr[-4000:],
        "passed": status == "ok" and judge(expected, stdout),
        "duration_ms": int((time.time() - started) * 1000),
        "backend": "local",
    }


def run(code: str, stdin_text: str = "", expected: str = "", timeout_sec: int | None = None,
        memory_mb: int = 256, mode: str = "auto", retry: int = 1) -> dict:
    """跑一次代码。

    mode：
      - `auto`：先远端容器，失败自动重试 `retry` 次，仍失败降级本机（结果标 degraded）
      - `docker`：只用容器，失败直接返回错误 + `remote_failed=True`，交给用户点“重试/降级”
      - `local`：跳过容器，直接本机受限执行
    """
    timeout_sec = max(1, min(MAX_TIMEOUT, int(timeout_sec or SANDBOX_TIMEOUT)))
    if not code.strip():
        return {"status": "error", "stdout": "", "stderr": "代码为空", "passed": False,
                "duration_ms": 0, "backend": "none"}
    if len(code.encode("utf-8")) > 64 * 1024:
        return {"status": "error", "stdout": "", "stderr": "代码超过 64KB", "passed": False,
                "duration_ms": 0, "backend": "none"}

    mode = (mode or "auto").lower()
    if mode == "local":
        return _run_local(code, stdin_text, expected, timeout_sec, memory_mb)

    if not (SANDBOX_URL and SANDBOX_TOKEN):
        if mode == "docker":
            return {"status": "error", "stdout": "", "stderr": "没有配置远端沙箱（PLATFORM_SANDBOX_URL）",
                    "passed": False, "duration_ms": 0, "backend": "none", "remote_failed": True}
        fallback = _run_local(code, stdin_text, expected, timeout_sec, memory_mb)
        fallback["degraded"] = True
        return fallback

    attempts = 1 + max(0, min(3, int(retry)))
    last_error = None
    for index in range(attempts):
        if index:
            time.sleep(0.8)  # 隧道抖动时给一次重连机会
        try:
            return _run_remote(code, stdin_text, expected, timeout_sec, memory_mb)
        except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
            last_error = exc

    if mode == "docker":
        return {"status": "error", "stdout": "", "stderr": f"远端沙箱不可用：{last_error}",
                "passed": False, "duration_ms": 0, "backend": "docker", "remote_failed": True}
    fallback = _run_local(code, stdin_text, expected, timeout_sec, memory_mb)
    note = "（远端沙箱不可用：" + str(last_error) + "，已自动降级本机执行）"
    fallback["stderr"] = (note + chr(10) + fallback["stderr"]).strip()
    fallback["degraded"] = True
    return fallback
