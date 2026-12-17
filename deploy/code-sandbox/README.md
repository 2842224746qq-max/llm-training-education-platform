# 代码沙箱（在线编程的执行环境）

在线编程的代码**不在 Web 进程里执行**，而是交给这台独立的机器，在一次性 Docker 容器里跑：

```
平台（GPU 机） → 127.0.0.1:8901（supervisor 的 code-tunnel，SSH 隧道）
                    → 沙箱机 dockerd → docker run --rm -i --network none -m 256m --cpus 1 --pids-limit 64 --read-only
```

## 为什么单独一台机器

- 平台所在的 CompShare 实例本身是容器，没有 `CAP_SYS_ADMIN`，`unshare` 被拒，
  dockerd 能起来但**解镜像层时报 `unshare: operation not permitted`**，跑不了容器；
- 这台沙箱机是真虚拟机（overlayfs + cgroup v2），Docker 正常；
- **不需要 GPU**：只跑 Python 判题，可以开无卡模式省钱。要让学生写 GPU 代码时，
  再单独准备一台带卡的执行机，平台只改 `PLATFORM_SANDBOX_URL` 即可。

## 部署步骤（沙箱机）

```bash
# 1. 安装 docker（Ubuntu 24.04 自带源里的 docker.io 就够）
sudo apt-get update && sudo apt-get install -y docker.io
sudo systemctl enable --now docker

# 2. 拉镜像（国内直连 Docker Hub 常超时，用镜像源再打本地 tag）
sudo docker pull docker.m.daocloud.io/library/python:3.11-slim
sudo docker tag docker.m.daocloud.io/library/python:3.11-slim python:3.11-slim

# 3. 放服务并启动
mkdir -p ~/cjl/code-sandbox
cp sandbox.py code-sandbox.service ~/cjl/code-sandbox/
sudo cp ~/cjl/code-sandbox/code-sandbox.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now code-sandbox

# 4. 拿 token（首次启动自动生成）与自检
cat ~/.code-sandbox-token
curl -s http://127.0.0.1:8901/health     # {"ok":true,"docker":"29.x","image_ready":true}
```

沙箱服务需要免密 sudo 调 docker（`ubuntu` 用户在 docker 组，或用 `sudo -n`），
否则容器起不来，`/health` 会返回 `ok=false` 并带上原因。

## 平台侧接线（GPU 机）

```bash
# backend/.env
PLATFORM_SANDBOX_URL=http://127.0.0.1:8901
PLATFORM_SANDBOX_TOKEN=<沙箱机 ~/.code-sandbox-token 的内容>

# 隧道（supervisor 常驻，见 /etc/supervisor/conf.d/code-tunnel.conf）
ssh-keygen -t ed25519 -N "" -f /root/.ssh/code_sandbox
ssh-copy-id -i /root/.ssh/code_sandbox.pub ubuntu@<沙箱机IP>     # 或手工追加到 authorized_keys
# supervisor 命令行：
#   ssh -N -i /root/.ssh/code_sandbox -o ExitOnForwardFailure=yes \
#       -L 127.0.0.1:8901:127.0.0.1:8901 ubuntu@<沙箱机IP>
```

隧道的好处：**不用在云控制台放端口**，沙箱只监听回环，平台也只在回环上访问它。

## 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | `{ok, docker, image, image_ready}`，平台据此显示"容器隔离中 / 不可用" |
| POST | `/run` | 需要 header `X-Sandbox-Token`；body `{code, stdin, expected, timeout_sec, memory_mb}` |

`/run` 返回 `{status, stdout, stderr, passed, duration_ms, backend}`；
`status` 取 `ok / failed / timeout / error`，`passed` 是"输出与 expected 逐行对比"的结果。

## 失败时的行为

平台侧 `app/coding.py` 有 `mode` 参数：

- `auto`（默认）：容器优先，失败自动重试后**降级为本机受限子进程**，结果标 `degraded`；
- `docker`：只用容器，失败返回 `remote_failed`，由用户在页面上点「重试容器 / 改用本机」；
- `local`：直接本机执行（隔离性弱，仅当沙箱不可用时兜底）。

降级执行仍然限内存/CPU/文件大小并超时终止，但没有独立内核命名空间，权限边界比容器弱。
