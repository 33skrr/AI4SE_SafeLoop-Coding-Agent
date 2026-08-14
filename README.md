# SafeLoop Coding Agent Harness

SafeLoop is a governance-focused Python coding-agent harness. It accepts only
four typed actions (`read_file`, `write_file`, `run_tests`, and `finish`),
checks every action against deterministic workspace policy, records the full
audit trail in SQLite, and pauses risky test-file or large writes for human
approval. The operator console exposes the same service layer used by tests;
there is no arbitrary shell or command input.

## Architecture

`AgentLoop` asks an injected provider for one action at a time. `Guardrail`
resolves and validates paths before `ToolDispatcher` performs bounded file or
pytest operations. `Repository` persists tasks, actions, approvals, test
feedback, and small project memories. `TaskService` enforces one active task
and approval transitions. FastAPI and Jinja templates provide the local or
public-demo operator console. `MockLLM` makes the complete workflow
deterministic and offline; the OpenAI adapter is optional.

## Local Setup

Python 3.11 or newer is required.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[test]"
safeloop
```

On macOS or Linux, activate with `source .venv/bin/activate`. Open
`http://127.0.0.1:8000/`, enter an existing bounded workspace, select Mock,
and start a task. Mock mode needs no network or API key.

## OpenAI Provider

In local mode, set or replace the key through the operator console. SafeLoop
stores it through the operating-system keyring and its status endpoint returns
only whether a key exists and its source. Configure the model identifier with
`OPENAI_MODEL`, for example:

```powershell
$env:OPENAI_MODEL="gpt-5-mini"
safeloop
```

For headless private deployments, prefer a read-only secret file:

```powershell
$env:SAFELOOP_OPENAI_SECRET_FILE="C:\secrets\openai-key"
safeloop
```

`OPENAI_API_KEY` remains a compatibility input. Environment variables are
plaintext, process-visible compatibility inputs and are not the preferred
credential mechanism.

## Mechanism Demo

The offline demo constructs the production repository, policy, dispatcher,
loop, and service in temporary workspaces. It proves path escape denial,
failed-test feedback followed by correction, and approval before a test write:

```powershell
python -m safeloop.demo
```

## Tests

No test performs a network request or requires credentials:

```powershell
python -m pytest -q
```

On a Windows host whose system pytest temp directory is inaccessible, use a
workspace-owned directory:

```powershell
python -m pytest -q -p no:cacheprovider --basetemp .test-tmp\verify
```

## Docker

Build and run the default public demo:

```console
docker build -t safeloop:local .
docker run --rm -p 8000:8000 safeloop:local
```

The image runs as a non-root user. Public mode fixes the provider to Mock,
uses only `/tmp/safeloop/demo-workspace`, rejects arbitrary workspace paths,
and does not expose credential routes. Its runtime data disappears with the
container.

For a private local deployment, bind the listener to loopback, mount the
workspace, and mount the key read-only:

```console
docker run --rm -p 127.0.0.1:8000:8000 \
  -e SAFELOOP_PUBLIC_DEMO=0 \
  -e SAFELOOP_OPENAI_SECRET_FILE=/run/secrets/openai \
  -e OPENAI_MODEL=gpt-5-mini \
  -v /absolute/workspace:/workspace \
  -v /absolute/openai-key:/run/secrets/openai:ro \
  safeloop:local
```

Use `/workspace` in the task form. Do not expose private mode directly to an
untrusted network.

## Public and Private Modes

Public demo mode is intentionally fixed to Mock and one generated workspace;
credential endpoints are absent. Private mode accepts an operator-selected
existing workspace and can use Mock or OpenAI. Local credential and state
changes require a loopback peer, and browser state changes must match the
request origin.

## Threat Model

The model output is untrusted. SafeLoop rejects unknown actions, absolute or
escaping paths, symlink escapes, sensitive files, unsupported extensions, and
unapproved risky writes. Pytest is launched as an argument array with no shell,
a timeout, bounded output, disabled cache, and a workspace-owned temp path.
SQLite records decisions and results for later inspection. SafeLoop does not
sandbox Python tests from the host operating system; run untrusted repositories
inside an appropriately isolated container or virtual machine.
