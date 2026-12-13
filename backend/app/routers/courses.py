"""课程平台接口：按学历 / 课程方向筛选与搜索。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from sqlalchemy import func, or_, select

from ..deps import DB
from ..models import Course
from ..schemas import CourseDetail, CourseList, CourseOut

router = APIRouter(prefix="/api/courses", tags=["课程平台"])

CATEGORY_COLORS = {
    "Python": "#fa8c16",
    "机器学习": "#722ed1",
    "深度学习": "#13c2c2",
    "具身智能": "#f5222d",
    "大模型开发": "#faad14",
}
LEVEL_COLORS = {"本科": "#52c41a", "高职": "#1677ff", "通识": "#8c8c8c"}

LEVELS = ["全部", "高职", "本科"]
CATEGORIES = ["全部", "Python", "机器学习", "深度学习", "具身智能", "大模型开发"]


def _to_out(course: Course) -> CourseOut:
    return CourseOut(
        id=course.id,
        title=course.title,
        level=course.level,
        category=course.category,
        description=course.description,
        chapters=course.chapters,
        hours=course.hours,
        badge_color=CATEGORY_COLORS.get(course.category, "#8c8c8c"),
        level_color=LEVEL_COLORS.get(course.level, "#8c8c8c"),
    )


@router.get("", response_model=CourseList)
def list_courses(
    db: DB,
    level: str | None = None,
    category: str | None = None,
    q: str | None = None,
) -> CourseList:
    stmt = select(Course)
    if level and level != "全部":
        stmt = stmt.where(Course.level == level)
    if category and category != "全部":
        stmt = stmt.where(Course.category == category)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        stmt = stmt.where(or_(Course.title.like(kw), Course.description.like(kw)))

    rows = db.scalars(stmt.order_by(Course.sort, Course.id)).all()
    items = [_to_out(c) for c in rows]
    return CourseList(total=len(items), items=items)


@router.get("/filters")
def filters(db: DB) -> dict:
    levels = sorted({c.level for c in db.scalars(select(Course)).all()})
    categories = [
        c.category
        for c in db.scalars(
            select(Course).group_by(Course.category).order_by(func.min(Course.sort))
        ).all()
    ]
    return {"levels": ["全部", *levels], "categories": ["全部", *categories]}


@router.get("/{course_id}", response_model=CourseDetail)
def get_course(course_id: int, db: DB) -> CourseDetail:
    course = db.get(Course, course_id)
    if course is None:
        raise HTTPException(status_code=404, detail="课程不存在")
    base = _to_out(course)
    return CourseDetail(**base.model_dump(), chapter_list=course.chapter_list)
