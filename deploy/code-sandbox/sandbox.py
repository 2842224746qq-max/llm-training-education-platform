#!/usr/bin/env python3
"""在线编程的代码沙箱服务（跑在能开 Docker 的机器上）。

只有两个接口，全部用标准库实现，不装任何依赖：

  GET  /health           → 沙箱与镜像状态
  POST /run              → 把提交的代码放进一次性容器里跑，返回输出与判定结果

隔离手段：docker run --rm --network none -m 256m --cpus 1 --pids-limit 64，
容器内只读挂载代码目录，超时到点 `docker kill`，不落任何持久文件。

调用方（平台后端）通过 header `X-Sandbox-Token` 鉴权，token 在
`~/.code-sandbox-token`（首次启动自动生成）。
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

IMAGE = os.environ.get("SANDBOX_IMAGE", "python:3.11-slim")
PORT = int(os.environ.get("SANDBOX_PORT", "8901"))
TOKEN_FILE = Path(os.environ.get("SANDBOX_TOKEN_FILE", str(Path.home() / ".code-sandbox-token")))
MAX_CODE_BYTES = 64 * 1024
MAX_TIMEOUT = 30
DEFAULT_TIMEOUT = 10
DEFAULT_MEMORY_MB = 256


def token() -> str:
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    value = secrets.token_hex(24)
    TOKEN_FILE.write_text(value + "\n", encoding="utf-8")
    TOKEN_FILE.chmod(0o600)
    return value


def docker_ok() -> tuple[bool, str]:
    try:
        out = subprocess.run(
            ["sudo", "-n", "docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True, text=True, timeout=15,
        )
        if out.returncode == 0:
            return True, out.stdout.strip()
        return False, (out.stderr or "").strip()[:200]
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)[:200]


def image_present() -> bool:
    try:
        out = subprocess.run(
            ["sudo", "-n", "docker", "image", "inspect", IMAGE],
            capture_output=True, text=True, timeout=15,
        )
        return out.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def run_code(payload: dict) -> dict:
    code = str(payload.get("code") or "")
    stdin_text = str(payload.get("stdin") or "")
    expected = payload.get("expected") or ""
    timeout_sec = min(MAX_TIMEOUT, max(1, int(payload.get("timeout_sec") or DEFAULT_TIMEOUT)))
    memory_mb = min(2048, max(64, int(payload.get("memory_mb") or DEFAULT_MEMORY_MB)))

    if not code.strip():
        return {"status": "error", "stdout": "", "stderr": "代码为空", "passed": False,
                "duration_ms": 0, "backend": "docker"}
    if len(code.encode("utf-8")) > MAX_CODE_BYTES:
        return {"status": "error", "stdout": "", "stderr": "代码超过 64KB", "passed": False,
                "duration_ms": 0, "backend": "docker"}

    started = time.time()
    with tempfile.TemporaryDirectory(prefix="sandbox-") as tmp:
        work = Path(tmp)
        (work / "main.py").write_text(code, encoding="utf-8")
        cmd = [
            "sudo", "-n", "docker", "run", "--rm", "-i",
            "--network", "none",
            "-m", f"{memory_mb}m",
            "--cpus", "1",
            "--pids-limit", "64",
            "--read-only",
            "-v", f"{work}:/work:ro",
            "-w", "/work",
            IMAGE, "python", "main.py",
        ]
        try:
            proc = subprocess.run(
                cmd, input=stdin_text, capture_output=True, text=True, timeout=timeout_sec,
            )
            stdout, stderr, code_ok = proc.stdout, proc.stderr, proc.returncode
            status = "ok" if code_ok == 0 else "failed"
        except subprocess.TimeoutExpired as exc:
            stdout = (exc.stdout or b"").decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            stderr = f"超时：超过 {timeout_sec}s 被终止"
            status = "timeout"
        except (OSError, subprocess.SubprocessError) as exc:
            stdout, stderr, status = "", f"执行失败：{exc}", "error"

    duration = int((time.time() - started) * 1000)
    passed = False
    if expected and status == "ok":
        norm = lambda text: "\n".join(line.rstrip() for line in str(text).strip("\n").splitlines())
        passed = norm(stdout) == norm(expected)
    return {
        "status": status,
        "stdout": stdout[-8000:],
        "stderr": stderr[-4000:],
        "passed": passed,
        "duration_ms": duration,
        "backend": "docker",
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "CodeSandbox/1.0"

    def log_message(self, fmt: str, *args) -> None:  # 少打日志，避免噪声
        return

    def _send(self, code: int, body: dict) -> None:
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.split("?")[0] != "/health":
            self._send(404, {"error": "not found"})
            return
        ok, version = docker_ok()
        self._send(200, {"ok": ok, "docker": version, "image": IMAGE, "image_ready": image_present() if ok else False})

    def do_POST(self) -> None:  # noqa: N802
        if self.path.split("?")[0] != "/run":
            self._send(404, {"error": "not found"})
            return
        if self.headers.get("X-Sandbox-Token") != token():
            self._send(401, {"error": "token 不正确"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(min(length, MAX_CODE_BYTES + 8192)) or b"{}")
        except (ValueError, OSError):
            self._send(400, {"error": "请求体不是合法 JSON"})
            return
        ok, version = docker_ok()
        if not ok:
            self._send(503, {"error": f"docker 不可用：{version}"})
            return
        self._send(200, run_code(payload if isinstance(payload, dict) else {}))


def main() -> None:
    token()
    ok, version = docker_ok()
    print(f"[sandbox] docker={'ok' if ok else 'unavailable'} version={version} image={IMAGE}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
