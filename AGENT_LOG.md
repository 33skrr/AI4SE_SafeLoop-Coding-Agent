# Agent Log

## 2026-08-14 - Requirements intake

- Task: project scoping.
- Skills: none during initial assignment reading; later installed Superpowers as required by the course.
- Context: merged the common requirements with the Coding Agent Harness requirements.
- Human intervention: user selected Python, planned GPT-5.6, and reported a seven-hour deadline.
- Lesson: delivery constraints require a narrow Python-only scope and deterministic MockLLM path.

## 2026-08-14 - Superpowers installation verification

- Task: environment setup.
- Skill: `using-superpowers`.
- Result: after restarting Codex, the Superpowers plugin exposed brainstorming, planning, TDD, worktree, subagent, review, and completion skills.
- Human intervention: user installed the plugin and restarted Codex.
- Lesson: skill availability must be verified in the active session rather than inferred from an installation claim.

## 2026-08-14 - Brainstorming rounds

- Task: SPEC design.
- Skill: `brainstorming`.
- Key decisions: Python-only; automatic normal source edits with governed dangerous actions; MockLLM and optional OpenAI modes; minimal operator WebUI; modular single process with SQLite.
- Human intervention: user selected each option and confirmed four design sections.
- Lesson: governance can be both the main engineering contribution and the most reliable offline demonstration target.

## 2026-08-14 - Specification written

- Task: write approved design.
- Skill: `brainstorming`.
- Outputs: `SPEC.md`, `SPEC_PROCESS.md`, and `docs/superpowers/specs/2026-08-14-safeloop-design.md`.
- Human intervention: pending written-spec review.
- Lesson: the public deployment must use a fixed temporary demo workspace; allowing arbitrary server paths would contradict the threat model.

## 2026-08-14 - Specification migration

- Task: move the approved specification artifacts into the delivery repository.
- Skill: `using-superpowers`.
- Result: copied `SPEC.md`, `SPEC_PROCESS.md`, `AGENT_LOG.md`, and the Superpowers design document; all four destination SHA-256 hashes match their sources.
- Human intervention: user identified the original specification directory and requested continuation in the current repository.
- Lesson: byte-level verification avoids silently carrying forward the console's incorrect text-decoding display.

## 2026-08-14 - Implementation plan written

- Task: turn the approved SafeLoop design into an executable TDD plan.
- Skill: `writing-plans`.
- Result: created `PLAN.md` with twelve testable tasks, exact file boundaries, verification commands, commit checkpoints, and an explicit cold-start review gate.
- Human intervention: execution strategy remains to be selected after plan review.
- Lesson: the system is best planned as one integrated feedback loop with independently testable increments rather than disconnected subsystem projects.
## 2026-08-14 - Implementation and acceptance

- Skills used: `using-superpowers`, `brainstorming`, `writing-plans`,
  `using-git-worktrees`, `test-driven-development`, `systematic-debugging`,
  `subagent-driven-development`, `requesting-code-review`,
  `verification-before-completion`, and `finishing-a-development-branch`.
- Result: Tasks 1-11 implemented in focused commits. Final local suite:
  `94 passed, 1 skipped`; credential scan returned `NO_MATCHES`; deterministic
  demo and editable install completed successfully.
- Human intervention: user selected subagent-driven execution and later asked
  for status; no API key or remote deployment was supplied.
- Review outcome: focused Task 9 review found and led to the loopback peer and
  Referer fixes in `c24f61e`. The first cold-start attempt did not return and
  no result was fabricated; a later isolated SPEC/PLAN-only review completed
  and is recorded below.
- Environment limits: Docker is not installed, so image and container smoke
  checks remain unavailable; GitLab and public URL checks were not exercised.
- Lesson: Windows SQLite connections must be closed explicitly when demos use
  temporary directories; the repository connection context now owns closure.

## 2026-08-14 - Cold-start specification review and reflection

- Task: complete the required SPEC/PLAN-only cold-start gate and document the engineering reflection.
- Skills: `using-superpowers`, `receiving-code-review`, `writing-plans`, `brainstorming`, and `verification-before-completion`.
- Review method: a fresh isolated task (`01a000d7-d97c-7e60-bbdd-44c611cc17dd`) read only `SPEC.md` and `PLAN.md`; no implementation, tests, README, history, commands, or file edits were allowed.
- Result: the reviewer returned 14 confirmed gaps: pytest trust boundary, stale test evidence, public deployment isolation, hard limits, configuration safety envelope, approval CAS/preimages, database/filesystem atomicity, single-active-task atomicity, symlink revalidation, feedback-dependent actions, history/external acceptance coverage, error/timestamp semantics, credential precedence, and plan-status ambiguity.
- Documentation changes: recorded the exact findings and dispositions in `SPEC_PROCESS.md`; amended `SPEC.md` and `PLAN.md`; added Task 13 for implementation and external release remediation; added `REFLECTION.md`.
- Human intervention: user supplied the final delivery checklist and requested the reflection questions; the public URL and GitLab pass remain unverified external requirements.
- Lesson: a cold-start reviewer is most useful before implementation. Documentation amendments define the next engineering work but do not by themselves prove the newly specified behavior.

## 2026-08-15 - Task 13 cold-start remediation

- Task: implement the cold-start review amendments and close the independent code-review findings.
- Skills: `using-superpowers`, `executing-plans`, `test-driven-development`, `systematic-debugging`, `receiving-code-review`, and `verification-before-completion`.
- TDD result: added failing regressions for configuration relationships, blank workspaces, public path redaction, symlink chains, persisted workspace revisions, bounded raw action audits, SHA-256 restart reconciliation, complete risk reasons, feedback-dependent demonstration, approval CAS concurrency, atomic approval execution claims, stale approvals after denial/restart, stale WebUI evidence, and DNS-rebinding Host checks; all executable regressions turned green.
- Implementation result: successful writes atomically persist their result and increment a task revision; pytest evidence records that revision; restart recovery compares intended and observed hashes without replay; approval, task, and action execution states are claimed in one transaction; actions persist all guardrail reasons; public task payloads redact server paths; local state changes require loopback peer and Host; wheel package data is present.
- Verification: full suite `126 passed, 3 skipped`; focused suites `61 passed, 3 skipped`, `20 passed`, and `25 passed`; deterministic demo succeeded; wheel SHA-256 `2bc6d624f4368a2b18784c5243e79ec50cb7956fd275c3a2092ed5810d347e51`; current-tree and reachable-history strict credential scans returned zero matches; `git diff --check` passed after documentation edits.
- Environment limits: Docker is unavailable, only a GitHub remote is configured, no NJU GitLab pipeline was run, and no public deployment URL was tested.
- Human intervention: the user asked to continue the first required project item; no credentials, deployment target, or external CI authorization were supplied.
- Lesson: persisting freshness and recovery metadata is necessary because an in-memory invalidation can make the loop correct while leaving the audit API misleading after restart.
