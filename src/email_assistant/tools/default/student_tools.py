"""学生事务工单场景的 mock 工具（不依赖任何外部 API）。

工具分两类，边界是「有没有副作用」：

- 只读（READ_ONLY_TOOLS）：查学籍档案、查申请进度、查课程、查维修时段，Agent 可以直接调用；
- 有副作用（SIDE_EFFECT_TOOLS）：提交奖学金申请、申请开在读证明、创建报修单、给学生回信，
  一律先走人工审批（见 ``student_ops_assistant.interrupt_handler``），并由
  ``tools/idempotency.py`` 按 ``tool_call_id`` 保证只真正执行一次。

数据都在进程内存里，重启即清空；换成真实教务/后勤系统时只需要替换这几个函数体。
"""

from typing import Optional

from langchain_core.tools import tool
from pydantic import BaseModel

# ---------------------------------------------------------------- mock 数据

_STUDENTS = {
    "2023010101": {
        "name": "陈思远",
        "college": "计算机学院",
        "grade": "2023 级本科",
        "gpa": 3.72,
        "credits_earned": 78,
        "courses": ["高等数学 A", "离散数学", "数据结构", "大学英语（三）"],
        "awards": ["2024-2025 学年 校级二等奖学金"],
        "flags": ["家庭经济困难认定：已通过（2026-09）"],
    },
    "2024020207": {
        "name": "林可",
        "college": "经济管理学院",
        "grade": "2024 级本科",
        "gpa": 3.41,
        "credits_earned": 52,
        "courses": ["微观经济学", "会计学原理", "概率论与数理统计"],
        "awards": [],
        "flags": ["家庭经济困难认定：未提交"],
    },
}

# 预置一条历史申请，用于演示「查进度 → 发现缺材料 → 起草补材料清单」这条链路
_APPLICATIONS = {
    "SA-2026-0091": {
        "student_id": "2023010101",
        "type": "奖学金申请",
        "item": "国家励志奖学金",
        "status": "待补材料",
        "missing": ["2025-2026 学年成绩单（教务处盖章）", "家庭经济困难认定表"],
        "owner": "学生事务中心 奖助办",
    },
}

_COURSES = {
    "CS203": {
        "name": "数据结构",
        "credits": 3.5,
        "term": "2026-2027-1",
        "prereq": "CS102 程序设计基础",
        "capacity": "余量 12/120",
        "time": "周二 3-4 节、周四 5-6 节",
        "teacher": "王敏",
    },
    "CS305": {
        "name": "机器学习导论",
        "credits": 3.0,
        "term": "2026-2027-1",
        "prereq": "CS203 数据结构、概率论与数理统计",
        "capacity": "余量 4/80",
        "time": "周三 7-8 节",
        "teacher": "李哲",
    },
    "MA102": {
        "name": "概率论与数理统计",
        "credits": 3.0,
        "term": "2026-2027-1",
        "prereq": "高等数学 A",
        "capacity": "余量 30/150",
        "time": "周一 1-2 节",
        "teacher": "赵芸",
    },
}

_REPAIR_SLOTS = {
    "紫荆 3 号楼": ["2026-12-18 14:00-16:00", "2026-12-19 09:00-11:00"],
    "紫荆 5 号楼": ["2026-12-18 10:00-12:00", "2026-12-20 15:00-17:00"],
}

# 有副作用工具写入的「表」
_CERT_REQUESTS: dict = {}
_REPAIR_TICKETS: dict = {}
_OUTBOX: list = []

_COUNTERS = {"SA": 91, "EC": 12, "RP": 305}


def _next_id(prefix: str) -> str:
    """生成单号。故意用全局自增：如果同一 tool_call_id 被执行两次，这里会多出一条记录。"""
    _COUNTERS[prefix] += 1
    return f"{prefix}-2026-{_COUNTERS[prefix]:04d}"


def _format_application(application_id: str, application: dict) -> str:
    missing = "；".join(application["missing"]) or "无"
    return (
        f"单号：{application_id}｜类型：{application['type']}｜项目：{application['item']}\n"
        f"状态：{application['status']}｜缺件：{missing}｜受理部门：{application['owner']}"
    )


# ---------------------------------------------------------------- 只读工具


@tool
def get_student_profile(student_id: str) -> str:
    """只读：按学号查询学籍档案（学院、年级、GPA、已修课程、奖助记录、困难认定状态）。"""
    student = _STUDENTS.get(student_id)
    if not student:
        return f"未找到学号 {student_id} 的学籍档案，请先向学生确认学号。"
    return (
        f"学号：{student_id}\n姓名：{student['name']}\n学院：{student['college']}\n"
        f"年级：{student['grade']}\nGPA：{student['gpa']}\n已获学分：{student['credits_earned']}\n"
        f"已修课程：{'、'.join(student['courses'])}\n"
        f"奖助记录：{'；'.join(student['awards']) or '无'}\n"
        f"其他标记：{'；'.join(student['flags']) or '无'}"
    )


@tool
def get_application_status(student_id: str, application_id: str = "") -> str:
    """只读：查询奖助/证明类申请的办理进度与缺件清单。不传 application_id 时返回该生全部在办申请。"""
    if application_id:
        application = _APPLICATIONS.get(application_id)
        if not application:
            return f"未找到单号 {application_id}，请确认单号是否正确。"
        if application["student_id"] != student_id:
            return f"单号 {application_id} 不属于学号 {student_id}，存在越权查询，已拒绝。"
        return _format_application(application_id, application)

    mine = {k: v for k, v in _APPLICATIONS.items() if v["student_id"] == student_id}
    if not mine:
        return f"学号 {student_id} 目前没有在办申请。"
    return "\n\n".join(_format_application(k, v) for k, v in mine.items())


@tool
def query_course_catalog(keyword: str, term: str = "2026-2027-1") -> str:
    """只读：按课程代码或课程名关键词查询开课信息（学分、先修、余量、上课时间、任课教师）。"""
    hits = [
        (code, course)
        for code, course in _COURSES.items()
        if keyword.strip().upper() in code.upper() or keyword.strip() in course["name"]
    ]
    if not hits:
        return f"{term} 学期没有匹配「{keyword}」的课程，请让学生提供课程代码。"
    lines = [
        f"{code}｜{course['name']}｜{course['credits']} 学分｜{course['teacher']}\n"
        f"  先修要求：{course['prereq']}\n"
        f"  容量：{course['capacity']}\n"
        f"  上课时间：{course['time']}"
        for code, course in hits
    ]
    return f"{term} 学期匹配结果：\n" + "\n".join(lines)


@tool
def list_repair_slots(building: str) -> str:
    """只读：查询某宿舍楼未来可预约的上门维修时段。"""
    for name, slots in _REPAIR_SLOTS.items():
        if building.strip() in name or name in building.strip():
            return f"{name} 可预约时段：{'、'.join(slots)}"
    known = "、".join(_REPAIR_SLOTS)
    return f"没有查到「{building}」的可预约时段。目前可查楼栋：{known}。"


# ---------------------------------------------------------------- 有副作用工具（必须审批）


@tool
def submit_scholarship_application(
    student_id: str,
    scholarship_code: str,
    statement: str,
    attachment_ids: Optional[list] = None,
) -> str:
    """有副作用：为学生提交奖学金申请（教务老师审批通过后才会真正提交）。"""
    if student_id not in _STUDENTS:
        return f"提交失败：学号 {student_id} 不存在。"
    application_id = _next_id("SA")
    _APPLICATIONS[application_id] = {
        "student_id": student_id,
        "type": "奖学金申请",
        "item": scholarship_code,
        "status": "已提交，等待学院初审",
        "missing": [],
        "statement": statement,
        "attachments": attachment_ids or [],
        "owner": "学生事务中心 奖助办",
    }
    return (
        f"已提交奖学金申请：单号 {application_id}，项目 {scholarship_code}，"
        f"附件 {len(attachment_ids or [])} 份。状态：已提交，等待学院初审。"
    )


@tool
def request_enrollment_certificate(
    student_id: str, purpose: str, copies: int = 1, delivery_method: str = "自助打印"
) -> str:
    """有副作用：为学生提交在读证明办理申请（教务老师审批通过后才会真正受理）。"""
    if student_id not in _STUDENTS:
        return f"办理失败：学号 {student_id} 不存在。"
    request_id = _next_id("EC")
    _CERT_REQUESTS[request_id] = {
        "student_id": student_id,
        "purpose": purpose,
        "copies": copies,
        "delivery_method": delivery_method,
        "status": "已受理，制证中",
    }
    return (
        f"已受理在读证明办理：单号 {request_id}，用途「{purpose}」，{copies} 份，"
        f"领取方式：{delivery_method}。预计 1 个工作日后可领取。"
    )


@tool
def create_repair_ticket(
    student_id: str,
    building: str,
    room: str,
    category: str,
    description: str,
    preferred_slot: str = "",
) -> str:
    """有副作用：提交宿舍报修工单并派单给后勤（教务老师审批通过后才会真正派单）。"""
    if student_id not in _STUDENTS:
        return f"报修失败：学号 {student_id} 不存在。"
    ticket_id = _next_id("RP")
    _REPAIR_TICKETS[ticket_id] = {
        "student_id": student_id,
        "building": building,
        "room": room,
        "category": category,
        "description": description,
        "preferred_slot": preferred_slot,
        "status": "已派单，等待后勤确认",
    }
    slot = preferred_slot or "由后勤电话约定"
    return (
        f"已创建宿舍报修单：单号 {ticket_id}，地点 {building} {room}，类别 {category}，"
        f"上门时段 {slot}。后勤会在 24 小时内确认。"
    )


@tool
def send_reply_to_student(ticket_id: str, to: str, subject: str, content: str) -> str:
    """有副作用：把最终答复发给学生（教务老师审批通过后才会真正发出）。"""
    _OUTBOX.append(
        {"ticket_id": ticket_id, "to": to, "subject": subject, "content": content}
    )
    return (
        f"已向 {to} 发送回信（工单 {ticket_id}），主题《{subject}》，正文 {len(content)} 字。"
    )


# ---------------------------------------------------------------- 流程控制工具


@tool
class Done(BaseModel):
    """工单处理完成：不再有后续工具调用。"""

    done: bool


@tool
class Question(BaseModel):
    """向教务老师提问，等待人工补充政策口径或材料判断。"""

    content: str


# ---------------------------------------------------------------- 工具分组

READ_ONLY_TOOLS = (
    get_student_profile,
    get_application_status,
    query_course_catalog,
    list_repair_slots,
)

SIDE_EFFECT_TOOLS = (
    submit_scholarship_application,
    request_enrollment_certificate,
    create_repair_ticket,
    send_reply_to_student,
)

READ_ONLY_TOOL_NAMES = frozenset(t.name for t in READ_ONLY_TOOLS)
SIDE_EFFECT_TOOL_NAMES = frozenset(t.name for t in SIDE_EFFECT_TOOLS)


def mock_db_snapshot() -> dict:
    """返回 mock 数据库的条数快照，用于本地自检「同一 tool_call_id 只写一次」。"""
    return {
        "applications": len(_APPLICATIONS),
        "certificate_requests": len(_CERT_REQUESTS),
        "repair_tickets": len(_REPAIR_TICKETS),
        "outbox": len(_OUTBOX),
    }
