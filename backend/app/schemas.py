"""请求 / 响应模型。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["admin", "teacher", "student"]


class LoginRequest(BaseModel):
    username: str
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    name: str
    role: str
    email: str = ""
    phone: str = ""
    school: str = ""
    status: str = "active"
    created_at: datetime | None = None


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class UserCreate(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=64)
    role: Role
    password: str = Field(default="123456", min_length=6, max_length=128)
    email: str = ""
    phone: str = ""
    school: str = ""


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=64)
    role: Role | None = None
    email: str | None = None
    phone: str | None = None
    school: str | None = None
    status: Literal["active", "disabled"] | None = None
    password: str | None = Field(default=None, min_length=6, max_length=128)


class UserList(BaseModel):
    total: int
    items: list[UserOut]


class ResourceOut(BaseModel):
    id: int
    name: str
    type: str
    total: float
    unit: str
    allocated: float
    available: float
    total_text: str
    created_at: datetime


class ResourceList(BaseModel):
    total: int
    items: list[ResourceOut]


class AllocationOut(BaseModel):
    id: int
    resource_id: int
    resource_name: str
    resource_type: str
    user_id: int
    user_name: str
    amount: float
    unit: str
    amount_text: str
    created_at: datetime


class AllocationList(BaseModel):
    total: int
    items: list[AllocationOut]


class AllocationCreate(BaseModel):
    resource_id: int
    user_id: int
    amount: float = Field(gt=0)


class CourseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    level: str
    category: str
    description: str
    chapters: int
    hours: int
    badge_color: str = "#722ed1"
    level_color: str = "#52c41a"


class CourseDetail(CourseOut):
    chapter_list: list[str] = []


class CourseList(BaseModel):
    total: int
    items: list[CourseOut]


class CompetitionOut(BaseModel):
    id: int
    title: str
    subtitle: str
    description: str
    status: str
    level: str
    team_size_min: int
    team_size_max: int
    signup_start: datetime
    signup_end: datetime
    contest_start: datetime
    contest_end: datetime
    tracks: list[str]
    team_count: int = 0
    my_team_id: int | None = None


class TeamMemberOut(BaseModel):
    id: int
    username: str
    name: str
    role: str  # captain / member
    school: str = ""


class TeamOut(BaseModel):
    id: int
    competition_id: int
    competition_title: str
    name: str
    school: str
    track: str
    status: str
    review_comment: str
    captain: TeamMemberOut
    members: list[TeamMemberOut]
    advisor: TeamMemberOut | None = None
    created_at: datetime


class TeamList(BaseModel):
    total: int
    items: list[TeamOut]


class TeamCreate(BaseModel):
    name: str = Field(min_length=2, max_length=96)
    school: str = ""
    track: str = ""


class TeamReview(BaseModel):
    approve: bool
    reason: str = ""


class MemberAdd(BaseModel):
    user_id: int


class SubmissionCreate(BaseModel):
    stage: str = "初赛"
    title: str = ""
    content: str = ""


class SubmissionOut(BaseModel):
    id: int
    team_id: int
    stage: str
    title: str
    content: str
    status: str
    created_at: datetime


class CompetitionStats(BaseModel):
    competitions: int
    teams: int
    pending_review: int


class ModelCard(BaseModel):
    id: str
    name: str
    kind: str  # text / vision / agent
    provider: str
    params: str
    summary: str
    scenes: list[str]
    priority: str


class ModelList(BaseModel):
    backend_provider: str
    backend_model: str
    backend_online: bool
    items: list[ModelCard]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: int | None = None
    model: str = "text-chat"
    system: str = ""
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=16, le=4096)


class ChatReply(BaseModel):
    session_id: int
    log_id: int
    reply: str
    provider: str
    model: str
    latency_ms: int
    prompt_tokens: int
    completion_tokens: int
    prompt_chars: int
    feedback: int


class SessionCreate(BaseModel):
    title: str = ""
    model: str = "text-chat"


class SessionOut(BaseModel):
    id: int
    title: str
    model: str
    created_at: datetime
    updated_at: datetime


class SessionList(BaseModel):
    items: list[SessionOut]


class FeedbackIn(BaseModel):
    value: int = Field(ge=-1, le=1)


class ChatLogOut(BaseModel):
    id: int
    model: str
    provider: str
    temperature: float
    prompt_chars: int
    reply_chars: int
    latency_ms: int
    prompt_tokens: int
    completion_tokens: int
    created_at: datetime


class ChatLogList(BaseModel):
    total: int
    items: list[ChatLogOut]


class FileOut(BaseModel):
    key: str
    url: str
    size: int
    storage: str


class VoiceTaskOut(BaseModel):
    id: int
    order_id: str
    filename: str
    file_url: str
    storage: str
    duration_ms: int
    status: str
    status_text: str
    text: str
    created_at: datetime


class VoiceTaskList(BaseModel):
    total: int
    items: list[VoiceTaskOut]


class TtsIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    vcn: str = "xiaoyan"
    speed: int = Field(default=50, ge=0, le=100)
    volume: int = Field(default=50, ge=0, le=100)
    pitch: int = Field(default=50, ge=0, le=100)


class TtsOut(BaseModel):
    status: str
    message: str = ""
    vcn: str
    url: str
    size: int
    storage: str


class MediaRequest(BaseModel):
    prompt: str = ""
    file_key: str = ""
    media_url: str = ""
    media_kind: str = "image"


class MediaReply(BaseModel):
    reply: str
    model: str
    provider: str
    latency_ms: int
    message: str = ""


# ---------------------------- 大模型开发平台（LLaMA Factory） ----------------------------


class TrainJobCreate(BaseModel):
    """新建一个 LoRA / QLoRA 微调任务；参数默认值按 4090 上跑 1~7B 模型给。"""

    name: str = Field(min_length=1, max_length=96)
    base_model: str = Field(min_length=1)  # 基座模型目录（绝对路径）
    dataset: str = Field(min_length=1)
    template: str = "default"
    finetuning_type: Literal["lora", "qlora"] = "lora"
    lora_rank: int = Field(default=8, ge=1, le=128)
    cutoff_len: int = Field(default=1024, ge=128, le=8192)
    batch_size: int = Field(default=1, ge=1, le=32)
    grad_accum: int = Field(default=8, ge=1, le=128)
    learning_rate: float = Field(default=1e-4, gt=0, le=1e-2)
    num_epochs: float = Field(default=3.0, gt=0, le=20)
    max_samples: int = Field(default=0, ge=0)


class TrainMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class TrainChatRequest(BaseModel):
    messages: list[TrainMessage] = Field(min_length=1)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: int = Field(default=512, ge=16, le=4096)


# ---------------------------- 教学智能体 ----------------------------


class PackCreate(BaseModel):
    offering_id: int
    exam_id: int | None = None
    instruction: str = Field(min_length=2, max_length=1000)
    scope: str = ""
    title: str = ""
    spec: dict[str, int] | None = None


class QuestionUpdate(BaseModel):
    stem: str | None = Field(default=None, max_length=2000)
    kind: Literal["single", "multiple", "judge", "short"] | None = None
    options: list[str] | None = None
    answer: str | None = Field(default=None, max_length=200)
    explanation: str | None = Field(default=None, max_length=2000)
    rubric: str | None = Field(default=None, max_length=1000)
    score: float | None = Field(default=None, gt=0, le=50)


class PackPublishIn(BaseModel):
    class_ids: list[int] = []


class SubmitAnswer(BaseModel):
    question_id: int
    answer: str = Field(default="", max_length=4000)


class SubmitIn(BaseModel):
    answers: list[SubmitAnswer] = Field(min_length=1)


class GradeIn(BaseModel):
    score: float = Field(ge=0)
    reason: str = Field(default="", max_length=250)


class BankQuestionIn(BaseModel):
    stem: str = Field(min_length=2, max_length=2000)
    answer: str = Field(min_length=1, max_length=200)
    explanation: str = ""
    rubric: str | None = None
    reason: str = ""


# ---------------------------- 在线编程 ----------------------------


class CodeRunRequest(BaseModel):
    problem_id: int
    code: str = Field(min_length=1, max_length=60000)
    stdin: str | None = None
    timeout_sec: int | None = Field(default=None, ge=1, le=30)
    # auto：容器优先，失败自动重试后降级；docker：只用容器（失败交用户决定）；local：只用本机
    mode: Literal["auto", "docker", "local"] = "auto"
    retry: int = Field(default=1, ge=0, le=3)
