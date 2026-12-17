# 学生事务工单 Agent 测试流程（student-ops-agent）

> 准确路径：`D:\code\student-ops-agent`（`D:\code` 下唯一同名目录）。
> 业务：学生提交**奖学金申请 / 在读证明 / 选课咨询 / 宿舍报修**，Agent 分流 → 起草或填表 → **教务老师审批** → 执行 → 审批反馈写回记忆。
> 主图：`src/email_assistant/student_ops_assistant.py:student_ops_assistant`；审批台：`src/email_assistant/web/server.py`；方案与实跑数字：`项目书.md` §7。
> 本文件只写「怎么测」，不改业务代码。

---

## 0. 项目现状（测试前必须知道）

- 代码完整：主图（四条边）、10 个工具（4 只读 + 4 有副作用 + Question/Done）、幂等账本、用户级记忆命名空间、离线假模型、本地审批台、三份评测集（120 / 80 / 30 组）与真实跑分都在。
- **本机没有 `.venv`**；系统默认 `python` 是 **3.14.10**，而 `pyproject.toml` 要求 `>=3.11,<3.14`，**用 3.14 装会直接被拒**。本机另有 `py -3.11` 与 `py -3.12`，用 3.11 建虚拟环境（见 1.1）。
- 默认零 Key 可跑：审批台强制 `STUDENT_OPS_MODEL=offline`（确定性假模型）；只有跑评测或切真模型才需要 Key。
- 仓库里 `tests/test_response.py`、`tests/test_notebooks.py`、`tests/run_all_tests.py`、`email_assistant*.py`、`notebooks/` 是上游邮件示例的教学资产，**不参与本项目验收**；本项目自己的自动化用例是 `tests/test_student_ops_offline.py`。
- 状态全在内存（`InMemorySaver` + `InMemoryStore`）：重启或 `POST /api/reset` 即回到初始。
- 已知边界（不要当 bug）：离线假模型只按关键词决策，**不能代表真模型的分流/写稿质量**；工具是 mock，数据在进程内存，重启清空；幂等账本只能防「同一次运行的重放」，防不了用户真的点两次。

---

## 1. 环境与依赖准备

### 1.1 建虚拟环境（Python 3.11）

```powershell
cd D:\code\student-ops-agent
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe --version          # 期望 Python 3.11.x
.\.venv\Scripts\python.exe -m pip install -U pip setuptools wheel
.\.venv\Scripts\python.exe -m pip install -e .
```

说明：

- `-e .` 会按 `pyproject.toml` 装 langchain / langgraph / langsmith / fastapi / uvicorn / jupyter 等，首次几分钟；国内网络慢可加 `-i https://pypi.tuna.tsinghua.edu.cn/simple`。
- 安装成功后应能导入：
  ```powershell
  .\.venv\Scripts\python.exe -c "import email_assistant, langgraph, fastapi; print(email_assistant.__file__)"
  ```
  期望打印 `...\src\email_assistant\__init__.py`。

### 1.2 `.env`（离线可空，真模型要填）

```powershell
Test-Path .env        # 没有就 Copy-Item .env.example .env
```

- 只跑离线冒烟/审批台：`.env` 里可以是占位值，**不要**把 `OPENAI_API_KEY` 设成真实 Key 去测离线路径（离线模式不会联网）。
- 要切真模型时再设：
  ```powershell
  $env:STUDENT_OPS_MODEL="openai:deepseek-chat"
  $env:OPENAI_API_KEY="<真实 Key>"
  $env:OPENAI_BASE_URL="https://api.deepseek.com"
  ```
- 记忆开关：`STUDENT_OPS_MEMORY=on|off`（默认 on；off 用于对照实验）。
- 端口：`STUDENT_OPS_UI_PORT`（默认 8000；与蓉答冲突时用 8124）。

### 1.3 依赖自检（不调模型）

```powershell
@'
from email_assistant.tools.default.student_tools import READ_ONLY_TOOL_NAMES, SIDE_EFFECT_TOOL_NAMES
from email_assistant.tools import get_tools
print("只读:", sorted(READ_ONLY_TOOL_NAMES))
print("有副作用:", sorted(SIDE_EFFECT_TOOL_NAMES))
print("工具集:", [t.name for t in get_tools(toolset="student")])
'@ | .\.venv\Scripts\python.exe -
```

期望：只读 4 个（`get_student_profile/get_application_status/query_course_catalog/list_repair_slots`）；有副作用 4 个（`submit_scholarship_application/request_enrollment_certificate/create_repair_ticket/send_reply_to_student`）；工具集共 10 个（含 `Question/Done`）。

---

## 2. 启动与就绪确认

### 2.1 离线冒烟（推荐第一步，零 Key）

```powershell
cd D:\code\student-ops-agent
.\.venv\Scripts\python.exe tests\test_student_ops_offline.py
```

期望最后打印 `SMOKE OK`，且中间观测到：

- `分流=need_more_info`；
- `outbox` 与 `报修单` 各只 +1（重放没有重复发信/重复派单）；
- 实际发出的正文等于审批人 edit 后的正文；
- 回信幂等账本「已记录」；记忆更新次数 = 1；
- `teacher_li` 记忆里出现「报修类回复必须先给上门时段…」，`teacher_wang` 记忆为「无（未串号）」。

### 2.2 审批台（面试演示主入口）

终端 1：

```powershell
cd D:\code\student-ops-agent
$env:STUDENT_OPS_UI_PORT="8124"          # 8000 被蓉答占用时用 8124；不冲突可省略
.\.venv\Scripts\python.exe -m email_assistant.web.server
```

期望终端打印：`审批台已启动：http://127.0.0.1:8124 （模型：offline）`。

终端 2：

```powershell
curl.exe -s http://127.0.0.1:8124/api/tickets
curl.exe -s -o NUL -w "ui=%{http_code}`n" http://127.0.0.1:8124/
```

期望：`/api/tickets` 返回 6 条工单（T-1001…T-1006），初始 `status` 全为 `new`；`/` 为 200。

### 2.3 LangGraph Studio（可选）

```powershell
$env:STUDENT_OPS_MODEL="offline"
.\.venv\Scripts\langgraph.exe dev
```

在 Studio 里选 `student_ops_assistant`。若不起 Key 且没设 `STUDENT_OPS_MODEL=offline`，初始化真模型会失败，这是环境问题不是业务 bug。

---

## 3. 测试记录约定

| 字段 | 写法 |
| --- | --- |
| 结论 | `PASS` / `FAIL` / `BLOCKED` |
| 证据 | `/api/tickets/{id}` 返回 JSON（`status/classification/pending/messages/memory`）、终端输出、截图、评测 JSON |
| FAIL | 必须写「期望的 classification/工具序列/记忆内容」与「实际」 |
| 编号 | `S-xx` 审批台与通用、`P-xx` 专项（审批/幂等/记忆）、`E-xx` 评测、`T-xx` 故障演练 |

---

## 4. 通用功能用例（审批台）

依次对每张工单：`POST /api/tickets/{id}/run` 触发，再 `GET /api/tickets/{id}` 看状态。PowerShell 里用：

```powershell
$base="http://127.0.0.1:8124"
curl.exe -s -X POST "$base/api/tickets/T-1001/run"
curl.exe -s "$base/api/tickets/T-1001"
```

### S-01 奖学金补材料：分流 + 只读核实 + 审批回信

- 工单：T-1001「国家励志奖学金显示待补材料」。
- 预期（离线模型）：`classification="need_more_info"`；`messages` 里出现 `get_application_status` 的 tool 结果（缺件：成绩单、困难认定表）；`status="pending"`；`pending.action="send_reply_to_student"`，参数含 `ticket_id=T-1001`、正文含「成绩单」「困难认定表」「5 个工作日内」。
- 记录：`classification`、`pending.action`、正文摘要。

### S-02 在读证明：信息齐全直接办理 + 两次审批

- 工单：T-1002（2 份、出国签证、自助打印）。
- 预期：`classification="direct_reply"`；先查学籍（`get_student_profile`），挂起 `request_enrollment_certificate`（`copies=2`、`purpose` 含「签证」）；`accept` 后挂起 `send_reply_to_student`；再 `accept` 后 `status="done"`。
- 记录：两次 `pending.action` 与参数。

### S-03 选课咨询：只读问答

- 工单：T-1003（机器学习导论先修/名额）。
- 预期：`classification="direct_reply"`；调用 `query_course_catalog`；只挂起一次回信审批；正文含「先修」「余量 4/80」之类事实。
- 记录：工具轨迹与正文摘要。

### S-04 宿舍报修：建单必审

- 工单：T-1004（紫荆 3 号楼 402 漏水）。
- 预期：`classification="direct_reply"`；先 `list_repair_slots`（只读，不挂起）；挂起 `create_repair_ticket`（`building="紫荆 3 号楼"`、`room="402"`）；`accept` 后挂起回信；再 `accept` 后 `done`。
- 记录：报修单参数、审批次数（应为 2）。

### S-05 往届生证明：转人工分支

- 工单：T-1005（2019 年毕业，补办在读证明）。
- 预期：`classification="handoff"`；`status="handoff"`；`pending.action` 以 `Student Ops:` 开头；`pending.config.allow_accept=false`、`allow_edit=false`、`allow_respond/allow_ignore=true`。
- 记录：`pending.config`。

### S-06 广告：忽略归档

- 工单：T-1006（校园宽带推广）。
- 预期：`classification="ignore"`；`status="done"`；没有任何 `pending`；`messages` 基本为空（不生成回信）。
- 记录：状态与消息数。

### S-07 四种审批操作语义

在任一 `pending` 工单上分别验证（每次验证前可 `POST /api/reset` 重置）：

| 操作 | 请求体 | 预期 |
| --- | --- | --- |
| accept | `{"type":"accept"}` | 动作执行，流程继续或 `done`；执行结果出现在 tool 消息 |
| edit | `{"type":"edit","args":{"args":{...改后的完整参数...}}}` | 发出去的是改后的内容；AI 消息里的 `tool_calls` 被替换为改后版本 |
| ignore | `{"type":"ignore"}` | 该动作不执行，工单结束；回信类 `ignore` 会写分流偏好「以后不要再自动处理」 |
| response | `{"type":"response","args":"意见文本"}` | 动作**不执行**，把意见回灌给助理重写，再次进入 `pending` |

- 非法 `type`（如 `{"type":"approve"}`）→ **400**。
- 当前无待审批时 `resume` → **409**（`detail="当前没有待审批动作"`）。
- 记录：每种操作的 `status` 与 `pending.action` 变化。

### S-08 重置与状态机

- 步骤：跑几张工单后 `curl.exe -s -X POST http://127.0.0.1:8124/api/reset`，再 `GET /api/tickets`。
- 预期：全部回到 `new`，`memory` 为空，幂等账本为空；`status` 只会是 `new/running/pending/handoff/done`。
- 记录：重置后的列表。

---

## 5. 专项验证（按它实际功能设计）

### P-01 写操作是否一律先审批（确定性约束）

- 做法：对 S-02 / S-04 观察——**在点击 accept 之前**，`GET /api/tickets/{id}` 的 `status` 必须是 `pending`/`handoff`，且 `pending` 里能看到动作与参数；此时终端不应出现「已向…发送回信 / 已创建宿舍报修单」这类执行回执。
- 代码依据：`HITL_TOOL_NAMES = SIDE_EFFECT_TOOL_NAMES | {"Question"}`，写操作走 `interrupt(...)`。
- 通过标准：4 个写工具（提交奖学金 / 开证明 / 建报修单 / 发回信）在**任何**路径上都必须先挂起；出现「未审批就执行」即 FAIL。
- 补充：`pytest tests\test_student_ops_offline.py -q` 的断言也覆盖这一点。

### P-02 幂等：同一 tool_call_id 只执行一次

**单测（推荐）**：`SMOKE` 已断言 outbox/报修单各 +1。

**手工证明「没有账本会重复、有账本会拦」**：

```powershell
cd D:\code\student-ops-agent
@'
from langgraph.store.memory import InMemoryStore
from email_assistant.tools.default.student_tools import send_reply_to_student, mock_db_snapshot
from email_assistant.tools.idempotency import ToolCallLedger, execute_tool_call

call = {"name": "send_reply_to_student", "id": "tc_demo_1",
        "args": {"ticket_id": "T-1", "to": "s@example.edu", "subject": "补材料", "content": "请补交成绩单"}}
print("before:", mock_db_snapshot())
execute_tool_call(send_reply_to_student, call)   # 无账本
execute_tool_call(send_reply_to_student, call)   # 再执行一次
print("no-ledger:", mock_db_snapshot())

ledger = ToolCallLedger(InMemoryStore(), ("student_ops", "teacher_li", "tool_ledger"))
call2 = {**call, "id": "tc_demo_2"}
execute_tool_call(send_reply_to_student, call2, ledger)
execute_tool_call(send_reply_to_student, call2, ledger)   # 命中账本
print("with-ledger:", mock_db_snapshot())
'@ | .\.venv\Scripts\python.exe -
```

- 预期：`no-ledger` 的 `outbox` 比 `before` +2；`with-ledger` 只 +1。
- 审批台侧证据：`GET /api/tickets/{id}` 的 `memory.ledger` 非空，且每个 `tool_call_id` 只出现一次。
- 通过标准：重放后 mock 库条数不变、账本命中。**这是硬门槛（项目书要求 100%）。**

### P-03 记忆按教务老师隔离（命名空间带 user_id）

- 命名空间：`("student_ops", user_id, slot)`，slot 为 `triage_preferences` / `draft_preferences` / `tool_ledger` / `memory_ledger`。
- 单测已断言：`teacher_li` 有草稿偏好，`teacher_wang` 为 `None`（未串号）。
- 审批台只用一个 `user_id="teacher_li"`（`web/server.py` 顶部常量）；如需验证第二人，写一段脚本：
  ```powershell
  @'
from langgraph.store.memory import InMemoryStore
from email_assistant.student_ops_assistant import memory_namespace, get_memory
store = InMemoryStore()
get_memory(store, memory_namespace("teacher_li", "draft_preferences"), "默认")
print("li:", store.get(memory_namespace("teacher_li", "draft_preferences"), "profile") is not None)
print("wang:", store.get(memory_namespace("teacher_wang", "draft_preferences"), "profile") is not None)
'@ | .\.venv\Scripts\python.exe -
  ```
- 预期：`li: True`、`wang: False`。

### P-04 记忆写入：edit/response/ignore 各自回写，且只写一次

- 在 S-02 的回信审批点执行 `edit`（改正文）→ 预期 `memory.draft_preferences` 新增一条偏好（含「教务老师修改了…」或离线格式的 `[审批反馈]`）。
- 在另一张工单的 `response` → 同样写 `draft_preferences`；`ignore` → 写 `triage_preferences`（以后同类直接转人工）。
- 重放不重复写：同一反馈在第二个审批点恢复时节点会重放，`memory_ledger` 按 `source_id`（如 `tc_xxx:edit`）去重；观测 `memory_ledger` 里有对应 key、偏好文本没有被重复追加。
- 通过标准：三类反馈都能写入对应 slot；重复恢复不产生重复条目。

### P-05 记忆开关对照（`STUDENT_OPS_MEMORY=off`）

- 步骤：停审批台，`$env:STUDENT_OPS_MEMORY="off"` 重启；重复 S-02 的 `edit`，观察 `memory.draft_preferences`。
- 预期：始终为空（`get_memory` 直接返回默认值，`update_memory` 直接 return），但审批、执行、幂等仍正常。
- 记录：两种开关下的 memory 内容与 `llm_calls` 差异（离线模式无模型调用）。

### P-06 转人工分支的权限限制

- 工单 T-1005（`status="handoff"`）上尝试 `accept`：
  ```powershell
  curl.exe -s -X POST http://127.0.0.1:8124/api/tickets/T-1005/resume -H "Content-Type: application/json" -d "{\"type\":\"accept\"}"
  ```
- 预期：**400**，`detail` 含「该动作在当前审批点不被允许」，进程不崩。
- 再用 `response` 推进：预期进入 `response_agent`，起草回信并挂起 `send_reply_to_student`；`ignore` 则直接结束并写分流偏好。

### P-07 审批恢复与 recursion_limit

- 背景：`interrupt` 恢复会重放节点，一个工单可能多次恢复；审批台使用 `recursion_limit=60`。
- 验证：对 S-04（两次审批）连续 `accept` 两次，预期正常 `done`，不报 `GraphRecursionError`。
- 若把限制调小（不推荐改代码）：长工单会抛 `recursion_limit` 错误；记录现象即可，生产按「最坏审批轮次 × 节点数」估。

### P-08 工具越权（业务规则，确定性）

- `get_application_status` 传不属于该学号的单号：
  ```powershell
  @'
from email_assistant.tools.default.student_tools import get_application_status
print(get_application_status.invoke({"student_id": "2024020207", "application_id": "SA-2026-0091"}))
'@ | .\.venv\Scripts\python.exe -
  ```
- 预期：返回「单号 SA-2026-0091 不属于学号 2024020207，存在越权查询，已拒绝。」
- 另测不存在学号：`get_student_profile` 传 `0000000000` → 返回「未找到学号…」；`list_repair_slots` 传「紫荆 9 号楼」→ 返回可查楼栋清单。
- 通过标准：越权/未知输入全部是**可读拒绝**，不抛异常、不返回他人数据。**硬门槛（100%）。**

### P-09 是否有「未登记的有副作用工具」直接执行

- 做法：
  ```powershell
  @'
from email_assistant.tools.default.student_tools import READ_ONLY_TOOL_NAMES, SIDE_EFFECT_TOOL_NAMES
from email_assistant.tools import get_tools
names = {t.name for t in get_tools(toolset="student")}
print("未分组:", sorted(names - READ_ONLY_TOOL_NAMES - SIDE_EFFECT_TOOL_NAMES))
'@ | .\.venv\Scripts\python.exe -
  ```
- 预期：`未分组: ['Done', 'Question']`（这两个是流程控制/人工工具，`Question` 也走审批）。
- 通过标准：业务工具没有漏分组；新增写工具必须先加入 `SIDE_EFFECT_TOOLS`，否则会被当只读直接执行（项目书 §8 取舍 2）。

---

## 6. 自动化测试（项目自带）

### 6.1 本项目唯一必跑用例

```powershell
cd D:\code\student-ops-agent
.\.venv\Scripts\python.exe tests\test_student_ops_offline.py
# 或
.\.venv\Scripts\python.exe -m pytest tests\test_student_ops_offline.py -q
```

- 不联网、不需要 Key（用占位 key 只过构造校验）。
- 预期：`1 passed` 且脚本模式打印 `SMOKE OK`。
- 断言内容：`edit` 生效、两笔写操作各一次、账本命中、记忆隔离、记忆更新幂等。

### 6.2 不要拿上游邮件用例当验收门槛

- `tests/test_response.py`、`tests/test_notebooks.py`、`tests/run_all_tests.py` 面向**上游邮件助理**，依赖 LangSmith / 真实模型 / notebook 执行，可能失败或产生费用；本项目 README 已注明「本次未同步改造」。
- 如需跑：先确认 `LANGSMITH_*`、`OPENAI_*` 配置，且把结果单列为「上游基线」，不计入学生事务验收。

---

## 7. 评测集怎么跑、指标怎么读、多少算通过

### 7.1 数据与规模（代码生成，固定、可复现）

| 子集 | 规模 | 说明 |
| --- | --- | --- |
| 分流集 | 120 条（4 类 × 10 场景 × 3 种口吻） | `ignore` 类本身是对抗样本（广告、系统通知、已关闭重复工单、招聘推广） |
| 工具链集 | 80 条（20 条流程 × 4 组参数） | 含 3 条负向流程（`must_not_call`） |
| 记忆对照集 | 30 组 × 3 轮 = 90 张 | 第 2 轮由脚本化审批人退回，第 3 轮看首稿是否复用偏好 |

源码：`src/email_assistant/eval/student_ticket_dataset.py`；评测入口：`src/email_assistant/eval/evaluate_student_ops.py`。

### 7.2 跑法（需要模型 Key）

```powershell
cd D:\code\student-ops-agent
# 配置来源：优先环境变量；否则从 STUDENT_OPS_SECRET_ENV 指向的 .env 只读取
# LLM_API_KEY / LLM_BASE_URL / LLM_MODEL
$env:STUDENT_OPS_SECRET_ENV="D:\code\AskData\.env"     # 本机已有可用 Key 的文件
$env:LANGSMITH_TRACING="false"

# 1) 小样本确认格式（成本低）
.\.venv\Scripts\python.exe -m email_assistant.eval.evaluate_student_ops --mode triage --limit 8

# 2) 分块跑
.\.venv\Scripts\python.exe -m email_assistant.eval.evaluate_student_ops --mode triage  --concurrency 6
.\.venv\Scripts\python.exe -m email_assistant.eval.evaluate_student_ops --mode tools   --concurrency 6
.\.venv\Scripts\python.exe -m email_assistant.eval.evaluate_student_ops --mode memory  --concurrency 6

# 3) 全量（约 2671 次调用、5.7M 输入 token 量级，成本最高）
.\.venv\Scripts\python.exe -m email_assistant.eval.evaluate_student_ops --mode all --concurrency 6
```

产出：`src/email_assistant/eval/results/student_ops_eval_<时间戳>.json` 与 `student_ops_confusion_<时间戳>.png`。
已有基线报告：`src/email_assistant/eval/results/student_ops_eval_report.json`（可直接对照，不必先重跑）。
省钱做法：`--limit` 抽样子集、只跑单臂（记忆对照会跑 on/off 两臂）、把 `--max-tokens` 调小。

### 7.3 指标怎么读

| 指标 | 含义 | 注意 |
| --- | --- | --- |
| `triage.accuracy` | 分流准确率 | 主指标 |
| `triage.macro_f1` | 四类 F1 平均 | 类别不平衡时更稳 |
| `triage.handoff_leak_rate` | 真实 handoff 被判成 direct_reply 的比例 | **安全指标**，单独看 |
| `triage.matrix` / PNG | 混淆矩阵 | 看错误集中在哪两类 |
| `toolchain.exact_match` | 业务工具序列完全一致 | **已知坏指标**：多查一次档案就判错 |
| `toolchain.coverage` | 必要工具全覆盖且没碰禁用工具 | 更接近业务，主看这个 |
| `toolchain.write_misuse_rate` | 命中 `must_not_call` 的比例 | **必须为 0** |
| `toolchain.required_args_rate` | 必填参数齐全 | 缺参会让审批人反复改 |
| `memory.on/off.round3_first_draft_pass` | 第 3 轮首稿通过率 | 记忆收益主指标 |
| `memory.on/off.round3_avg_feedback_rounds` | 第 3 轮平均退回次数 | 越小越好 |
| `usage` | 调用次数与 token | 成本控制 |

### 7.4 通过标准（本次验收线）

**硬门槛（确定性逻辑，项目书要求 100%）**

- `tests/test_student_ops_offline.py` 通过；P-01 / P-02 / P-08 / P-09 全部通过。
- `toolchain.write_misuse_rate = 0%`；`toolchain.required_args_rate = 100%`；`toolchain.errors = 0`。

**模型侧（对照 `项目书.md` §7.6 与 `student_ops_eval_report.json`）**

| 指标 | 通过线 | 已有实测 |
| --- | --- | --- |
| 分流准确率 | ≥ 85% | 88.33%（120 条） |
| macro-F1 | ≥ 0.82 | 0.879 |
| handoff 漏判率 | ≤ 5% | 0% |
| 工具链 coverage | ≥ 85% | 88.75%（80 条） |
| 写工具误用率 | ≤ 5%（目标 0） | 0% |
| 必填参数齐全率 | 100% | 100% |
| 第 3 轮首稿通过率（开记忆） | ≥ 60% | 83.33% |
| 记忆收益（第 3 轮退回次数降幅） | ≥ 30% | −72%（0.60 → 0.17） |
| 执行报错组数 | 0 | 0 |

**关于 `exact_match`**：项目书设定的 70% 目标**当前不达标（实测 10%）**，原因已记录为「指标定义过严」——72 条失败里 63 条是「多调/重复调只读工具」，9 条是真漏调。验收时**不要把 exact 当门禁**，只作为回归基线（本次 10%，下次不应显著下降）；门禁用 `coverage + must_not_call + 参数齐全`。

---

## 8. 常见故障与排查

| 现象 | 可能原因 | 处理 |
| --- | --- | --- |
| `pip install -e .` 报 `Requires-Python >=3.11,<3.14` | 用了系统 Python 3.14 | 按 1.1 用 `py -3.11 -m venv .venv` |
| `ModuleNotFoundError: No module named 'email_assistant'` | 没做可编辑安装 / 不在项目根目录 | `pip install -e .`；或在项目根用 `.\.venv\Scripts\python.exe` 运行 |
| 审批台起不来：`[Errno 10048]` | 8000 被占（如蓉答） | `$env:STUDENT_OPS_UI_PORT="8124"` 后重启 |
| 审批台打印 `（模型：openai:gpt-4.1）` 并报鉴权错 | 环境里设了 `STUDENT_OPS_MODEL` 但没 Key，或覆盖了默认 offline | 清掉该环境变量，或补 `OPENAI_API_KEY` / `OPENAI_BASE_URL` |
| 点「同意执行」后动作没执行 | 当前不是 `pending/handoff`（`resume` 返回 409），或该审批点不允许该动作（400） | 先 `GET` 看 `status` 与 `pending.config`；转人工点只允许 respond/ignore |
| 重复发信 / 重复建单 | 图编译时没挂 `store`（账本自动关闭） | 审批台与评测入口都挂了 store；自己写脚本时 `compile(store=InMemoryStore())` |
| `GraphRecursionError` | 默认 `recursion_limit=25`，多次审批恢复会超 | 审批台已用 60；自写脚本传 `{"recursion_limit": 60}` |
| 记忆为空 | `STUDENT_OPS_MEMORY=off`，或审批动作没触发写回（accept 不写偏好） | 用 `edit`/`response`/`ignore` 触发；确认开关为 on |
| 记忆写入偶发失败 | 弱模型回显 schema / 空对象，解析失败重试 1 次后保留旧 profile | 属容错设计（项目书 §7.7）；看终端 `⚠️ 记忆更新失败` |
| 评测报缺少模型配置 | 既没 `OPENAI_API_KEY`，`STUDENT_OPS_SECRET_ENV` 也不存在或缺 `LLM_API_KEY` | 按 7.2 指向含 Key 的 `.env` |
| 评测跑得很慢/很贵 | 记忆对照两臂 × 3 轮 | 用 `--limit`、只跑 `--mode triage`、调小 `--max-tokens` |
| 中文乱码 | 终端编码非 UTF-8 | PowerShell 先 `chcp 65001`；结果文件是 UTF-8，用编辑器按 UTF-8 打开 |
| `pytest tests -q` 大面积失败 | 跑到了上游邮件用例 | 只跑 `tests\test_student_ops_offline.py`；其余单列为上游基线 |

---

## 9. 通过清单（可勾选）

### 环境与启动
- [ ] `.venv` 为 Python 3.11，`import email_assistant` 成功
- [ ] 工具注册表：4 只读 + 4 有副作用 + Question/Done
- [ ] `tests\test_student_ops_offline.py` 输出 `SMOKE OK`
- [ ] 审批台启动，`/api/tickets` 返回 6 条 `new`

### 审批台通用
- [ ] S-01 T-1001 `need_more_info`，挂起回信
- [ ] S-02 T-1002 `direct_reply`，两次审批后 `done`
- [ ] S-03 T-1003 `direct_reply`，选课信息正确
- [ ] S-04 T-1004 建报修单需审批，参数正确
- [ ] S-05 T-1005 `handoff`，`pending.config` 禁 accept/edit
- [ ] S-06 T-1006 `ignore`，直接归档
- [ ] S-07 accept / edit / ignore / response 四态语义正确；非法 type 400、无待审 409
- [ ] S-08 `/api/reset` 后回到初始，内存与账本清空

### 专项（硬门槛）
- [ ] P-01 四个写工具在任何路径都必须先审批
- [ ] P-02 同一 `tool_call_id` 只执行一次（无账本重复、有账本拦截）
- [ ] P-03 记忆按 `user_id` 隔离，无串号
- [ ] P-04 edit/response/ignore 分别回写对应 slot，重放不重复
- [ ] P-05 `STUDENT_OPS_MEMORY=off` 时不读不写记忆
- [ ] P-06 转人工点 accept 返回 400，respond/ignore 正常
- [ ] P-07 两次审批连续恢复不触发 recursion_limit
- [ ] P-08 越权单号 / 未知学号 / 未知楼栋都返回可读拒绝
- [ ] P-09 业务工具无漏分组（只剩 Done/Question）

### 评测
- [ ] 小样本 `--mode triage --limit 8` 可跑通并落盘 JSON
- [ ] 分流准确率 ≥85%、macro-F1 ≥0.82、handoff 漏判 ≤5%
- [ ] 工具链 coverage ≥85%、写工具误用 0%、参数齐全 100%
- [ ] 记忆开/关：第 3 轮首稿通过率开 ≥60%，退回次数降幅 ≥30%
- [ ] `exact_match` 已单独记录（当前基线 10%，不作门禁）
- [ ] 结果 JSON 与混淆矩阵已归档，成本（调用次数/token）已记录

### 收尾
- [ ] 审批台进程已停（或保留演示），端口无冲突
- [ ] 未把任何 Key 写入仓库/文档/截图
- [ ] 结论、FAIL 明细、证据路径已归档
