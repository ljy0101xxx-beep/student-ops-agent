# 学生事务工单 Agent（基于 agents-from-scratch）

本仓库在 [langchain-ai/agents-from-scratch](https://github.com/langchain-ai/agents-from-scratch) 之上改造，
业务域换成高校「学生事务工单」：学生提交**奖学金申请 / 在读证明办理 / 选课咨询 / 宿舍报修**，
Agent 负责分类分流（直接答复 / 需补材料 / 转人工）、起草回复或填表提交，**教务老师审批后**才真正回信或提交，
审批反馈再写回长期记忆。

- 完整方案（业务、架构、评测、里程碑、取舍与风险）：**[项目书.md](./项目书.md)**
- 主业务图：`src/email_assistant/student_ops_assistant.py`（在 LangGraph Studio 里选 `student_ops_assistant`）

**仓库地址：** https://github.com/ljy0101xxx-beep/student-ops-agent

## 这个项目改自哪里

上游是 [langchain-ai/agents-from-scratch](https://github.com/langchain-ai/agents-from-scratch)，一份「邮件助理」的分步教程。
骨架基本沿用它：

- **双图结构**：外层 workflow 只做分流与路由，内层 `StateGraph` 负责工具循环，子图当节点挂到外层；
- **四态审批**：`interrupt` 挂起、`Command(resume=...)` 恢复，accept / edit / ignore / response 四条分支，写操作一律先停住；
- **记忆读写范式**：`Store` 里按 namespace 存 profile，读时初始化默认值，按审批反馈增量改写。

在骨架上我改的和加的：

- 去掉 Gmail 那一档（`tools/gmail/`、Gmail 版主图、`cron.py`、Google 依赖），业务换成学生事务工单；
- **学生事务工具集**：4 个只读 + 4 个有副作用，写操作全部走审批；
- **按 `tool_call_id` 的幂等账本**：解决审批恢复时节点重放导致的重复提交；记忆更新同样按反馈来源 id 去重（`memory_ledger`）；
- **按用户隔离的记忆命名空间** `("student_ops", user_id, slot)`，避免多个教务老师共用一份偏好；
- **本地审批台**：FastAPI + 单页，默认离线假模型，面试官不配 key 也能点完整流程；
- **学生工单评测集与结果**：分流 120 / 工具链 80 / 记忆 30 组三份数据、混淆矩阵与开关注忆对照，实跑数字见项目书 §7.6。

上游的邮件示例（`email_assistant*.py`、`notebooks/`、`tests/`）保留在仓库里作为对照，未同步改造。

本次改造只动了四件事，其余保留上游结构以便对比：

| 改动 | 位置 |
| --- | --- |
| 去掉 Gmail 那一档、移除 Google 依赖 | 删除 `tools/gmail/`、`email_assistant_hitl_memory_gmail.py`、`cron.py`、`uv.lock`；`utils.py` 删掉 Gmail 专用函数；`pyproject.toml` 去掉 `google-*`、`html2text` |
| 有副作用工具按 `tool_call_id` 幂等 | 新增 `tools/idempotency.py` |
| 记忆命名空间带用户维度 `("student_ops", user_id, slot)` | `student_ops_assistant.memory_namespace` |
| mock 邮件工具换成学生事务工具（4 只读 + 4 有副作用） | 新增 `tools/default/student_tools.py`；`tools/base.py` 增加 `toolset="student"` |

> 说明：`notebooks/`、`tests/`、`eval/` 以及 `email_assistant*.py` 是上游邮件示例的教学资产，本次未同步改造，
> 它们仍指向 email 工具集，不参与学生事务工单的演示路径。

## 离线冒烟（不需要任何 API key）

```bash
python tests/test_student_ops_offline.py    # 也可以：pytest tests/test_student_ops_offline.py -q
```

用进程内的脚本化假模型把一张工单的最小闭环跑完：分流（`need_more_info`）→ 只读工具核实 →
起草回信 + 建报修单 → 审批 `edit` / `accept` → 审批意见写回记忆。断言里包含：

- 审批人改的正文是真的发出去了（`edit` 生效）；
- 两笔写操作各只执行一次——第二个审批点恢复时节点会重放，第一封回信被 `ToolCallLedger` 拦下；
- 记忆写在 `("student_ops", user_id, "draft_preferences")` 下，别的老师读不到。

只在进程内用占位 key 通过 `ChatOpenAI` 的构造校验，不会发起网络请求，也不会把 key 写进仓库或日志。

## 审批页面（本地，零 API key，面试可直接点）

```bash
pip install -e .                      # 首次：装依赖（含 fastapi / uvicorn）
python -m email_assistant.web.server  # 打开 http://127.0.0.1:8000
```

默认 `STUDENT_OPS_MODEL=offline`：确定性假模型，零网络请求、零费用。页面里能做完整审批闭环：

- 左侧 6 张工单：奖学金补材料（需补材料）、在读证明、选课咨询、宿舍报修、往届生证明（转人工）、广告（忽略归档）；
- 右侧详情：工单原文、AI 起草的回信正文、**本次要执行的有副作用动作及其参数**；
- 四种操作：同意执行（accept）/ 改完再执行（edit）/ 驳回归档（ignore）/ 回复意见让助理重写（response）；
- 每次操作后刷新：状态推进（含转人工分支）、处理过程时间线、记忆面板（`triage_preferences`、`draft_preferences` 变更时会闪一下）、幂等账本记录。

切真模型（可选）：

```bash
STUDENT_OPS_MODEL=openai:deepseek-chat OPENAI_API_KEY=... OPENAI_BASE_URL=https://api.deepseek.com \
  python -m email_assistant.web.server
```

Windows PowerShell 用 `$env:STUDENT_OPS_MODEL="openai:deepseek-chat"` 逐条设置；端口用 `STUDENT_OPS_UI_PORT=8124`；
状态全在内存里，重启或点右上角「重置全部状态」即回到初始。

## 评测（分流 / 工具链 / 记忆开关对照）

```bash
# 小样本先确认格式
python -m email_assistant.eval.evaluate_student_ops --mode triage --limit 8
# 全量：120 条分流 + 80 条工具链 + 30 组记忆对照
python -m email_assistant.eval.evaluate_student_ops --mode all --concurrency 8
```

模型配置只从环境变量读取（`OPENAI_API_KEY` / `OPENAI_BASE_URL` / `STUDENT_OPS_MODEL`）；
也可以用 `STUDENT_OPS_SECRET_ENV` 指向外部 .env，脚本只读 `LLM_API_KEY / LLM_BASE_URL / LLM_MODEL`，
不打印、不落盘。产出在 `src/email_assistant/eval/results/`：指标 JSON + 分流混淆矩阵 PNG。

最近一次实跑（DeepSeek-chat，分流 120 / 工具链 80 / 记忆 30 组）：分流准确率 88.33%、转人工漏判 0%、
写工具误用 0%、开记忆后第 3 轮首稿通过 83.33%（关记忆 36.67%）。明细见
[`src/email_assistant/eval/results/`](src/email_assistant/eval/results/) 与项目书 §7.6。

### 数据集是怎么造出来的

三份数据都在 `src/email_assistant/eval/student_ticket_dataset.py` 里，用「模板 × 变体」在代码中生成，不依赖随机数，跑两次结果一样。

| 子集 | 规模 | 合成方式 |
| --- | --- | --- |
| 分流集 | 120 = 4 类 × 10 个场景 × 3 种表达 | 每类先写 10 个场景（典型 + 边界），每个场景套 3 种学生口吻：正式 / 口语 / 带情绪；`ignore` 类本身就是对抗样本（广告、系统通知、已关闭重复工单、招聘与讲座推广） |
| 工具链集 | 80 = 20 条流程 × 4 组参数 | 每条流程写一个工单模板与期望工具序列，再换 4 组参数（学号、楼栋房号、课程、证明份数与用途）；其中 3 条是负向流程，明确「不得调用某个写工具」 |
| 记忆对照集 | 30 = 10 个场景族 × 3 组，每组 3 轮 | 同一族 3 轮工单：第 1 轮暴露问题，第 2 轮由脚本化的「审批人」按验收要点退回（把偏好写进记忆），第 3 轮看首稿是否已经符合 |

标签是写模板时一起定的，不是事后回填；验收要点（例如「回信要写明学生事务大厅和时限」）就是脚本化审批人的判定规则。

**它不能说明什么**，面试时主动讲：

- 工单是合成的，语言偏「教科书」，真实工单里的错别字、截图、跨事项混杂、情绪化表达覆盖不足；
- 期望工具序列是「最少必要集」，多查一次档案这种无害行为在 exact-match 里会被判错，所以 exact 只有 10%，看 coverage（88.75%）更接近业务；
- 「审批人」是脚本，验收规则是我定的关键词，所以记忆对照衡量的是「口径复用」，不等于真人改稿意愿；
- 120 / 80 / 30 只够做方向性判断，不能当上线门槛；真要用于决策，至少补到千级并做双人标注。

---

以下为上游 agents-from-scratch 的原始说明，保留它用来说明骨架来源。注意：上游主线是「邮件助理 + Gmail 接入」，
本仓库已去掉 Gmail 那一档，业务换成了学生事务工单；下文涉及邮件的段落只作为改造前的背景阅读。

## 上游项目说明（agents-from-scratch）

这个仓库是一份「从零构建 Agent」的教程。它的最终形态是一个「环境感知型」（ambient）Agent，
在接入 Gmail API 之后替你管理邮件。内容分成四个部分，每部分都有配套的 notebook 与代码，
代码放在 `src/email_assistant` 目录下。四部分从 Agent 基础开始，依次讲到 Agent 评测、人工介入（HITL），
最后是记忆；合起来就是一个可以部署的 Agent，同一套思路也能迁移到其他任务上。

![整体结构](notebooks/img/overview.png)

## 环境准备

### Python 版本

* 请使用 Python 3.11 或更高版本。
* 这个版本与 LangGraph 的兼容性最好。

```shell
python3 --version
```

### API 密钥

* 如果没有 OpenAI 的 API 密钥，可以到[这里](https://openai.com/index/openai-api/)注册。
* 到[这里](https://smith.langchain.com/)注册 LangSmith。
* 生成 LangSmith 的 API 密钥。

### 设置环境变量

* 在仓库根目录创建 `.env` 文件：

```shell
# Copy the .env.example file to .env
cp .env.example .env
```

* 在 `.env` 里填入以下内容：

```shell
LANGSMITH_API_KEY=your_langsmith_api_key
LANGSMITH_TRACING=true
LANGSMITH_PROJECT="interrupt-workshop"
OPENAI_API_KEY=your_openai_api_key
```

* 也可以直接在终端里设置环境变量：

```shell
export LANGSMITH_API_KEY=your_langsmith_api_key
export LANGSMITH_TRACING=true
export OPENAI_API_KEY=your_openai_api_key
```

### 安装依赖包

**推荐用 uv（更快、更稳）**

```shell
# Install uv if you haven't already
pip install uv

# Install the package with development dependencies
uv sync --extra dev

# Activate the virtual environment
source .venv/bin/activate
```

**另一种方式：用 pip**

```shell
$ python3 -m venv .venv
$ source .venv/bin/activate
# Ensure you have a recent version of pip (required for editable installs with pyproject.toml)
$ python3 -m pip install --upgrade pip
# Install the package in editable mode
$ pip install -e .
```

> **⚠️ 重要**：不要跳过安装这一步。notebook 要能正常运行，必须做可编辑安装。
> 包名是 `interrupt_workshop`，导入名是 `email_assistant`，装好之后可以在任意位置用
> `from email_assistant import ...` 导入。

## 目录结构

仓库按四个部分组织，每部分一个 notebook，配套代码放在 `src/email_assistant` 目录下。

### 前置：LangGraph 入门

想快速了解 LangGraph 和本仓库用到的一些概念，可以先读
[LangGraph 101 notebook](notebooks/langgraph_101.ipynb)。这个 notebook 讲聊天模型、工具调用、
Agent 与工作流的区别、LangGraph 的节点 / 边 / 记忆，以及 LangGraph Studio 的基本用法。

### 构建 Agent

* Notebook：[notebooks/agent.ipynb](/notebooks/agent.ipynb)
* 代码：[src/email_assistant/email_assistant.py](/src/email_assistant/email_assistant.py)

![Agent 整体结构](notebooks/img/overview_agent.png)

这个 notebook 演示如何构建邮件助理：把[邮件分流](https://langchain-ai.github.io/langgraph/tutorials/workflows/)
和负责写回复的 Agent 组合起来。完整实现在 `src/email_assistant/email_assistant.py`。

![Studio 截图](notebooks/img/studio.png)

### 评测

* Notebook：[notebooks/evaluation.ipynb](/notebooks/evaluation.ipynb)

![评测整体结构](notebooks/img/overview_eval.png)

这个 notebook 介绍如何做评测，数据集在 [eval/email_dataset.py](/eval/email_dataset.py)。
它演示了两种跑法：用 Pytest，以及用 LangSmith 的 `evaluate` 接口；评测内容包括用 LLM 当裁判
（LLM-as-a-judge）给回复质量打分，以及对工具调用和分流结果做比对。

![评测截图](notebooks/img/eval.png)

### 人工介入（HITL）

* Notebook：[notebooks/hitl.ipynb](/notebooks/hitl.ipynb)
* 代码：[src/email_assistant/email_assistant_hitl.py](/src/email_assistant/email_assistant_hitl.py)

![HITL 整体结构](notebooks/img/overview_hitl.png)

这个 notebook 演示如何加入人工介入（HITL），让人来复核指定的工具调用（比如发邮件、约会议）。
人工介入的界面用的是 [Agent Inbox](https://github.com/langchain-ai/agent-inbox)。
完整实现在 [src/email_assistant/email_assistant_hitl.py](/src/email_assistant/email_assistant_hitl.py)。

![Agent Inbox 中的邮件会话](notebooks/img/agent-inbox.png)

### 记忆

* Notebook：[notebooks/memory.ipynb](/notebooks/memory.ipynb)
* 代码：[src/email_assistant/email_assistant_hitl_memory.py](/src/email_assistant/email_assistant_hitl_memory.py)

![记忆整体结构](notebooks/img/overview_memory.png)

这个 notebook 演示如何给邮件助理加上记忆，让它能从用户反馈里学习、逐渐贴合偏好。
带记忆的版本（[email_assistant_hitl_memory.py](/src/email_assistant/email_assistant_hitl_memory.py)）
用 [LangGraph Store](https://langchain-ai.github.io/langgraph/concepts/memory/#long-term-memory) 持久化记忆，
完整实现同样在上面这个文件里。

## 接入外部 API

上面的 notebook 用的都是模拟（mock）出来的邮件与日历工具。

### Gmail 接入（本仓库已移除）

上游的 Gmail 集成（`src/email_assistant/tools/gmail/`、`email_assistant_hitl_memory_gmail.py`、`cron.py`）
以及 `pyproject.toml` 里的 `google-api-python-client` / `google-auth-*` 依赖已在本仓库删除：
学生事务工单是 demo 级项目，审批发生在教务老师侧，不需要真实邮箱 OAuth。
要恢复上游的 Gmail 能力，请参照上游仓库对应的提交。

## 运行测试

仓库自带一套自动化测试，用来评测邮件助理。

测试会核对工具调用是否正确、回复质量是否达标，结果用 LangSmith 记录。

### 用 [run_all_tests.py](/tests/run_all_tests.py) 跑测试

```shell
python tests/run_all_tests.py
```

### 测试结果

测试结果会记录到 LangSmith，项目名取 `.env` 里的 `LANGSMITH_PROJECT`。在 LangSmith 上可以看到：

- Agent 调用链路的可视化；
- 各项评测指标的明细；
- 不同实现之间的横向对比。

### 可用的测试实现

当前可测的实现有：

- `email_assistant` —— 基础版邮件助理。

### 测试 notebook

也可以跑测试，确认所有 notebook 都能正常执行：

```shell
# Run all notebook tests
python tests/test_notebooks.py

# Or run via pytest
pytest tests/test_notebooks.py -v
```

## 后续可扩展的方向

接入 [LangMem](https://langchain-ai.github.io/langmem/) 来管理记忆：

* 维护一组后台记忆；
* 增加记忆检索工具，让 Agent 能在后台记忆里查事实。


