from typing import Dict, List, Optional
from langchain_core.tools import BaseTool

# 业务工具集：email = 上游示例（教学基线），student = 学生事务工单（本项目主业务）
TOOLSETS = ("email", "student")


def _email_tools() -> Dict[str, BaseTool]:
    from email_assistant.tools.default.email_tools import write_email, Done, Question
    from email_assistant.tools.default.calendar_tools import schedule_meeting, check_calendar_availability

    return {
        "write_email": write_email,
        "Done": Done,
        "Question": Question,
        "schedule_meeting": schedule_meeting,
        "check_calendar_availability": check_calendar_availability,
    }


def _student_tools() -> Dict[str, BaseTool]:
    """学生事务工单工具集：4 个只读 + 4 个有副作用 + 2 个流程控制。"""
    from email_assistant.tools.default.student_tools import (
        Done,
        Question,
        create_repair_ticket,
        get_application_status,
        get_student_profile,
        list_repair_slots,
        query_course_catalog,
        request_enrollment_certificate,
        send_reply_to_student,
        submit_scholarship_application,
    )

    return {
        "get_student_profile": get_student_profile,
        "get_application_status": get_application_status,
        "query_course_catalog": query_course_catalog,
        "list_repair_slots": list_repair_slots,
        "submit_scholarship_application": submit_scholarship_application,
        "request_enrollment_certificate": request_enrollment_certificate,
        "create_repair_ticket": create_repair_ticket,
        "send_reply_to_student": send_reply_to_student,
        "Question": Question,
        "Done": Done,
    }


def get_tools(tool_names: Optional[List[str]] = None, toolset: str = "email") -> List[BaseTool]:
    """Get specified tools or all tools if tool_names is None.

    Args:
        tool_names: Optional list of tool names to include. If None, returns all tools.
        toolset: Which tool set to use, either "email" (upstream example) or "student"
            (student-affairs tickets).

    Returns:
        List of tool objects
    """
    if toolset not in TOOLSETS:
        raise ValueError(f"Unknown toolset: {toolset}, expected one of {TOOLSETS}")

    all_tools = _student_tools() if toolset == "student" else _email_tools()

    if tool_names is None:
        return list(all_tools.values())

    return [all_tools[name] for name in tool_names if name in all_tools]

def get_tools_by_name(tools: Optional[List[BaseTool]] = None) -> Dict[str, BaseTool]:
    """Get a dictionary of tools mapped by name."""
    if tools is None:
        tools = get_tools()

    return {tool.name: tool for tool in tools}
