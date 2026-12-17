"""离线假模型：零 API key、零网络请求地驱动整条链路。

只服务于 demo / 演示 / 冒烟测试，能力边界写在下面，别拿它当「模型效果」：

- ``OfflineRouter``：按关键词判分流（与 ``prompts.default_student_triage_instructions`` 的规则一一对应）；
- ``OfflineAgent``：按工单意图 + 已调用工具决定下一步，产出和真模型一样的 tool_calls；
- ``apply_feedback_to_profile``：把审批反馈按固定格式追加进记忆 profile。

真模型打开方式是 ``STUDENT_OPS_MODEL=openai:<model>``；本模块不参与那条路径。
"""

import re
import uuid
from typing import List

from langchain_core.messages import AIMessage, BaseMessage

from email_assistant.schemas import TicketRouterSchema

_HANDOFF_WORDS = ("投诉", "异议", "申诉", "退学", "心理", "纪律", "名额满了", "加一个名额", "书面说明", "第三次提交")
_IGNORE_WORDS = ("广告", "推广", "招新", "讲座", "快递", "闭馆", "系统通知", "维护公告", "已关闭")
_REPAIR_WORDS = ("报修", "漏水", "空调", "插座", "水龙头", "门锁", "床板", "网络端口", "灯不亮", "维修")
_AWARD_WORDS = ("奖学金", "助学金", "励志", "困难认定", "奖助")
_COURSE_WORDS = ("选课", "课程", "先修", "学分", "余量", "名额", "上课时间")


def _ticket_text(messages) -> str:
    """只取第一条人工消息（工单正文 + 指令），避免把系统提示里的示例词当成工单内容。"""
    for message in messages:
        role = message.get("role") if isinstance(message, dict) else getattr(message, "type", "")
        if role in ("user", "human"):
            content = message.get("content") if isinstance(message, dict) else getattr(message, "content", "")
            if isinstance(content, str):
                return content
    return ""


def _called_tools(messages) -> List[str]:
    called = []
    for message in messages:
        if isinstance(message, BaseMessage) and isinstance(message, AIMessage):
            for call in message.tool_calls or []:
                called.append(call["name"])
    return called


def intent_of(text: str) -> str:
    """粗粒度意图识别：只服务演示工单，不追求泛化。"""
    if "毕业" in text and "证明" in text:
        return "handoff_cert"
    if any(word in text for word in _HANDOFF_WORDS):
        return "handoff"
    if any(word in text for word in _IGNORE_WORDS) and not any(word in text for word in _REPAIR_WORDS):
        return "ignore"
    if any(word in text for word in _REPAIR_WORDS):
        return "repair"
    if any(word in text for word in _AWARD_WORDS):
        return "award"
    if "证明" in text:
        return "cert"
    if any(word in text for word in _COURSE_WORDS):
        return "course"
    return "award"


def _student_id(text: str) -> str:
    match = re.search(r"(20\d{8})", text)
    return match.group(1) if match else "2023010101"


def _ticket_id(text: str) -> str:
    match = re.search(r"(T-\d{3,6})", text)
    return match.group(1) if match else "T-0000"


def _building(text: str) -> str:
    match = re.search(r"(紫荆\s*\d+\s*号楼)", text)
    return match.group(1) if match else ""


def _room(text: str) -> str:
    match = re.search(r"号楼\s*(\d{2,4})", text)
    return match.group(1) if match else ""


def _course(text: str) -> str:
    for name in ("机器学习导论", "数据结构", "概率论与数理统计"):
        if name in text:
            return name
    return "机器学习导论"


def _copies(text: str) -> int:
    match = re.search(r"(\d+)\s*份", text)
    return int(match.group(1)) if match else 1


def _purpose(text: str) -> str:
    if "出国" in text or "签证" in text:
        return "出国交流签证"
    if "实习" in text or "入职" in text:
        return "实习入职"
    if "银行" in text or "贷款" in text:
        return "银行助学贷款"
    return "个人用途"


class OfflineRouter:
    """替代 ``llm_router``：返回与真模型同构的 ``TicketRouterSchema``。"""

    def invoke(self, messages) -> TicketRouterSchema:
        text = _ticket_text(messages)
        intent = intent_of(text)

        if intent in ("handoff", "handoff_cert"):
            classification = "handoff"
            reasoning = "涉及政策例外/争议/往届生核验，必须转人工"
        elif intent == "ignore":
            classification = "ignore"
            reasoning = "与学生事务无关的广告/通知，归档"
        elif intent == "repair":
            complete = bool(_building(text) and _room(text))
            classification = "direct_reply" if complete else "need_more_info"
            reasoning = "报修信息完整可派单" if complete else "报修缺楼栋/房号，需要学生补充"
        elif intent == "award":
            need_info = any(word in text for word in ("补材料", "待补", "缺", "还需要交什么"))
            classification = "need_more_info" if need_info else "direct_reply"
            reasoning = "申请存在缺件，需要补材料" if need_info else "材料齐全，可直接办理"
        elif intent == "cert":
            need_info = "用途" not in text and "出国" not in text and "实习" not in text and "银行" not in text
            classification = "need_more_info" if need_info else "direct_reply"
            reasoning = "证明缺用途，先问清" if need_info else "用途份数明确，可直接办理"
        else:
            classification = "direct_reply"
            reasoning = "常规咨询，信息足够直接答复"

        return TicketRouterSchema(reasoning=reasoning, classification=classification)


def _reply(intent: str, text: str) -> dict:
    """按意图组装回信参数；内容里带上业务要写的关键要素（便于演示验收）。"""
    ticket_id = _ticket_id(text)
    student_id = _student_id(text)

    if intent == "handoff_cert":
        content = (
            "已收到您的补办申请。往届生在读证明需要先由学院核验学籍档案，无法在线直接开具。\n"
            "下一步：请把毕业证书照片发到学生事务大厅邮箱，我们转档案室核验。\n"
            "时限：3 个工作日内答复核验结果。"
        )
        subject = "往届生在读证明补办：需线下核验"
    elif intent == "award":
        content = (
            "查到您的国家励志奖学金申请状态为「待补材料」，还缺：\n"
            "1. 2025-2026 学年成绩单（教务处盖章）\n"
            "2. 家庭经济困难认定表\n"
            "下一步：材料交到学生事务大厅 3 号窗口，或在线上办事大厅上传。\n"
            "时限：本通知发布起 5 个工作日内提交，逾期视为放弃本次申请。"
        )
        subject = "国家励志奖学金补材料清单"
    elif intent == "cert":
        content = (
            f"已为您提交 {_copies(text)} 份在读证明办理，用途：{_purpose(text)}。\n"
            "下一步：制证完成后可在自助打印终端领取，也可到学生事务大厅窗口领取。\n"
            "时限：1 个工作日内完成制证。"
        )
        subject = "在读证明办理已受理"
    elif intent == "repair":
        content = (
            f"已为 {_building(text) or '您的宿舍'} {_room(text) or ''} 提交报修单，后勤已派单。\n"
            "下一步：师傅会在 24 小时内电话联系确认上门时间，请宿舍留人。\n"
            "时限：24 小时内首次上门。"
        )
        subject = "宿舍报修已派单"
    else:
        course = _course(text)
        content = (
            f"{course}：3.0 学分，先修要求为数据结构与概率论，本学期余量 4/80。\n"
            "下一步：在教务系统选课页面直接选课，冲突会提示。\n"
            "时限：选课截止到本学期第 16 周。"
        )
        subject = f"{course} 选课信息"

    return {
        "ticket_id": ticket_id,
        "to": f"{student_id}@campus.example.edu",
        "subject": subject,
        "content": content,
    }


class OfflineAgent:
    """替代 ``llm_with_tools``：按意图与已调用工具决定下一步工具调用。"""

    def invoke(self, messages) -> AIMessage:
        text = _ticket_text(messages)
        intent = intent_of(text)
        called = _called_tools(messages)
        student_id = _student_id(text)

        def call(name: str, args: dict) -> AIMessage:
            return AIMessage(
                content="",
                tool_calls=[{"name": name, "args": args, "id": f"off_{uuid.uuid4().hex[:8]}"}],
            )

        if intent == "handoff_cert":
            if "send_reply_to_student" not in called:
                return call("send_reply_to_student", _reply(intent, text))
            return call("Done", {"done": True})

        if intent == "award":
            if "get_application_status" not in called:
                return call(
                    "get_application_status",
                    {"student_id": student_id, "application_id": "SA-2026-0091"},
                )
            if "send_reply_to_student" not in called:
                return call("send_reply_to_student", _reply(intent, text))
            return call("Done", {"done": True})

        if intent == "cert":
            if "get_student_profile" not in called:
                return call("get_student_profile", {"student_id": student_id})
            if "request_enrollment_certificate" not in called:
                return call(
                    "request_enrollment_certificate",
                    {
                        "student_id": student_id,
                        "purpose": _purpose(text),
                        "copies": _copies(text),
                        "delivery_method": "自助打印",
                    },
                )
            if "send_reply_to_student" not in called:
                return call("send_reply_to_student", _reply(intent, text))
            return call("Done", {"done": True})

        if intent == "repair":
            building = _building(text)
            room = _room(text)
            if "list_repair_slots" not in called and building:
                return call("list_repair_slots", {"building": building})
            if building and room and "create_repair_ticket" not in called:
                return call(
                    "create_repair_ticket",
                    {
                        "student_id": student_id,
                        "building": building,
                        "room": room,
                        "category": "水电维修",
                        "description": text[-120:],
                        "preferred_slot": "2026-12-18 14:00-16:00",
                    },
                )
            if "send_reply_to_student" not in called:
                return call("send_reply_to_student", _reply(intent, text))
            return call("Done", {"done": True})

        # course / 兜底
        if "query_course_catalog" not in called:
            return call("query_course_catalog", {"keyword": _course(text)})
        if "send_reply_to_student" not in called:
            return call("send_reply_to_student", _reply(intent, text))
        return call("Done", {"done": True})


def apply_feedback_to_profile(current_profile: str, messages) -> str:
    """把审批反馈追加成一条偏好，保持「只增改、不整体覆盖」的语义。"""
    feedback = ""
    for message in reversed(messages):
        content = message.get("content") if isinstance(message, dict) else getattr(message, "content", "")
        role = message.get("role") if isinstance(message, dict) else getattr(message, "type", "")
        if role in ("user", "human") and isinstance(content, str) and content.strip():
            feedback = " ".join(content.split())
            break

    if not feedback:
        return current_profile

    note = f"- [审批反馈] {feedback[:120]}"
    if note in current_profile:
        return current_profile
    return f"{current_profile.rstrip()}\n{note}"
