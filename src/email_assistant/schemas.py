from pydantic import BaseModel, Field
from typing_extensions import TypedDict, Literal
from langgraph.graph import MessagesState

class RouterSchema(BaseModel):
    """Analyze the unread email and route it according to its content."""

    reasoning: str = Field(
        description="Step-by-step reasoning behind the classification."
    )
    classification: Literal["ignore", "respond", "notify"] = Field(
        description="The classification of an email: 'ignore' for irrelevant emails, "
        "'notify' for important information that doesn't need a response, "
        "'respond' for emails that need a reply",
    )

class StateInput(TypedDict):
    # This is the input to the state
    email_input: dict

class State(MessagesState):
    # This state class has the messages key build in
    email_input: dict
    classification_decision: Literal["ignore", "respond", "notify"]

class EmailData(TypedDict):
    id: str
    thread_id: str
    from_email: str
    subject: str
    page_content: str
    send_time: str
    to_email: str

class UserPreferences(BaseModel):
    """Updated user preferences based on user's feedback."""
    chain_of_thought: str = Field(description="Reasoning about which user preferences need to add/update if required")
    user_preferences: str = Field(description="Updated user preferences")


# ---------------------------------------------------------------- 学生事务工单

# 分流结果：直接答复 / 需补材料 / 转人工 / 与业务无关
TicketClassification = Literal["direct_reply", "need_more_info", "handoff", "ignore"]

class TicketRouterSchema(BaseModel):
    """判断一张学生工单应该走哪条处理分支。"""

    reasoning: str = Field(description="Step-by-step reasoning behind the classification.")
    classification: TicketClassification = Field(
        description="'direct_reply' 事项明确且材料齐全，Agent 可直接起草答复；"
        "'need_more_info' 需要学生补充材料或信息；"
        "'handoff' 涉及例外审批、争议、投诉或超出政策口径，必须转人工；"
        "'ignore' 与学生事务无关（广告、系统通知、重复工单）"
    )

class TicketInput(TypedDict):
    # This is the input to the state
    ticket_input: dict  # 工单内容，字段见 TicketData
    user_id: str  # 教务老师账号：记忆与幂等账本的隔离维度

class TicketState(MessagesState):
    # This state class has the messages key build in
    ticket_input: dict
    user_id: str
    classification_decision: TicketClassification

class TicketData(TypedDict):
    ticket_id: str
    channel: Literal["web", "email", "counter"]
    student_id: str
    student_name: str
    subject: str
    body: str