# 大模型教学平台（后端接口 + 简易前端）

面向院校人工智能教学的平台原型，覆盖 **大模型应用、用户管理、竞赛报名、课程平台** 四条主线，
后端使用 FastAPI 提供接口，前端为原生 HTML/CSS/JS 单页应用，依赖与运行环境由 **uv** 统一管理。

界面参照《整体架构与功能说明》的产品域划分：顶部导航为大模型应用 / 大模型开发平台 / 课堂平台 /
竞赛报名系统 / 管理系统，管理系统下设系统健康监控、用户管理、资源分配。

## 技术栈

| 层 | 选型 |
| --- | --- |
| 运行时 / 依赖 | [uv](https://docs.astral.sh/uv/) + Python 3.11+ |
| 后端 | FastAPI、SQLAlchemy 2.0、SQLite、PyJWT |
| 前端 | 原生 HTML / CSS / JavaScript（无构建步骤），SVG 手绘图表 |
| 存储 | 阿里云 OSS（oss2），未配置时落本地 |
| 语音 | 讯飞录音文件转写（标准版）+ 在线语音合成（流式版，WebSocket） |
| 测试 | pytest + httpx（FastAPI TestClient） |

## 目录结构

```
backend/app/
  main.py            # 应用组装（create_app 工厂）
  config.py          # 数据库、密钥、在线窗口配置
  db.py models.py    # SQLAlchemy 基类、数据模型
  security.py        # PBKDF2 口令散列 + JWT
  deps.py            # 依赖注入：当前用户、角色校验
  monitoring.py      # CPU / GPU / 存储采集
  seed.py            # 初始账号、课程、赛事、资源
  ai.py              # 文本模型出口：百炼（OpenAI 兼容）/ Ollama / 演示引擎
  multimodal.py      # 视觉（qwen3-vl）与全模态（qwen3-omni）
  voice.py           # 讯飞录音文件转写（ASR 标准版）
  tts.py             # 语音合成：百炼 qwen3-tts-flash（默认）/ 讯飞在线合成 + 音色库
  storage.py         # 文件存储：阿里云 OSS，未配置时落本地
  routers/           # auth / users / system / resources / courses / competitions
                     # chat / files / voice / multimodal
  static/            # 单页前端（index.html、login.html、css、js）
tests/test_api.py    # 接口测试
```

## 快速开始

```bash
uv sync                                   # 安装依赖（含 dev 组）
uv run uvicorn app.main:create_app --factory --app-dir backend --reload --port 8000
```

打开 <http://127.0.0.1:8000> 会自动跳转登录页；接口文档在 <http://127.0.0.1:8000/docs>。

### 演示账号

| 账号 | 密码 | 角色 |
| --- | --- | --- |
| admin | admin123 | 平台管理员（用户管理、资源分配、队伍校审） |
| teacher | teacher123 | 教师 |
| student | student123 | 学生（报名组队、提交作品） |

> 账号与口令仅用于教学演示，生产部署请通过 `PLATFORM_SECRET` 更换 JWT 密钥并修改初始口令。

### 运行测试

```bash
uv run pytest
```

## 接口一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/auth/login` | 登录，返回 JWT 与用户信息 |
| GET | `/api/auth/me` | 当前用户 |
| POST | `/api/auth/logout` | 退出 |
| GET | `/api/users` | 用户列表（按角色 / 关键字 / 状态筛选，管理员） |
| GET | `/api/users/options` | 账号选择项（组队邀请、资源分配用，仅返回最小字段） |
| POST | `/api/users` | 新增教师 / 学生账号 |
| PATCH | `/api/users/{id}` | 修改资料、启停、重置口令 |
| DELETE | `/api/users/{id}` | 删除账号（禁止删除自己与最后一个管理员） |
| GET | `/api/system/overview` | 仪表盘数据：教师 / 学生数、在线数、CPU / GPU、存储 |
| GET | `/api/system/history?points=N` | CPU / GPU 使用率曲线 |
| GET | `/api/resources` | 系统所有资源 |
| GET | `/api/resources/available` | 可用资源 |
| GET | `/api/resources/user` | 本人（管理员可传 `user_id` 查他人）已分配资源 |
| GET | `/api/resources/allocations` | 全部资源分配记录（管理员，用户资源页签） |
| POST | `/api/resources/assign` | 分配算力（管理员） |
| GET | `/api/courses?level=&category=&q=` | 课程列表与筛选 |
| GET | `/api/courses/{id}` | 课程详情与章节 |
| GET | `/api/competitions` | 赛事列表（学生登录时返回自己已报名的 `my_team_id`） |
| GET | `/api/competitions/{id}/teams` | 队伍列表（按角色过滤可见范围） |
| POST | `/api/competitions/{id}/teams` | 报名建队（待校审） |
| POST | `/api/teams/{id}/review` | 队伍资格审核（管理员） |
| POST | `/api/teams/{id}/members` | 邀请队员（队长） |
| DELETE | `/api/teams/{id}/members/{uid}` | 移除队员（队长） |
| POST | `/api/teams/{id}/submissions` | 提交作品（需校审通过） |
| GET | `/api/chat/models` | 模型广场：能力卡片 + 当前实际生效的后端与模型名 |
| POST | `/api/chat` | 对话：可续接 `session_id`，落库消息与调用记录 |
| GET | `/api/chat/sessions` | 我的历史对话 |
| POST | `/api/chat/sessions` | 新建空会话 |
| DELETE | `/api/chat/sessions/{id}` | 删除会话（连带消息） |
| GET | `/api/chat/sessions/{id}/messages` | 会话消息（仅本人可读） |
| POST | `/api/chat/{log_id}/feedback` | 回答评分 👍/👎，`value` 取 1 / -1 / 0 |
| GET | `/api/chat/logs?limit=N` | 调用记录（学生只看自己，管理员 / 教师看全部） |
| GET | `/api/chat/models/available` | 网关实际可用的模型清单（供「模型自选」，缓存 5 分钟） |
| GET | `/api/files/status` | 当前存储后端（oss / local） |
| POST | `/api/files/upload` | 上传文件（≤100 MB），返回 `key` 与访问地址 |
| GET | `/api/voice/status` | ASR / TTS / 存储三方的配置状态 |
| GET | `/api/voice/voices` | 音色库（发音人编码、名称、风格） |
| POST | `/api/voice/transcribe` | 上传音频并提交讯飞转写任务（异步） |
| GET | `/api/voice/tasks/{id}` | 查转写任务，未完成时顺带轮询一次讯飞 |
| GET | `/api/voice/tasks?limit=N` | 转写记录（学生只看自己） |
| POST | `/api/voice/tts` | 文本转语音，结果落 OSS / 本地并返回播放地址 |
| GET | `/api/multimodal/status` | 视觉 / 全模态的模型与配置状态 |
| POST | `/api/multimodal/vision` | 图片理解（`file_key` 或 `media_url`） |
| POST | `/api/multimodal/omni` | 全模态：图片 / 音频 / 视频 + 文本 |

## 模型体验的四个模块

| 模块 | 后端 | 说明 |
| --- | --- | --- |
| 文本模型 | 阿里云百炼（OpenAI 兼容） | 系统提示词 + 温度 + 生成长度 + 模型自选（清单来自网关），带 token 用量与耗时 |
| 语音模型 | ASR：讯飞录音文件转写（标准版）；TTS：百炼 `qwen3-tts-flash`（可切讯飞） | 上传音频→异步转写→取回文本；文本→wav，音色库可选，支持自定义音色名 |
| 视觉模型 | 百炼 `qwen3-vl-plus` | 图片先落 OSS，再以 URL 交给模型 |
| 全模态 | 百炼 `qwen3-omni-flash` | 图片 / 音频 / 视频 + 文本统一输入 |

四者共用同一把百炼 Key；讯飞的 ASR 与 TTS 各需一对凭证（见下）。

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

| 变量 | 用途 |
| --- | --- |
| `PLATFORM_OPENAI_KEY` | 百炼 Key，文本 / 视觉 / 全模态共用 |
| `PLATFORM_OPENAI_MODEL` | 文本模型，默认 `qwen-plus` |
| `PLATFORM_OPENAI_BASE` | 兼容地址；私有 MaaS 工作空间填 `https://ws-xxx.maas.aliyuncs.com/compatible-mode/v1` |
| `PLATFORM_VISION_MODEL` / `PLATFORM_OMNI_MODEL` | 默认 `qwen3-vl-plus` / `qwen3-omni-flash` |
| `PLATFORM_OSS_ENDPOINT` / `_BUCKET` / `_KEY_ID` / `_KEY_SECRET` | 四项齐备才启用 OSS |
| `PLATFORM_OSS_SIGNED_TTL` | 签名 URL 有效期，默认 3600 秒 |
| `PLATFORM_XFYUN_APP_ID` / `PLATFORM_XFYUN_API_SECRET` | 讯飞 ASR（标准版只需要这两个） |
| `PLATFORM_TTS_PROVIDER` | `auto`（默认：讯飞配齐用讯飞，否则百炼）/ `dashscope` / `xfyun` |
| `PLATFORM_TTS_MODEL` | 百炼合成模型，默认 `qwen3-tts-flash` |
| `PLATFORM_XFYUN_API_KEY` | 仅当讯飞也开通了 TTS 时才需要，与 APISecret 一起 |

**缺配置时的行为**：不报 500。文本模型降级到内置演示引擎（把调用链路摊开给学生看，
不编造答案）；语音返回 `status=unconfigured` 并说明缺哪个变量；文件退回本地存储。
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
- 判断顺序：账号有效 → 角色 → 关系（本校 / 本队 / 本课程）→ 状态与时间 → 配额。

## 分支说明

| 分支 | 内容 |
| --- | --- |
| `main` | 后端接口 + 简易前端（登录、导航、接口直连的列表页） |
| `feature/user-competition-course` | 完整界面：用户管理系统（增删改查 / 分页 / 筛选）、竞赛平台（报名、组队、校审、提交）、课堂平台（学历 / 方向筛选、搜索、课程详情）、系统健康监控（CPU / GPU 曲线、仪表盘、存储） |

## 界面结构

| 页面 | 路径 | 说明 |
| --- | --- | --- |
| 登录 | `/login` | 账号密码登录，token 存本地，401 自动回登录页 |
| 大模型应用 | `#/apps` | 五个页签：文本调试 / 语音模型 / 视觉模型 / 全模态 / 调用记录 |
| 大模型开发平台 | `#/dev` | 算力、存储与个人配额总览 |
| 课堂平台 | `#/classroom` | 学历 / 课程方向筛选、关键字搜索、课程卡片与章节目录 |
| 竞赛报名系统 | `#/competition` | 赛事卡片、报名建队、队员管理、资格校审、作品提交 |
| 管理系统 | `#/admin` | 入口页（系统健康监控 / 用户管理 / 资源分配） |
| 系统健康监控 | `#/admin/health` | CPU / GPU 折线图（3 秒轮询）、仪表盘指标、存储使用率 |
| 用户管理 | `#/admin/users` | 账号列表、角色筛选、搜索、分页、新增 / 查看 / 编辑 / 删除 |
| 资源分配 | `#/admin/resources` | 系统所有资源 / 可用资源 / 用户资源三个页签，分配算力 |
