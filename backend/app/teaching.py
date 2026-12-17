"""教学智能体的业务层：指令理解、复习包生成、补题、自动评分、版本对比。

设计取舍（对应《教学智能体流程 v0.5》与《各部分大致实现方式》）：

- **模型只负责“起草”**。生成题目、判主观题用本地模型；教师确认发布、权限判断、
  逐题重置这些必须由后端做，模型说了不算。
- **能算的不用模型**。题型数量、缺额补齐、客观题判分、题目内容指纹（判断“改没改”）
  都是确定性计算，模型不可用时这些功能照常工作。
- **失败要可解释**。模型返回的不是合法 JSON 时退回模板题，并在 `AgentTask.message`
  里写清原因；评分失败标 `pending`，不计零分。
"""

from __future__ import annotations

import json
import re
from typing import Any

from . import local_llm

KIND_LABELS = {"single": "单选题", "multiple": "多选题", "judge": "判断题", "short": "简答题"}
DEFAULT_SPEC = {"single": 5, "judge": 2, "short": 1}

# 指令里出现这些词就按对应题量理解，例如“5 道单选 + 2 道判断”
_KIND_PATTERNS = {
    "single": ("单选", "单项选择"),
    "multiple": ("多选", "多项选择"),
    "judge": ("判断",),
    "short": ("简答", "问答", "论述"),
}


MODEL_WAIT_SECONDS = 150  # 教师点"生成"是明确动作，允许等模型加载完


def _ensure_model() -> tuple[bool, str]:
    """确保本地模型在跑：没起来就自己拉起并等它就绪（最多等 MODEL_WAIT_SECONDS）。

    教学智能体不像 /api/chat 那样会顺带预热，之前模型被训练停掉后就一直连不上，
    生成只能退回模板题。这里自己做一次“拉起 + 等就绪”。
    """
    status = local_llm.status()
    if not status.get("enabled"):
        return False, "本地模型未启用（PLATFORM_LOCAL_ENABLED=0）"
    if status.get("up"):
        return True, ""
    result = local_llm.start(wait=MODEL_WAIT_SECONDS)
    if result.get("ok") and local_llm.status().get("up"):
        return True, ""
    return False, result.get("message", "本地模型未就绪")


def parse_spec(instruction: str) -> dict[str, int]:
    """从教师原话里抽出题型数量，抽不到就用默认值。"""
    spec: dict[str, int] = {}
    for kind, words in _KIND_PATTERNS.items():
        for word in words:
            match = re.search(rf"(\d+)\s*道?[^，。；\s]{{0,4}}{word}", instruction)
            if not match:
                match = re.search(rf"{word}[^，。；\s]{{0,4}}(\d+)\s*道", instruction)
            if match:
                spec[kind] = max(1, min(20, int(match.group(1))))
                break
    return spec or dict(DEFAULT_SPEC)


def _prompt(context: dict, spec: dict[str, int]) -> list[dict]:
    scope = context.get("scope") or "（教师未填具体章节，按课程整体出题）"
    bank = context.get("bank_samples") or []
    bank_text = "\n".join(f"- [{b['kind']}] {b['stem'][:80]}" for b in bank[:5]) or "（暂无共享优质题）"
    wanted = "、".join(f"{KIND_LABELS[k]} {v} 道" for k, v in spec.items())
    return [
        {
            "role": "system",
            "content": (
                "你是职业院校的助教，负责根据课程与考试范围出复习题。"
                "只输出 JSON 数组，不要解释、不要 Markdown 代码块。"
                '数组元素格式：{"kind":"single|multiple|judge|short","stem":"题干",'
                '"options":["A. ...","B. ..."],"answer":"A","explanation":"解析",'
                '"score":5,"rubric":"主观题评分标准，客观题留空"}。'
                "单选题 4 个选项、答案用字母；判断题 answer 只能是 对 或 错；"
                "简答题 options 为空数组、必须给 rubric。内容必须落在给定范围内，不许编造事实。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"课程：{context.get('course')}\n班级：{context.get('class_name')}\n"
                f"考试：{context.get('exam_title')}\n范围：{scope}\n"
                f"教师要求：{context.get('instruction')}\n"
                f"需要生成：{wanted}\n同课程优质题参考：\n{bank_text}\n"
                f"请输出 {sum(spec.values())} 道题的 JSON 数组。"
            ),
        },
    ]


def _clean_json(text: str) -> list[dict]:
    """模型偶尔会带 ```json 包裹或前后废话，这里只取出数组部分。"""
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end <= start:
        raise ValueError("没有找到 JSON 数组")
    return json.loads(text[start : end + 1])


def _coerce(item: dict, kind_hint: str = "") -> dict | None:
    """把模型产出规整成内部结构；不合格的返回 None（宁可少一道，也不塞垃圾）。"""
    kind = str(item.get("kind") or kind_hint).strip()
    if kind in ("单选", "单选题"):
        kind = "single"
    elif kind in ("多选", "多选题"):
        kind = "multiple"
    elif kind in ("判断", "判断题"):
        kind = "judge"
    elif kind in ("简答", "简答题"):
        kind = "short"
    if kind not in KIND_LABELS:
        return None
    stem = str(item.get("stem") or "").strip()
    answer = str(item.get("answer") or "").strip()
    if not stem or not answer:
        return None
    options = item.get("options") or []
    if not isinstance(options, list):
        options = []
    options = [str(o).strip() for o in options if str(o).strip()]
    if kind in ("single", "multiple") and len(options) < 2:
        return None
    if kind == "judge":
        options, answer = ["对", "错"], ("对" if answer in ("对", "正确", "T", "true", "True") else "错")
    try:
        score = float(item.get("score") or (8 if kind == "short" else 5))
    except (TypeError, ValueError):
        score = 5.0
    return {
        "kind": kind,
        "stem": stem[:2000],
        "options": options[:6],
        "answer": answer[:200],
        "explanation": str(item.get("explanation") or "")[:2000],
        "score": max(1.0, min(50.0, score)),
        "rubric": str(item.get("rubric") or "")[:1000],
    }


def _template_questions(context: dict, spec: dict[str, int], reason: str) -> list[dict]:
    """模型不可用时的兜底题：明确标注“模板题，请教师补充”，不假装是模型产出。"""
    scope = (context.get("scope") or context.get("course") or "本课程").strip()
    out: list[dict] = []
    for index in range(spec.get("single", 0)):
        out.append(
            {
                "kind": "single",
                "stem": f"（模板题）关于「{scope}」的说法，下列哪一项最准确？",
                "options": ["A. 需要结合课程材料判断", "B. 与本课程无关", "C. 只适用于旧版本", "D. 以上都不对"],
                "answer": "A",
                "explanation": f"模板题占位（{reason}），请教师按课件补充题干与选项。",
                "score": 5.0,
                "rubric": "",
            }
        )
    for _ in range(spec.get("judge", 0)):
        out.append(
            {
                "kind": "judge",
                "stem": f"（模板题）「{scope}」的相关内容需要结合考试范围逐条核对。",
                "options": ["对", "错"],
                "answer": "对",
                "explanation": f"模板题占位（{reason}），请教师核对后修改。",
                "score": 4.0,
                "rubric": "",
            }
        )
    for _ in range(spec.get("short", 0)):
        out.append(
            {
                "kind": "short",
                "stem": f"（模板题）请说明「{scope}」中的关键步骤，并各举一例。",
                "options": [],
                "answer": "（参考答案待教师补充）",
                "explanation": "模板题占位，请教师补充参考答案与评分标准。",
                "score": 10.0,
                "rubric": "按要点给分：概念 4 分，步骤 4 分，例子 2 分。",
            }
        )
    return out


def generate_questions(context: dict, spec: dict[str, int]) -> tuple[list[dict], str]:
    """生成候选题：先试本地模型，失败退回模板题。返回 (题目, 说明)。"""
    ready, reason_text = _ensure_model()
    if not ready:
        return _template_questions(context, spec, reason_text), (
            f"已退回模板题：{reason_text}（可在「大模型应用」里发一条消息预热模型，或在"
            "「大模型开发平台 → 数据与基座」确认本地模型状态）"
        )
    messages = _prompt(context, spec)
    result = local_llm.chat(messages, temperature=0.4, max_tokens=1800)
    if result.get("ok"):
        try:
            raw = _clean_json(result.get("reply", ""))
            items = [q for q in (_coerce(item) for item in raw if isinstance(item, dict)) if q]
            if items:
                return _trim_to_spec(items, spec), f"本地模型 {result.get('model')} 生成 {len(items)} 道"
            reason = "模型输出里没有合格题目"
        except (ValueError, TypeError) as exc:
            reason = f"模型输出解析失败（{exc}）"
    else:
        reason = result.get("message", "本地模型不可用")
    return _template_questions(context, spec, reason), f"已退回模板题：{reason}"


def _trim_to_spec(items: list[dict], spec: dict[str, int]) -> list[dict]:
    """按题型目标数量裁剪/补齐顺序，保证顺序稳定（先单选，再判断，最后简答）。"""
    order = ["single", "multiple", "judge", "short"]
    buckets: dict[str, list[dict]] = {k: [] for k in order}
    for item in items:
        buckets.setdefault(item["kind"], []).append(item)
    out: list[dict] = []
    for kind in order:
        want = spec.get(kind, 0)
        if not want:
            continue  # 目标数量为 0 就一道都不要，否则补题会把整套题再塞一遍
        out.extend(buckets.get(kind, [])[:want])
    return out


def missing_counts(current: list[dict], spec: dict[str, int]) -> dict[str, int]:
    """按题型算缺额：教师删掉几道就只补几道（“换题”而不是“改总量”）。"""
    have: dict[str, int] = {}
    for item in current:
        have[item["kind"]] = have.get(item["kind"], 0) + 1
    return {kind: max(0, want - have.get(kind, 0)) for kind, want in spec.items() if want}


def grade_objective(question_kind: str, correct: str, student: str) -> bool | None:
    """客观题判分：返回 True/False；主观题返回 None（交给模型）。"""
    if question_kind not in ("single", "multiple", "judge"):
        return None
    norm = lambda text: re.sub(r"\s+", "", str(text or "")).upper()
    if question_kind == "multiple":
        return set(norm(student)) == set(norm(correct)) and bool(norm(student))
    return norm(student) == norm(correct)


def grade_short(stem: str, reference: str, rubric: str, student: str, max_score: float) -> dict:
    """主观题评分：模型给分 + 理由；模型不可用就返回 pending，不计 0 分。"""
    if not str(student or "").strip():
        return {"ok": True, "score": 0.0, "feedback": "未作答", "pending": False}
    messages = [
        {
            "role": "system",
            "content": (
                "你是严格的阅卷老师。根据参考答案与评分标准给学生答案打分，只输出 JSON："
                '{"score": 数字, "feedback": "得分点与扣分理由，80 字以内"}。'
                f"满分 {max_score} 分，分数不得超过满分，也不得为负。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"题目：{stem}\n参考答案：{reference}\n评分标准：{rubric or '按要点给分'}\n"
                f"学生答案：{student}"
            ),
        },
    ]
    ready, _ = _ensure_model()
    if not ready:
        return {"ok": False, "score": 0.0, "feedback": "本地模型未就绪，评分待重试", "pending": True}
    result = local_llm.chat(messages, temperature=0.1, max_tokens=300)
    if not result.get("ok"):
        return {"ok": False, "score": 0.0, "feedback": "评分服务暂不可用，等待重试", "pending": True}
    try:
        data = json.loads(_clean_text_json(result.get("reply", "")))
        score = float(data.get("score", 0))
        score = max(0.0, min(float(max_score), score))
        return {"ok": True, "score": round(score, 1), "feedback": str(data.get("feedback") or "")[:300],
                "pending": False}
    except (ValueError, TypeError):
        return {"ok": False, "score": 0.0, "feedback": "评分结果无法解析，等待重试", "pending": True}


def _clean_text_json(text: str) -> str:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("没有 JSON 对象")
    return text[start : end + 1]


def notice_text(context: dict, spec: dict[str, int]) -> str:
    """通知正文：只写教师给过的事实，缺的留“（待补充）”，不编造。"""
    exam_at = context.get("exam_at") or "（时间待补充）"
    place = context.get("place") or "（地点待补充）"
    scope = context.get("scope") or "（范围待补充）"
    counts = "、".join(f"{KIND_LABELS[k]} {v} 道" for k, v in spec.items())
    return (
        f"【{context.get('exam_title') or '期末复习'}】{context.get('class_name')} {context.get('course')}\n"
        f"考试时间：{exam_at}\n考试地点：{place}\n复习范围：{scope}\n"
        f"本次复习包含：通知、复习资料与练习题（{counts}）。\n"
        "请先看资料再做练习；全部题目作答完毕后提交，提交后可以看到答案解析。"
    )


def material_list(context: dict) -> list[dict]:
    """复习资料清单：优先用教师已有课件，缺的时候留空并提示，不凭空生成文件。"""
    items: list[dict] = []
    if context.get("scope"):
        items.append({"type": "scope", "title": "考试范围（教师填写）", "content": context["scope"]})
    items.append(
        {
            "type": "hint",
            "title": "复习建议",
            "content": "按考试范围逐条对照课件；错题先看解析再回看对应章节。",
        }
    )
    return items
