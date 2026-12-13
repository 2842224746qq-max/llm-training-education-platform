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
