"""竞赛平台接口：赛事列表、报名组队、校审、作品提交。

权限边界参考知识库《统一用户与权限边界汇总》：学生建队后进入待校审，
校审通过（管理员 / 校管理员）才可提交作品；教师无审核与评分权。
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..deps import CurrentUser, DB, OptionalUser
from ..models import Competition, Submission, Team, TeamMember, User, now
from ..schemas import (
    CompetitionOut,
    CompetitionStats,
    MemberAdd,
    SubmissionCreate,
    SubmissionOut,
    TeamCreate,
    TeamList,
    TeamMemberOut,
    TeamOut,
    TeamReview,
)

router = APIRouter(prefix="/api/competitions", tags=["竞赛平台"])
# 队伍相关端点按资源维度挂在 /api/teams 下，便于前端独立调用
teams_router = APIRouter(prefix="/api/teams", tags=["竞赛平台"])

STATUS_TEXT = {
    "pending_school_review": "待校审",
    "active": "已通过",
    "rejected": "已驳回",
}


def _member_out(user: User, role: str) -> TeamMemberOut:
    return TeamMemberOut(
        id=user.id, username=user.username, name=user.name, role=role, school=user.school
    )


def _team_out(db: DB, team: Team) -> TeamOut:
    competition = db.get(Competition, team.competition_id)
    captain = db.get(User, team.captain_id)
    rows = db.execute(
        select(TeamMember, User)
        .join(User, User.id == TeamMember.user_id)
        .where(TeamMember.team_id == team.id)
        .order_by(TeamMember.id)
    ).all()
    members = [_member_out(user, link.role) for link, user in rows]
    advisor = db.get(User, team.advisor_id) if team.advisor_id else None
    return TeamOut(
        id=team.id,
        competition_id=team.competition_id,
        competition_title=competition.title if competition else "",
        name=team.name,
        school=team.school,
        track=team.track,
        status=team.status,
        review_comment=team.review_comment,
        captain=_member_out(captain, "captain") if captain else TeamMemberOut(
            id=0, username="", name="", role="captain"
        ),
        members=members,
        advisor=_member_out(advisor, "advisor") if advisor else None,
        created_at=team.created_at,
    )


def _competition_out(db: DB, comp: Competition, user: User | None = None) -> CompetitionOut:
    team_count = db.scalar(
        select(func.count()).select_from(Team).where(Team.competition_id == comp.id)
    ) or 0
    my_team_id = None
    if user is not None and user.role == "student":
        my_team_id = db.scalar(
            select(TeamMember.team_id)
            .join(Team, Team.id == TeamMember.team_id)
            .where(Team.competition_id == comp.id, TeamMember.user_id == user.id)
            .order_by(TeamMember.id)
        )
    return CompetitionOut(
        id=comp.id,
        title=comp.title,
        subtitle=comp.subtitle,
        description=comp.description,
        status=comp.status,
        level=comp.level,
        team_size_min=comp.team_size_min,
        team_size_max=comp.team_size_max,
        signup_start=comp.signup_start,
        signup_end=comp.signup_end,
        contest_start=comp.contest_start,
        contest_end=comp.contest_end,
        tracks=comp.tracks,
        team_count=team_count,
        my_team_id=my_team_id,
    )


@router.get("", response_model=dict)
def list_competitions(db: DB, user: OptionalUser) -> dict:
    rows = db.scalars(select(Competition).order_by(Competition.id)).all()
    items = [_competition_out(db, c, user) for c in rows]
    return {"total": len(items), "items": [i.model_dump(mode="json") for i in items]}


@router.get("/stats", response_model=CompetitionStats)
def stats(db: DB, user: CurrentUser) -> CompetitionStats:
    comps = db.scalar(select(func.count()).select_from(Competition)) or 0
    teams = db.scalar(select(func.count()).select_from(Team)) or 0
    pending = db.scalar(
        select(func.count()).select_from(Team).where(Team.status == "pending_school_review")
    ) or 0
    return CompetitionStats(competitions=comps, teams=teams, pending_review=pending)


@router.get("/{competition_id}", response_model=CompetitionOut)
def get_competition(competition_id: int, db: DB) -> CompetitionOut:
    comp = db.get(Competition, competition_id)
    if comp is None:
        raise HTTPException(status_code=404, detail="赛事不存在")
    return _competition_out(db, comp)


@router.get("/{competition_id}/teams", response_model=TeamList)
def list_teams(competition_id: int, db: DB, user: CurrentUser) -> TeamList:
    comp = db.get(Competition, competition_id)
    if comp is None:
        raise HTTPException(status_code=404, detail="赛事不存在")

    stmt = select(Team).where(Team.competition_id == competition_id)
    if user.role == "student":
        my_team_ids = select(TeamMember.team_id).where(TeamMember.user_id == user.id)
        stmt = stmt.where(Team.id.in_(my_team_ids))
    elif user.role == "teacher":
        # 指导老师只查看自己关联的队伍
        stmt = stmt.where(Team.advisor_id == user.id)

    teams = db.scalars(stmt.order_by(Team.id)).all()
    items = [_team_out(db, t) for t in teams]
    return TeamList(total=len(items), items=items)


@router.post("/{competition_id}/teams", response_model=TeamOut, status_code=201)
def create_team(
    competition_id: int, payload: TeamCreate, db: DB, user: CurrentUser
) -> TeamOut:
    if user.role == "admin":
        raise HTTPException(status_code=403, detail="管理员不通过报名参赛，请使用代建入口")
    comp = db.get(Competition, competition_id)
    if comp is None:
        raise HTTPException(status_code=404, detail="赛事不存在")
    if comp.status != "报名中":
        raise HTTPException(status_code=400, detail="赛事当前不在报名阶段")

    existing = db.scalar(
        select(Team).where(
            Team.competition_id == competition_id, Team.name == payload.name
        )
    )
    if existing:
        raise HTTPException(status_code=409, detail="该赛事下队伍名称已存在")

    registered = db.scalar(
        select(TeamMember)
        .join(Team, Team.id == TeamMember.team_id)
        .where(Team.competition_id == competition_id, TeamMember.user_id == user.id)
    )
    if registered:
        raise HTTPException(status_code=400, detail="你已报名该赛事，如需调整请联系队长或管理员")

    team = Team(
        competition_id=competition_id,
        name=payload.name,
        school=payload.school or user.school,
        track=payload.track,
        captain_id=user.id,
        status="pending_school_review",
    )
    db.add(team)
    db.flush()
    db.add(TeamMember(team_id=team.id, user_id=user.id, role="captain"))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="该赛事下队伍名称已存在")
    db.refresh(team)
    return _team_out(db, team)


@teams_router.post("/{team_id}/review", response_model=TeamOut)
def review_team(team_id: int, payload: TeamReview, db: DB, user: CurrentUser) -> TeamOut:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="仅校管理员 / 平台管理员可审核队伍资格")
    team = db.get(Team, team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="队伍不存在")

    team.status = "active" if payload.approve else "rejected"
    team.review_comment = payload.reason
    team.reviewed_by = user.id
    db.commit()
    db.refresh(team)
    return _team_out(db, team)


@teams_router.get("/{team_id}", response_model=TeamOut)
def get_team(team_id: int, db: DB, user: CurrentUser) -> TeamOut:
    team = db.get(Team, team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="队伍不存在")
    if user.role == "student":
        member = db.scalar(
            select(TeamMember).where(
                TeamMember.team_id == team_id, TeamMember.user_id == user.id
            )
        )
        if member is None:
            raise HTTPException(status_code=403, detail="只能查看本人所在队伍")
    return _team_out(db, team)


def _require_captain(db: DB, team: Team, user: User) -> None:
    if user.role == "admin":
        return
    if team.captain_id != user.id:
        raise HTTPException(status_code=403, detail="仅队长可管理本队成员")


@teams_router.post("/{team_id}/members", response_model=TeamOut, status_code=201)
def add_member(team_id: int, payload: MemberAdd, db: DB, user: CurrentUser) -> TeamOut:
    team = db.get(Team, team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="队伍不存在")
    _require_captain(db, team, user)

    target = db.get(User, payload.user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    if target.role != "student":
        raise HTTPException(status_code=400, detail="只能邀请学生账号加入队伍")

    comp = db.get(Competition, team.competition_id)
    count = db.scalar(
        select(func.count()).select_from(TeamMember).where(TeamMember.team_id == team_id)
    ) or 0
    limit = comp.team_size_max if comp else 4
    if count >= limit:
        raise HTTPException(status_code=400, detail=f"队伍人数已达上限 {limit} 人")
    duplicated = db.scalar(
        select(TeamMember).where(
            TeamMember.team_id == team_id, TeamMember.user_id == target.id
        )
    )
    if duplicated:
        raise HTTPException(status_code=400, detail="该成员已在队伍中")

    db.add(TeamMember(team_id=team_id, user_id=target.id, role="member"))
    db.commit()
    db.refresh(team)
    return _team_out(db, team)


@teams_router.delete("/{team_id}/members/{member_id}", response_model=TeamOut)
def remove_member(team_id: int, member_id: int, db: DB, user: CurrentUser) -> TeamOut:
    team = db.get(Team, team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="队伍不存在")
    _require_captain(db, team, user)

    if member_id == team.captain_id:
        raise HTTPException(status_code=400, detail="请先转让队长身份，再移除队长")

    link = db.scalar(
        select(TeamMember).where(
            TeamMember.team_id == team_id, TeamMember.user_id == member_id
        )
    )
    if link is None:
        raise HTTPException(status_code=404, detail="该用户不在队伍中")
    db.delete(link)
    db.commit()
    db.refresh(team)
    return _team_out(db, team)


@teams_router.post("/{team_id}/submissions", response_model=SubmissionOut, status_code=201)
def submit(team_id: int, payload: SubmissionCreate, db: DB, user: CurrentUser) -> SubmissionOut:
    team = db.get(Team, team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="队伍不存在")
    member = db.scalar(
        select(TeamMember).where(TeamMember.team_id == team_id, TeamMember.user_id == user.id)
    )
    if member is None and user.role != "admin":
        raise HTTPException(status_code=403, detail="只能提交本队作品")
    if team.status != "active":
        raise HTTPException(status_code=400, detail="队伍尚未通过校审，暂不能提交作品")

    submission = Submission(
        team_id=team_id,
        stage=payload.stage,
        title=payload.title or f"{team.name} {payload.stage}作品",
        content=payload.content,
        status="submitted",
    )
    db.add(submission)
    db.commit()
    db.refresh(submission)
    return SubmissionOut.model_validate(submission, from_attributes=True)


@teams_router.get("/{team_id}/submissions", response_model=list[SubmissionOut])
def list_submissions(team_id: int, db: DB, user: CurrentUser) -> list[SubmissionOut]:
    team = db.get(Team, team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="队伍不存在")
    if user.role == "student":
        member = db.scalar(
            select(TeamMember).where(
                TeamMember.team_id == team_id, TeamMember.user_id == user.id
            )
        )
        if member is None:
            raise HTTPException(status_code=403, detail="只能查看本队提交记录")
    rows = db.scalars(
        select(Submission).where(Submission.team_id == team_id).order_by(Submission.id)
    ).all()
    return [SubmissionOut.model_validate(r, from_attributes=True) for r in rows]
