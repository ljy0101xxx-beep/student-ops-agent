"""审批页面（demo）：本地起服务，打开就能点，默认零 API key。

启动：
    python -m email_assistant.web.server      # http://127.0.0.1:8000

默认用离线假模型（``STUDENT_OPS_MODEL=offline``）驱动，可用环境变量切真模型：
    STUDENT_OPS_MODEL=openai:deepseek-chat OPENAI_API_KEY=... OPENAI_BASE_URL=... \
        python -m email_assistant.web.server

页面能力：工单列表 → 详情（AI 草稿 + 本次要执行的有副作用动作）→ accept / edit / ignore / response
四种审批操作 → 状态推进（含转人工分支）→ 记忆写入效果。
"""

import os

# 必须在导入图之前确定运行模式：默认离线，零 key 可用
os.environ.setdefault("STUDENT_OPS_MODEL", "offline")
os.environ.setdefault("STUDENT_OPS_MEMORY", "on")
os.environ.setdefault("LANGSMITH_TRACING", "false")

from pathlib import Path
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

import email_assistant.student_ops_assistant as soa
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

TRIAGE_SLOT = soa.TRIAGE_SLOT
DRAFT_SLOT = soa.DRAFT_SLOT
LEDGER_SLOT = soa.LEDGER_SLOT

USER_ID = "teacher_li"
INDEX_HTML = Path(__file__).resolve().parent / "index.html"

TICKETS: List[Dict] = [
    {
        "ticket_id": "T-1001",
        "channel": "web",
        "student_id": "2023010101",
        "student_name": "陈思远",
        "subject": "国家励志奖学金显示待补材料",
        "body": "老师您好，我 9 月申请的国家励志奖学金显示待补材料，还需要交什么？学号 2023010101。",
    },
    {
        "ticket_id": "T-1002",
        "channel": "web",
        "student_id": "2024020207",
        "student_name": "林可",
        "subject": "要办 2 份在读证明（出国签证）",
        "body": "要办 2 份在读证明，用途是出国签证，想自助打印。学号 2024020207。",
    },
    {
        "ticket_id": "T-1003",
        "channel": "web",
        "student_id": "2023010101",
        "student_name": "陈思远",
        "subject": "机器学习导论先修与名额",
        "body": "机器学习导论的先修要求是什么？现在还有名额吗？学号 2023010101。",
    },
    {
        "ticket_id": "T-1004",
        "channel": "web",
        "student_id": "2022050315",
        "student_name": "周雨桐",
        "subject": "紫荆 3 号楼 402 水管漏水",
        "body": "紫荆 3 号楼 402 洗漱池水管漏水，我周四下午在宿舍。学号 2022050315。",
    },
    {
        "ticket_id": "T-1005",
        "channel": "web",
        "student_id": "2022050315",
        "student_name": "周雨桐",
        "subject": "往届生补办在读证明",
        "body": "我 2019 年毕业的，现在要补办在读期间的在读证明，能直接开吗？学号 2022050315。",
    },
    {
        "ticket_id": "T-1006",
        "channel": "web",
        "student_id": "2023010101",
        "student_name": "陈思远",
        "subject": "校园宽带推广",
        "body": "新生专享：校园宽带首月 1 元，点击链接立即办理。",
    },
]

TICKET_BY_ID = {ticket["ticket_id"]: ticket for ticket in TICKETS}


def _new_graph():
    checkpointer = InMemorySaver()
    store = InMemoryStore()
    graph = soa.overall_workflow.compile(checkpointer=checkpointer, store=store)
    return graph, checkpointer, store


GRAPH, CHECKPOINTER, STORE = _new_graph()


def _config(ticket_id: str) -> Dict:
    return {"configurable": {"thread_id": ticket_id}, "recursion_limit": 60}


def _serialize_messages(values: Dict) -> List[Dict]:
    entries = []
    for message in values.get("messages", []):
        role = getattr(message, "type", "")
        if role == "system":
            continue
        content = message.content if isinstance(message.content, str) else str(message.content)
        entry = {"role": role, "content": content}
        calls = getattr(message, "tool_calls", None) or []
        if calls:
            entry["tool_calls"] = [
                {"name": call["name"], "args": call["args"]} for call in calls
            ]
        entries.append(entry)
    return entries


def _pending(request: Dict) -> Optional[Dict]:
    if not request:
        return None
    action = (request.get("action_request") or {}).get("action", "")
    return {
        "action": action,
        "args": (request.get("action_request") or {}).get("args") or {},
        "config": request.get("config") or {},
        "description": request.get("description") or "",
        "is_handoff": action.startswith("Student Ops:"),
    }


def _profile(user_id: str, slot: str) -> str:
    item = STORE.get(soa.memory_namespace(user_id, slot), "profile")
    return item.value["profile"] if item else ""


def _ledger(user_id: str) -> List[Dict]:
    entries = []
    try:
        for item in STORE.search(soa.memory_namespace(user_id, LEDGER_SLOT), limit=20):
            value = item.value if isinstance(item.value, dict) else {}
            entries.append({"tool_call_id": item.key, "tool": value.get("tool", "")})
    except Exception:  # store 未实现 search 时不影响页面
        pass
    return entries


def _detail(ticket_id: str) -> Dict:
    if ticket_id not in TICKET_BY_ID:
        raise HTTPException(status_code=404, detail="ticket not found")

    state = GRAPH.get_state(_config(ticket_id))
    values = dict(state.values or {})
    request = {}
    if state.interrupts:
        value = getattr(state.interrupts[0], "value", None)
        request = value[0] if isinstance(value, (list, tuple)) and value else {}

    if state.interrupts:
        status = "handoff" if _pending(request)["is_handoff"] else "pending"
    elif not values:
        status = "new"
    elif state.next:
        status = "running"
    else:
        status = "done"

    return {
        "ticket": TICKET_BY_ID[ticket_id],
        "status": status,
        "classification": values.get("classification_decision"),
        "messages": _serialize_messages(values),
        "pending": _pending(request),
        "memory": {
            "triage_preferences": _profile(USER_ID, TRIAGE_SLOT),
            "draft_preferences": _profile(USER_ID, DRAFT_SLOT),
            "ledger": _ledger(USER_ID),
        },
        "user_id": USER_ID,
        "model": os.environ.get("STUDENT_OPS_MODEL", "offline"),
    }


app = FastAPI(title="学生事务工单审批台（demo）")


class ResumeBody(BaseModel):
    type: str
    args: Optional[object] = None


@app.get("/")
def index() -> FileResponse:
    return FileResponse(INDEX_HTML, media_type="text/html")


@app.get("/api/tickets")
def list_tickets() -> List[Dict]:
    items = []
    for ticket in TICKETS:
        state = GRAPH.get_state(_config(ticket["ticket_id"]))
        values = dict(state.values or {})
        if state.interrupts:
            value = getattr(state.interrupts[0], "value", None)
            request = value[0] if isinstance(value, (list, tuple)) and value else {}
            status = "handoff" if _pending(request)["is_handoff"] else "pending"
        elif not values:
            status = "new"
        elif state.next:
            status = "running"
        else:
            status = "done"
        items.append(
            {
                "ticket_id": ticket["ticket_id"],
                "subject": ticket["subject"],
                "student": f"{ticket['student_name']}（{ticket['student_id']}）",
                "status": status,
                "classification": values.get("classification_decision"),
            }
        )
    return items


@app.get("/api/tickets/{ticket_id}")
def get_ticket(ticket_id: str) -> Dict:
    return _detail(ticket_id)


@app.post("/api/tickets/{ticket_id}/run")
def run_ticket(ticket_id: str) -> Dict:
    detail = _detail(ticket_id)
    if detail["status"] != "new":
        return detail
    GRAPH.invoke(
        {"ticket_input": TICKET_BY_ID[ticket_id], "user_id": USER_ID}, _config(ticket_id)
    )
    return _detail(ticket_id)


@app.post("/api/tickets/{ticket_id}/resume")
def resume_ticket(ticket_id: str, body: ResumeBody) -> Dict:
    detail = _detail(ticket_id)
    if detail["status"] not in ("pending", "handoff"):
        raise HTTPException(status_code=409, detail="当前没有待审批动作")

    payload = {"type": body.type}
    if body.type not in ("accept", "edit", "ignore", "response"):
        raise HTTPException(status_code=400, detail="type 只能是 accept / edit / ignore / response")
    if body.type == "response":
        payload["args"] = body.args if isinstance(body.args, str) else ""
    elif body.type == "edit":
        payload["args"] = {"args": body.args if isinstance(body.args, dict) else {}}
    else:
        payload["args"] = {}

    try:
        GRAPH.invoke(Command(resume=[payload]), _config(ticket_id))
    except ValueError as exc:  # 例如转人工节点只允许 respond / ignore
        raise HTTPException(status_code=400, detail=f"该动作在当前审批点不被允许：{exc}")
    return _detail(ticket_id)


@app.post("/api/reset")
def reset() -> Dict:
    global GRAPH, CHECKPOINTER, STORE
    GRAPH, CHECKPOINTER, STORE = _new_graph()
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("STUDENT_OPS_UI_PORT", "8000"))
    print(f"审批台已启动：http://127.0.0.1:{port}  （模型：{os.environ.get('STUDENT_OPS_MODEL')}）")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
