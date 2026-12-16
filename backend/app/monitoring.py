"""主机指标采集：CPU、GPU、存储。

GPU 通过 nvidia-smi 读取，没有可用显卡时返回 0（与一体机未挂载 GPU 的表现一致）。
"""

from __future__ import annotations

import shutil
import subprocess
import threading
import time
from collections import deque
from datetime import datetime

import psutil

from .config import BASE_DIR

MAX_POINTS = 180
_ONLINE_LOCK = threading.Lock()
_history: deque[tuple[str, float, float]] = deque(maxlen=MAX_POINTS)

_gpu_cache: tuple[float, float] = (0.0, 0.0)  # (数值, 采样时间)
_GPU_TTL = 3.0


def gpu_percent() -> float:
    global _gpu_cache
    now = time.time()
    if now - _gpu_cache[1] < _GPU_TTL:
        return _gpu_cache[0]
    value = 0.0
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=1.5,
        )
        if result.returncode == 0:
            numbers = [float(x) for x in result.stdout.split() if x.strip()]
            if numbers:
                value = round(sum(numbers) / len(numbers), 1)
    except (OSError, ValueError, subprocess.SubprocessError):
        value = 0.0
    _gpu_cache = (value, now)
    return value


def cpu_percent() -> float:
    return round(psutil.cpu_percent(interval=0.1), 1)


def sample(force: bool = False) -> tuple[str, float, float]:
    """采样一次并写入历史；同一秒内重复调用复用上一条。"""
    with _ONLINE_LOCK:
        stamp = datetime.now().strftime("%H:%M:%S")
        if _history and not force:
            last = _history[-1]
            if last[0] == stamp:
                return last
        cpu = cpu_percent()
        gpu = gpu_percent()
        entry = (stamp, cpu, gpu)
        if _history and _history[-1][0] == stamp:
            _history[-1] = entry
        else:
            _history.append(entry)
        return entry


def history(points: int = 30) -> dict[str, list]:
    points = max(2, min(points, MAX_POINTS))
    sample()
    with _ONLINE_LOCK:
        data = list(_history)
    if not data:
        data = [(datetime.now().strftime("%H:%M:%S"), 0.0, 0.0)]
    while len(data) < points:
        # 数据不足时用最早的采样补齐，保证曲线连续
        data.insert(0, (data[0][0], data[0][1], data[0][2]))
    data = data[-points:]
    return {
        "timestamps": [d[0] for d in data],
        "cpu": [d[1] for d in data],
        "gpu": [d[2] for d in data],
    }


def storage() -> dict[str, float]:
    usage = shutil.disk_usage(str(BASE_DIR))
    total_gb = usage.total / 1024**3
    # ext4/overlay 会给 root 预留 5% 块，disk_usage.used 不含预留部分，
    # 仪表盘上「已用 + 剩余 = 总量」更符合直觉，所以用 total - free 算已用
    used_gb = (usage.total - usage.free) / 1024**3
    free_gb = usage.free / 1024**3
    percent = round(used_gb / total_gb * 100, 1) if total_gb else 0.0
    return {
        "used_gb": round(used_gb, 2),
        "total_gb": round(total_gb, 2),
        "free_gb": round(free_gb, 2),
        "percent": percent,
    }


def reset() -> None:
    """清空采样历史（测试使用）。"""
    with _ONLINE_LOCK:
        _history.clear()
