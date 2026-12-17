"""初始数据：默认账号、课程、赛事、资源。"""

from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Competition, Course, Resource, User
from .security import hash_password


def _dt(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d %H:%M")


def seed_all(db: Session) -> None:
    if db.scalar(select(func.count()).select_from(User)) == 0:
        _seed_users(db)
    if db.scalar(select(func.count()).select_from(Course)) == 0:
        _seed_courses(db)
    if db.scalar(select(func.count()).select_from(Competition)) == 0:
        _seed_competitions(db)
    if db.scalar(select(func.count()).select_from(Resource)) == 0:
        _seed_resources(db)
    db.commit()
    seed_teaching(db)


def _seed_users(db: Session) -> None:
    users = [
        User(
            username="admin",
            name="平台管理员",
            role="admin",
            password_hash=hash_password("admin123"),
            email="admin@example.edu.cn",
            school="示例大学",
        ),
        User(
            username="teacher",
            name="王老师",
            role="teacher",
            password_hash=hash_password("teacher123"),
            email="teacher@example.edu.cn",
            school="示例大学",
        ),
        User(
            username="teacher03",
            name="李老师",
            role="teacher",
            password_hash=hash_password("teacher123"),
            email="teacher03@example.edu.cn",
            school="示例高职",
        ),
        User(
            username="student",
            name="张同学",
            role="student",
            password_hash=hash_password("student123"),
            email="student@example.edu.cn",
            school="示例大学",
        ),
        User(
            username="student02",
            name="陈同学",
            role="student",
            password_hash=hash_password("student123"),
            school="示例大学",
        ),
        User(
            username="student03",
            name="刘同学",
            role="student",
            password_hash=hash_password("student123"),
            school="示例大学",
        ),
        User(
            username="student04",
            name="赵同学",
            role="student",
            password_hash=hash_password("student123"),
            school="示例高职",
        ),
    ]
    db.add_all(users)


COURSES = [
    dict(
        title="Python基础",
        level="本科",
        category="Python",
        description="从零开始学习Python编程语言，掌握Python基础语法、数据类型、函数、类等核心概念",
        chapters=9,
        hours=40,
        chapter_list=[
            "第1章 环境搭建与第一个程序",
            "第2章 变量与数据类型",
            "第3章 运算符与表达式",
            "第4章 流程控制",
            "第5章 函数与作用域",
            "第6章 模块与包",
            "第7章 面向对象编程",
            "第8章 文件与异常",
            "第9章 综合项目实践",
        ],
    ),
    dict(
        title="机器学习",
        level="本科",
        category="机器学习",
        description="学习机器学习的基本概念、算法原理和实践应用，包括线性回归、逻辑回归、随机森林等",
        chapters=4,
        hours=30,
        chapter_list=[
            "第1章 机器学习概览",
            "第2章 线性回归与逻辑回归",
            "第3章 决策树与随机森林",
            "第4章 模型评估与调优",
        ],
    ),
    dict(
        title="深度学习",
        level="本科",
        category="深度学习",
        description="学习神经网络、卷积神经网络、循环神经网络等深度学习核心概念",
        chapters=5,
        hours=35,
        chapter_list=[
            "第1章 神经网络基础",
            "第2章 反向传播与优化器",
            "第3章 卷积神经网络",
            "第4章 循环神经网络与注意力",
            "第5章 训练技巧与部署",
        ],
    ),
    dict(
        title="具身智能",
        level="本科",
        category="具身智能",
        description="学习机器人控制、机械臂操作、视觉感知等具身智能核心技术",
        chapters=13,
        hours=45,
        chapter_list=[
            "第1章 具身智能概论",
            "第2章 机器人运动学",
            "第3章 机械臂建模",
            "第4章 视觉感知基础",
            "第5章 标定与手眼协同",
            "第6章 抓取与操作",
            "第7章 强化学习控制",
            "第8章 仿真环境搭建",
            "第9章 模仿学习",
            "第10章 多模态感知融合",
            "第11章 导航与避障",
            "第12章 真实机器人部署",
            "第13章 综合实训项目",
        ],
    ),
    dict(
        title="大模型开发",
        level="本科",
        category="大模型开发",
        description="学习大模型API调用、Prompt工程、LangChain应用开发等",
        chapters=5,
        hours=30,
        chapter_list=[
            "第1章 大模型能力与应用形态",
            "第2章 推理 API 与参数调优",
            "第3章 Prompt 工程实践",
            "第4章 LangChain 应用开发",
            "第5章 RAG 与智能体实战",
        ],
    ),
    dict(
        title="Python数据处理",
        level="高职",
        category="Python",
        description="面向高职同学的数据处理入门，使用Python完成数据采集、清洗与可视化",
        chapters=6,
        hours=24,
        chapter_list=[
            "第1章 Python语法快速入门",
            "第2章 列表与字典",
            "第3章 数据采集脚本",
            "第4章 数据清洗",
            "第5章 可视化图表",
            "第6章 综合案例",
        ],
    ),
    dict(
        title="机器学习应用实训",
        level="高职",
        category="机器学习",
        description="以任务驱动的方式完成分类、回归与聚类项目，掌握模型训练基本流程",
        chapters=5,
        hours=28,
        chapter_list=[
            "第1章 实训环境准备",
            "第2章 数据预处理",
            "第3章 分类任务实训",
            "第4章 回归任务实训",
            "第5章 模型评估报告",
        ],
    ),
    dict(
        title="大模型应用开发实训",
        level="高职",
        category="大模型开发",
        description="调用大模型接口完成智能问答、文档助手等应用，理解提示词与检索增强",
        chapters=6,
        hours=26,
        chapter_list=[
            "第1章 大模型接口调用",
            "第2章 提示词设计",
            "第3章 文档问答助手",
            "第4章 知识库检索",
            "第5章 应用部署",
            "第6章 项目答辩",
        ],
    ),
    dict(
        title="人工智能通识",
        level="通识",
        category="机器学习",
        description="面向全校学生的人工智能通识课程，理解大模型、机器学习与社会影响",
        chapters=4,
        hours=16,
        chapter_list=[
            "第1章 人工智能发展简史",
            "第2章 机器如何学习",
            "第3章 大模型与生成式AI",
            "第4章 伦理、安全与职业发展",
        ],
    ),
]


def _seed_courses(db: Session) -> None:
    for index, item in enumerate(COURSES):
        data = dict(item)
        chapter_list = data.pop("chapter_list")
        db.add(
            Course(
                **data,
                chapter_json=json.dumps(chapter_list, ensure_ascii=False),
                sort=index,
            )
        )


def _seed_competitions(db: Session) -> None:
    db.add_all(
        [
            Competition(
                title="2026 全国大学生大模型创新应用大赛",
                subtitle="面向本科与高职学生的团队赛，围绕行业场景构建大模型应用",
                description="参赛队伍基于平台提供的大模型推理能力，完成场景调研、原型开发与演示视频提交。"
                "初赛提交方案书与原型，决赛现场答辩。",
                status="报名中",
                level="本科",
                team_size_min=2,
                team_size_max=4,
                signup_start=_dt("2026-11-20 09:00"),
                signup_end=_dt("2026-12-31 18:00"),
                contest_start=_dt("2027-01-10 09:00"),
                contest_end=_dt("2027-01-20 18:00"),
                tracks_json=json.dumps(["应用开发", "算法优化"], ensure_ascii=False),
            ),
            Competition(
                title="省级具身智能挑战赛",
                subtitle="机器人抓取与操作任务，软硬件分题提交",
                description="围绕机械臂抓取与视觉感知设置软件、硬件两个分题，"
                "队伍需完成仿真验证与真机演示。",
                status="报名中",
                level="本科",
                team_size_min=3,
                team_size_max=5,
                signup_start=_dt("2026-12-01 09:00"),
                signup_end=_dt("2027-01-15 18:00"),
                contest_start=_dt("2027-02-20 09:00"),
                contest_end=_dt("2027-03-05 18:00"),
                tracks_json=json.dumps(["软件分题", "硬件分题"], ensure_ascii=False),
            ),
            Competition(
                title="Python 算法编程个人赛",
                subtitle="个人赛制，在线评测排名",
                description="单人参赛，考察数据结构与算法基础，比赛期间在线提交代码并由评测机排名。",
                status="报名中",
                level="高职",
                team_size_min=1,
                team_size_max=1,
                signup_start=_dt("2026-11-25 09:00"),
                signup_end=_dt("2027-01-05 18:00"),
                contest_start=_dt("2027-01-08 09:00"),
                contest_end=_dt("2027-01-08 12:00"),
                tracks_json=json.dumps(["算法赛道"], ensure_ascii=False),
            ),
            Competition(
                title="2025 校园智能应用大赛（已结束）",
                subtitle="往届赛事，可查看获奖名单",
                description="往届赛事用于展示历史成绩与获奖名单，报名与提交通道已关闭。",
                status="已结束",
                level="本科",
                team_size_min=1,
                team_size_max=3,
                signup_start=_dt("2025-09-01 09:00"),
                signup_end=_dt("2025-10-15 18:00"),
                contest_start=_dt("2025-10-20 09:00"),
                contest_end=_dt("2025-11-01 18:00"),
                tracks_json=json.dumps(["应用开发"], ensure_ascii=False),
            ),
        ]
    )


def _seed_resources(db: Session) -> None:
    db.add_all(
        [
            Resource(name="CPU Cores", type="compute", total=14, unit="cores"),
            Resource(name="GPU Memory", type="compute", total=7.96, unit="GB"),
            Resource(name="Storage", type="storage", total=467.89, unit="GB"),
        ]
    )


def seed_teaching(db) -> None:
    """教学智能体的最小样例：两个班、一位教师、几名学生、两场考试、三道编程题。

    只在表为空时写入，避免覆盖教师后来造的数据。
    """
    from .models import (
        ClassMember,
        CodeProblem,
        CourseOffering,
        Exam,
        TeachingClass,
        User,
    )

    if db.query(TeachingClass).count():
        return
    teacher = db.query(User).filter(User.username == "teacher").first()
    admin = db.query(User).filter(User.username == "admin").first()
    students = db.query(User).filter(User.role == "student").all()
    courses = db.query(Course).order_by(Course.id).all()
    if not (teacher and courses):
        return

    klass_a = TeachingClass(name="人工智能2301", grade="2023级", school_year="2026-2027")
    klass_b = TeachingClass(name="人工智能2302", grade="2023级", school_year="2026-2027")
    db.add_all([klass_a, klass_b])
    db.flush()
    for student in students[:6]:
        db.add(ClassMember(class_id=klass_a.id, user_id=student.id))
    for student in students[6:]:
        db.add(ClassMember(class_id=klass_b.id, user_id=student.id))
    if admin:
        db.add(ClassMember(class_id=klass_a.id, user_id=admin.id))

    offering_a = CourseOffering(teacher_id=teacher.id, class_id=klass_a.id, course_id=courses[0].id)
    offering_b = CourseOffering(teacher_id=teacher.id, class_id=klass_b.id, course_id=courses[0].id)
    db.add_all([offering_a, offering_b])
    db.flush()

    scope = "第 1-6 章：提示词工程、RAG 流程、微调数据准备"
    db.add_all(
        [
            Exam(offering_id=offering_a.id, title=f"{courses[0].title} 期末考试",
                 exam_at=datetime(2027, 1, 12, 9, 0), place="实训楼 A301", scope=scope),
            Exam(offering_id=offering_b.id, title=f"{courses[0].title} 期末考试",
                 exam_at=datetime(2027, 1, 13, 14, 0), place="实训楼 A302", scope=scope),
        ]
    )

    db.add_all(
        [
            CodeProblem(
                title="求 1 到 n 的平方和",
                description="读入一个整数 n，输出 1^2+2^2+...+n^2 的结果。",
                difficulty="入门",
                template="n = int(input())\n# 在这里写你的代码\n",
                stdin="4\n",
                expected="30",
            ),
            CodeProblem(
                title="统计单词出现次数",
                description="读入一行英文句子，输出出现次数最多的单词及次数（并列时取字典序较小的）。",
                difficulty="简单",
                template="line = input().strip()\n",
                stdin="the quick the lazy the dog\n",
                expected="the 3",
            ),
            CodeProblem(
                title="列表去重并排序",
                description="读入一行用逗号分隔的整数，输出去重后从小到大的结果，用空格分隔。",
                difficulty="中等",
                template="nums = [int(x) for x in input().split(',')]\n",
                stdin="3,1,3,2,2\n",
                expected="1 2 3",
            ),
        ]
    )
    db.commit()
