# SafeLoop Coding Agent Harness - Specification

## 1. 问题陈述

大型 Coding Agent 可以直接修改文件和执行命令，但对教学、小型项目和本地代码库而言，用户通常难以判断 Agent 将执行什么、危险动作是否会越界，以及测试失败后 Agent 是否真的依据客观反馈修正。SafeLoop 面向希望在受控环境中让 AI 修复小型 Python 项目的开发者和学生，提供一个可审计、可审批、可离线测试的 Coding Agent Harness。

SafeLoop 的目标不是替代完整 IDE，也不是构建通用自主开发平台。它聚焦单个 Python 工作区，自己实现 Agent 主循环、工具分发、治理护栏、反馈闭环、最小记忆和声明式配置。真实 LLM 只负责提出下一步结构化动作；动作能否执行、如何执行、何时暂停和何时停止均由确定性代码决定。

## 2. 目标与非目标

### 2.1 目标

- 支持读取和修改小型 Python/pytest 项目。
- 使用结构化动作协议约束 LLM 输出。
- 通过路径围栏、敏感文件规则和审批状态机治理动作。
- 将 pytest 结果解析为客观反馈并回灌给 Agent。
- 使用 MockLLM 在离线环境确定性验证全部核心机制。
- 通过最小 WebUI 展示任务、动作、审批、反馈和最终状态。
- 安全管理真实 LLM API key，并提供 Docker 与云端演示形态。

### 2.2 非目标

- 不支持 JavaScript、Java、Rust 等其他语言。
- 不提供完整代码编辑器、文件树或多用户协作。
- 不允许任意 shell、Git push、软件发布、数据库操作或通用联网工具。
- 不使用 LangChain AgentExecutor、AutoGen、CrewAI、LlamaIndex Agent 或宿主 Coding Agent 的主循环。
- 首版不支持并行任务、崩溃后自动续跑或分布式 worker。

## 3. 目标用户与用户故事

1. 作为 Python 开发者，我希望提交一个修复任务并让 Agent 在指定工作区内读取和修改代码，以便减少重复排查工作。
2. 作为谨慎的项目维护者，我希望路径越界、敏感文件访问和未授权动作被确定性拦截，以便 LLM 无法仅凭提示词绕过边界。
3. 作为任务审批者，我希望高风险写入在执行前暂停并展示原因，以便我可以批准或拒绝。
4. 作为开发者，我希望 Agent 运行 pytest 并依据失败结果调整下一步动作，以便修复过程使用客观反馈而不是自我宣称成功。
5. 作为评审者，我希望使用 MockLLM 重放固定动作序列，以便在没有网络和真实 API 的情况下验证主循环、治理、反馈与停机机制。
6. 作为运维者，我希望安全录入、更新和清除 API key，且状态页面不显示明文，以便凭据不进入源码、日志或数据库。
7. 作为课程评审者，我希望从 WebUI 和审计日志看到每一步动作、规则判定和工具结果，以便判断 Harness 是否确实由代码实现。

这些故事彼此可独立测试，范围小且结果可客观判定，符合 INVEST 的独立、可协商、有价值、可估算、小粒度和可测试原则。

## 4. 功能规约

### 4.1 任务与主循环

**输入：** 工作区路径、自然语言任务、运行模式（Mock 或 OpenAI）、最大步骤数。

**行为：**

1. 校验工作区存在且为目录。
2. 创建任务并将状态置为 `RUNNING`。
3. 组装用户目标、相关记忆、最近动作和剩余步数。
4. 调用可注入的 `LLMProvider.next_action(context)`。
5. 将返回值解析为严格的动作模型。
6. 依次经过护栏、工具执行和反馈记录。
7. 在安全动作完成后继续下一轮；需要审批时暂停。
8. 根据确定性停机规则结束任务。

**输出：** 任务状态、动作时间线、最终摘要和最近测试结果。

**边界条件：** 首版同一进程只允许运行一个任务；最大步骤数默认 8，可配置为 1-20。

**错误处理：** 无效动作允许重试一次；连续两次无效则任务失败。服务重启时遗留的 `RUNNING` 或 `WAITING_APPROVAL` 任务标记为 `INTERRUPTED`。

### 4.2 动作协议

允许的动作只有：

```json
{"type":"read_file","path":"src/example.py"}
{"type":"write_file","path":"src/example.py","content":"..."}
{"type":"run_tests","target":"tests/test_example.py"}
{"type":"finish","summary":"All tests pass"}
```

- `read_file`：读取允许类型的 UTF-8 文本文件，输出长度受限。
- `write_file`：创建或替换工作区内允许类型的文本文件。
- `run_tests`：由 Harness 构造参数数组并调用 `python -m pytest <target>`，不经过 shell。
- `finish`：仅在最近一次测试通过时可将任务标记为成功，否则作为无效结束请求反馈给 LLM。

未知字段、未知动作、空路径、绝对路径和超长内容均被 Pydantic 模型拒绝。

### 4.3 工具

#### 文件读取

- 输入：相对路径。
- 行为：解析真实绝对路径，经过护栏后读取。
- 输出：文件内容或结构化错误。
- 边界：默认最大 64 KiB；只允许 `.py`、`.toml`、`.ini`、`.cfg`、`.txt`、`.md`、`.yaml`、`.yml`。
- 错误：不存在、非 UTF-8、过大或不允许类型时返回工具错误，不抛出到服务顶层。

#### 文件写入

- 输入：相对路径和完整内容。
- 行为：护栏判定后写入；父目录必须已存在，首版不自动创建任意目录。
- 输出：写入字节数和内容摘要哈希。
- 边界：普通源代码文件可自动修改；测试文件写入和超过 64 KiB 的写入需要审批；敏感文件与路径越界一律拒绝。
- 错误：权限不足、目录不存在或编码失败时返回工具错误。

#### pytest 执行

- 输入：空目标、测试目录或具体测试文件。
- 行为：构造 `sys.executable -m pytest` 参数数组，在工作区运行，超时默认 30 秒。
- 输出：退出码、通过/失败数量、失败摘要、截断后的标准输出与错误输出。
- 边界：目标必须位于工作区且属于 `tests/` 或为允许的测试文件；不接受附加 shell 参数。
- 错误：pytest 不存在、超时或进程启动失败时产生结构化工具错误。

### 4.4 治理护栏与审批

护栏返回 `ALLOW`、`REQUIRE_APPROVAL` 或 `DENY`：

- `ALLOW`：工作区内读取允许文件、修改普通源代码、运行受控 pytest。
- `REQUIRE_APPROVAL`：写入 `tests/` 下文件，或单次写入超过 64 KiB。
- `DENY`：路径越界、符号链接逃逸、敏感文件访问、未知动作、绝对路径、删除意图或任意 shell 请求。

路径安全采用 `Path.resolve()` 后的父子关系判断，不使用字符串前缀判断。敏感文件至少包含 `.env`、`.env.*`、`*.pem`、`*.key` 与 `.git/config`。

审批状态机：

```text
RUNNING -> WAITING_APPROVAL -> RUNNING
                          \-> REJECTED
```

等待审批时只保存动作，不执行副作用。批准时重新校验动作和工作区边界后执行；拒绝则结束任务。每次规则判定和人工决定均进入审计日志。

### 4.5 pytest 反馈闭环

`FeedbackParser` 将 pytest 结果转换为：

```json
{
  "passed": false,
  "exit_code": 1,
  "passed_count": 3,
  "failed_count": 1,
  "failure_summary": "test_divide_by_zero failed"
}
```

结构化反馈加入下一轮上下文。Harness 不让 LLM 自行判断测试是否通过。最近测试未通过时，`finish` 不会被接受为成功。

### 4.6 LLM 适配器

`LLMProvider` 仅暴露单次决策接口，不包含 Agent runner。

- `MockLLM`：按预置动作序列返回结果，并记录收到的上下文，用于离线测试和演示。
- `OpenAIProvider`：使用 OpenAI Python SDK 的单次模型调用；模型标识由 `OPENAI_MODEL` 或配置项提供，不在源码中假设账户一定拥有某个模型。

真实提供商不可用时，任务明确失败，不自动降级为 Mock，以免用户误解执行来源。

### 4.7 记忆与上下文

SQLite 保存项目约定、任务摘要和审计数据。记忆条目包含标签，检索使用确定性的标签/关键词匹配和数量上限，不引入向量数据库。

每轮上下文只包含：系统动作协议、用户目标、最多 5 条相关项目记忆、最近 6 个动作/结果、最近测试反馈和剩余步数。API key 和完整历史绝不进入上下文。

### 4.8 WebUI

最小操作台提供：

- 创建任务；
- 选择 Mock 或 OpenAI 模式；
- 查看任务状态和动作时间线；
- 查看风险原因并批准/拒绝；
- 查看 pytest 结果和最终摘要；
- 设置、更新、查看配置状态和清除 API key。

任务在 FastAPI 进程内后台线程执行。WebUI 不提供任意命令输入框。

本地模式允许管理员指定工作区。公开云端演示固定使用由应用复制生成的临时示例工作区，禁用任意服务器路径输入、真实 LLM 模式和凭据管理端点，只用于安全展示 Mock 机制。

## 5. 非功能性需求

### 5.1 性能

- 除 LLM 和 pytest 外，单个 API 请求在常规开发机上目标响应时间小于 500 ms。
- 文件内容、工具输出、上下文条数和任务步数均有硬限制。
- 首版仅支持单个活动任务，避免并发状态竞争。

### 5.2 安全与凭据威胁模型

**威胁：** LLM 诱导路径越界、读取凭据、生成危险命令、利用符号链接逃逸、日志泄露 key、把 key 提交到 Git、公共 WebUI 访问服务器文件。

**对策：**

- 结构化动作白名单，不提供通用 shell 工具。
- `resolve()` 后检查路径归属并拒绝敏感文件。
- 子进程使用参数数组、固定可执行入口、工作目录和超时。
- API key 本地优先通过 `keyring` 存入 Windows Credential Manager。
- 提供隐藏输入、状态查看、更新和清除；状态接口不回显明文。
- key 不写入 SQLite、日志、LLM 上下文、源码或 Git。
- `.gitignore` 排除 `.env`、数据库、日志和本地运行数据。
- Docker/云端优先使用平台 Secret 或只读 secret 文件；环境变量作为兼容来源，并在 README 明示其明文和进程可见风险。
- 公共演示固定 Mock 模式和临时示例工作区。

### 5.3 可用性

- 状态和错误使用用户可理解的中文/英文短消息。
- 审批页面必须展示动作、目标、风险原因和可能副作用。
- Mock 演示无需 API key 或网络。

### 5.4 可观测性

- 每个任务、动作、护栏判定、工具结果、反馈和审批均有时间戳。
- 日志使用结构化字段并对敏感值脱敏。
- WebUI 可以按任务查看完整时间线。

### 5.5 可靠性

- 核心机制测试不访问网络。
- SQLite 事务保证动作状态和审计记录一致。
- 服务启动时清理遗留运行状态并标记为 `INTERRUPTED`。

## 6. 系统架构与数据流

```text
Browser
  -> FastAPI routes/templates
  -> TaskService
  -> AgentLoop <-> LLMProvider (Mock/OpenAI)
  -> Guardrail
  -> ToolDispatcher
       -> File tools
       -> Pytest runner -> FeedbackParser
  -> Repository layer -> SQLite
  -> CredentialStore -> OS keyring
```

数据流：用户创建任务后，TaskService 启动 AgentLoop。AgentLoop 从仓储层获取最小上下文并请求下一动作。动作通过模型校验和 Guardrail；允许动作交由工具执行，需审批动作落库并暂停，拒绝动作记录后反馈或终止。工具结果与 pytest 反馈落库并进入下一轮。停机后任务结果通过 WebUI 展示。

## 7. 数据模型

### Task

- `id`: UUID，主键。
- `goal`: 用户任务描述。
- `workspace`: 规范化工作区路径。
- `provider`: `mock` 或 `openai`。
- `status`: `PENDING/RUNNING/WAITING_APPROVAL/SUCCEEDED/FAILED/REJECTED/INTERRUPTED`。
- `step_count`, `max_steps`: 步数约束。
- `summary`, `error`: 最终信息。
- `created_at`, `updated_at`: 时间戳。

### ActionRecord

- `id`, `task_id`, `step_no`。
- `action_type`, `payload_json`。
- `guardrail_decision`, `guardrail_reason`。
- `tool_result_json`。
- `created_at`。

### Approval

- `id`, `task_id`, `action_id`。
- `status`: `PENDING/APPROVED/REJECTED`。
- `reason`, `decided_at`。

### MemoryEntry

- `id`, `workspace_key`, `kind`, `content`, `tags`, `created_at`。
- `kind` 仅允许 `project_rule` 或 `task_summary`。

数据库不保存 API key。

## 8. 领域与机制设计

### 8.1 工具

读取文件、写入文件和运行 pytest。工具接口、输入模型和返回模型均由项目代码定义。

### 8.2 客观反馈信号

pytest 退出码和解析后的测试统计是主要反馈信号。`FeedbackParser` 由确定性代码实现，结果被 AgentLoop 强制回灌。

### 8.3 危险动作

路径越界、敏感文件访问、符号链接逃逸和任意命令被拒绝；测试文件或超大写入需要审批。Guardrail 与审批状态机均可在无 LLM 时测试。

### 8.4 记忆

项目约定和历史任务摘要存入 SQLite，通过标签/关键词和硬数量限制按需载入。存储与检索由项目代码实现。

### 8.5 重点维度：治理

主要贡献是多层治理：动作 schema、路径围栏、敏感文件策略、风险分级、HITL 状态机、执行前二次校验和审计记录。移除真实 LLM 后，可以直接构造动作验证允许、暂停、拒绝和状态转换。

## 9. 技术选型与理由

- Python 3.11+：用户熟悉，适合在截止时间内完成清晰模块和测试。
- FastAPI + Jinja2：用少量代码提供 API 与 WebUI，避免前后端双工程。
- Pydantic：严格解析 LLM 动作和配置。
- SQLite：无需外部服务，支持事务和可审计持久化。
- pytest：与目标领域一致，便于 TDD 和反馈解析。
- keyring：调用操作系统凭据存储，本地不落明文配置。
- OpenAI Python SDK：只使用单次模型 API，不使用任何 Agent runner。
- Docker：统一运行环境并支持云端部署。

WebUI 使用简洁的服务端模板，不引入复杂前端设计系统。由于 UI 仅为操作和审批控制台，不进行独立 SPA 或复杂视觉设计。

## 10. 配置设计

声明式配置包含：

- 允许的文件扩展名；
- 敏感文件模式；
- 文件与输出大小限制；
- pytest 超时；
- 最大 Agent 步数；
- 自动允许和需要审批的规则；
- OpenAI 模型标识。

安全默认值内置于代码；外部 YAML 只能收紧或在验证后修改允许项，非法配置启动失败并给出明确错误。

## 11. 测试与机制演示

一键测试命令为 `pytest` 或 `make test`。核心测试全部注入 MockLLM，不访问网络。

必须覆盖：

- 动作解析和未知动作拒绝；
- 主循环顺序、上下文回灌和停机；
- 路径越界、敏感文件、符号链接逃逸；
- 测试文件写入暂停、批准前无副作用、批准后二次校验；
- 审批拒绝终止；
- pytest 失败解析和超时；
- MockLLM 收到失败反馈后改变动作；
- 最近测试未通过时拒绝成功结束；
- 步数上限；
- 记忆筛选和数量限制；
- Web API 创建、查询与审批。

机制演示脚本或测试固定复现：

1. `../outside.py` 被路径护栏拒绝；
2. MockLLM 先写入错误实现，pytest 失败，再写入正确实现并通过；
3. 测试文件写入进入等待，批准前文件不变，批准后执行。

## 12. 凭据与分发设计

### 本地运行

首次选择 OpenAI 模式时，如未配置 key，WebUI 引导隐藏录入并保存到 OS keyring。用户可以查看是否配置、更新或清除，但无法通过 UI 获取明文。

### Docker

提供 `Dockerfile`，可通过单条构建和运行命令启动。Mock 模式不需要凭据。真实模式优先从挂载的只读 secret 文件读取，兼容环境变量并说明风险。容器只挂载用户明确指定的工作区。

### 云端演示

公开 URL 默认只开放 Mock 模式和临时示例项目，避免远程用户访问服务器文件或提交真实 key。README 说明公开演示与本地完整模式的差异。

## 13. 验收标准

- 在全新环境安装依赖后可一键运行测试，且无需网络/API key。
- MockLLM 能驱动自研主循环完成至少一个多轮任务。
- 三类工具通过统一 Dispatcher 执行并返回结构化结果。
- Guardrail 对危险路径给出确定性拒绝。
- 需审批动作在批准前没有文件副作用。
- pytest 失败被解析、保存并出现在下一次 MockLLM 输入中。
- 测试未通过时 LLM 的 `finish` 不能使任务成功。
- API key 不出现在源码、数据库、日志、测试快照或 Git 历史中。
- WebUI 可创建 Mock 任务、查看时间线、处理审批和查看结果。
- Docker 镜像可构建并启动 WebUI。
- `.gitlab-ci.yml` 包含名为 `unit-test` 的 job，最后一次流水线通过。
- 提供可访问的公开 WebUI URL，公共实例不能访问任意服务器路径。

## 14. 风险与未决事项

- GPT-5.6 的实际 API 模型标识和账户权限必须在用户账户中验证，因此模型名保持可配置。
- 7 小时期限使云部署、远程仓库 PR 和 CI 成为高风险环节，应优先保证确定性核心机制与文档证据。
- pytest 文本格式可能随插件变化；首版以退出码为权威，统计解析失败时保留原始截断输出。
- Windows keyring 在无桌面凭据后端的容器中不可用，因此容器使用 secret 文件/平台 Secret。
- 公共云端不能安全操作访问者本地代码，故只演示内置临时项目；本地模式才支持用户工作区。
- 课程文件同时出现 GitHub PR 与 NJU Git/GitLab CI 要求。项目将以 NJU GitLab 最终提交和 `.gitlab-ci.yml` 为准，并尽可能保留 GitHub 镜像或 PR 证据；若时间允许，应向教师确认。

