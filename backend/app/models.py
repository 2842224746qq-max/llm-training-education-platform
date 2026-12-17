"""数据模型：用户、课程、竞赛队伍、资源与配额、大模型调用记录、语音转写任务。"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def now() -> datetime:
    return datetime.now().replace(microsecond=0)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(64))
    role: Mapped[str] = mapped_column(String(16), index=True)  # admin / teacher / student
    password_hash: Mapped[str] = mapped_column(String(256), default="")
    email: Mapped[str] = mapped_column(String(128), default="")
    phone: Mapped[str] = mapped_column(String(32), default="")
    school: Mapped[str] = mapped_column(String(128), default="")
    status: Mapped[str] = mapped_column(String(16), default="active")  # active / disabled
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Course(Base):
    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(128), index=True)
    level: Mapped[str] = mapped_column(String(16), index=True)  # 本科 / 高职 / 通识
    category: Mapped[str] = mapped_column(String(32), index=True)
    description: Mapped[str] = mapped_column(String(512), default="")
    chapters: Mapped[int] = mapped_column(Integer, default=0)
    hours: Mapped[int] = mapped_column(Integer, default=0)
    chapter_json: Mapped[str] = mapped_column(Text, default="[]")
    sort: Mapped[int] = mapped_column(Integer, default=0)

    @property
    def chapter_list(self) -> list[str]:
        return json.loads(self.chapter_json or "[]")


class Competition(Base):
    __tablename__ = "competitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(160))
    subtitle: Mapped[str] = mapped_column(String(256), default="")
    description: Mapped[str] = mapped_column(String(1024), default="")
    status: Mapped[str] = mapped_column(String(16), default="报名中")  # 报名中/进行中/已结束
    level: Mapped[str] = mapped_column(String(16), default="本科")
    team_size_min: Mapped[int] = mapped_column(Integer, default=1)
    team_size_max: Mapped[int] = mapped_column(Integer, default=4)
    signup_start: Mapped[datetime] = mapped_column(DateTime, default=now)
    signup_end: Mapped[datetime] = mapped_column(DateTime, default=now)
    contest_start: Mapped[datetime] = mapped_column(DateTime, default=now)
    contest_end: Mapped[datetime] = mapped_column(DateTime, default=now)
    tracks_json: Mapped[str] = mapped_column(Text, default="[]")

    @property
    def tracks(self) -> list[str]:
        return json.loads(self.tracks_json or "[]")


class Team(Base):
    __tablename__ = "teams"
    __table_args__ = (UniqueConstraint("competition_id", "name", name="uq_team_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    competition_id: Mapped[int] = mapped_column(ForeignKey("competitions.id"), index=True)
    name: Mapped[str] = mapped_column(String(96))
    school: Mapped[str] = mapped_column(String(128), default="")
    track: Mapped[str] = mapped_column(String(64), default="")
    captain_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    advisor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="pending_school_review")
    review_comment: Mapped[str] = mapped_column(String(256), default="")
    reviewed_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class TeamMember(Base):
    __tablename__ = "team_members"
    __table_args__ = (UniqueConstraint("team_id", "user_id", name="uq_team_member"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[str] = mapped_column(String(16), default="member")  # captain / member
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Submission(Base):
    __tablename__ = "submissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), index=True)
    stage: Mapped[str] = mapped_column(String(32), default="初赛")
    title: Mapped[str] = mapped_column(String(160), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="submitted")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Resource(Base):
    __tablename__ = "resources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    type: Mapped[str] = mapped_column(String(32), default="compute")  # compute / storage
    total: Mapped[float] = mapped_column(default=0.0)
    unit: Mapped[str] = mapped_column(String(16), default="cores")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)

    @property
    def total_text(self) -> str:
        if float(self.total).is_integer():
            return f"{int(self.total)} {self.unit}"
        return f"{self.total:.2f} {self.unit}"


class Allocation(Base):
    __tablename__ = "allocations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    resource_id: Mapped[int] = mapped_column(ForeignKey("resources.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    amount: Mapped[float] = mapped_column(default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class OperationLog(Base):
    __tablename__ = "operation_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str] = mapped_column(String(128), default="")
    detail: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())


def as_dict(model: Any) -> dict[str, Any]:
    return {c.name: getattr(model, c.name) for c in model.__table__.columns}


class ChatSession(Base):
    """一次连续对话；按用户隔离，删除会话时连带删除消息。"""

    __tablename__ = "chat_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(64), default="新的对话")
    model: Mapped[str] = mapped_column(String(64), default="text-chat")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(
        ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(16), default="user")  # user / assistant
    content: Mapped[str] = mapped_column(Text, default="")
    provider: Mapped[str] = mapped_column(String(16), default="")
    model: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ChatLog(Base):
    """调用记录：参数、耗时、token 用量与 👍/👎 反馈，供教学分析导出。"""

    __tablename__ = "chat_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    session_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    model: Mapped[str] = mapped_column(String(64), default="text-chat")
    provider: Mapped[str] = mapped_column(String(16), default="mock")
    temperature: Mapped[float] = mapped_column(default=0.7)
    max_tokens: Mapped[int] = mapped_column(Integer, default=1024)
    prompt_chars: Mapped[int] = mapped_column(Integer, default=0)
    reply_chars: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    feedback: Mapped[int] = mapped_column(Integer, default=0)  # 0 未评 / 1 赞 / -1 踩
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class VoiceTask(Base):
    """一次录音文件转写：文件存 OSS，任务状态与结果留档，便于学生回看与教师核查。"""

    __tablename__ = "voice_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    order_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    filename: Mapped[str] = mapped_column(String(256), default="")
    file_key: Mapped[str] = mapped_column(String(512), default="")
    file_url: Mapped[str] = mapped_column(String(1024), default="")
    storage: Mapped[str] = mapped_column(String(32), default="")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="submitted")
    status_text: Mapped[str] = mapped_column(String(64), default="")
    text: Mapped[str] = mapped_column(Text, default="")
    raw_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class TrainingJob(Base):
    """一次微调任务：参数、进程号、日志与产物路径都落库，便于课后复盘。

    真正的训练进程由 `app.llamafactory` 通过 llamafactory-cli 拉起，
    这张表只保存「怎么跑的」和「跑成什么样」，重启服务不丢历史。
    """

    __tablename__ = "training_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(96), default="")
    base_model: Mapped[str] = mapped_column(String(128), default="")
    model_path: Mapped[str] = mapped_column(String(512), default="")
    dataset: Mapped[str] = mapped_column(String(128), default="")
    template: Mapped[str] = mapped_column(String(64), default="default")
    finetuning_type: Mapped[str] = mapped_column(String(16), default="lora")  # lora / qlora
    quantization_bit: Mapped[int] = mapped_column(Integer, default=0)
    lora_rank: Mapped[int] = mapped_column(Integer, default=8)
    cutoff_len: Mapped[int] = mapped_column(Integer, default=1024)
    batch_size: Mapped[int] = mapped_column(Integer, default=1)
    grad_accum: Mapped[int] = mapped_column(Integer, default=8)
    learning_rate: Mapped[float] = mapped_column(default=1e-4)
    num_epochs: Mapped[float] = mapped_column(default=3.0)
    max_samples: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="starting", index=True)
    pid: Mapped[int] = mapped_column(Integer, default=0)
    run_dir: Mapped[str] = mapped_column(String(512), default="")
    log_path: Mapped[str] = mapped_column(String(512), default="")
    output_dir: Mapped[str] = mapped_column(String(512), default="")
    message: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


# ============================ 教学智能体 ============================


class TeachingClass(Base):
    """班级：任教关系与社区可见性都以它为单位。"""

    __tablename__ = "teaching_classes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    grade: Mapped[str] = mapped_column(String(32), default="")
    school_year: Mapped[str] = mapped_column(String(16), default="2026-2027")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ClassMember(Base):
    __tablename__ = "class_members"
    __table_args__ = (UniqueConstraint("class_id", "user_id", name="uq_class_member"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("teaching_classes.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class CourseOffering(Base):
    """任教关系：某学年、某教师、在某班上某门课。教师可操作范围由它决定。"""

    __tablename__ = "course_offerings"
    __table_args__ = (UniqueConstraint("teacher_id", "class_id", "course_id", name="uq_offering"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("teaching_classes.id"), index=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    school_year: Mapped[str] = mapped_column(String(16), default="2026-2027")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Exam(Base):
    """已发布的考试安排：时间、地点、范围由教师给，智能体不得编造。"""

    __tablename__ = "exams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    offering_id: Mapped[int] = mapped_column(ForeignKey("course_offerings.id"), index=True)
    title: Mapped[str] = mapped_column(String(128))
    exam_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    place: Mapped[str] = mapped_column(String(128), default="")
    scope: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ReviewPack(Base):
    """复习包：通知 + 资料 + 题目。version 每次重新发布 +1。"""

    __tablename__ = "review_packs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    offering_id: Mapped[int] = mapped_column(ForeignKey("course_offerings.id"), index=True)
    exam_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = mapped_column(String(160), default="")
    notice: Mapped[str] = mapped_column(Text, default="")
    materials_json: Mapped[str] = mapped_column(Text, default="[]")
    spec_json: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(16), default="draft")
    version: Mapped[int] = mapped_column(Integer, default=1)
    instruction: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)

    @property
    def materials(self) -> list:
        return json.loads(self.materials_json or "[]")

    @property
    def spec(self) -> dict:
        return json.loads(self.spec_json or "{}")


class PackQuestion(Base):
    """复习包里的题：题干/答案/解析/评分标准任一变化都触发该题作答重置。"""

    __tablename__ = "pack_questions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pack_id: Mapped[int] = mapped_column(ForeignKey("review_packs.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16), default="single")
    stem: Mapped[str] = mapped_column(Text, default="")
    options_json: Mapped[str] = mapped_column(Text, default="[]")
    answer: Mapped[str] = mapped_column(Text, default="")
    explanation: Mapped[str] = mapped_column(Text, default="")
    score: Mapped[float] = mapped_column(default=5.0)
    rubric: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(16), default="agent")
    removed: Mapped[int] = mapped_column(Integer, default=0)
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)

    @property
    def options(self) -> list:
        return json.loads(self.options_json or "[]")

    @property
    def fingerprint(self) -> str:
        raw = "|".join([self.kind, self.stem, self.options_json, self.answer, self.explanation, self.rubric])
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()


class SharedQuestion(Base):
    """课程共享优质题库：同课程教师与管理员可改，改动留审计记录。"""

    __tablename__ = "shared_questions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16), default="single")
    stem: Mapped[str] = mapped_column(Text, default="")
    options_json: Mapped[str] = mapped_column(Text, default="[]")
    answer: Mapped[str] = mapped_column(Text, default="")
    explanation: Mapped[str] = mapped_column(Text, default="")
    score: Mapped[float] = mapped_column(default=5.0)
    rubric: Mapped[str] = mapped_column(Text, default="")
    difficulty: Mapped[str] = mapped_column(String(16), default="medium")
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class AuditLog(Base):
    """通用审计：题库增删改、教师改分都写这里。"""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    target_type: Mapped[str] = mapped_column(String(32), default="")
    target_id: Mapped[int] = mapped_column(Integer, default=0)
    action: Mapped[str] = mapped_column(String(32), default="")
    actor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    before_json: Mapped[str] = mapped_column(Text, default="{}")
    after_json: Mapped[str] = mapped_column(Text, default="{}")
    reason: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class PackPublish(Base):
    """复习包在某个班级的发布记录（= 一条社区主帖），带内容版本号。"""

    __tablename__ = "pack_publishes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pack_id: Mapped[int] = mapped_column(ForeignKey("review_packs.id"), index=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("teaching_classes.id"), index=True)
    offering_id: Mapped[int] = mapped_column(ForeignKey("course_offerings.id"), index=True)
    title: Mapped[str] = mapped_column(String(160), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default="published")
    published_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    published_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class PackSubmission(Base):
    """整份提交（教学）：提交后才解锁答案与解析，并触发自动评分。"""

    __tablename__ = "pack_submissions"
    __table_args__ = (UniqueConstraint("publish_id", "user_id", name="uq_submission"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    publish_id: Mapped[int] = mapped_column(ForeignKey("pack_publishes.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default="draft")
    score: Mapped[float] = mapped_column(default=0.0)
    max_score: Mapped[float] = mapped_column(default=0.0)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class AnswerRecord(Base):
    """逐题作答与评分：题目内容变化时只重置这一道题。"""

    __tablename__ = "answer_records"
    __table_args__ = (UniqueConstraint("submission_id", "question_id", name="uq_answer"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("pack_submissions.id"), index=True)
    question_id: Mapped[int] = mapped_column(Integer, index=True)
    fingerprint: Mapped[str] = mapped_column(String(64), default="")
    answer: Mapped[str] = mapped_column(Text, default="")
    score: Mapped[float] = mapped_column(default=0.0)
    max_score: Mapped[float] = mapped_column(default=0.0)
    state: Mapped[str] = mapped_column(String(16), default="answered")
    feedback: Mapped[str] = mapped_column(Text, default="")
    graded: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class AgentTask(Base):
    """智能体任务：生成、评分、发布都留状态与失败原因。"""

    __tablename__ = "agent_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), default="generate")
    ref_id: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="running")
    message: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


# ============================ 在线编程 ============================


class CodeProblem(Base):
    """编程题：expected 为期望输出（逐行比较）。"""

    __tablename__ = "code_problems"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    difficulty: Mapped[str] = mapped_column(String(16), default="入门")
    template: Mapped[str] = mapped_column(Text, default="")
    stdin: Mapped[str] = mapped_column(Text, default="")
    expected: Mapped[str] = mapped_column(Text, default="")
    course_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class CodeRun(Base):
    """一次运行：代码、输出、判定结果与执行后端（docker / local）。"""

    __tablename__ = "code_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    problem_id: Mapped[int] = mapped_column(ForeignKey("code_problems.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    code: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="ok")
    stdout: Mapped[str] = mapped_column(Text, default="")
    stderr: Mapped[str] = mapped_column(Text, default="")
    passed: Mapped[int] = mapped_column(Integer, default=0)
    backend: Mapped[str] = mapped_column(String(16), default="local")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
