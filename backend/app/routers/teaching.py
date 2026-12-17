"""教学智能体接口：教师工作台（生成→打磨→发布→复核）与学生端（社区→作答→成绩）。

权限一律由后端按「任教关系 / 班级成员」判断，模型给的参数不参与授权：

| 角色 | 能做什么 |
| --- | --- |
| 教师 | 只能操作自己任教的班课：生成复习包、改题补题、入优质题库、发布/重发、复核改分 |
| 学生 | 只能看本班帖子、作答与提交、看自己的答案与分数 |
| 管理员 | 可维护全校共享题库（改动留审计记录） |
"""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import desc, select

from .. import teaching
from ..deps import DB, CurrentUser, Staff
from ..models import (
    AnswerRecord,
    AuditLog,
    ClassMember,
    Course,
    CourseOffering,
    Exam,
    PackPublish,
    PackQuestion,
    PackSubmission,
    ReviewPack,
    SharedQuestion,
    TeachingClass,
    User,
    now,
)
from ..schemas import (
    BankQuestionIn,
    GradeIn,
    PackCreate,
    PackPublishIn,
    QuestionUpdate,
    SubmitIn,
)

router = APIRouter(prefix="/api/teach", tags=["教学智能体"])


def _new_question(pack_id: int, order_index: int, item: dict) -> PackQuestion:
    """生成层给的是 options 列表，模型层要存 JSON 字段，这里统一转一次。"""
    data = dict(item)
    options = data.pop("options", [])
    return PackQuestion(
        pack_id=pack_id,
        order_index=order_index,
        options_json=json.dumps(options, ensure_ascii=False),
        **data,
    )


def _class_of(db: DB, class_id: int) -> TeachingClass:
    item = db.get(TeachingClass, class_id)
    if item is None:
        raise HTTPException(status_code=404, detail="班级不存在")
    return item


def _offering_for(db: DB, user, offering_id: int) -> CourseOffering:
    offering = db.get(CourseOffering, offering_id)
    if offering is None:
        raise HTTPException(status_code=404, detail="任教关系不存在")
    if user.role != "admin" and offering.teacher_id != user.id:
        raise HTTPException(status_code=403, detail="只能操作自己任教的班级课程")
    return offering


def _pack_for(db: DB, user, pack_id: int) -> ReviewPack:
    pack = db.get(ReviewPack, pack_id)
    if pack is None:
        raise HTTPException(status_code=404, detail="复习包不存在")
    _offering_for(db, user, pack.offering_id)
    return pack


def _student_class_ids(db: DB, user_id: int) -> list[int]:
    return list(db.scalars(select(ClassMember.class_id).where(ClassMember.user_id == user_id)).all())


def _question_dict(item: PackQuestion, with_answer: bool = True) -> dict:
    data = {
        "id": item.id,
        "kind": item.kind,
        "kind_label": teaching.KIND_LABELS.get(item.kind, item.kind),
        "stem": item.stem,
        "options": item.options,
        "score": item.score,
        "source": item.source,
        "removed": bool(item.removed),
    }
    if with_answer:
        data.update({"answer": item.answer, "explanation": item.explanation, "rubric": item.rubric})
    return data


def _audit(db: DB, target_type: str, target_id: int, action: str, actor_id: int,
           before: dict | None = None, after: dict | None = None, reason: str = "") -> None:
    db.add(
        AuditLog(
            target_type=target_type,
            target_id=target_id,
            action=action,
            actor_id=actor_id,
            before_json=json.dumps(before or {}, ensure_ascii=False),
            after_json=json.dumps(after or {}, ensure_ascii=False),
            reason=reason[:250],
        )
    )


# ------------------------------------------------------------------ 范围与考试


@router.get("/offerings")
def list_offerings(db: DB, user: CurrentUser) -> list[dict]:
    """教师返回自己的任教班课；学生返回所在班级的课程。"""
    if user.role == "student":
        class_ids = _student_class_ids(db, user.id)
        if not class_ids:
            return []
        rows = db.scalars(select(CourseOffering).where(CourseOffering.class_id.in_(class_ids))).all()
    else:
        stmt = select(CourseOffering)
        if user.role != "admin":
            stmt = stmt.where(CourseOffering.teacher_id == user.id)
        rows = db.scalars(stmt).all()
    out = []
    for item in rows:
        klass = db.get(TeachingClass, item.class_id)
        course = db.get(Course, item.course_id)
        out.append(
            {
                "offering_id": item.id,
                "class_id": item.class_id,
                "class_name": klass.name if klass else "",
                "course_id": item.course_id,
                "course": course.title if course else "",
                "school_year": item.school_year,
            }
        )
    return out


@router.get("/exams")
def list_exams(db: DB, user: CurrentUser, offering_id: int = Query(...)) -> list[dict]:
    _offering_for(db, user, offering_id)
    rows = db.scalars(select(Exam).where(Exam.offering_id == offering_id).order_by(Exam.exam_at)).all()
    return [
        {"id": i.id, "title": i.title, "exam_at": i.exam_at, "place": i.place, "scope": i.scope}
        for i in rows
    ]


# ------------------------------------------------------------------ 复习包


@router.post("/packs", status_code=201)
def create_pack(payload: PackCreate, db: DB, user: Staff) -> dict:
    offering = _offering_for(db, user, payload.offering_id)
    klass = _class_of(db, offering.class_id)
    course = db.get(Course, offering.course_id)
    exam = db.get(Exam, payload.exam_id) if payload.exam_id else None
    if exam and exam.offering_id != offering.id:
        raise HTTPException(status_code=400, detail="考试不属于该班课")

    spec = (
        {k: int(v) for k, v in payload.spec.items() if int(v) > 0}
        if payload.spec
        else teaching.parse_spec(payload.instruction)
    )
    bank = db.scalars(
        select(SharedQuestion)
        .where(SharedQuestion.course_id == offering.course_id, SharedQuestion.status == "active")
        .limit(5)
    ).all()
    context = {
        "course": course.title if course else "",
        "class_name": klass.name,
        "exam_title": exam.title if exam else "期末复习",
        "exam_at": exam.exam_at.strftime("%Y-%m-%d %H:%M") if exam else "",
        "place": exam.place if exam else "",
        "scope": (exam.scope if exam else "") or payload.scope,
        "instruction": payload.instruction,
        "bank_samples": [{"kind": b.kind, "stem": b.stem} for b in bank],
    }

    questions, note = teaching.generate_questions(context, spec)
    pack = ReviewPack(
        offering_id=offering.id,
        exam_id=exam.id if exam else None,
        title=payload.title or f"{klass.name}·{(course.title if course else '')}复习包",
        notice=teaching.notice_text(context, spec),
        materials_json=json.dumps(teaching.material_list(context), ensure_ascii=False),
        spec_json=json.dumps(spec, ensure_ascii=False),
        instruction=payload.instruction,
        status="draft",
        created_by=user.id,
        updated_at=now(),
    )
    db.add(pack)
    db.flush()
    for index, item in enumerate(questions):
        db.add(_new_question(pack.id, index, item))
    _audit(db, "pack", pack.id, "generate", user.id,
           after={"spec": spec, "count": len(questions)}, reason=note)
    db.commit()
    return {"pack_id": pack.id, "count": len(questions), "spec": spec, "message": note}


@router.get("/packs")
def list_packs(db: DB, user: Staff, offering_id: int | None = Query(default=None)) -> list[dict]:
    stmt = select(ReviewPack).order_by(desc(ReviewPack.id)).limit(50)
    if user.role != "admin":
        own = [o.id for o in db.scalars(
            select(CourseOffering).where(CourseOffering.teacher_id == user.id)).all()]
        stmt = stmt.where(ReviewPack.offering_id.in_(own or [-1]))
    if offering_id:
        stmt = stmt.where(ReviewPack.offering_id == offering_id)
    return [
        {
            "id": p.id, "title": p.title, "offering_id": p.offering_id, "status": p.status,
            "version": p.version, "created_at": p.created_at, "updated_at": p.updated_at,
        }
        for p in db.scalars(stmt).all()
    ]


@router.get("/packs/{pack_id}")
def pack_detail(pack_id: int, db: DB, user: Staff) -> dict:
    pack = _pack_for(db, user, pack_id)
    offering = db.get(CourseOffering, pack.offering_id)
    klass = db.get(TeachingClass, offering.class_id) if offering else None
    course = db.get(Course, offering.course_id) if offering else None
    questions = db.scalars(
        select(PackQuestion).where(PackQuestion.pack_id == pack.id)
        .order_by(PackQuestion.order_index, PackQuestion.id)
    ).all()
    publishes = db.scalars(select(PackPublish).where(PackPublish.pack_id == pack.id)).all()
    return {
        "id": pack.id, "title": pack.title, "notice": pack.notice, "materials": pack.materials,
        "spec": pack.spec, "status": pack.status, "version": pack.version, "instruction": pack.instruction,
        "offering_id": pack.offering_id,
        "class_name": klass.name if klass else "", "course": course.title if course else "",
        "questions": [_question_dict(q) for q in questions if not q.removed],
        "removed_count": sum(1 for q in questions if q.removed),
        "publishes": [
            {"id": p.id, "class_id": p.class_id, "version": p.version, "published_at": p.published_at}
            for p in publishes
        ],
    }


@router.patch("/questions/{question_id}")
def update_question(question_id: int, payload: QuestionUpdate, db: DB, user: Staff) -> dict:
    question = db.get(PackQuestion, question_id)
    if question is None:
        raise HTTPException(status_code=404, detail="题目不存在")
    _pack_for(db, user, question.pack_id)
    before = _question_dict(question)
    for field in ("stem", "answer", "explanation", "rubric", "kind"):
        value = getattr(payload, field, None)
        if value is not None:
            setattr(question, field, value)
    if payload.options is not None:
        question.options_json = json.dumps(payload.options, ensure_ascii=False)
    if payload.score is not None:
        question.score = float(payload.score)
    question.source = "teacher"
    question.updated_at = now()
    _audit(db, "question", question.id, "update", user.id,
           before=before, after=_question_dict(question))
    db.commit()
    return _question_dict(question)


@router.delete("/questions/{question_id}")
def delete_question(question_id: int, db: DB, user: Staff) -> dict:
    """删除 = 标记 removed 并按题型缺额补题（只补缺的那几道，保留教师已认可的内容）。"""
    question = db.get(PackQuestion, question_id)
    if question is None:
        raise HTTPException(status_code=404, detail="题目不存在")
    pack = _pack_for(db, user, question.pack_id)
    question.removed = 1
    question.updated_at = now()
    db.flush()  # autoflush 关着，先落地才能算准缺额
    _audit(db, "question", question.id, "remove", user.id, before=_question_dict(question))

    alive = db.scalars(
        select(PackQuestion).where(PackQuestion.pack_id == pack.id, PackQuestion.removed == 0)
    ).all()
    deficit = teaching.missing_counts([{"kind": q.kind} for q in alive], pack.spec or {})
    added: list[int] = []
    if any(deficit.values()):
        offering = db.get(CourseOffering, pack.offering_id)
        klass = db.get(TeachingClass, offering.class_id) if offering else None
        course = db.get(Course, offering.course_id) if offering else None
        context = {
            "course": course.title if course else "",
            "class_name": klass.name if klass else "",
            "exam_title": pack.title,
            "scope": "",
            "instruction": pack.instruction,
            "avoid": [q.stem for q in db.scalars(
                select(PackQuestion).where(PackQuestion.pack_id == pack.id)).all() if q.removed][-3:],
            "bank_samples": [],
        }
        new_items, note = teaching.generate_questions(context, deficit)
        base = max([q.order_index for q in alive], default=0) + 1
        for offset, item in enumerate(new_items):
            row = _new_question(pack.id, base + offset, item)
            db.add(row)
            db.flush()
            added.append(row.id)
        _audit(db, "pack", pack.id, "refill", user.id,
               after={"added": added, "deficit": deficit}, reason=note)
    pack.updated_at = now()
    db.commit()
    return {"removed": question.id, "added": added, "deficit": deficit}


@router.post("/questions/{question_id}/to-bank")
def to_bank(question_id: int, db: DB, user: Staff) -> dict:
    """教师主动勾选优质题入库：固化当时认可的内容，题目后续再改不影响题库。"""
    question = db.get(PackQuestion, question_id)
    if question is None:
        raise HTTPException(status_code=404, detail="题目不存在")
    pack = _pack_for(db, user, question.pack_id)
    offering = db.get(CourseOffering, pack.offering_id)
    item = SharedQuestion(
        course_id=offering.course_id, kind=question.kind, stem=question.stem,
        options_json=question.options_json, answer=question.answer,
        explanation=question.explanation, score=question.score, rubric=question.rubric,
        created_by=user.id,
    )
    db.add(item)
    db.flush()
    _audit(db, "bank", item.id, "create", user.id, after={"stem": item.stem[:120]})
    db.commit()
    return {"bank_id": item.id}


# ------------------------------------------------------------------ 发布与重发


def _snapshot(db: DB, pack_id: int) -> dict:
    """最近一次发布时的题目指纹快照；没有就返回空。"""
    row = db.scalars(
        select(AuditLog)
        .where(AuditLog.target_type == "pack", AuditLog.target_id == pack_id,
               AuditLog.action.in_(("publish", "republish")))
        .order_by(desc(AuditLog.id))
    ).first()
    if not row:
        return {}
    try:
        return json.loads(row.after_json).get("fingerprints", {}) or {}
    except ValueError:
        return {}


def _publish_body(pack: ReviewPack, klass: TeachingClass) -> str:
    return f"{pack.notice}\n\n—— 由教师发布到「{klass.name}」课程社区 · 版本 v{pack.version}"


@router.post("/packs/{pack_id}/publish")
def publish_pack(pack_id: int, payload: PackPublishIn, db: DB, user: Staff) -> dict:
    pack = _pack_for(db, user, pack_id)
    offering = db.get(CourseOffering, pack.offering_id)
    targets = payload.class_ids or [offering.class_id]
    created, skipped = [], []
    for class_id in targets:
        if class_id != offering.class_id:
            skipped.append(class_id)  # 只能发到本次班课所属班级；跨班需要另有任教关系
            continue
        klass = _class_of(db, class_id)
        exists = db.scalars(
            select(PackPublish).where(PackPublish.pack_id == pack.id, PackPublish.class_id == class_id)
        ).first()
        if exists:
            exists.title = pack.title
            exists.body = _publish_body(pack, klass)
            exists.version = pack.version
            exists.published_at = now()
            created.append(exists.id)
            continue
        row = PackPublish(
            pack_id=pack.id, class_id=class_id, offering_id=offering.id, title=pack.title,
            body=_publish_body(pack, klass), version=pack.version, published_by=user.id,
        )
        db.add(row)
        db.flush()
        created.append(row.id)
    pack.status = "published"
    pack.updated_at = now()
    _audit(db, "pack", pack.id, "publish", user.id,
           after={"publishes": created, "skipped": skipped,
                  "fingerprints": {str(q.id): q.fingerprint for q in db.scalars(
                      select(PackQuestion).where(PackQuestion.pack_id == pack.id,
                                                 PackQuestion.removed == 0)).all()}})
    db.commit()
    return {"published": created, "skipped": skipped, "version": pack.version}


@router.post("/packs/{pack_id}/republish")
def republish_pack(pack_id: int, payload: PackPublishIn, db: DB, user: Staff) -> dict:
    """编辑后重新发布：版本 +1；只重置「题干/答案/解析/评分标准真的变了」的题。"""
    pack = _pack_for(db, user, pack_id)
    rows = db.scalars(select(PackQuestion).where(PackQuestion.pack_id == pack.id)).all()
    snap = _snapshot(db, pack.id)
    changed = [q.id for q in rows if not q.removed and snap.get(str(q.id)) != q.fingerprint]
    kept = [q.id for q in rows if not q.removed and snap.get(str(q.id)) == q.fingerprint]

    pack.version += 1
    reset_count = 0
    if changed:
        publishes = db.scalars(select(PackPublish).where(PackPublish.pack_id == pack.id)).all()
        for publish in publishes:
            publish.version = pack.version
            publish.published_at = now()
            submissions = db.scalars(
                select(PackSubmission).where(PackSubmission.publish_id == publish.id)).all()
            for submission in submissions:
                submission.version = pack.version
                answers = db.scalars(
                    select(AnswerRecord).where(
                        AnswerRecord.submission_id == submission.id,
                        AnswerRecord.question_id.in_(changed),
                    )
                ).all()
                for answer in answers:
                    answer.answer = ""
                    answer.score = 0.0
                    answer.graded = 0
                    answer.state = "reset"
                    answer.feedback = "题目已更新，请重新作答"
                    answer.updated_at = now()
                    reset_count += 1
                if submission.status == "submitted":
                    submission.status = "draft"
    pack.updated_at = now()
    _audit(db, "pack", pack.id, "republish", user.id,
           after={"version": pack.version, "changed": changed, "kept": len(kept), "reset": reset_count,
                  "fingerprints": {str(q.id): q.fingerprint for q in rows if not q.removed}})
    db.commit()
    return {"version": pack.version, "changed_questions": changed,
            "kept_questions": len(kept), "reset_answers": reset_count}


# ------------------------------------------------------------------ 学生端


@router.get("/posts")
def list_posts(db: DB, user: CurrentUser) -> list[dict]:
    if user.role == "student":
        class_ids = _student_class_ids(db, user.id)
        if not class_ids:
            return []
        rows = db.scalars(
            select(PackPublish).where(PackPublish.class_id.in_(class_ids)).order_by(desc(PackPublish.id))
        ).all()
    else:
        rows = db.scalars(select(PackPublish).order_by(desc(PackPublish.id)).limit(50)).all()
    out = []
    for item in rows:
        klass = db.get(TeachingClass, item.class_id)
        submission = db.scalars(
            select(PackSubmission).where(
                PackSubmission.publish_id == item.id, PackSubmission.user_id == user.id)
        ).first()
        out.append(
            {
                "id": item.id, "title": item.title, "body": item.body,
                "class_name": klass.name if klass else "", "version": item.version,
                "published_at": item.published_at,
                "my_status": submission.status if submission else "todo",
                "my_score": submission.score if submission else None,
            }
        )
    return out


@router.get("/posts/{publish_id}")
def post_detail(publish_id: int, db: DB, user: CurrentUser) -> dict:
    publish = db.get(PackPublish, publish_id)
    if publish is None:
        raise HTTPException(status_code=404, detail="帖子不存在")
    if user.role == "student" and publish.class_id not in _student_class_ids(db, user.id):
        raise HTTPException(status_code=403, detail="不是本班帖子")
    pack = db.get(ReviewPack, publish.pack_id)
    questions = db.scalars(
        select(PackQuestion).where(PackQuestion.pack_id == publish.pack_id, PackQuestion.removed == 0)
        .order_by(PackQuestion.order_index, PackQuestion.id)
    ).all()
    submission = db.scalars(
        select(PackSubmission).where(
            PackSubmission.publish_id == publish.id, PackSubmission.user_id == user.id)
    ).first()
    answers = {}
    if submission:
        for row in db.scalars(select(AnswerRecord).where(
                AnswerRecord.submission_id == submission.id)).all():
            answers[row.question_id] = {
                "answer": row.answer, "state": row.state, "score": row.score,
                "feedback": row.feedback, "graded": bool(row.graded),
            }
    submitted = bool(submission and submission.status == "submitted")
    with_answer = user.role != "student" or submitted
    return {
        "id": publish.id, "title": publish.title, "body": publish.body, "version": publish.version,
        "notice": pack.notice if pack else "", "materials": pack.materials if pack else [],
        "questions": [_question_dict(q, with_answer=with_answer) for q in questions],
        "answer_unlocked": with_answer,
        "my_status": submission.status if submission else "todo",
        "my_score": submission.score if submission else None,
        "max_score": submission.max_score if submission else sum(q.score for q in questions),
        "answers": answers,
    }


@router.post("/posts/{publish_id}/submit")
def submit_post(publish_id: int, payload: SubmitIn, db: DB, user: CurrentUser) -> dict:
    publish = db.get(PackPublish, publish_id)
    if publish is None:
        raise HTTPException(status_code=404, detail="帖子不存在")
    if publish.class_id not in _student_class_ids(db, user.id):
        raise HTTPException(status_code=403, detail="不是本班帖子")
    questions = db.scalars(
        select(PackQuestion).where(PackQuestion.pack_id == publish.pack_id, PackQuestion.removed == 0)
    ).all()
    given = {item.question_id: str(item.answer or "").strip() for item in payload.answers}
    missing = [q.id for q in questions if not given.get(q.id)]
    if missing:
        raise HTTPException(status_code=400,
                            detail=f"还有 {len(missing)} 道题没作答，整份提交需要全部完成")

    submission = db.scalars(
        select(PackSubmission).where(
            PackSubmission.publish_id == publish.id, PackSubmission.user_id == user.id)
    ).first()
    if submission is None:
        submission = PackSubmission(publish_id=publish.id, user_id=user.id, max_score=0.0)
        db.add(submission)
        db.flush()

    total, pending = 0.0, 0
    for question in questions:
        record = db.scalars(
            select(AnswerRecord).where(
                AnswerRecord.submission_id == submission.id,
                AnswerRecord.question_id == question.id,
            )
        ).first()
        if record is None:
            record = AnswerRecord(submission_id=submission.id, question_id=question.id,
                                  max_score=question.score)
            db.add(record)
        record.answer = given[question.id][:4000]
        record.max_score = question.score
        record.fingerprint = question.fingerprint
        record.state = "answered"
        objective = teaching.grade_objective(question.kind, question.answer, record.answer)
        if objective is None:
            result = teaching.grade_short(
                question.stem, question.answer, question.rubric, record.answer, question.score)
            record.score = result["score"]
            record.feedback = result["feedback"]
            record.graded = 0 if result.get("pending") else 1
            if result.get("pending"):
                pending += 1
                record.state = "pending"
        else:
            record.score = question.score if objective else 0.0
            record.feedback = "回答正确" if objective else f"参考答案：{question.answer}"
            record.graded = 1
        record.updated_at = now()
        total += record.score

    submission.version = publish.version
    submission.status = "submitted"
    submission.score = round(total, 1)
    submission.max_score = round(sum(q.score for q in questions), 1)
    submission.submitted_at = now()
    db.commit()
    return {
        "submission_id": submission.id, "score": submission.score,
        "max_score": submission.max_score, "pending_count": pending, "answer_unlocked": True,
    }


@router.get("/posts/{publish_id}/result")
def post_result(publish_id: int, db: DB, user: CurrentUser) -> dict:
    publish = db.get(PackPublish, publish_id)
    if publish is None:
        raise HTTPException(status_code=404, detail="帖子不存在")
    submission = db.scalars(
        select(PackSubmission).where(
            PackSubmission.publish_id == publish.id, PackSubmission.user_id == user.id)
    ).first()
    if submission is None or submission.status != "submitted":
        raise HTTPException(status_code=409, detail="提交后才能查看答案解析与成绩")
    questions = {q.id: q for q in db.scalars(
        select(PackQuestion).where(PackQuestion.pack_id == publish.pack_id, PackQuestion.removed == 0)
    ).all()}
    items = []
    for row in db.scalars(select(AnswerRecord).where(
            AnswerRecord.submission_id == submission.id)).all():
        question = questions.get(row.question_id)
        items.append(
            {
                "question_id": row.question_id,
                "kind": question.kind if question else "",
                "stem": question.stem if question else "",
                "answer_standard": question.answer if question else "",
                "explanation": question.explanation if question else "",
                "my_answer": row.answer,
                "score": row.score,
                "max_score": row.max_score,
                "graded": bool(row.graded),
                "feedback": row.feedback,
                "state": row.state,
            }
        )
    return {
        "score": submission.score, "max_score": submission.max_score,
        "submitted_at": submission.submitted_at, "items": items,
    }


# ------------------------------------------------------------------ 教师复核


@router.get("/posts/{publish_id}/submissions")
def list_submissions(publish_id: int, db: DB, user: Staff) -> list[dict]:
    publish = db.get(PackPublish, publish_id)
    if publish is None:
        raise HTTPException(status_code=404, detail="帖子不存在")
    _offering_for(db, user, publish.offering_id)
    out = []
    for item in db.scalars(select(PackSubmission).where(
            PackSubmission.publish_id == publish_id)).all():
        student = db.get(User, item.user_id)
        answers = db.scalars(select(AnswerRecord).where(
            AnswerRecord.submission_id == item.id)).all()
        out.append(
            {
                "submission_id": item.id,
                "student": student.name if student else f"#{item.user_id}",
                "status": item.status, "score": item.score, "max_score": item.max_score,
                "submitted_at": item.submitted_at,
                "pending": sum(1 for a in answers if a.state == "pending"),
                "answers": [
                    {
                        "id": a.id, "question_id": a.question_id, "answer": a.answer,
                        "score": a.score, "max_score": a.max_score, "graded": bool(a.graded),
                        "feedback": a.feedback, "state": a.state,
                    }
                    for a in answers
                ],
            }
        )
    return out


@router.patch("/answers/{answer_id}/grade")
def adjust_grade(answer_id: int, payload: GradeIn, db: DB, user: Staff) -> dict:
    answer = db.get(AnswerRecord, answer_id)
    if answer is None:
        raise HTTPException(status_code=404, detail="作答记录不存在")
    submission = db.get(PackSubmission, answer.submission_id)
    publish = db.get(PackPublish, submission.publish_id) if submission else None
    if publish is None:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    _offering_for(db, user, publish.offering_id)

    before = answer.score
    answer.score = max(0.0, min(float(answer.max_score or 0), float(payload.score)))
    answer.graded = 1
    answer.state = "answered"
    answer.feedback = payload.reason or answer.feedback
    answer.updated_at = now()

    siblings = db.scalars(select(AnswerRecord).where(
        AnswerRecord.submission_id == answer.submission_id)).all()
    submission.score = round(sum(a.score for a in siblings), 1)
    _audit(db, "answer", answer.id, "adjust", user.id,
           before={"score": before}, after={"score": answer.score}, reason=payload.reason or "")
    db.commit()
    return {"answer_id": answer.id, "score": answer.score, "submission_score": submission.score}


# ------------------------------------------------------------------ 共享题库


@router.get("/bank")
def list_bank(db: DB, user: CurrentUser, course_id: int | None = Query(default=None)) -> list[dict]:
    stmt = select(SharedQuestion).where(SharedQuestion.status == "active") \
        .order_by(desc(SharedQuestion.id)).limit(100)
    if course_id:
        stmt = stmt.where(SharedQuestion.course_id == course_id)
    return [
        {
            "id": i.id, "course_id": i.course_id, "kind": i.kind,
            "kind_label": teaching.KIND_LABELS.get(i.kind, i.kind),
            "stem": i.stem, "answer": i.answer, "explanation": i.explanation, "score": i.score,
        }
        for i in db.scalars(stmt).all()
    ]


@router.patch("/bank/{bank_id}")
def update_bank(bank_id: int, payload: BankQuestionIn, db: DB, user: Staff) -> dict:
    item = db.get(SharedQuestion, bank_id)
    if item is None:
        raise HTTPException(status_code=404, detail="题库题目不存在")
    before = {"stem": item.stem, "answer": item.answer, "explanation": item.explanation}
    item.stem = payload.stem
    item.answer = payload.answer
    item.explanation = payload.explanation
    if payload.rubric is not None:
        item.rubric = payload.rubric
    _audit(db, "bank", item.id, "update", user.id, before=before,
           after={"stem": item.stem, "answer": item.answer, "explanation": item.explanation},
           reason=payload.reason or "")
    db.commit()
    return {"id": item.id, "updated": True}


@router.delete("/bank/{bank_id}", status_code=204)
def remove_bank(bank_id: int, db: DB, user: Staff, reason: str = Query(default="")) -> None:
    item = db.get(SharedQuestion, bank_id)
    if item is None:
        raise HTTPException(status_code=404, detail="题库题目不存在")
    item.status = "removed"
    _audit(db, "bank", item.id, "remove", user.id, before={"stem": item.stem[:120]}, reason=reason)
    db.commit()
