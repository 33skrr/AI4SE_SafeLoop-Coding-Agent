# SPEC Process

## 1. 方法与工具

本项目使用 Codex App 中安装的 Superpowers `brainstorming` 技能生成设计。流程遵守“先理解上下文、逐个提问、比较多个方案、分节确认设计、写入规约、自检、用户复核”的顺序。在设计确认前未创建实现代码。

## 2. 初始上下文

- 用户选择课程 A 类 Coding Agent Harness。
- 用户熟悉 Python，计划使用 GPT-5.6。
- 用户报告距离截止约 7 小时，因此必须严格控制范围。
- 工作目录最初只有空的 `outputs/` 和 `work/`，尚未初始化 Git。

## 3. Brainstorming 关键迭代

### 迭代 1：语言范围

**智能体问题：** 只支持 Python、支持多语言，还是只分析不修改？

**用户决策：** 选择仅支持 Python 项目。

**影响：** 放弃通用多语言工具链，把客观反馈固定为 pytest，降低实现与测试复杂度，同时保持 Coding Agent 的完整闭环。

### 迭代 2：普通修改与危险动作

**智能体问题：** 普通工作区修改自动执行、所有修改审批，还是只输出建议？

**用户决策：** 普通修改自动执行，危险操作才审批。

**影响：** Harness 保留实际自动化能力，同时将治理重点放在确定性路径围栏、敏感文件规则和 HITL 状态机。后续设计进一步明确：普通源代码写入允许，测试文件和超大写入需要审批，路径越界等直接拒绝。

### 迭代 3：真实模型与离线测试

**智能体问题：** 双模式、只用 MockLLM，还是强制真实模型？

**用户决策：** 选择 MockLLM + GPT-5.6 双模式。

**影响：** LLM 被抽象为可注入接口。所有核心测试和机制演示无需网络，真实模型只是同一接口的额外适配器。这使“移除真实 LLM 后机制仍可验证”的评分标准得到直接满足。

### 迭代 4：WebUI 范围

**智能体问题：** 最小操作台、完整 IDE，还是只有输入框？

**用户决策：** 选择最小操作台。

**影响：** UI 只承担任务输入、模式选择、动作时间线、审批和结果展示，不实现代码编辑器与文件树。这样既满足公开 WebUI 交付要求，也避免 UI 吞噬核心机制的开发时间。

## 4. 架构方案比较

### 方案 1：纯内存单进程

优点是最快；缺点是状态与记忆维度薄弱，重启丢失证据。

### 方案 2：模块化单进程 + SQLite

优点是六个 Harness 维度都能落地、模块可独立测试、无需外部基础设施。用户选择此方案。

### 方案 3：FastAPI + worker + Redis/Celery

更接近生产架构，但在 7 小时内会引入部署、状态同步和测试负担，因此被否决。

## 5. 分节确认

用户依次确认了：

1. 系统边界与组件架构；
2. 主循环、结构化动作和 pytest 反馈闭环；
3. 治理、审批、凭据与记忆；
4. WebUI、错误处理、测试、机制演示和分发。

## 6. AI 建议与人工判断

### 采纳的 AI 建议

- 选择治理作为主要贡献，因为其机制密集且可确定性单测。
- 将真实模型与 MockLLM 放在同一抽象层后面。
- 使用 SQLite 而不是额外服务保存任务、审批和审计。
- 公共云端只开放 Mock 模式和临时示例工作区，避免暴露服务器文件。

### 被用户选择否决或被范围控制排除的建议

- 多语言支持：时间与测试矩阵过大。
- 完整 Web IDE：偏离 Harness 核心。
- 异步队列和 Redis：部署复杂度高于本项目收益。
- 所有写入都审批：会削弱 Agent 的自动化闭环。

## 7. 对 Brainstorming 技能的阶段性反思

技能做得好的地方是强制逐项确认范围，尤其把“真实模型能运行”和“核心机制可离线验证”分离；它也阻止了在规约尚未清晰时直接编码。其不足是完整逐节确认会消耗紧迫截止时间，而且默认设计文档结构与课程指定 `SPEC.md` 有重复，需要将两套要求合并维护。

## 8. 冷启动验证状态

冷启动验证已于 2026-08-14 在独立 Codex 任务中完成。审查者只读取 `SPEC.md` 和 `PLAN.md`，没有读取实现、测试、README、其他文档或 Git 历史，也没有修改文件。完整问题、结论和处置见第 11 节。

## 9. 仓库迁移与实施计划

- 2026-08-14：将 `SPEC.md`、`SPEC_PROCESS.md`、`AGENT_LOG.md` 和 `docs/superpowers/specs/2026-08-14-safeloop-design.md` 从原规约目录迁移到交付仓库。
- 迁移后对四个文件执行 SHA-256 校验，结果与原文件一致，没有在迁移过程中改写规约内容。
- 使用 Superpowers `writing-plans` 技能生成根目录 `PLAN.md`。计划采用 TDD、小步验证和频繁提交，将实现拆为动作协议、治理、工具、持久化、Provider、主循环、审批、凭据、WebUI、机制演示、分发和验收十二个任务。
- 下一道门槛是计划自检完成后的执行方式选择；实现阶段必须使用 `subagent-driven-development` 或 `executing-plans`，并在宣称完成前使用 `verification-before-completion`。

## 10. Post-implementation review record (2026-08-14)

Task 9 received a focused specification review. The reviewer identified two
confirmed gaps: local credential routes trusted the attacker-controlled Host
header instead of the peer address, and a cross-site Referer was accepted when
Origin was absent. Regression tests were added first, then commit `c24f61e`
changed local state and credential routes to require a loopback peer and
normalized Referer into the existing origin comparison.

The earlier cold-start attempt did not return and no feedback was fabricated.
A later isolated Codex task completed the required SPEC/PLAN-only review; its
identity, exact findings, and resulting amendments are recorded below.

## 11. Cold-start SPEC/PLAN review (2026-08-14)

### 11.1 Isolation and prompt

- Codex task: `SafeLoop 冷启动规约审查`
- Task ID: `01a000d7-d97c-7e60-bbdd-44c611cc17dd`
- Isolated worktree: `C:\Users\26582\.codex\worktrees\e120\AI4SE_SafeLoop-Coding-Agent`
- Scope instruction: “严格只读取仓库根目录的 `SPEC.md` 和 `PLAN.md`；不要读取实现代码、README、测试、Git 历史、其他 docs，也不要执行命令或修改任何文件。”
- Review question: identify “会阻塞实现的歧义、不正确或未经说明的假设、缺失的验收覆盖、会以不同方式实现的行为”，按严重度给出位置、问题、影响和最小修订，并区分确认缺口与实现选择。

审查者没有提出需要等待用户回答的澄清问题，最终明确回答：**`SPEC.md` 和 `PLAN.md` 都需要修订。**

### 11.2 Exact confirmed findings

以下标题、严重度、位置和核心问题按审查者最终回复记录；处置列是主任务核验后的决定。

1. **P0｜错误安全假设：受控 pytest 并不等于受控执行。** 位置：`SPEC.md:103`、`SPEC.md:187`、`PLAN.md:340`。参数数组、`shell=False` 和路径围栏不能阻止被导入的 Python 代码读取外部文件、联网或启动进程。**处置：采纳。** 规约改为“本地工作区必须受信任”，公开模式只运行服务器生成代码，不再把 pytest 调用约束描述为沙箱。
2. **P0｜陈旧测试结果可以授权成功结束。** 位置：`SPEC.md:78`、`PLAN.md:567`。原规则允许“测试通过 -> 再次写代码 -> finish”。**处置：采纳。** 写入递增工作区修订并使旧测试失效，`finish` 只接受最后一次写入后的通过结果。
3. **P0｜公共部署是强制验收项，但计划没有部署步骤，也未定义共享实例隔离。** 位置：`SPEC.md:171`、`SPEC.md:366`、`PLAN.md:908`。**处置：采纳。** 保留课程要求的公开 URL，增加真实部署、外部健康检查和任务验证；公共模式改为每任务全新副本、拒绝客户端路径、终态清理和跨任务不可见。
4. **P1｜“超长内容”和硬上限没有可实现定义。** 位置：`SPEC.md:80`、`SPEC.md:97`、`SPEC.md:178`、`PLAN.md:140`。**处置：采纳。** 明确路径、目标/摘要、动作 JSON、读取、写入和工具输出上限，并区分 64 KiB 审批阈值与 1 MiB 无条件拒绝上限。
5. **P1｜配置“只能收紧”与计划中的普通校验不一致。** 位置：`SPEC.md:313`、`PLAN.md:167`。**处置：采纳。** 明确扩展名只能取默认子集、敏感模式只能增加、各上限不得突破安全包络；放宽只允许显式不安全本地模式，公共模式禁止。
6. **P1｜审批恢复缺少并发、幂等和工作区变更规则。** 位置：`SPEC.md:125`、`PLAN.md:642`。重复批准、批准/拒绝竞态、重启后旧批准和等待期间文件变化均未定义，单一 reason 也不能表达多风险。**处置：采纳。** 使用 compare-and-set、完整风险集合和目标预映像；变化后标记 `STALE`，`INTERRUPTED` 任务不能恢复旧审批。
7. **P1｜SQLite 无法保证数据库与文件副作用原子一致。** 位置：`SPEC.md:212`、`PLAN.md:642`。**处置：采纳。** 将保证缩小为数据库内部原子，增加执行阶段、原子文件替换和启动核对；不声称 SQLite 能回滚文件系统。
8. **P1｜单活动任务约束没有原子定义。** 位置：`SPEC.md:60`、`PLAN.md:642`。**处置：采纳。** 明确三个活动状态，并要求任务创建和活动槽占用在同一事务或进程锁完成，计划增加并发创建验收。
9. **P1｜路径检查与实际文件操作之间存在符号链接竞态。** 位置：`SPEC.md:116`、`PLAN.md:242`。**处置：采纳并限定威胁模型。** Guardrail 和工具执行都重新解析并拒绝符号链接链；并发恶意宿主仍由“受信任本地工作区/外部隔离”边界处理。
10. **P1｜验收没有证明“反馈导致动作改变”。** 位置：`SPEC.md:327`、`PLAN.md:526`。固定动作队列只证明反馈被传入。**处置：采纳。** 计划要求条件式 Mock 在观察到失败反馈后才返回修复动作，并对上下文断言。
11. **P1｜外部与凭据验收覆盖不足。** 位置：`SPEC.md:362`、`SPEC.md:365`、`PLAN.md:929`。工作树 grep 不能证明历史无 key，计划也没有实际运行 GitLab 流水线。**处置：采纳。** 增加所有可达提交、运行时数据扫描，以及推送、等待流水线、记录 URL/SHA/状态的外部步骤。
12. **P2｜若干状态和安全行为仍无确定答案。** 位置：`SPEC.md:90`、`SPEC.md:114`、`SPEC.md:205`。工具错误是否继续、空内容是否算删除、动作阶段时间戳均不明确。**处置：采纳。** 增加错误分类；已有非空文件被写空视为需审批的截断；补充判定、执行和反馈时间戳。
13. **P2｜凭据更新和清除的含义在多来源下不成立。** 位置：`SPEC.md:190`、`SPEC.md:343`、`PLAN.md:695`。**处置：采纳。** 固定 secret file > keyring > environment；状态报告有效来源和只读性，设置/清除只影响 keyring，不虚报有效凭据已变化。
14. **P2｜计划完成状态自相矛盾。** 位置：`PLAN.md:44`、`PLAN.md:969`。**处置：采纳。** 声明原复选框是不可变执行基线，末尾日期状态为权威，并新增 Task 13 跟踪审查后修复。

### 11.3 Implementation choices, not mandatory gaps

审查者另列四项“仅供考虑”：为连续 `DENY` 设置独立上限；pytest 统计解析失败时使用 `null/unknown`；写文件采用同目录临时文件和原子替换；默认只保存成功任务摘要。前两项保持为实现选择，没有写成强制规约；原子替换因确认的数据库/文件一致性缺口而采纳；失败摘要保留但必须标注为未验证，不能当作项目约定检索。

### 11.4 Before/after change log

- **Before:** pytest 被称为“受控”但没有信任前提。**After:** 明确它不是执行沙箱，本地代码受信任，公共代码由服务器生成。
- **Before:** 任意历史通过结果可以授权 `finish`。**After:** 测试证据绑定工作区修订，写入立即使旧结果失效。
- **Before:** 大小、审批、并发和持久化边界多为原则描述。**After:** 写入/动作/路径上限、CAS 审批、预映像、活动状态、执行阶段和恢复规则可直接测试。
- **Before:** 公开 URL、GitLab pass 和 Git 历史无凭据是声明，没有完整执行步骤。**After:** Task 13 明确推送、等待、记录和外部验证；缺少平台权限时必须报告未完成。
- **Before:** 固定 Mock 队列可以绕过“反馈改变动作”的实质。**After:** 条件式 Mock 必须观察失败反馈才产生修复动作。

这次审查发生在初版实现之后，因此修订规约不等于实现已经满足新要求。Task 13 是显式待办；在其测试、源码和外部证据完成前，不得把这些新条款记为已验收。

## 12. Task 13 remediation record (2026-08-15)

Task 13 followed explicit TDD cycles. Boundary tests first failed for the
write-limit invariant, blank local workspace, public approval path redaction,
persisted workspace revisions, oversized raw action auditing, recovery
reconciliation, complete approval reasons, feedback-dependent demonstration,
and DNS-rebinding Host validation. The implementation was changed only after
the expected failures were observed.

An independent implementation review then checked the uncommitted Task 13
diff against the amended SPEC and PLAN. Confirmed findings were: missing
workspace/test revisions, blanket failure of all `EXECUTING` actions on
restart, oversized raw payload persistence before validation, incomplete
multi-reason audit/UI presentation, blank-workspace fallback, public approval
path leakage, symlink acceptance inside the workspace, and the cross-field
write-limit gap. Each confirmed item received a focused regression. The
existing approval compare-and-set implementation passed a newly added
two-repository concurrency test without source changes.

The follow-up review found two remaining approval lifecycle gaps: a denied
revalidation left its approval `PENDING`, and approval/task/action transitions
were not claimed in one transaction. New regressions now require stale
terminal approvals on denial/restart and atomically transition
`PENDING + WAITING_APPROVAL + PENDING` to
`APPROVED + RUNNING + EXECUTING` before any file side effect.

Fresh local evidence after remediation is `126 passed, 3 skipped`. The skips
are Windows hosts where symlink creation is unavailable. The demo proves the
correction callback observed failed pytest feedback. The wheel contains all
templates and static CSS. Strict credential-pattern scans found zero matching
current files and zero matching file revisions across reachable Git history.
Docker, NJU GitLab CI, and a public deployment remain external incomplete
items and are not inferred from local success.
