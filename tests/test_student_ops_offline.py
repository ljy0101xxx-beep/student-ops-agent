#!/usr/bin/env python
"""离线冒烟：不调用任何模型 API，用脚本化的假模型把最小闭环跑一遍。

覆盖的链路（一张工单）：
    分流(need_more_info) → 只读工具核实 → 起草回信 + 建报修单
    → 人工审批(edit 回信 / accept 报修) → 写回记忆 → Done

顺带验证：interrupt 恢复时节点重放，同一个 tool_call_id 只真正执行一次（不会发两封回信）。

用法：
    python tests/test_student_ops_offline.py
    pytest tests/test_student_ops_offline.py -q

注意：
- 只用占位 key 满足 ChatOpenAI 的构造校验，不会发起任何网络请求；
- 假模型只做「按轮次吐出预设 tool_calls」，不代表真实模型的决策质量。
"""

import os
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

# 占位 key：仅用于通过 ChatOpenAI 初始化校验，不写入仓库、不打印、不发请求
os.environ.setdefault("OPENAI_API_KEY", "sk-offline-placeholder")
os.environ.setdefault("STUDENT_OPS_MEMORY", "on")

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from email_assistant import student_ops_assistant as soa
from email_assistant.schemas import TicketRouterSchema, UserPreferences
from email_assistant.tools.default import student_tools

TICKET = {
    "ticket_id": "T-2026-0412",
    "channel": "web",
    "student_id": "2023010101",
    "student_name": "陈思远",
    "subject": "紫荆 3 号楼 402 漏水，顺便问奖学金材料",
    "body": "老师您好，宿舍水管一直漏水，不知道什么时候能有人来看。另外我 9 月申请的国家励志奖学金显示待补材料，还需要交什么？",
}

EDITED_REPLY = "维修师傅会在 12 月 18 日 14:00-16:00 上门，请宿舍留人；奖学金还需补交成绩单与困难认定表。"


class StubRouter:
    """替代 llm_router：按正文关键词做确定性分流。"""

    def invoke(self, messages):
        text = messages[-1]["content"]
        if "漏水" in text or "报修" in text:
            return TicketRouterSchema(
                reasoning="报修信息不完整（没有明确故障细节与可上门时段），同时夹杂材料问题",
                classification="need_more_info",
            )
        return TicketRouterSchema(reasoning="常规咨询，可直接答复", classification="direct_reply")


class StubAgent:
    """替代 llm_with_tools：按轮次吐出预设的 tool_calls。

    第 2 轮故意一次给两个写操作，用来验证「审批 A → 审批 B 时节点重放，A 不会执行两次」。
    """

    def __init__(self):
        self.turn = 0

    def invoke(self, messages):
        self.turn += 1
        if self.turn == 1:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "get_application_status",
                        "args": {"student_id": "2023010101", "application_id": "SA-2026-0091"},
                        "id": "tc_read_1",
                    }
                ],
            )
        if self.turn == 2:
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "send_reply_to_student",
                        "args": {
                            "ticket_id": TICKET["ticket_id"],
                            "to": "chen@example.edu",
                            "subject": "补材料与报修安排",
                            "content": "初稿：请补交成绩单；报修已收到。",
                        },
                        "id": "tc_write_reply",
                    },
                    {
                        "name": "create_repair_ticket",
                        "args": {
                            "student_id": "2023010101",
                            "building": "紫荆 3 号楼",
                            "room": "402",
                            "category": "水管漏水",
                            "description": "洗漱池下方水管持续渗水",
                            "preferred_slot": "2026-12-18 14:00-16:00",
                        },
                        "id": "tc_write_repair",
                    },
                ],
            )
        return AIMessage(
            content="",
            tool_calls=[{"name": "Done", "args": {"done": True}, "id": "tc_done"}],
        )


class StubStructuredMemory:
    """替代 init_chat_model(...).with_structured_output(UserPreferences)。"""

    def __init__(self, counter=None):
        self.counter = counter if counter is not None else {"calls": 0}

    def invoke(self, messages):
        self.counter["calls"] += 1
        return UserPreferences(
            chain_of_thought="离线冒烟：审批人编辑了回信，记一条起草偏好",
            user_preferences="# 起草偏好（离线冒烟写入）\n- 报修类回复必须先给上门时段，并提醒宿舍留人",
        )


class StubMemoryModel:
    def __init__(self, counter):
        self.counter = counter

    def with_structured_output(self, schema):
        return StubStructuredMemory(self.counter)


def _resume(graph, config, response):
    """把审批结果送回图里：interrupt() 返回的是 resume 值本身，节点取 [0]。"""
    return graph.invoke(Command(resume=[response]), config)


def run_scenario():
    """跑完一条工单，返回观测到的关键事实。"""
    # 用假模型替换模块级的三处 LLM 入口（不改业务代码）
    memory_calls = {"calls": 0}
    soa.llm_router = StubRouter()
    soa.llm_with_tools = StubAgent()
    soa.init_chat_model = lambda *args, **kwargs: StubMemoryModel(memory_calls)

    store = InMemoryStore()
    checkpointer = InMemorySaver()
    graph = soa.overall_workflow.compile(checkpointer=checkpointer, store=store)

    config = {"configurable": {"thread_id": "thread-offline-1"}}
    before = student_tools.mock_db_snapshot()

    # 1) 分流 + 起草（第一个 interrupt 在这里挂起）
    first = graph.invoke({"ticket_input": TICKET, "user_id": "teacher_li"}, config)
    interrupts = first.get("__interrupt__") or ()
    assert interrupts, "预期在写操作处挂起等审批"
    print(f"[1] 分流={first.get('classification_decision')}，挂起审批 {len(interrupts)} 个")

    # 2) 审批人改稿后同意（edit）
    second = _resume(
        graph,
        config,
        {
            "type": "edit",
            "args": {
                "args": {
                    "ticket_id": TICKET["ticket_id"],
                    "to": "chen@example.edu",
                    "subject": "补材料与报修安排",
                    "content": EDITED_REPLY,
                }
            },
        },
    )
    interrupts = second.get("__interrupt__") or ()
    assert interrupts, "第二笔写操作（报修单）应再次挂起审批"
    print(f"[2] edit 后继续，遇到第 {len(interrupts)} 个审批点（报修单）")

    # 3) 审批人直接同意（accept）；恢复时节点会从头重放，第一封回信不能重发
    final = _resume(graph, config, {"type": "accept", "args": {}})
    assert not (final.get("__interrupt__") or ()), "两步审批后应正常结束"
    print("[3] accept 后工单结束")

    after = student_tools.mock_db_snapshot()

    ledger = store.get(("student_ops", "teacher_li", "tool_ledger"), "tc_write_reply")
    reply_profile = store.get(("student_ops", "teacher_li", "draft_preferences"), "profile")
    other_profile = store.get(("student_ops", "teacher_wang", "draft_preferences"), "profile")
    memory_ledger = store.get(("student_ops", "teacher_li", "memory_ledger"), "tc_write_reply:edit")

    return {
        "classification": first.get("classification_decision"),
        "before": before,
        "after": after,
        "outbox": list(student_tools._OUTBOX),
        "repair_tickets": dict(student_tools._REPAIR_TICKETS),
        "ledger_hit": ledger is not None,
        "memory_updates": memory_calls["calls"],
        "memory_ledger_hit": memory_ledger is not None,
        "reply_profile": reply_profile.value["profile"] if reply_profile else None,
        "other_profile": other_profile.value["profile"] if other_profile else None,
        "tool_messages": [
            m.content if isinstance(m.content, str) else m.content
            for m in final["messages"]
            if getattr(m, "type", "") == "tool"
        ],
    }


def test_minimal_closed_loop():
    obs = run_scenario()

    # 分流落在「需补材料」
    assert obs["classification"] == "need_more_info"

    # 两个写操作各只生效一次（重放没有造成重复发信）
    assert obs["after"]["outbox"] - obs["before"]["outbox"] == 1
    assert obs["after"]["repair_tickets"] - obs["before"]["repair_tickets"] == 1

    # edit 生效：发出去的是审批人改过的正文
    assert obs["outbox"][-1]["content"] == EDITED_REPLY
    assert obs["outbox"][-1]["ticket_id"] == TICKET["ticket_id"]

    # 幂等账本留下了这一笔
    assert obs["ledger_hit"]

    # 审批反馈写回该老师的记忆，且没有串到别的老师
    assert "报修类回复必须先给上门时段" in (obs["reply_profile"] or "")
    assert obs["other_profile"] is None

    # 记忆更新也幂等：整个流程里第二个审批点恢复会重放节点，
    # 但同一条 edit 反馈只应触发一次记忆更新（否则 calls == 2、偏好被重复改写）
    assert obs["memory_updates"] == 1
    assert obs["memory_ledger_hit"]


if __name__ == "__main__":
    observations = run_scenario()
    print("\n--- 观测结果 ---")
    print(f"分流结果       : {observations['classification']}")
    print(f"副作用条数变化 : outbox {observations['before']['outbox']}→{observations['after']['outbox']}，"
          f"报修单 {observations['before']['repair_tickets']}→{observations['after']['repair_tickets']}")
    print(f"实际发出的正文 : {observations['outbox'][-1]['content']}")
    print(f"回信幂等账本   : {'已记录' if observations['ledger_hit'] else '缺失'}")
    print(f"记忆更新次数   : {observations['memory_updates']}（重放不重复更新）"
          f"，memory_ledger {'已记录' if observations['memory_ledger_hit'] else '缺失'}")
    print(f"teacher_li 记忆: {(observations['reply_profile'] or '').splitlines()[-1] or '空'}")
    print(f"teacher_wang 记忆: {observations['other_profile'] if observations['other_profile'] else '无（未串号）'}")
    print("\n工具消息：")
    for message in observations["tool_messages"]:
        print(f"  - {message}")
    print("\nSMOKE OK")
