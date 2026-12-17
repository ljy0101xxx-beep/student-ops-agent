from typing import List, Any
import json

def format_email_markdown(subject, author, to, email_thread, email_id=None):
    """Format email details into a nicely formatted markdown string for display
    
    Args:
        subject: Email subject
        author: Email sender
        to: Email recipient
        email_thread: Email content
        email_id: Optional email ID
    """
    id_section = f"\n**ID**: {email_id}" if email_id else ""
    
    return f"""

**Subject**: {subject}
**From**: {author}
**To**: {to}{id_section}

{email_thread}

---
"""

def format_for_display(tool_call):
    """Format content for display in Agent Inbox
    
    Args:
        tool_call: The tool call to format
    """
    # Initialize empty display
    display = ""
    
    # Add tool call information
    if tool_call["name"] == "write_email":
        display += f"""# Email Draft

**To**: {tool_call["args"].get("to")}
**Subject**: {tool_call["args"].get("subject")}

{tool_call["args"].get("content")}
"""
    elif tool_call["name"] == "schedule_meeting":
        display += f"""# Calendar Invite

**Meeting**: {tool_call["args"].get("subject")}
**Attendees**: {', '.join(tool_call["args"].get("attendees"))}
**Duration**: {tool_call["args"].get("duration_minutes")} minutes
**Day**: {tool_call["args"].get("preferred_day")}
"""
    elif tool_call["name"] == "Question":
        # Special formatting for questions to make them clear
        display += f"""# Question for User

{tool_call["args"].get("content")}
"""
    else:
        # Generic format for other tools
        display += f"""# Tool Call: {tool_call["name"]}

Arguments:"""
        
        # Check if args is a dictionary or string
        if isinstance(tool_call["args"], dict):
            display += f"\n{json.dumps(tool_call['args'], indent=2)}\n"
        else:
            display += f"\n{tool_call['args']}\n"
    return display

def parse_email(email_input: dict) -> dict:
    """Parse an email input dictionary.

    Args:
        email_input (dict): Dictionary containing email fields:
            - author: Sender's name and email
            - to: Recipient's name and email
            - subject: Email subject line
            - email_thread: Full email content

    Returns:
        tuple[str, str, str, str]: Tuple containing:
            - author: Sender's name and email
            - to: Recipient's name and email
            - subject: Email subject line
            - email_thread: Full email content
    """
    return (
        email_input["author"],
        email_input["to"],
        email_input["subject"],
        email_input["email_thread"],
    )

def extract_message_content(message) -> str:
    """Extract content from different message types as clean string.
    
    Args:
        message: A message object (HumanMessage, AIMessage, ToolMessage)
        
    Returns:
        str: Extracted content as clean string
    """
    content = message.content
    
    # Check for recursion marker in string
    if isinstance(content, str) and '<Recursion on AIMessage with id=' in content:
        return "[Recursive content]"
    
    # Handle string content
    if isinstance(content, str):
        return content
        
    # Handle list content (AIMessage format)
    elif isinstance(content, list):
        text_parts = []
        for item in content:
            if isinstance(item, dict) and 'text' in item:
                text_parts.append(item['text'])
        return "\n".join(text_parts)
    
    # Don't try to handle recursion to avoid infinite loops
    # Just return string representation instead
    return str(content)

def format_few_shot_examples(examples):
    """Format examples into a readable string representation.

    Args:
        examples (List[Item]): List of example items from the vector store, where each item
            contains a value string with the format:
            'Email: {...} Original routing: {...} Correct routing: {...}'

    Returns:
        str: A formatted string containing all examples, with each example formatted as:
            Example:
            Email: {email_details}
            Original Classification: {original_routing}
            Correct Classification: {correct_routing}
            ---
    """
    formatted = []
    for example in examples:
        # Parse the example value string into components
        email_part = example.value.split('Original routing:')[0].strip()
        original_routing = example.value.split('Original routing:')[1].split('Correct routing:')[0].strip()
        correct_routing = example.value.split('Correct routing:')[1].strip()
        
        # Format into clean string
        formatted_example = f"""Example:
Email: {email_part}
Original Classification: {original_routing}
Correct Classification: {correct_routing}
---"""
        formatted.append(formatted_example)
    
    return "\n".join(formatted)

def extract_tool_calls(messages: List[Any]) -> List[str]:
    """Extract tool call names from messages, safely handling messages without tool_calls."""
    tool_call_names = []
    for message in messages:
        # Check if message is a dict and has tool_calls
        if isinstance(message, dict) and message.get("tool_calls"):
            tool_call_names.extend([call["name"].lower() for call in message["tool_calls"]])
        # Check if message is an object with tool_calls attribute
        elif hasattr(message, "tool_calls") and message.tool_calls:
            tool_call_names.extend([call["name"].lower() for call in message.tool_calls])
    
    return tool_call_names

def format_messages_string(messages: List[Any]) -> str:
    """Format messages into a single string for analysis."""
    return '\n'.join(message.pretty_repr() for message in messages)

def show_graph(graph, xray=False):
    """Display a LangGraph mermaid diagram with fallback rendering.
    
    Handles timeout errors from mermaid.ink by falling back to pyppeteer.
    
    Args:
        graph: The LangGraph object that has a get_graph() method
    """
    from IPython.display import Image
    try:
        # Try the default renderer first
        return Image(graph.get_graph(xray=xray).draw_mermaid_png())
    except Exception as e:
        # Fall back to pyppeteer if the default renderer fails
        import nest_asyncio
        nest_asyncio.apply()
        from langchain_core.runnables.graph import MermaidDrawMethod
        return Image(graph.get_graph().draw_mermaid_png(draw_method=MermaidDrawMethod.PYPPETEER))


# ---------------------------------------------------------------- 学生事务工单

def parse_ticket(ticket_input: dict) -> tuple[str, str, str, str]:
    """Parse a student-affairs ticket into (student_id, student_name, subject, body)."""
    return (
        ticket_input["student_id"],
        ticket_input["student_name"],
        ticket_input["subject"],
        ticket_input["body"],
    )

def format_ticket_markdown(ticket_input: dict) -> str:
    """Format ticket details into markdown for approval UI / interrupt description."""
    return f"""

**工单号**: {ticket_input.get("ticket_id", "-")}
**渠道**: {ticket_input.get("channel", "-")}
**学生**: {ticket_input.get("student_name", "-")}（学号 {ticket_input.get("student_id", "-")}）
**标题**: {ticket_input.get("subject", "-")}

{ticket_input.get("body", "")}

---
"""

def format_ticket_for_display(tool_call: dict) -> str:
    """Format a pending tool call for the human reviewer (approval UI).

    Args:
        tool_call: The tool call that is waiting for approval
    """
    name = tool_call["name"]
    args = tool_call["args"] or {}

    if name == "send_reply_to_student":
        return f"""# 待发回信（待教务老师审批）

**To**: {args.get("to")}
**工单**: {args.get("ticket_id")}
**Subject**: {args.get("subject")}

{args.get("content")}
"""
    elif name == "submit_scholarship_application":
        return f"""# 奖学金申请（待审批提交）

**学生**: {args.get("student_id")}
**项目**: {args.get("scholarship_code")}
**附件**: {", ".join(args.get("attachment_ids") or []) or "无"}

**申请说明**:
{args.get("statement")}
"""
    elif name == "request_enrollment_certificate":
        return f"""# 在读证明办理（待审批提交）

**学生**: {args.get("student_id")}
**用途**: {args.get("purpose")}
**份数**: {args.get("copies")}
**领取方式**: {args.get("delivery_method")}
"""
    elif name == "create_repair_ticket":
        return f"""# 宿舍报修单（待审批派单）

**学生**: {args.get("student_id")}
**地点**: {args.get("building")} {args.get("room")}
**类别**: {args.get("category")}
**上门时段**: {args.get("preferred_slot") or "未指定"}

**故障描述**:
{args.get("description")}
"""
    elif name == "Question":
        return f"""# 需要教务老师补充信息

{args.get("content")}
"""
    else:
        return f"# Tool Call: {name}\n\nArguments:\n{json.dumps(args, ensure_ascii=False, indent=2)}\n"