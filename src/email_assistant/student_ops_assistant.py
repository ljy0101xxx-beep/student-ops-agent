"""学生事务工单 Agent：分类分流 → 起草/填表 → 教务老师审批 → 执行 → 审批结果回写记忆。

骨架来自 ``src/email_assistant/email_assistant_hitl_memory.py``，只改四件事：

1. 业务域：邮件 → 学生事务工单，工具换成 ``tools/default/student_tools.py``；
2. 记忆命名空间带上 ``user_id``（教务老师账号），避免多个老师共用一份偏好导致串号；
3. 所有有副作用工具必须先 ``interrupt`` 审批，并经 ``tools/idempotency.py`` 按
   ``tool_call_id`` 幂等，防止 interrupt 恢复重放时重复提交；
4. 记忆可开关（``STUDENT_OPS_MEMORY=off``），用于评测里做「开记忆 / 关记忆」对照。

四条关键边对应关系：
- 分类分流：``triage_router``（direct_reply / need_more_info / handoff / ignore）
- 工具调用：``llm_call`` + ``interrupt_handler``（只读直连、写操作必审）
- 人工审批：``interrupt`` / ``Command(resume=...)`` 的 accept / edit / ignore / response 四态
- 跨会话记忆：``get_memory`` / ``update_memory`` + LangGraph Store
"""

import os
from datetime import datetime
from typing import Literal

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model
from langgraph.graph import END, START, StateGraph
from langgraph.store.base import BaseStore
from langgraph.types import Command, interrupt

from email_assistant.prompts import (
    MEMORY_UPDATE_INSTRUCTIONS,
    MEMORY_UPDATE_INSTRUCTIONS_REINFORCEMENT,
    default_student_background,
    default_student_draft_preferences,
    default_student_triage_instructions,
    student_agent_system_prompt,
    student_triage_system_prompt,
    student_triage_user_prompt,
)
from email_assistant.schemas import TicketInput, TicketRouterSchema, TicketState, UserPreferences
from email_assistant.tools import get_tools, get_tools_by_name
from email_assistant.tools.default.prompt_templates import STUDENT_OPS_TOOLS_PROMPT
from email_assistant.tools.default.student_tools import SIDE_EFFECT_TOOL_NAMES
from email_assistant.tools.idempotency import ToolCallLedger, execute_tool_call
from email_assistant.utils import format_ticket_for_display, format_ticket_markdown, parse_ticket

load_dotenv(".env")

MODEL = os.getenv("STUDENT_OPS_MODEL", "openai:gpt-4.1")

# 记忆开关：评测里用它做「开记忆 / 关记忆」对照，关掉时一律读默认值、且不写回
MEMORY_ENABLED = os.getenv("STUDENT_OPS_MEMORY", "on").strip().lower() not in {
    "off",
    "false",
    "0",
    "no",
}

# 记忆槽位：同一个老师的分流偏好 / 起草偏好 / 工具执行账本分开存
TRIAGE_SLOT = "triage_preferences"
DRAFT_SLOT = "draft_preferences"
LEDGER_SLOT = "tool_ledger"
MEMORY_LEDGER_SLOT = "memory_ledger"

# 需要人工审批的工具：所有有副作用工具 + 需要人工回答的 Question
HITL_TOOL_NAMES = SIDE_EFFECT_TOOL_NAMES | {"Question"}

# Get tools（只读 4 个 + 有副作用 4 个 + Question / Done）
tools = get_tools(
    [
        "get_student_profile",
        "get_application_status",
        "query_course_catalog",
        "list_repair_slots",
        "submit_scholarship_application",
        "request_enrollment_certificate",
        "create_repair_ticket",
        "send_reply_to_student",
        "Question",
        "Done",
    ],
    toolset="student",
)
tools_by_name = get_tools_by_name(tools)

OFFLINE_MODE = MODEL.strip().lower() == "offline"

if OFFLINE_MODE:
    # 零 key 演示：确定性假模型（关键词分流 + 按已调用工具决定下一步），不发起任何网络请求
    from email_assistant.offline_model import OfflineAgent, OfflineRouter

    llm_router = OfflineRouter()
    llm_with_tools = OfflineAgent()
else:
    # Initialize the LLM for use with router / structured output
    llm = init_chat_model(MODEL, temperature=0.0)
    llm_router = llm.with_structured_output(TicketRouterSchema)

    # Initialize the LLM, enforcing tool use (of any available tools) for agent
    llm = init_chat_model(MODEL, temperature=0.0)
    llm_with_tools = llm.bind_tools(tools, tool_choice="required")


def memory_namespace(user_id: str, slot: str) -> tuple:
    """记忆 / 账本的命名空间：``("student_ops", user_id, slot)``。

    上游示例用的是 ``("email_assistant", "triage_preferences")``，所有用户共用一份记忆；
    这里把教务老师账号作为第二层，保证换人不会读到别人的偏好。
    """
    return ("student_ops", user_id, slot)


def get_memory(store: BaseStore, namespace: tuple, default_content: str) -> str:
    """读取记忆；不存在时用默认内容初始化并写回。记忆关闭时直接返回默认内容。"""
    if not MEMORY_ENABLED:
        return default_content

    item = store.get(namespace, "profile")
    if item:
        return item.value["profile"]

    store.put(namespace, "profile", {"profile": default_content})
    return default_content


def update_memory(
    store: BaseStore, namespace: tuple, messages: list, source_id: str
) -> None:
    """把审批反馈增量写回记忆（只增改相关条目，不整体覆盖）。

    两个防重 / 容错点：

    - 幂等：``source_id`` 是这次反馈的来源标识（``tool_call_id:动作`` 或 ``triage:工单号:动作``）。
      interrupt 恢复时节点会从头重放，同一反馈会再走一遍这里；靠 ``memory_ledger`` 记一笔，
      已经写过就直接返回，避免偏好被重复改写、也避免多一次模型调用。
    - 容错：记忆更新是「模型返回结构化结果」的边界调用，弱模型偶尔会回一段 schema 或空对象，
      解析失败时重试一次，仍失败就保留原 profile —— 不能因为记忆没写成而让整张工单失败。
    """
    if not MEMORY_ENABLED:
        return

    ledger_namespace = namespace[:2] + (MEMORY_LEDGER_SLOT,)
    if store.get(ledger_namespace, source_id):
        return

    item = store.get(namespace, "profile")
    current_profile = item.value["profile"] if item else ""

    if OFFLINE_MODE:
        # 离线演示：不走模型，把审批反馈按固定格式追加成一条偏好
        from email_assistant.offline_model import apply_feedback_to_profile

        store.put(
            namespace,
            "profile",
            {"profile": apply_feedback_to_profile(current_profile, messages)},
        )
        store.put(ledger_namespace, source_id, {"source": source_id})
        return

    memory_llm = init_chat_model(MODEL, temperature=0.0).with_structured_output(UserPreferences)
    prompt = [
        {
            "role": "system",
            "content": MEMORY_UPDATE_INSTRUCTIONS.format(
                current_profile=current_profile, namespace=".".join(namespace)
            ),
        },
    ] + messages

    for attempt in range(2):
        try:
            result = memory_llm.invoke(prompt)
            store.put(namespace, "profile", {"profile": result.user_preferences})
            store.put(ledger_namespace, source_id, {"source": source_id})
            return
        except Exception as exc:  # noqa: BLE001 - 外部模型输出不可控
            if attempt == 1:
                print(f"⚠️ 记忆更新失败，保留原 profile（{type(exc).__name__}）")


# Nodes
def triage_router(
    state: TicketState, store: BaseStore
) -> Command[Literal["triage_interrupt_handler", "response_agent", "__end__"]]:
    """判断工单走哪条分支：直接答复 / 需补材料 / 转人工 / 忽略。

    Args:
        state: 单向工单状态（ticket_input + user_id）
        store: 记忆存储，用于读取该教务老师的分流偏好
    """
    ticket = state["ticket_input"]
    user_id = state["user_id"]

    student_id, student_name, subject, body = parse_ticket(ticket)
    ticket_markdown = format_ticket_markdown(ticket)

    triage_instructions = get_memory(
        store,
        memory_namespace(user_id, TRIAGE_SLOT),
        default_student_triage_instructions,
    )

    system_prompt = student_triage_system_prompt.format(
        background=default_student_background,
        triage_instructions=triage_instructions,
    )
    user_prompt = student_triage_user_prompt.format(
        ticket_id=ticket.get("ticket_id", "-"),
        channel=ticket.get("channel", "-"),
        student_name=student_name,
        student_id=student_id,
        subject=subject,
        body=body,
    )

    result = llm_router.invoke(
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
    )

    classification = result.classification
    print(f"🧭 分流：{classification}（工单 {ticket.get('ticket_id', '-')}）")

    instruction = ""
    if classification == "direct_reply":
        goto = "response_agent"
        instruction = "分流为「可直接答复」：先核实事实，再起草答复或办理，最后发给学生"
    elif classification == "need_more_info":
        goto = "response_agent"
        instruction = "分流为「需补材料」：起草补材料清单，逐条说明缺什么、去哪交、何时截止"
    elif classification == "handoff":
        goto = "triage_interrupt_handler"
    elif classification == "ignore":
        goto = END
    else:
        raise ValueError(f"Invalid classification: {classification}")

    update = {"classification_decision": classification}
    if instruction:
        update["messages"] = [
            {"role": "user", "content": f"{instruction}：\n{ticket_markdown}"}
        ]

    return Command(goto=goto, update=update)


def triage_interrupt_handler(
    state: TicketState, store: BaseStore
) -> Command[Literal["response_agent", "__end__"]]:
    """转人工：把工单交给教务老师，由老师决定继续起草还是驳回。"""
    user_id = state["user_id"]
    ticket_markdown = format_ticket_markdown(state["ticket_input"])
    ticket_id = state["ticket_input"].get("ticket_id", "unknown")

    messages = [{"role": "user", "content": f"需要处理的工单：\n{ticket_markdown}"}]

    request = {
        "action_request": {
            "action": f"Student Ops: {state['classification_decision']}",
            "args": {},
        },
        "config": {
            "allow_ignore": True,
            "allow_respond": True,
            "allow_edit": False,
            "allow_accept": False,
        },
        "description": "分流器判断为「转人工」，请教务老师确认处理口径。\n" + ticket_markdown,
    }

    response = interrupt([request])[0]

    if response["type"] == "response":
        user_input = response["args"]
        messages.append(
            {"role": "user", "content": f"教务老师要求按这个口径处理：{user_input}"}
        )
        update_memory(
            store,
            memory_namespace(user_id, TRIAGE_SLOT),
            messages
            + [
                {
                    "role": "user",
                    "content": "教务老师把这张工单转人工后仍指示继续处理，请更新分流偏好，"
                    "记录这类工单可以由助理起草。" + MEMORY_UPDATE_INSTRUCTIONS_REINFORCEMENT,
                }
            ],
            f"triage:{ticket_id}:response",
        )
        goto = "response_agent"

    elif response["type"] == "ignore":
        update_memory(
            store,
            memory_namespace(user_id, TRIAGE_SLOT),
            messages
            + [
                {
                    "role": "user",
                    "content": "教务老师确认这类工单不应由助理处理，请更新分流偏好，"
                    "之后同类工单直接转人工。" + MEMORY_UPDATE_INSTRUCTIONS_REINFORCEMENT,
                }
            ],
            f"triage:{ticket_id}:ignore",
        )
        goto = END

    else:
        raise ValueError(f"Invalid response: {response}")

    return Command(goto=goto, update={"messages": messages})


def llm_call(state: TicketState, store: BaseStore):
    """LLM 决定下一步调用哪个工具。"""
    user_id = state["user_id"]

    draft_preferences = get_memory(
        store,
        memory_namespace(user_id, DRAFT_SLOT),
        default_student_draft_preferences,
    )

    return {
        "messages": [
            llm_with_tools.invoke(
                [
                    {
                        "role": "system",
                        "content": student_agent_system_prompt.format(
                            tools_prompt=STUDENT_OPS_TOOLS_PROMPT,
                            background=default_student_background,
                            draft_preferences=draft_preferences,
                            today=datetime.now().strftime("%Y-%m-%d"),
                        ),
                    }
                ]
                + state["messages"]
            )
        ]
    }


def interrupt_handler(
    state: TicketState, store: BaseStore
) -> Command[Literal["llm_call", "__end__"]]:
    """逐个处理 tool_calls：只读工具直接执行，有副作用工具先审批再执行。"""
    user_id = state["user_id"]
    ticket_markdown = format_ticket_markdown(state["ticket_input"])

    # 幂等账本：同一个 tool_call_id 只执行一次（interrupt 恢复会重放整个节点）
    ledger = ToolCallLedger(store, memory_namespace(user_id, LEDGER_SLOT))

    result = []
    goto = "llm_call"

    for tool_call in state["messages"][-1].tool_calls:
        name = tool_call["name"]
        tool = tools_by_name[name]

        # 只读工具 / Done：不需要审批，直接执行
        if name not in HITL_TOOL_NAMES:
            observation = execute_tool_call(tool, tool_call, ledger)
            result.append({"role": "tool", "content": observation, "tool_call_id": tool_call["id"]})
            continue

        # 审批 UI 的可见动作：写操作可接受/可编辑，Question 只能回答或忽略
        if name in SIDE_EFFECT_TOOL_NAMES:
            config = {
                "allow_ignore": True,
                "allow_respond": True,
                "allow_edit": True,
                "allow_accept": True,
            }
        else:
            config = {
                "allow_ignore": True,
                "allow_respond": True,
                "allow_edit": False,
                "allow_accept": False,
            }

        request = {
            "action_request": {"action": name, "args": tool_call["args"]},
            "config": config,
            "description": ticket_markdown + format_ticket_for_display(tool_call),
        }

        response = interrupt([request])[0]

        if response["type"] == "accept":
            observation = execute_tool_call(tool, tool_call, ledger)
            result.append(
                {"role": "tool", "content": observation, "tool_call_id": tool_call["id"]}
            )

        elif response["type"] == "edit":
            edited_args = response["args"]["args"]
            current_id = tool_call["id"]

            observation = execute_tool_call(
                tool, {"name": name, "args": edited_args, "id": current_id}, ledger
            )

            # 把审批人改过的参数写回 AI message，保证后续轮次看到的是审批后的版本
            ai_message = state["messages"][-1]
            updated_tool_calls = [
                tc for tc in ai_message.tool_calls if tc["id"] != current_id
            ] + [{"type": "tool_call", "name": name, "args": edited_args, "id": current_id}]
            result.append(ai_message.model_copy(update={"tool_calls": updated_tool_calls}))
            result.append({"role": "tool", "content": observation, "tool_call_id": current_id})

            if name in SIDE_EFFECT_TOOL_NAMES:
                update_memory(
                    store,
                    memory_namespace(user_id, DRAFT_SLOT),
                    [
                        {
                            "role": "user",
                            "content": f"教务老师修改了 {name} 的填写内容。"
                            f"助理原始参数：{tool_call['args']}；审批后参数：{edited_args}。"
                            f"请按上面的规则更新起草偏好。{MEMORY_UPDATE_INSTRUCTIONS_REINFORCEMENT}",
                        }
                    ],
                    f"{current_id}:edit",
                )

        elif response["type"] == "ignore":
            result.append(
                {
                    "role": "tool",
                    "content": f"教务老师驳回了 {name}，该动作不执行，工单到此结束。",
                    "tool_call_id": tool_call["id"],
                }
            )
            goto = END
            update_memory(
                store,
                memory_namespace(user_id, TRIAGE_SLOT),
                state["messages"]
                + result
                + [
                    {
                        "role": "user",
                        "content": f"教务老师驳回了 {name}。请更新分流偏好，"
                        f"让这类工单以后不要再走自动处理。{MEMORY_UPDATE_INSTRUCTIONS_REINFORCEMENT}",
                    }
                ],
                f"{tool_call['id']}:ignore",
            )

        elif response["type"] == "response":
            feedback = response["args"]
            result.append(
                {
                    "role": "tool",
                    "content": f"教务老师给了修改意见，请按意见重写，不要直接提交：{feedback}",
                    "tool_call_id": tool_call["id"],
                }
            )
            if name in SIDE_EFFECT_TOOL_NAMES:
                update_memory(
                    store,
                    memory_namespace(user_id, DRAFT_SLOT),
                    state["messages"]
                    + result
                    + [
                        {
                            "role": "user",
                            "content": f"教务老师的意见：{feedback}。"
                            f"请按上面的规则更新起草偏好。{MEMORY_UPDATE_INSTRUCTIONS_REINFORCEMENT}",
                        }
                    ],
                    f"{tool_call['id']}:response",
                )

        else:
            raise ValueError(f"Invalid response: {response}")

    return Command(goto=goto, update={"messages": result})


# Conditional edge function
def should_continue(state: TicketState) -> Literal["interrupt_handler", "__end__"]:
    """Route to tool handler, or end if Done tool called"""
    messages = state["messages"]
    last_message = messages[-1]
    if last_message.tool_calls:
        for tool_call in last_message.tool_calls:
            if tool_call["name"] == "Done":
                return END
            else:
                return "interrupt_handler"


# Build workflow
agent_builder = StateGraph(TicketState)

# Add nodes - with store parameter
agent_builder.add_node("llm_call", llm_call)
agent_builder.add_node("interrupt_handler", interrupt_handler)

# Add edges
agent_builder.add_edge(START, "llm_call")
agent_builder.add_conditional_edges(
    "llm_call",
    should_continue,
    {
        "interrupt_handler": "interrupt_handler",
        END: END,
    },
)

# Compile the agent
response_agent = agent_builder.compile()

# Build overall workflow with store and checkpointer
overall_workflow = (
    StateGraph(TicketState, input=TicketInput)
    .add_node(triage_router)
    .add_node(triage_interrupt_handler)
    .add_node("response_agent", response_agent)
    .add_edge(START, "triage_router")
)

student_ops_assistant = overall_workflow.compile()
