from pathlib import Path


def test_gitignore_excludes_credentials_and_runtime_data() -> None:
    text = Path(".gitignore").read_text(encoding="utf-8")
    for pattern in [".env", "*.db", "*.sqlite", "*.log", ".safeloop/"]:
        assert pattern in text


def test_gitlab_ci_has_unit_test_job() -> None:
    text = Path(".gitlab-ci.yml").read_text(encoding="utf-8")
    assert "unit-test:" in text
    assert "python -m pytest" in text


def test_docker_runs_public_demo_by_default() -> None:
    text = Path("Dockerfile").read_text(encoding="utf-8")
    assert "SAFELOOP_PUBLIC_DEMO=1" in text
    assert "uvicorn" in text


def test_python_package_includes_operator_console_assets() -> None:
    text = Path("pyproject.toml").read_text(encoding="utf-8")
    assert "[tool.setuptools.package-data]" in text
    assert 'templates/*.html' in text
    assert 'static/*.css' in text
