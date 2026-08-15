from pathlib import Path

from safeloop.models import MemoryKind
from safeloop.storage import Repository


def test_memory_search_is_deterministic_and_limited(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "safeloop.db")
    for index in range(8):
        repo.add_memory(
            "workspace",
            MemoryKind.PROJECT_RULE,
            f"pytest rule {index}",
            ["pytest"],
        )
    results = repo.search_memories("workspace", "pytest failure", limit=5)
    assert len(results) == 5
    assert [item.content for item in results] == [
        f"pytest rule {index}" for index in range(7, 2, -1)
    ]


def test_memory_search_prefers_more_matching_terms(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "safeloop.db")
    repo.add_memory("workspace", MemoryKind.PROJECT_RULE, "pytest", ["test"])
    repo.add_memory(
        "workspace",
        MemoryKind.TASK_SUMMARY,
        "pytest timeout recovery",
        ["failure"],
    )
    results = repo.search_memories("workspace", "pytest failure", limit=5)
    assert results[0].content == "pytest timeout recovery"


def test_memory_search_does_not_cross_workspaces(tmp_path: Path) -> None:
    repo = Repository(tmp_path / "safeloop.db")
    repo.add_memory("one", MemoryKind.PROJECT_RULE, "pytest one", ["pytest"])
    repo.add_memory("two", MemoryKind.PROJECT_RULE, "pytest two", ["pytest"])
    results = repo.search_memories("one", "pytest", limit=5)
    assert [item.workspace_key for item in results] == ["one"]
