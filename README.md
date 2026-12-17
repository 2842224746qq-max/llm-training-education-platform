# 大模型教学平台（大模型应用 · 开发平台 · 课堂 · 竞赛）

面向院校人工智能教学的平台原型，覆盖 **大模型应用、大模型开发平台、用户管理、竞赛报名、课程平台**
五条主线：既能体验文本 / 语音 / 视觉 / 全模态模型，也能在「大模型开发平台」里选基座模型、
配 LoRA 参数、一键微调并加载适配器对话。后端 FastAPI 提供接口，前端为原生 HTML/CSS/JS 单页应用，
依赖与运行环境由 **uv** 统一管理。

界面参照《整体架构与功能说明》的产品域划分：顶部导航为大模型应用 / 大模型开发平台 / 课堂平台 /
竞赛报名系统 / 管理系统，管理系统下设系统健康监控、用户管理、资源分配。

## 访问入口（先看这个）

| 场景 | 地址 | 说明 |
| --- | --- | --- |
| **线上部署（当前）** | **<http://117.50.223.171:7860>** | 就是这一条，浏览器直接打开；由 supervisor 常驻 |
| 本机开发调试 | <http://127.0.0.1:8000> | 只在服务器/开发机上有效，默认 `--host 127.0.0.1`，外网访问不到 |
| 接口文档 | `/docs` | 拼在上面任一地址后面，例如 <http://117.50.223.171:7860/docs> |

> ⚠️ **8000 不是线上地址**。这台 CompShare 实例的安全组只放行了 **7860 / 8888**，
> 其他端口即使服务起起来、即使绑了 `0.0.0.0`，外网也连不上。要换端口必须先在云控制台放行，
> 然后改 `deploy/llm-platform.supervisor.conf` 里的 `--port`。
> 另外别同时跑两个实例（`uv run ... --port 8000` 和 supervisor 那份共用一个 SQLite 库与同一块 GPU，
> 会 `database is locked`、互相抢显存）。

## 技术栈

| 层            | 选型                                                          |
| ------------- | ------------------------------------------------------------- |
| 运行时 / 依赖 | [uv](https://docs.astral.sh/uv/) + Python 3.11+               |
| 后端          | FastAPI、SQLAlchemy 2.0、SQLite、PyJWT                        |
| 前端          | 原生 HTML / CSS / JavaScript（无构建步骤），SVG 手绘图表      |
| 训练 / 推理   | LLaMA Factory（源码入库，Apache-2.0）+ transformers 后端       |
| 存储          | 阿里云 OSS（oss2），未配置时落本地                            |
| 语音          | 讯飞录音文件转写（标准版）+ 在线语音合成（流式版，WebSocket） |
| 测试          | pytest + httpx（FastAPI TestClient）                          |

## 目录结构

```
backend/app/
  main.py            # 应用组装（create_app 工厂）
  config.py          # 数据库、密钥、在线窗口、LLaMA Factory 与本地模型配置
  db.py models.py    # SQLAlchemy 基类、数据模型
  security.py        # PBKDF2 口令散列 + JWT
  deps.py            # 依赖注入：当前用户、角色校验
  monitoring.py      # CPU / GPU / 存储采集
  seed.py            # 初始账号、课程、赛事、资源
  ai.py              # 文本模型出口：本地模型 → 百炼 → Ollama → 演示引擎
  local_llm.py       # 本地大模型常驻服务（llamafactory-cli api，回环 8861）
  llamafactory.py    # LLaMA Factory 适配层：数据集 / 基座模型 / 训练调度 / 适配器推理
  multimodal.py      # 视觉（qwen3-vl）与全模态（qwen3-omni）
  voice.py           # 讯飞录音文件转写（ASR 标准版）
  tts.py             # 语音合成：百炼 qwen3-tts-flash（默认）/ 讯飞在线合成 + 音色库
  storage.py         # 文件存储：阿里云 OSS，未配置时落本地
  routers/           # auth / users / system / resources / courses / competitions
                     # chat / files / voice / multimodal / train（大模型开发平台）
  static/            # 单页前端（index.html、login.html、css、js；views/dev.js 是开发平台页）
tests/               # 接口测试：test_api / test_train（开发平台）/ test_local_llm（后端选路）
third_party/         # 第三方代码（LLaMA Factory 源码，来源与许可证见 third_party/README.md）
deploy/              # 部署模板：platform.env.example / llm-platform.supervisor.conf / install.sh
runs/                # 运行时产物：每个训练任务一个 job-<id>/（日志 + LoRA 适配器）
```

## 快速开始

```bash
uv sync                                   # 安装依赖（含 dev 组）
# 仅本机调试：默认只绑 127.0.0.1，外网访问不到；线上请用 supervisor 的 7860
uv run uvicorn app.main:create_app --factory --app-dir backend --reload --port 8000
```

- 本机调试：打开 <http://127.0.0.1:8000>（自动跳登录页），接口文档在 `/docs`
- **线上访问：<http://117.50.223.171:7860>**（`bash deploy/install.sh` 部署，见「部署到 GPU 服务器」）
- 调试完记得停掉手动的实例，只保留 supervisor 那一个，否则两个进程会抢同一个库和同一块显卡

> 「大模型开发平台」需要 `third_party/llamafactory/.venv`（`deploy/install.sh` 会建；手工建是
> `uv venv --python 3.11 third_party/llamafactory/.venv && uv pip install -e third_party/llamafactory`）。
> 没建之前这一页会显示「LLaMA Factory 未接入」，其它页面不受影响。

### 演示账号

| 账号    | 密码       | 角色                                       |
| ------- | ---------- | ------------------------------------------ |
| admin   | admin123   | 平台管理员（用户管理、资源分配、队伍校审） |
| teacher | teacher123 | 教师                                       |
| student | student123 | 学生（报名组队、提交作品）                 |

> 账号与口令仅用于教学演示，生产部署请通过 `PLATFORM_SECRET` 更换 JWT 密钥并修改初始口令。

### 运行测试

```bash
uv run pytest
```

71 项用例全部离线：`tests/conftest.py` 会把云端 Key、Ollama、本地模型统一关掉，
跑测试不会占 GPU，也不会对外发请求。

## 接口一览

| 方法   | 路径                               | 说明                                                  |
| ------ | ---------------------------------- | ----------------------------------------------------- |
| POST   | `/api/auth/login`                  | 登录，返回 JWT 与用户信息                             |
| GET    | `/api/auth/me`                     | 当前用户                                              |
| POST   | `/api/auth/logout`                 | 退出                                                  |
| GET    | `/api/users`                       | 用户列表（按角色 / 关键字 / 状态筛选，管理员）        |
| GET    | `/api/users/options`               | 账号选择项（组队邀请、资源分配用，仅返回最小字段）    |
| POST   | `/api/users`                       | 新增教师 / 学生账号                                   |
| PATCH  | `/api/users/{id}`                  | 修改资料、启停、重置口令                              |
| DELETE | `/api/users/{id}`                  | 删除账号（禁止删除自己与最后一个管理员）              |
| GET    | `/api/system/overview`             | 仪表盘数据：教师 / 学生数、在线数、CPU / GPU、存储    |
| GET    | `/api/system/history?points=N`     | CPU / GPU 使用率曲线                                  |
| GET    | `/api/resources`                   | 系统所有资源                                          |
| GET    | `/api/resources/available`         | 可用资源                                              |
| GET    | `/api/resources/user`              | 本人（管理员可传 `user_id` 查他人）已分配资源         |
| GET    | `/api/resources/allocations`       | 全部资源分配记录（管理员，用户资源页签）              |
| POST   | `/api/resources/assign`            | 分配算力（管理员）                                    |
| GET    | `/api/courses?level=&category=&q=` | 课程列表与筛选                                        |
| GET    | `/api/courses/{id}`                | 课程详情与章节                                        |
| GET    | `/api/competitions`                | 赛事列表（学生登录时返回自己已报名的 `my_team_id`）   |
| GET    | `/api/competitions/{id}/teams`     | 队伍列表（按角色过滤可见范围）                        |
| POST   | `/api/competitions/{id}/teams`     | 报名建队（待校审）                                    |
| POST   | `/api/teams/{id}/review`           | 队伍资格审核（管理员）                                |
| POST   | `/api/teams/{id}/members`          | 邀请队员（队长）                                      |
| DELETE | `/api/teams/{id}/members/{uid}`    | 移除队员（队长）                                      |
| POST   | `/api/teams/{id}/submissions`      | 提交作品（需校审通过）                                |
| GET    | `/api/chat/models`                 | 模型广场：能力卡片 + 当前实际生效的后端与模型名       |
| POST   | `/api/chat`                        | 对话：可续接 `session_id`，落库消息与调用记录         |
| GET    | `/api/chat/sessions`               | 我的历史对话                                          |
| POST   | `/api/chat/sessions`               | 新建空会话                                            |
| DELETE | `/api/chat/sessions/{id}`          | 删除会话（连带消息）                                  |
| GET    | `/api/chat/sessions/{id}/messages` | 会话消息（仅本人可读）                                |
| POST   | `/api/chat/{log_id}/feedback`      | 回答评分 👍/👎，`value` 取 1 / -1 / 0                   |
| GET    | `/api/chat/logs?limit=N`           | 调用记录（学生只看自己，管理员 / 教师看全部）         |
| GET    | `/api/chat/models/available`       | 网关实际可用的模型清单（供「模型自选」，缓存 5 分钟） |
| GET    | `/api/files/status`                | 当前存储后端（oss / local）                           |
| POST   | `/api/files/upload`                | 上传文件（≤100 MB），返回 `key` 与访问地址            |
| GET    | `/api/voice/status`                | ASR / TTS / 存储三方的配置状态                        |
| GET    | `/api/voice/voices`                | 音色库（发音人编码、名称、风格）                      |
| POST   | `/api/voice/transcribe`            | 上传音频并提交讯飞转写任务（异步）                    |
| GET    | `/api/voice/tasks/{id}`            | 查转写任务，未完成时顺带轮询一次讯飞                  |
| GET    | `/api/voice/tasks?limit=N`         | 转写记录（学生只看自己）                              |
| POST   | `/api/voice/tts`                   | 文本转语音，结果落 OSS / 本地并返回播放地址           |
| GET    | `/api/multimodal/status`           | 视觉 / 全模态的模型与配置状态                         |
| POST   | `/api/multimodal/vision`           | 图片理解（`file_key` 或 `media_url`）                 |
| POST   | `/api/multimodal/omni`             | 全模态：图片 / 音频 / 视频 + 文本                     |
| GET    | `/api/dev/overview`                | 开发平台概览：LLaMA Factory 版本、显存、磁盘、任务、推理与本地模型状态 |
| GET    | `/api/dev/datasets`                | 数据集清单（`data/dataset_info.json` 与行数）          |
| POST   | `/api/dev/datasets`                | 上传 alpaca 格式数据集并登记（教师 / 管理员）          |
| GET    | `/api/dev/models`                  | 可选基座模型（预置清单，可开全盘扫描）                 |
| GET    | `/api/dev/jobs`                    | 训练任务列表（实时状态、进度、loss）                   |
| POST   | `/api/dev/jobs`                    | 新建并立即开训（教师 / 管理员）                        |
| GET    | `/api/dev/jobs/{id}`               | 任务详情 + loss 序列                                   |
| GET    | `/api/dev/jobs/{id}/log`           | 训练日志尾部（`?tail=20..2000`）                       |
| POST   | `/api/dev/jobs/{id}/stop`          | 停止训练（按进程组回收）                               |
| DELETE | `/api/dev/jobs/{id}`               | 删除任务记录（进程结束后）                             |
| GET    | `/api/dev/serve`                   | 适配器推理服务状态                                     |
| POST   | `/api/dev/serve/{job_id}`          | 用已完成任务的 LoRA 适配器起推理服务                   |
| POST   | `/api/dev/serve/stop`              | 停掉适配器推理服务                                     |
| GET    | `/api/dev/serve/log`               | 适配器推理服务日志                                     |
| POST   | `/api/dev/chat`                    | 与微调后的模型对话（转发到本机 OpenAI 兼容接口）       |

## 模型体验的四个模块

| 模块     | 后端                                                                     | 说明                                                                         |
| -------- | ------------------------------------------------------------------------ | ---------------------------------------------------------------------------- |
| 文本模型 | **本地模型**（Qwen2.5-3B-Instruct，服务器 4090）；不可用时降级百炼 / Ollama | 系统提示词 + 温度 + 生成长度 + 模型自选（本地模型 + 网关清单），带 token 用量与耗时 |
| 语音模型 | ASR：讯飞录音文件转写（标准版）；TTS：百炼 `qwen3-tts-flash`（可切讯飞） | 上传音频→异步转写→取回文本；文本→wav，音色库可选，支持自定义音色名           |
| 视觉模型 | 百炼 `qwen3-vl-plus`                                                     | 图片先落 OSS，再以 URL 交给模型                                              |
| 全模态   | 百炼 `qwen3-omni-flash`                                                  | 图片 / 音频 / 视频 + 文本统一输入                                            |

语音 / 视觉 / 全模态共用同一把百炼 Key（本地模型不依赖它）；讯飞的 ASR 与 TTS 各需一对凭证（见下）。

## 文件走向：OSS 中转

云端模型读不到本机路径，因此所有多媒体文件都走同一条链路：

```
浏览器上传 → /api/files/upload → storage.put()
            ├─ 配置了 OSS：put_object + 生成签名 URL（私有桶也能读）
            └─ 未配置 OSS：写 data/uploads/，小文件转 data URI 内联给模型
          → 视觉 / 全模态 / 语音接口只接收 key，每次调用现签地址
```

库里只存对象名，不存签名地址——签名会过期，存下来必然失效。

## 配置（backend/.env）

```bash
cp backend/.env.example backend/.env     # 该文件已被 .gitignore 忽略
```

| 变量                                                            | 用途                                                                                 |
| --------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| `PLATFORM_OPENAI_KEY`                                           | 百炼 Key，文本 / 视觉 / 全模态共用                                                   |
| `PLATFORM_OPENAI_MODEL`                                         | 文本模型，默认 `qwen-plus`                                                           |
| `PLATFORM_OPENAI_BASE`                                          | 兼容地址；私有 MaaS 工作空间填 `https://ws-xxx.maas.aliyuncs.com/compatible-mode/v1` |
| `PLATFORM_VISION_MODEL` / `PLATFORM_OMNI_MODEL`                 | 默认 `qwen3-vl-plus` / `qwen3-omni-flash`                                            |
| `PLATFORM_OSS_ENDPOINT` / `_BUCKET` / `_KEY_ID` / `_KEY_SECRET` | 四项齐备才启用 OSS                                                                   |
| `PLATFORM_OSS_SIGNED_TTL`                                       | 签名 URL 有效期，默认 3600 秒                                                        |
| `PLATFORM_XFYUN_APP_ID` / `PLATFORM_XFYUN_API_SECRET`           | 讯飞 ASR（标准版只需要这两个）                                                       |
| `PLATFORM_TTS_PROVIDER`                                         | `auto`（默认：讯飞配齐用讯飞，否则百炼）/ `dashscope` / `xfyun`                      |
| `PLATFORM_TTS_MODEL`                                            | 百炼合成模型，默认 `qwen3-tts-flash`                                                 |
| `PLATFORM_XFYUN_API_KEY`                                        | 仅当讯飞也开通了 TTS 时才需要，与 APISecret 一起                                     |
| `PLATFORM_LOCAL_ENABLED`                                        | 是否启用本地模型，默认 `1`                                                           |
| `PLATFORM_LOCAL_MODEL`                                          | 本地基座模型路径，默认 `/model/ModelScope/Qwen/Qwen2.5-3B-Instruct`                   |
| `PLATFORM_LOCAL_MODEL_NAME` / `_TEMPLATE`                       | 模型对外名字与对话模板（默认 `qwen2.5-3b-instruct` / `qwen`）                         |
| `PLATFORM_LOCAL_PORT`                                           | 本地模型服务回环端口，默认 8861                                                       |
| `PLATFORM_LLM_PROVIDER`                                         | `auto`（默认：本地模型→百炼→Ollama→演示引擎）/ `local` / `openai` / `ollama` / `mock` |
| `PLATFORM_LF_HOME` / `_VENV` / `_RUNS`                          | LLaMA Factory 源码、venv 与运行目录，默认都在项目内                                   |
| `PLATFORM_LF_MODEL_PRESETS`                                     | 界面上可选的基座模型（逗号分隔），默认 6 个                                           |
| `PLATFORM_LF_SCAN_MODELS`                                       | 设成 `1` 才全盘扫描模型盘（默认只给预置清单）                                          |
| `PLATFORM_LF_SERVE_PORT`                                        | 适配器推理回环端口，默认 8860                                                         |

**缺配置时的行为**：不报 500。文本模型按「本地模型 → 百炼 → Ollama → 内置演示引擎」依次降级，
全都没有时用演示引擎把调用链路摊开给学生看（不编造答案）；语音返回 `status=unconfigured`
并说明缺哪个变量；文件退回本地存储。
界面上每个模块都标着当前实际后端，`/api/chat/logs` 与 `/api/voice/tasks` 里能看到每次调用走的是谁。

**音色库**：百炼内置 Cherry / Serena / Ethan / Chelsie / Dylan（北京话）/ Jada（吴语）/
Sunny（四川话）/ Nofish 共 8 个音色；讯飞后端对应 8 个发音人编码。控制台里下载/授权了更多音色后，
把音色名填进语音页的「自定义 vcn」即可，无需改代码。

**讯飞标准版的两个坑**（实测记录，避免重复踩）：

1. `POST /v2/api/upload` 的参数必须放在 **query string**，音频作为 **裸 body**（`Content-Type: application/octet-stream`）上传。
   照文档用 multipart 提交会一直回 `100003 fileSize ... is not match actual size:0`。
2. `POST /v2/api/getResult` 同样走 query string，放 JSON body 会回 `26610 appId illegal`；
   业务数据在 `content` 字段（不是 `data`），文本在 `content.orderResult` 里的嵌套 JSON 中。
3. 纯音乐/静音文件会返回 `orderInfo.failType=6`（音频中没有有效语音），这是正常失败，不是签名问题。

**为什么 TTS 默认不是讯飞**：讯飞「录音文件转写（标准版）」只发 AppID + APISecret，
够做 ASR，但语音合成要另外开通「在线语音合成」才有 APIKey。为了避免卡在没开通的功能上，
TTS 默认复用百炼的 Key；讯飞三件套填齐后 `auto` 会自动优先用讯飞。

## 权限边界

依据知识库《统一用户与权限边界汇总》做简化实现：

- **平台管理员**：账号治理、算力分配、队伍资格审核；管理流程不包含专家评分权。
- **教师**：查看关联队伍，无校审权、无作品提交权。
- **学生**：报名建队、队长管理本队成员、校审通过后提交作品；只能看到本人 / 本队的队伍与提交记录。
- **开发平台**：学生可查看训练任务、进度与日志，可用微调后的模型对话；新建 / 停止 / 删除训练任务
  与上传数据集需要教师或管理员，且只能操作自己创建的任务（管理员不限）。
- 判断顺序：账号有效 → 角色 → 关系（本校 / 本队 / 本课程）→ 状态与时间 → 配额。

## 分支说明

| 分支                              | 内容                                                                                        |
| --------------------------------- | ------------------------------------------------------------------------------------------- |
| `main`                            | 当前开发主线：完整界面（用户管理、竞赛、课堂、系统监控）+ 大模型开发平台（LLaMA Factory 接入） |
| `feature/user-competition-course` | 早期做用户管理 / 竞赛 / 课堂界面的分支，已并入 `main`，仅为追溯保留                          |

## 本地大模型（默认对话后端）

「大模型应用」里的文本对话默认调用**部署在服务器上的本地模型**，不依赖外网：

```
浏览器 → /api/chat → app.ai（顺序：本地模型 → 百炼 → Ollama → 演示引擎）
                          └── app.local_llm → llamafactory-cli api（127.0.0.1:8861）
```

- 权重来自服务器模型盘（`/model`），不用下载；默认 `Qwen2.5-3B-Instruct`，
  换模型只改 `PLATFORM_LOCAL_MODEL` / `PLATFORM_LOCAL_MODEL_NAME` / `PLATFORM_LOCAL_TEMPLATE`。
- 只监听回环端口，浏览器拿不到模型端口，统一由平台转发；对话会落 `chat_logs` 供课后分析。
- **训练优先**：一块 24G 卡装不下「常驻模型 + 训练」，所以新建训练任务或启动适配器推理时
  平台会先让本地模型退出、释放显存；之后第一次对话再懒加载回来（首次会稍慢，
  没加载完的那次请求自动降级到百炼或演示引擎，不会卡住页面）。
- 状态落 `runs/local-llm.json`，日志 `runs/local-llm.log`。

## 大模型开发平台：接入 LLaMA Factory

「大模型开发平台」不再是静态的配额页，而是直接调度随项目一起入库的
**LLaMA Factory**（`third_party/llamafactory`，来源与许可证见
[`third_party/README.md`](third_party/README.md)）：选基座模型与数据集 → 配 LoRA/QLoRA 参数 →
一键开训 → 看 loss 曲线与日志 → 训练完成后加载适配器在线对话。

```
平台后端（FastAPI，与 LLaMA Factory 同机）
  ├── 训练：生成 config.yaml → setsid third_party/llamafactory/.venv/bin/llamafactory-cli train cfg.yaml
  │         日志落 runs/job-<id>/train.log，产物落 runs/job-<id>/out
  ├── 观测：解析日志里的 {'loss': ..., 'epoch': ...} 得到进度与曲线
  └── 推理：llamafactory-cli api（OpenAI 兼容，仅监听 127.0.0.1:8860）
            平台转发 /v1/chat/completions，浏览器不直连模型服务
```

一块 4090 同时只能干一件事，因此**训练、适配器推理、本地对话模型三者互斥**：有任务在跑时再提交
训练会返回 409；开训或起适配器推理前会先停掉本地对话模型并清理残留的推理进程，把显存腾出来。
任务记录落 `training_jobs` 表，重启服务不丢历史。

| 接口                              | 方法   | 说明                                                  |
| --------------------------------- | ------ | ----------------------------------------------------- |
| `/api/dev/overview`               | GET    | LLaMA Factory 版本/路径、显存、磁盘、任务与推理服务状态 |
| `/api/dev/datasets`               | GET    | `data/dataset_info.json` 里的数据集与行数              |
| `/api/dev/datasets`               | POST   | 上传 alpaca 格式数据集并登记（教师 / 管理员）          |
| `/api/dev/models`                 | GET    | 可选基座模型：默认 6 个预置项（`PLATFORM_LF_MODEL_PRESETS`），并给出 template |
| `/api/dev/jobs`                   | GET    | 任务列表（含实时状态、进度、loss）                     |
| `/api/dev/jobs`                   | POST   | 新建并立即开训（教师 / 管理员）                        |
| `/api/dev/jobs/{id}`              | GET    | 任务详情 + loss 序列                                   |
| `/api/dev/jobs/{id}/log`          | GET    | 训练日志尾部（`?tail=200`）                            |
| `/api/dev/jobs/{id}/stop`         | POST   | 停止训练（按进程组回收）                               |
| `/api/dev/jobs/{id}`              | DELETE | 删除任务记录（进程结束后）                             |
| `/api/dev/serve`                  | GET    | 推理服务状态                                           |
| `/api/dev/serve/{job_id}`         | POST   | 用某个已完成任务的适配器起推理服务                     |
| `/api/dev/serve/stop`             | POST   | 停掉推理服务                                           |
| `/api/dev/serve/log`              | GET    | 推理服务日志                                           |
| `/api/dev/chat`                   | POST   | 与微调后的模型对话（转发到本机 OpenAI 兼容接口）       |

**权限**：学生可查看任务、进度与日志，可用微调后的模型对话；新建 / 停止 / 删除任务需要教师或管理员。

**参数范围**（超出会返回 422，并在界面上指出是哪一项）：

| 参数 | 范围 | 默认 |
| --- | --- | --- |
| 训练轮数 `num_epochs` | > 0 且 ≤ 20 | 3 |
| 学习率 `learning_rate` | > 0 且 ≤ 0.01 | 1e-4 |
| batch size | 1–32 | 1 |
| 梯度累积 `grad_accum` | 1–128 | 8 |
| 截断长度 `cutoff_len` | 128–8192 | 1024 |
| LoRA rank | 1–128 | 8 |
| 最多样本数 `max_samples` | ≥ 0（0 = 全量） | 0 |
| 问答 `temperature` / `max_tokens` | 0–2 / 16–4096 | 0.7 / 512 |
| 日志 `tail` | 20–2000 行 | 200 |

**环境踩坑记录**（这台机器上实测）：

1. `torch` 与 `torchvision` 必须成对安装，否则报 `operator torchvision::nms does not exist`。
2. `ktransformers`（以及 `*-kt` 系列包）要求同一 venv **不能存在**上游 `transformers`，
   与 LLaMA Factory 常规训练互斥；`gptqmodel` / `hqq` / `torchao` 又会和 `transformers 5.x`
   抢版本。所以 `third_party/llamafactory/.venv` 里只装 LLaMA Factory 官方主依赖
   （torch 2.15 + torchvision 0.29.2 + transformers 5.24.1 + peft 0.18.1），
   量化 / kt 这类实验另开环境，不要往这个 venv 里叠。
3. 训练命令要 `cd` 到 LLaMA Factory 目录再跑，它按仓库内的 `data/` 找数据集。
4. 显存不够时（OOM）日志里的原始报错看不出该改什么，平台会把它翻成
   「调小 batch size / 把截断长度降到 512 / 改用 QLoRA」。

### 只用了 LLaMA Factory 的一小部分能力

一块 24G 的 4090 决定了很多功能不值得接进来，所以只挑了实现简单、显存开销小的：

| 用到 | 说明 |
| --- | --- |
| `train` + `stage: sft` | LoRA / QLoRA 指令微调（`lora_rank`、`cutoff_len`、epochs、lr、梯度累积） |
| `api` | 基座模型与 LoRA 适配器的 OpenAI 兼容推理服务（`infer_backend: huggingface`） |
| `dataset_info.json` | alpaca 格式数据集登记，支持上传自定义 |
| `template` | Qwen / Llama 等对话模板，按模型名自动带出 |

**没接**：DPO / KTO / PPO / Reward、预训练、Export（合并权重）、评测、LlamaBoard WebUI、
Ray / DeepSpeed / vLLM / SGLang、多模态训练。需要的话再单独加，不影响现有链路。

**磁盘**：训练日志与 LoRA 产物都在 `runs/job-<id>/`，删任务记录不会删产物，需要时可手工清理。

### 部署到 GPU 服务器

项目自带部署模板，服务器上一次跑完：

```bash
bash deploy/install.sh
```

它做四件事：建平台 venv（`uv sync`）、建 LLaMA Factory 的 venv
（`third_party/llamafactory/.venv`）、生成 `backend/.env`、把
`deploy/llm-platform.supervisor.conf` 写进 `/etc/supervisor/conf.d/` 并拉起服务。

- 服务地址：<http://<服务器IP>:7860> —— **不是 8000**。这台实例对外只放开了 7860 / 8888，
  其他端口外网一律不通（安全组），所以平台占用 7860；
  原先的 Stable Diffusion WebUI 已停用并连同它的 conda 环境一起删除、`/start.d/sd.sh`
  改名为 `sd.sh.disabled`，平台不需要它）。
- 全部配置集中在 `deploy/platform.env.example`（复制为 `backend/.env`），
  路径默认相对项目根目录，整个项目拷到别的机器不用改。
- 训练产物与日志：`runs/job-<id>/`；适配器推理回环端口 8860；本地模型回环端口 8861。
- 手动重启：`supervisorctl -c /usr/supervisor/supervisord.conf restart llm-platform`。

## 教学智能体（教师工作台 → 学生社区）

按《教学智能体流程 v0.5》落地，业务规则由后端执行，模型只负责"起草"：

```
教师选班课 → 说一句话（题量从话里解析）→ 生成复习包（通知 / 资料 / 题目）
   → 改题 / 删题（按题型缺额自动补题）/ 勾选入优质题库 → 发布到班级社区
学生看帖（提交前响应里没有 answer 字段）→ 全部作答后整份提交
   → 立刻解锁答案解析 + 自动评分（客观题规则比对；主观题模型评分，失败记 pending）
教师复核改分 → 改题后重新发布：按"发布时的题目指纹快照"比对，只重置改过的题
```

- 接口：`/api/teach/*`（offerings、exams、packs、questions、to-bank、publish、republish、
  posts、submit、result、submissions、answers/{id}/grade、bank）
- 权限：教师只能操作自己任教的班课；学生只能看本班帖子；改题库、改分都写 `audit_logs`
- 模型不可用时：出题退回**模板题**（接口 message 写明原因），主观题记 `pending` 不记零分
- 页面：`#/teach`（教师：范围 / 打磨 / 复核；学生：社区 / 作答 / 结果）

## 在线编程（代码在 Docker 容器里跑）

```
平台 → 127.0.0.1:8901（supervisor 常驻 SSH 隧道）→ 无卡机 dockerd → 一次性容器
        docker run --rm -i --network none -m 256m --cpus 1 --pids-limit 64 --read-only
```

- 接口：`GET /api/code/status|problems|problems/{id}|runs`、`POST /api/code/run`
- 沙箱服务：`deploy/code-sandbox/sandbox.py`（标准库实现，`X-Sandbox-Token` 鉴权，
  只有 `/health` 与 `/run`；超时 `docker kill`，不落持久文件）
- 沙箱机**不需要 GPU**（只跑 Python 判题），可用无卡模式省成本；
  沙箱不可达时平台降级为本机受限子进程，并在结果里标 `backend=local`，界面会提示未使用容器隔离
- 配置：`PLATFORM_SANDBOX_URL` / `PLATFORM_SANDBOX_TOKEN`（沙箱 token 在沙箱机 `~/.code-sandbox-token`）
- 部署模板：`deploy/code-sandbox/`（服务 + systemd 单元 + 说明）、`deploy/code-tunnel.supervisor.conf`（双机隧道）；**单机部署**与「跑不了 Docker 时怎么办」见 `deploy/code-sandbox/README.md`
- 页面：`#/code`（题目 + 编辑器 + 运行结果）

## 界面结构

| 页面           | 路径                | 说明                                                         |
| -------------- | ------------------- | ------------------------------------------------------------ |
| 登录           | `/login`            | 账号密码登录，token 存本地，401 自动回登录页                 |
| 大模型应用     | `#/apps`            | 五个页签：文本模型 / 语音模型 / 视觉模型 / 全模态 / 调用记录 |
| 大模型开发平台 | `#/dev`             | 训练任务 / 新建微调 / 推理体验 / 数据与基座四个页签（接 LLaMA Factory） |
| 教学智能体     | `#/teach`           | 教师：范围 / 打磨题目 / 复核改分；学生：社区 / 作答 / 结果 |
| 在线编程       | `#/code`            | 题目 + 编辑器，代码送 Docker 沙箱运行并判题              |
| 课堂平台       | `#/classroom`       | 学历 / 课程方向筛选、关键字搜索、课程卡片与章节目录          |
| 竞赛报名系统   | `#/competition`     | 赛事卡片、报名建队、队员管理、资格校审、作品提交             |
| 管理系统       | `#/admin`           | 入口页（系统健康监控 / 用户管理 / 资源分配）                 |
| 系统健康监控   | `#/admin/health`    | CPU / GPU 折线图（3 秒轮询）、仪表盘指标、存储使用率         |
| 用户管理       | `#/admin/users`     | 账号列表、角色筛选、搜索、分页、新增 / 查看 / 编辑 / 删除    |
| 资源分配       | `#/admin/resources` | 系统所有资源 / 可用资源 / 用户资源三个页签，分配算力         |
