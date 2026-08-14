# SafeLoop Acceptance Evidence

Date: 2026-08-14
OS: Microsoft Windows NT 10.0.26200.0 (AMD64)
Python: 3.12.13
Branch: `codex/safeloop-final`

## Local Commands

| Command | Exit | Evidence |
| --- | ---: | --- |
| `python -m pip install -e ".[test]"` | 0 | Editable installation completed. |
| `python -m pytest -q -p no:cacheprovider --basetemp .test-tmp\acceptance-full` | 0 | `94 passed, 1 skipped` in 14.09s. |
| focused credentials/WebUI tests | 0 | `14 passed` in 3.08s. |
| `python -m safeloop.demo` | 0 | `DENY/path_escape`; feedback `[false, true]` and `SUCCEEDED`; approval `false -> true`. |
| credential grep from `PLAN.md` | 0 | `NO_MATCHES`. |
| `GET http://127.0.0.1:8000/` after final restart | 0 | HTTP `200`. |

The Windows default pytest temp location was inaccessible in this environment.
`PytestRunner` now disables the cache plugin and uses
`<workspace>/.safeloop-pytest-tmp`; controller verification uses the explicit
workspace-owned `--basetemp` shown above.

## Package Evidence

`pip wheel . --no-deps --wheel-dir .test-tmp\wheel` completed with exit 0.
The wheel contains all three Jinja templates and `safeloop/static/styles.css`.

## WebUI Evidence

The in-app browser created a real Mock task. It reached `SUCCEEDED` and showed
pytest feedback, the action timeline, guardrail decision, and final summary.
Desktop and `390x844` mobile layouts were inspected; the mobile audit table
uses an internal horizontal scroll region.

## Specification Review Evidence

The required cold-start reviewer completed in isolated task
`01a000d7-d97c-7e60-bbdd-44c611cc17dd`, reading only `SPEC.md` and `PLAN.md`.
It returned 14 confirmed specification gaps; exact findings and the
before/after changes are recorded in `SPEC_PROCESS.md`. The resulting
implementation and external-release work is tracked as Task 13 in `PLAN.md`
and is not claimed complete by this local evidence.

## Unavailable External Checks

- Docker image build/run was not executed because Docker is not installed.
- GitLab CI was not triggered locally.
- No public URL or remote deployment was exercised.
