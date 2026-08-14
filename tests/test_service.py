from pathlib import Path

import pytest

from safeloop.models import TaskStatus


def test_rejects_second_active_task(service_factory, tmp_path: Path) -> None:
    service, _ = service_factory(tmp_path, [])
    with pytest.raises(RuntimeError, match="active task"):
        service.create_task("another", tmp_path, "mock", 8)


def test_rejects_missing_workspace(service_factory, tmp_path: Path) -> None:
    service, task_id = service_factory(tmp_path, [])
    service.repository.update_task(task_id, status=TaskStatus.FAILED)
    with pytest.raises(ValueError, match="workspace"):
        service.create_task("another", tmp_path / "missing", "mock", 8)


def test_public_demo_rejects_openai_and_arbitrary_workspace(
    service_factory,
    tmp_path: Path,
) -> None:
    service, task_id = service_factory(tmp_path, [], public_demo=True)
    service.repository.update_task(task_id, status=TaskStatus.FAILED)
    with pytest.raises(ValueError, match="Mock"):
        service.create_task("another", tmp_path, "openai", 8)
    other = tmp_path.parent / "other-workspace"
    other.mkdir(exist_ok=True)
    with pytest.raises(ValueError, match="public demo workspace"):
        service.create_task("another", other, "mock", 8)


def test_background_start_runs_task_to_terminal_state(
    service_factory,
    tmp_path: Path,
) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_ok.py").write_text(
        "def test_ok():\n    assert True\n",
        encoding="utf-8",
    )
    service, task_id = service_factory(
        tmp_path,
        [
            {"type": "run_tests", "target": "tests/test_ok.py"},
            {"type": "finish", "summary": "done"},
        ],
    )
    worker = service.start(task_id)
    worker.join(timeout=15)
    assert worker.is_alive() is False
    assert service.get_task(task_id).status is TaskStatus.SUCCEEDED
