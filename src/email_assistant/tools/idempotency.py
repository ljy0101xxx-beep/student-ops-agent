"""有副作用工具的执行幂等层：同一个 ``tool_call_id`` 只真正执行一次。

为什么需要：
LangGraph 的 ``interrupt`` 在恢复（``Command(resume=...)``）时会从节点开头重放整个节点函数。
``interrupt_handler`` 里已经审批通过、已经执行过的工具，在重放时会被再执行一遍——放在学生事务
场景里就是「同一个申请提交两次、同一封回信发两遍」。

做法：用 LangGraph Store 做执行账本，key 是 ``tool_call_id``，value 是首次执行结果；
重放命中账本时直接返回缓存结果，不再调用工具本体。
账本命名空间由调用方按 (user_id, tool_call_id) 组织，见
``student_ops_assistant.memory_namespace``。
"""

from typing import Any, Optional

from langgraph.store.base import BaseStore

from email_assistant.tools.default.student_tools import SIDE_EFFECT_TOOL_NAMES


class ToolCallLedger:
    """按 (namespace, tool_call_id) 记录有副作用工具执行结果的账本。

    store 为空（比如图没挂 store）时账本自动关闭，退化为「不去重」，方便离线单测。
    """

    def __init__(
        self, store: Optional[BaseStore], namespace: tuple, enabled: bool = True
    ) -> None:
        self._store = store
        self._namespace = namespace
        self._enabled = enabled and store is not None

    @property
    def enabled(self) -> bool:
        """账本是否生效。"""
        return self._enabled

    def get(self, tool_call_id: str) -> Optional[str]:
        """取首次执行结果；没执行过返回 None。"""
        if not self._enabled:
            return None
        item = self._store.get(self._namespace, tool_call_id)
        if item is None:
            return None
        value = getattr(item, "value", item)
        if isinstance(value, dict):
            return value.get("observation")
        return value

    def put(self, tool_call_id: str, tool_name: str, observation: Any) -> None:
        """记录一次真实执行。"""
        if not self._enabled:
            return
        self._store.put(
            self._namespace,
            tool_call_id,
            {"tool": tool_name, "observation": observation},
        )


def execute_tool_call(
    tool: Any, tool_call: dict, ledger: Optional[ToolCallLedger] = None
) -> Any:
    """执行一次工具调用；有副作用的工具按 ``tool_call_id`` 去重。"""
    tool_call_id = tool_call["id"]
    dedupe = tool.name in SIDE_EFFECT_TOOL_NAMES and ledger is not None

    if dedupe:
        cached = ledger.get(tool_call_id)
        if cached is not None:
            return (
                f"[幂等拦截] tool_call_id={tool_call_id} 已执行过，本次不重复执行。"
                f"首次执行结果：{cached}"
            )

    observation = tool.invoke(tool_call["args"])

    if dedupe:
        ledger.put(tool_call_id, tool.name, observation)

    return observation
