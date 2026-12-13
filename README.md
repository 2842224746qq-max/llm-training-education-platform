# 大模型教学平台（后端接口 + 简易前端）

面向院校人工智能教学的平台原型，覆盖 **用户管理、竞赛报名、课程平台** 三条主线，
后端使用 FastAPI 提供接口，前端为原生 HTML/CSS/JS 单页应用，依赖与运行环境由 **uv** 统一管理。

界面参照《整体架构与功能说明》的产品域划分：顶部导航为大模型应用 / 大模型开发平台 / 课堂平台 /
竞赛报名系统 / 管理系统，管理系统下设系统健康监控、用户管理、资源分配。

## 技术栈

| 层 | 选型 |
| --- | --- |
| 运行时 / 依赖 | [uv](https://docs.astral.sh/uv/) + Python 3.11+ |
| 后端 | FastAPI、SQLAlchemy 2.0、SQLite、PyJWT |
| 前端 | 原生 HTML / CSS / JavaScript（无构建步骤），SVG 手绘图表 |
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
  routers/           # auth / users / system / resources / courses / competitions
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
| 大模型应用 | `#/apps` | 模型体验入口占位（后续版本接入推理服务） |
| 大模型开发平台 | `#/dev` | 算力、存储与个人配额总览 |
| 课堂平台 | `#/classroom` | 学历 / 课程方向筛选、关键字搜索、课程卡片与章节目录 |
| 竞赛报名系统 | `#/competition` | 赛事卡片、报名建队、队员管理、资格校审、作品提交 |
| 管理系统 | `#/admin` | 入口页（系统健康监控 / 用户管理 / 资源分配） |
| 系统健康监控 | `#/admin/health` | CPU / GPU 折线图（3 秒轮询）、仪表盘指标、存储使用率 |
| 用户管理 | `#/admin/users` | 账号列表、角色筛选、搜索、分页、新增 / 查看 / 编辑 / 删除 |
| 资源分配 | `#/admin/resources` | 系统所有资源 / 可用资源 / 用户资源三个页签，分配算力 |
