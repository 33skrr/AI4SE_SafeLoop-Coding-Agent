from pathlib import Path

from safeloop.models import ApprovalStatus, TaskStatus


def test_test_write_waits_without_side_effect(service_factory, tmp_path: Path) -> None:
    service, task_id = service_factory(
        tmp_path,
        [
            {
                "type": "write_file",
                "path": "tests/test_new.py",
                "content": "def test_new():\n    assert True\n",
            }
        ],
    )
    service.run_now(task_id)
    assert service.get_task(task_id).status is TaskStatus.WAITING_APPROVAL
    assert not (tmp_path / "tests" / "test_new.py").exists()
    approval = service.pending_approval(task_id)
    assert approval.risk_reasons == ("test_write",)
    assert approval.normalized_path == "tests/test_new.py"
    assert approval.preimage_exists is False
    assert approval.preimage_sha256 is None


def test_approved_action_is_revalidated_executed_and_loop_resumes(
    service_factory,
    tmp_path: Path,
) -> None:
    service, task_id = service_factory(
        tmp_path,
        [
            {
                "type": "write_file",
                "path": "tests/test_new.py",
                "content": "def test_new():\n    assert True\n",
            },
            {"type": "run_tests", "target": "tests/test_new.py"},
            {"type": "finish", "summary": "approved and passing"},
        ],
    )
    service.run_now(task_id)
    approval = service.pending_approval(task_id)
    service.approve(approval.id, "reviewed")
    assert (tmp_path / "tests" / "test_new.py").exists()
    assert service.get_task(task_id).status is TaskStatus.SUCCEEDED
    assert service.get_approval(approval.id).status is ApprovalStatus.APPROVED


def test_approval_revalidation_can_deny_changed_filesystem(
    service_factory,
    tmp_path: Path,
) -> None:
    service, task_id = service_factory(
        tmp_path,
        [
            {
                "type": "write_file",
                "path": "tests/test_new.py",
                "content": "def test_new():\n    assert True\n",
            }
        ],
    )
    service.run_now(task_id)
    approval = service.pending_approval(task_id)
    (tmp_path / "tests").rmdir()
    (tmp_path / "tests").write_text("not a directory", encoding="utf-8")
    service.approve(approval.id, "reviewed")
    task = service.get_task(task_id)
    assert task.status is TaskStatus.FAILED
    assert task.error == "approval_revalidation_failed"
    assert service.get_approval(approval.id).status is ApprovalStatus.STALE
    assert not (tmp_path / "tests" / "test_new.py").exists()


def test_approval_becomes_stale_when_target_changes(
    service_factory,
    tmp_path: Path,
) -> None:
    service, task_id = service_factory(
        tmp_path,
        [
            {
                "type": "write_file",
                "path": "tests/test_new.py",
                "content": "def test_new():\n    assert True\n",
            }
        ],
    )
    service.run_now(task_id)
    approval = service.pending_approval(task_id)
    target = tmp_path / "tests" / "test_new.py"
    target.write_text("changed while waiting\n", encoding="utf-8")

    service.approve(approval.id, "reviewed")

    assert service.get_approval(approval.id).status is ApprovalStatus.STALE
    replacement = service.pending_approval(task_id)
    assert replacement.id != approval.id
    assert service.get_task(task_id).status is TaskStatus.WAITING_APPROVAL
    assert target.read_text(encoding="utf-8") == "changed while waiting\n"


def test_rejection_terminates_task(service_factory, tmp_path: Path) -> None:
    service, task_id = service_factory(
        tmp_path,
        [
            {
                "type": "write_file",
                "path": "tests/test_new.py",
                "content": "x = 1\n",
            }
        ],
    )
    service.run_now(task_id)
    approval = service.pending_approval(task_id)
    service.reject(approval.id, "not allowed")
    task = service.get_task(task_id)
    assert task.status is TaskStatus.REJECTED
    assert task.error == "not allowed"
    assert service.get_approval(approval.id).status is ApprovalStatus.REJECTED
