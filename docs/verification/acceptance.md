# SafeLoop Acceptance Evidence

Date: 2026-08-15
OS: Microsoft Windows NT 10.0.26200.0 (AMD64)
Python: 3.12.13
Branch: `codex/safeloop-final`

## Local Commands

| Command | Exit | Evidence |
| --- | ---: | --- |
| `python -m pip install -e ".[test]"` | 0 | Editable installation completed. |
| `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --basetemp .safeloop-pytest-tmp\commit-final` | 0 | `126 passed, 3 skipped` in 21.32s. |
| focused boundary/feedback suite | 0 | `61 passed, 3 skipped` in 10.26s. |
| focused persistence/approval suite | 0 | `20 passed` in 3.60s. |
| focused credentials/WebUI/service suite | 0 | `25 passed` in 7.18s. |
| `.venv\Scripts\python.exe -m safeloop.demo` | 0 | `DENY/path_escape`; feedback `[false, true]`, correction observed failed feedback, status `SUCCEEDED`; approval `false -> true`. |
| strict current-tree credential-pattern scan | 0 | `WORKTREE_MATCH_FILES=0`. |
| strict reachable-history credential-pattern scan | 0 | `HISTORY_MATCH_FILE_REVISIONS=0`. |
| runtime credential-variable presence check | 0 | `OPENAI_API_KEY=UNSET`; `SAFELOOP_OPENAI_SECRET_FILE=UNSET`. |
| `git diff --check` after evidence update | 0 | No whitespace errors. |
| `GET http://127.0.0.1:8000/` on commit `8c436c9` | 0 | HTTP `200`; page contains `SafeLoop`. |
| local `POST /api/tasks` Mock smoke | 0 | Task `3fc9b769-ee76-4e19-b8d3-90f0fcda6b21` reached `SUCCEEDED` with 2 actions, fresh passing pytest evidence, and summary `Mock task completed`. |

The Windows default pytest temp location was inaccessible in this environment.
`PytestRunner` now disables the cache plugin and uses
`<workspace>/.safeloop-pytest-tmp`; controller verification uses the explicit
workspace-owned `--basetemp` shown above.

## Package Evidence

The network-isolated build attempt could not download its temporary
`setuptools` dependency. Re-running with the bundled local Python,
`setuptools 83.0.0`, and `--no-build-isolation` completed with exit 0. It
produced `safeloop-0.1.0-py3-none-any.whl` with SHA-256
`2bc6d624f4368a2b18784c5243e79ec50cb7956fd275c3a2092ed5810d347e51`.
The wheel contains all three Jinja templates and `safeloop/static/styles.css`.

## WebUI Evidence

The in-app browser created a real Mock task. It reached `SUCCEEDED` and showed
pytest feedback, the action timeline, guardrail decision, and final summary.
Desktop and `390x844` mobile layouts were inspected; the mobile audit table
uses an internal horizontal scroll region.

After the Task 13 remediation commit, a second API-level smoke test exercised
the running console at `127.0.0.1:8000`. The production service created a Mock
task against the repository workspace, ran pytest, persisted two actions, and
returned fresh passing test evidence before accepting `finish`.

## Specification Review Evidence

The required cold-start reviewer completed in isolated task
`01a000d7-d97c-7e60-bbdd-44c611cc17dd`, reading only `SPEC.md` and `PLAN.md`.
It returned 14 confirmed specification gaps; exact findings and the
before/after changes are recorded in `SPEC_PROCESS.md`. Task 13 local
remediation received a second independent code review and focused regressions.

## Unavailable External Checks

- Docker image build/run was not executed because Docker is not installed.
- No NJU GitLab remote is configured; only the GitHub `origin` exists, so the
  required GitLab pipeline was not triggered.
- No public URL or remote deployment was exercised.
