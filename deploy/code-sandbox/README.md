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

## 单机部署：平台和沙箱放在同一台服务器

不再需要隧道，配置更少。分两种情况：

### 情况 A：这台机器能正常跑 Docker（真虚拟机 / 物理机 / 特权容器）

```bash
# 1. 沙箱服务跟着平台放在同一台
cp deploy/code-sandbox/sandbox.py /opt/code-sandbox/
sudo cp deploy/code-sandbox/code-sandbox.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now code-sandbox

# 2. 平台直连回环，不需要 SSH 隧道
# backend/.env
PLATFORM_SANDBOX_URL=http://127.0.0.1:8901
PLATFORM_SANDBOX_TOKEN=$(cat ~/.code-sandbox-token)
```

`/etc/supervisor/conf.d/` 里**不要**放 `code-tunnel.conf`；只需要
`llm-platform.conf`（和 `dockerd.conf`，如果你希望平台自己拉起 dockerd 而不是用 systemd）。

> 同一台机器上跑容器判题 + 训练时会争抢资源：判题容器限制在 1 核 256MB，
> 训练吃显存，两者可以共存；但如果排队的提交很多，建议给沙箱单独一台（就是现在的双机方案）。

### 情况 B：这台机器跑不了 Docker（例如 CompShare 这类容器实例）

`CapEff` 里没有 `CAP_SYS_ADMIN`，`unshare` 会被拒，dockerd 能起来但解镜像层会报
`unshare: operation not permitted`。这时有三种选择，按推荐顺序：

| 做法 | 怎么配 | 结果 |
| --- | --- | --- |
| 继续用远端沙箱机 | 保留 `code-tunnel.conf` + `PLATFORM_SANDBOX_URL=http://127.0.0.1:8901` | 代码在真容器里执行（推荐） |
| 本机降级执行 | `PLATFORM_SANDBOX_URL=`（留空）或让页面选「只用本机」 | 代码在本机受限子进程里跑：限内存/CPU/文件大小 + 超时，但**没有容器级隔离** |
| 申请特权实例 | 在云控制台把实例改成特权模式（能拿到 `CAP_SYS_ADMIN`） | dockerd 可用，回到情况 A |

页面上的「执行方式」下拉就是给这种情况用的：

- `auto`：先容器，失败自动重试后降级本机（结果标"已降级"）
- `docker`：只用容器，失败就报错，由用户点「重试容器 / 改用本机」
- `local`：直接本机执行

### 单机部署的 supervisor 清单

```
/etc/supervisor/conf.d/
├── llm-platform.conf     # 平台本体（deploy/llm-platform.supervisor.conf）
├── dockerd.conf          # 可选：平台自己拉起 dockerd（能跑 Docker 时）
└── code-tunnel.conf      # 只有双机方案才需要（deploy/code-tunnel.supervisor.conf）
```

改完都要 `supervisorctl -c /usr/supervisor/supervisord.conf update`。

## 双机与单机怎么选

| | 双机（当前部署） | 单机（Docker 可用） |
| --- | --- | --- |
| 隔离性 | 代码在另一台机器的容器里，出问题不影响平台 | 同机容器，隔离仍在，但抢 CPU/内存 |
| 成本 | 多一台（可无卡） | 省一台 |
| 配置复杂度 | 多一条隧道 + 一对 SSH key | 无隧道 |
| 适用 | 平台跑在容器实例里、或判题并发较高 | 平台跑在真虚拟机、判题量小 |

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
