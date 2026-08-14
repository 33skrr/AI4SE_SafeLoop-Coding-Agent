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

冷启动验证属于 `SPEC.md` 和 `PLAN.md` 完成后的下一道门槛，目前尚未执行。本文件不伪造第二智能体反馈；执行后必须补充它的暂停问题、错误解读、产出差距以及相应的 SPEC/PLAN 修改前后差异。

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

The required cold-start review was attempted with the intended scope of only
`SPEC.md` and `PLAN.md`, but the subagent channel did not return a review.
This document deliberately records no invented questions or findings, and no
specification or plan changes were made on the basis of unavailable feedback.
