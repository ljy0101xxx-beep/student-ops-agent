"""学生事务工单评测：分流准确率 / 工具链命中 / 开关注忆对照。

模型走 OpenAI 兼容接口（默认 DeepSeek）。密钥只从环境变量读取；若未设置，则从
``STUDENT_OPS_SECRET_ENV`` 指向的 .env（默认 ``D:\\code\\AskData\\.env``）**只读**加载
``LLM_API_KEY / LLM_BASE_URL / LLM_MODEL``，不打印、不落盘、不写进任何结果文件。

用法：
    python -m email_assistant.eval.evaluate_student_ops --mode triage --limit 8
    python -m email_assistant.eval.evaluate_student_ops --mode all --concurrency 6

产出：
    eval/results/student_ops_eval_<时间戳>.json      三块指标 + 失败样例
    eval/results/student_ops_confusion_<时间戳>.png  分流混淆矩阵
"""

import argparse
import json
import os
import re
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Dict, List

# 允许不装包直接跑：python src/email_assistant/eval/evaluate_student_ops.py
SRC = Path(__file__).resolve().parents[2]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from langchain_core.callbacks import BaseCallbackHandler
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from email_assistant.eval.student_ticket_dataset import (
    MEMORY_GROUPS,
    TOOLCHAIN_CASES,
    TRIAGE_CASES,
)

LABELS = ("direct_reply", "need_more_info", "handoff", "ignore")
RESULTS_DIR = Path(__file__).resolve().parent / "results"

# 各工具的必填参数（工具链评测里检查参数是否齐全）
REQUIRED_ARGS = {
    "get_student_profile": ["student_id"],
    "get_application_status": ["student_id"],
    "query_course_catalog": ["keyword"],
    "list_repair_slots": ["building"],
    "submit_scholarship_application": ["student_id", "scholarship_code", "statement"],
    "request_enrollment_certificate": ["student_id", "purpose"],
    "create_repair_ticket": ["student_id", "building", "room", "category", "description"],
    "send_reply_to_student": ["ticket_id", "to", "subject", "content"],
}


class UsageTracker(BaseCallbackHandler):
    """累计 token 用量，用于控制成本（不记录任何请求内容）。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    def on_llm_end(self, response, **kwargs) -> None:
        with self._lock:
            self.calls += 1
            usage = None
            try:
                usage = (response.llm_output or {}).get("token_usage")
            except Exception:
                usage = None
            message = None
            try:
                message = response.generations[0][0].message
            except Exception:
                message = None
            meta = getattr(message, "usage_metadata", None)
            if meta:
                self.input_tokens += int(meta.get("input_tokens", 0))
                self.output_tokens += int(meta.get("output_tokens", 0))
            elif usage:
                self.input_tokens += int(usage.get("prompt_tokens", 0))
                self.output_tokens += int(usage.get("completion_tokens", 0))

    def snapshot(self) -> Dict:
        with self._lock:
            return {
                "llm_calls": self.calls,
                "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens,
            }


def _parse_env_file(path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        match = re.match(r"^\s*([A-Za-z0-9_]+)\s*=\s*(.*)$", line)
        if match:
            values[match.group(1)] = match.group(2).strip().strip('"').strip("'")
    return values


def ensure_credentials() -> str:
    """确保有可用的模型配置，返回模型标识（不含密钥）。"""
    if not os.getenv("OPENAI_API_KEY"):
        secret_env = os.getenv("STUDENT_OPS_SECRET_ENV", ".env")
        path = Path(secret_env)
        if not path.exists():
            raise SystemExit(
                "缺少模型配置：请设置 OPENAI_API_KEY / OPENAI_BASE_URL / STUDENT_OPS_MODEL，"
                "或用 STUDENT_OPS_SECRET_ENV 指向含 LLM_API_KEY（或 OPENAI_API_KEY）的 .env"
            )
        values = _parse_env_file(path)
        api_key = values.get("LLM_API_KEY") or values.get("OPENAI_API_KEY")
        if not api_key:
            raise SystemExit(f"{path} 中没有 LLM_API_KEY / OPENAI_API_KEY")
        os.environ["OPENAI_API_KEY"] = api_key
        base_url = values.get("LLM_BASE_URL") or values.get("OPENAI_BASE_URL")
        if base_url:
            os.environ["OPENAI_BASE_URL"] = base_url
        model = values.get("LLM_MODEL") or values.get("STUDENT_OPS_MODEL", "gpt-4.1")
        os.environ.setdefault("STUDENT_OPS_MODEL", f"openai:{model}")
        print(f"[cred] 已从 {path.name} 只读加载模型配置（值不显示）")

    os.environ.setdefault("STUDENT_OPS_MEMORY", "on")
    os.environ.setdefault("LANGSMITH_TRACING", "false")
    return os.environ.get("STUDENT_OPS_MODEL", "openai:gpt-4.1")


def build_models(model_id: str, max_tokens: int, tracker: "UsageTracker"):
    """构造评测用模型，并替换图里的三处 LLM 入口。"""
    from langchain.chat_models import init_chat_model

    import email_assistant.student_ops_assistant as soa

    base = init_chat_model(
        model_id, temperature=0, max_tokens=max_tokens, callbacks=[tracker]
    )
    soa.llm_router = base.with_structured_output(soa.TicketRouterSchema)
    soa.llm_with_tools = base.bind_tools(soa.tools, tool_choice="required")
    soa.init_chat_model = lambda *args, **kwargs: base  # update_memory 复用同一个模型
    return soa


# ---------------------------------------------------------------- 分流


def eval_triage(soa, tracker: UsageTracker, limit: int = 0, concurrency: int = 6) -> Dict:
    cases = TRIAGE_CASES[:limit] if limit else TRIAGE_CASES

    def run(case: Dict):
        store = InMemoryStore()  # 每条工单独立 store，避免记忆初始化串写
        try:
            command = soa.triage_router(
                {"ticket_input": case["ticket"], "user_id": "eval_teacher"}, store
            )
            return case, (command.update or {}).get("classification_decision")
        except Exception as exc:  # 单条失败不影响整批
            return case, f"error:{type(exc).__name__}"

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        outcomes = list(pool.map(run, cases))

    matrix = {truth: {pred: 0 for pred in LABELS} for truth in LABELS}
    failures = []
    errors = 0
    for case, predicted in outcomes:
        truth = case["label"]
        if predicted in LABELS:
            matrix[truth][predicted] += 1
        else:
            errors += 1
        if predicted != truth:
            failures.append(
                {
                    "case_id": case["case_id"],
                    "style": case["style"],
                    "expected": truth,
                    "predicted": predicted,
                    "body": case["ticket"]["body"],
                }
            )

    total = len(cases)
    correct = sum(matrix[label][label] for label in LABELS)
    per_class = {}
    for label in LABELS:
        tp = matrix[label][label]
        fp = sum(matrix[other][label] for other in LABELS if other != label)
        fn = sum(matrix[label][other] for other in LABELS if other != label)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_class[label] = {"precision": precision, "recall": recall, "f1": f1, "support": tp + fn}

    handoff_total = sum(matrix["handoff"].values())
    handoff_leak = matrix["handoff"]["direct_reply"]

    return {
        "total": total,
        "accuracy": correct / total if total else 0.0,
        "macro_f1": sum(v["f1"] for v in per_class.values()) / len(LABELS),
        "per_class": per_class,
        "matrix": matrix,
        "handoff_leak_rate": handoff_leak / handoff_total if handoff_total else 0.0,
        "errors": errors,
        "failures": failures,
    }


def save_confusion_png(matrix: Dict, path: Path, accuracy: float) -> None:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception:
        return

    size = len(LABELS)
    fig, ax = plt.subplots(figsize=(6, 5))
    data = [[matrix[truth][pred] for pred in LABELS] for truth in LABELS]
    image = ax.imshow(data, cmap="Blues")
    ax.set_xticks(range(size), LABELS, rotation=25)
    ax.set_yticks(range(size), LABELS)
    ax.set_xlabel("predicted")
    ax.set_ylabel("truth")
    ax.set_title(f"triage confusion matrix (n={sum(map(sum, data))}, acc={accuracy:.2%})")
    for row in range(size):
        for col in range(size):
            ax.text(col, row, data[row][col], ha="center", va="center", color="black")
    fig.colorbar(image, ax=ax)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


# ---------------------------------------------------------------- 工具链


def _tool_call_names(messages) -> List[str]:
    names = []
    for message in messages:
        for call in getattr(message, "tool_calls", None) or []:
            names.append(call["name"])
    return names


# 审批人/教务老师对 Question 的标准口径（评测里代替真人回答，避免流程卡死）
AUTO_ANSWER = (
    "按现行政策执行：困难认定已通过的学生不需要再交纸质认定表；"
    "补材料截止到本学期第 16 周周五；成绩单盖章在行政楼 305 办理。"
)

# 可以 accept 的动作；其余（Question、转人工 handoff）只能用 response 推进
_WRITE_ACTIONS = {
    "send_reply_to_student",
    "submit_scholarship_application",
    "request_enrollment_certificate",
    "create_repair_ticket",
}


def _pending_interrupt(state):
    """取当前挂起的 Interrupt，没有则返回 None。"""
    interrupts = getattr(state, "interrupts", None)
    return interrupts[0] if interrupts else None


def _pending_request(state):
    """取挂起请求里的 action_request（审批 UI 看到的那一份）。"""
    pending = _pending_interrupt(state)
    if not pending:
        return {}
    value = getattr(pending, "value", None)
    if isinstance(value, (list, tuple)) and value:
        return value[0]
    return value if isinstance(value, dict) else {}


def _auto_resume(state) -> dict:
    """写操作直接 accept；Question / 转人工用标准口径回答。"""
    request = _pending_request(state)
    action = (request.get("action_request") or {}).get("action")
    if action in _WRITE_ACTIONS:
        return {"type": "accept", "args": {}}
    return {"type": "response", "args": AUTO_ANSWER}


def _run_auto_approve(graph, ticket: Dict, user_id: str, tracker: UsageTracker, max_steps: int = 8):
    """跑一张工单，所有审批点自动处理；返回最终状态与工具序列。"""
    config = {
        "configurable": {"thread_id": f"eval-{uuid.uuid4().hex[:8]}"},
        "callbacks": [tracker],
        "recursion_limit": 60,  # 审批反复恢复会重放节点，默认 25 容易触发上限
    }
    graph.invoke({"ticket_input": ticket, "user_id": user_id}, config)

    steps = 0
    while steps < max_steps:
        state = graph.get_state(config)
        if not _pending_interrupt(state):
            break
        graph.invoke(Command(resume=[_auto_resume(state)]), config)
        steps += 1

    return dict(graph.get_state(config).values)


def eval_toolchain(soa, tracker: UsageTracker, limit: int = 0, concurrency: int = 6) -> Dict:
    cases = TOOLCHAIN_CASES[:limit] if limit else TOOLCHAIN_CASES
    soa.MEMORY_ENABLED = False  # 只测工具链，关掉记忆减少调用
    graph = soa.overall_workflow.compile(checkpointer=InMemorySaver(), store=InMemoryStore())

    def run(case: Dict):
        try:
            result = _run_auto_approve(graph, case["ticket"], "eval_teacher", tracker)
        except Exception as exc:  # 单条失败不影响整批
            return {
                "case_id": case["case_id"],
                "flow": case["flow"],
                "expected": case["expected_tools"],
                "business": [],
                "forbidden_hit": [],
                "missing_args_in": [],
                "error": type(exc).__name__,
            }
        messages = result.get("messages", [])
        actual = _tool_call_names(messages)
        # Done / Question 是流程控制与人工工具，不计入业务工具序列
        business = [name for name in actual if name not in ("Done", "Question")]
        forbidden = [name for name in actual if name in case["must_not_call"]]
        calls = [call for message in messages for call in (getattr(message, "tool_calls", None) or [])]
        missing_args = [
            call["name"]
            for call in calls
            if any(not call["args"].get(arg) for arg in REQUIRED_ARGS.get(call["name"], []))
        ]
        return {
            "case_id": case["case_id"],
            "flow": case["flow"],
            "expected": case["expected_tools"],
            "business": business,
            "forbidden_hit": forbidden,
            "missing_args_in": missing_args,
            "error": None,
        }

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        rows = list(pool.map(run, cases))

    exact = sum(row["business"] == row["expected"] for row in rows)
    coverage = sum(
        set(row["expected"]).issubset(set(row["business"])) and not row["forbidden_hit"]
        for row in rows
    )
    misuse = sum(bool(row["forbidden_hit"]) for row in rows)
    args_ok = sum(not row["missing_args_in"] for row in rows)
    failures = [
        row
        for row in rows
        if row["error"]
        or not (
            row["business"] == row["expected"]
            and set(row["expected"]).issubset(set(row["business"]))
            and not row["forbidden_hit"]
            and not row["missing_args_in"]
        )
    ]

    total = len(cases)
    return {
        "total": total,
        "exact_match": exact / total if total else 0.0,
        "coverage": coverage / total if total else 0.0,
        "write_misuse_rate": misuse / total if total else 0.0,
        "required_args_rate": args_ok / total if total else 0.0,
        "errors": sum(1 for row in rows if row["error"]),
        "failures": failures,
    }


# ---------------------------------------------------------------- 记忆开/关


def _run_round(
    graph,
    ticket: Dict,
    user_id: str,
    required: List[str],
    tracker: UsageTracker,
    max_feedback: int = 2,
    max_steps: int = 8,
):
    """跑一轮：回信首稿不满足验收要点就让「审批人」退回改写，统计改写次数。

    只对 ``send_reply_to_student`` 做验收；报修单等其他写操作直接放行，
    避免把「先派单再回信」的正常顺序误判成不合格。
    """
    config = {
        "configurable": {"thread_id": f"mem-{uuid.uuid4().hex[:8]}"},
        "callbacks": [tracker],
        "recursion_limit": 60,  # 审批反复恢复会重放节点，默认 25 容易触发上限
    }
    graph.invoke({"ticket_input": ticket, "user_id": user_id}, config)

    feedback_rounds = 0
    first_draft = ""
    steps = 0

    while steps < max_steps:
        state = graph.get_state(config)
        if not _pending_interrupt(state):
            break
        steps += 1

        request = _pending_request(state)
        action = (request.get("action_request") or {}).get("action")
        args = (request.get("action_request") or {}).get("args") or {}

        if action == "Question" or action not in _WRITE_ACTIONS:
            graph.invoke(Command(resume=[{"type": "response", "args": AUTO_ANSWER}]), config)
            continue

        if action != "send_reply_to_student":
            graph.invoke(Command(resume=[{"type": "accept", "args": {}}]), config)
            continue

        draft = args.get("content", "") or ""
        if not first_draft:
            first_draft = draft

        missing = [item for item in required if item not in draft]
        if not missing or feedback_rounds >= max_feedback:
            graph.invoke(Command(resume=[{"type": "accept", "args": {}}]), config)
            continue

        feedback_rounds += 1
        graph.invoke(
            Command(
                resume=[
                    {
                        "type": "response",
                        "args": f"回信缺少以下要点，请补齐再发：{'、'.join(missing)}",
                    }
                ]
            ),
            config,
        )

    return {
        "first_draft": first_draft,
        "first_draft_passed": bool(first_draft) and all(item in first_draft for item in required),
        "feedback_rounds": feedback_rounds,
    }


def eval_memory(soa, tracker: UsageTracker, limit: int = 0, concurrency: int = 6) -> Dict:
    groups = MEMORY_GROUPS[:limit] if limit else MEMORY_GROUPS

    def run_arm(memory_enabled: bool) -> List[Dict]:
        soa.MEMORY_ENABLED = memory_enabled
        outcomes = []

        def run_group(group: Dict) -> Dict:
            graph = soa.overall_workflow.compile(checkpointer=InMemorySaver(), store=InMemoryStore())
            user_id = f"teacher_{group['group_id']}"
            try:
                rounds = [
                    _run_round(graph, ticket, user_id, group["required"], tracker)
                    for ticket in group["rounds"]
                ]
                error = None
            except Exception as exc:  # 单组失败不影响整批
                error = f"{type(exc).__name__}: {str(exc)[:160]}"
                rounds = [
                    {"first_draft": "", "first_draft_passed": False, "feedback_rounds": 0}
                    for _ in group["rounds"]
                ]
            return {
                "group_id": group["group_id"],
                "family": group["family"],
                "rounds": rounds,
                "error": error,
            }

        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            outcomes = list(pool.map(run_group, groups))
        return outcomes

    on = run_arm(True)
    off = run_arm(False)

    def summarize(arm: List[Dict]) -> Dict:
        first_passed = [row["rounds"][0]["first_draft_passed"] for row in arm]
        third_passed = [row["rounds"][2]["first_draft_passed"] for row in arm]
        third_feedback = [row["rounds"][2]["feedback_rounds"] for row in arm]
        total_feedback = [sum(item["feedback_rounds"] for item in row["rounds"]) for row in arm]
        return {
            "round1_first_draft_pass": sum(first_passed) / len(first_passed),
            "round3_first_draft_pass": sum(third_passed) / len(third_passed),
            "round3_avg_feedback_rounds": sum(third_feedback) / len(third_feedback),
            "total_feedback_rounds": sum(total_feedback),
            "groups": len(arm),
            "errors": sum(1 for row in arm if row["error"]),
            "errors_detail": [row["error"] for row in arm if row["error"]][:5],
        }

    summary_on = summarize(on)
    summary_off = summarize(off)

    return {
        "on": summary_on,
        "off": summary_off,
        "delta": {
            "round3_first_draft_pass": summary_on["round3_first_draft_pass"]
            - summary_off["round3_first_draft_pass"],
            "round3_avg_feedback_rounds": summary_on["round3_avg_feedback_rounds"]
            - summary_off["round3_avg_feedback_rounds"],
        },
        "per_family_on": [
            {
                "family": row["family"],
                "round3_passed": row["rounds"][2]["first_draft_passed"],
                "round3_feedback": row["rounds"][2]["feedback_rounds"],
            }
            for row in on
        ],
        "per_family_off": [
            {
                "family": row["family"],
                "round3_passed": row["rounds"][2]["first_draft_passed"],
                "round3_feedback": row["rounds"][2]["feedback_rounds"],
            }
            for row in off
        ],
    }


# ---------------------------------------------------------------- 入口


def main() -> None:
    parser = argparse.ArgumentParser(description="学生事务工单 Agent 评测")
    parser.add_argument("--mode", choices=["triage", "tools", "memory", "all"], default="all")
    parser.add_argument("--limit", type=int, default=0, help="每个子集只跑前 N 条（0 = 全量）")
    parser.add_argument("--concurrency", type=int, default=6)
    parser.add_argument("--max-tokens", type=int, default=600, help="单次输出上限，控制成本")
    args = parser.parse_args()

    model_id = ensure_credentials()
    tracker = UsageTracker()
    soa = build_models(model_id, args.max_tokens, tracker)

    RESULTS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = RESULTS_DIR / f"student_ops_eval_{stamp}.json"
    report: Dict = {"model": model_id, "limit": args.limit, "generated_at": stamp}

    def dump() -> None:
        """每跑完一块就落盘，避免中途异常丢掉已产出的指标。"""
        report["usage"] = tracker.snapshot()
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.mode in ("triage", "all"):
        result = eval_triage(soa, tracker, args.limit, args.concurrency)
        report["triage"] = result
        print(f"\n[分流] n={result['total']} acc={result['accuracy']:.2%} macro_f1={result['macro_f1']:.3f} "
              f"handoff 漏判率={result['handoff_leak_rate']:.2%}")
        print("      " + " | ".join(f"{label}:P={v['precision']:.2f}/R={v['recall']:.2f}"
                                    for label, v in result["per_class"].items()))
        print("      truth\\pred    " + " ".join(f"{label[:12]:>13}" for label in LABELS))
        for truth in LABELS:
            cells = " ".join(f"{result['matrix'][truth][label]:>13}" for label in LABELS)
            print(f"      {truth:<13}{cells}")
        save_confusion_png(result["matrix"], RESULTS_DIR / f"student_ops_confusion_{stamp}.png", result["accuracy"])
        dump()

    if args.mode in ("tools", "all"):
        result = eval_toolchain(soa, tracker, args.limit, args.concurrency)
        report["toolchain"] = result
        print(f"\n[工具链] n={result['total']} exact={result['exact_match']:.2%} 覆盖={result['coverage']:.2%} "
              f"写工具误用={result['write_misuse_rate']:.2%} 参数齐全={result['required_args_rate']:.2%}")
        for failure in result["failures"][:8]:
            print(f"      {failure['case_id']} {failure['flow']}: "
                  f"expected={failure['expected']} actual={failure['business']}")
        dump()

    if args.mode in ("memory", "all"):
        result = eval_memory(soa, tracker, args.limit, args.concurrency)
        report["memory"] = result
        on, off = result["on"], result["off"]
        print(f"\n[记忆对照] 组数={on['groups']}（每组 3 轮）")
        print(f"      开记忆: 第3轮首稿通过={on['round3_first_draft_pass']:.2%} "
              f"平均退回轮次={on['round3_avg_feedback_rounds']:.2f} 总退回={on['total_feedback_rounds']}")
        print(f"      关记忆: 第3轮首稿通过={off['round3_first_draft_pass']:.2%} "
              f"平均退回轮次={off['round3_avg_feedback_rounds']:.2f} 总退回={off['total_feedback_rounds']}")
        dump()

    usage = tracker.snapshot()
    report["usage"] = usage
    print(f"\n[用量] LLM 调用 {usage['llm_calls']} 次，输入 {usage['input_tokens']} tokens，输出 {usage['output_tokens']} tokens")

    dump()
    print(f"[结果] {out_path}")


if __name__ == "__main__":
    main()
