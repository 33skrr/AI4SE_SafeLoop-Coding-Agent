from pathlib import Path

import pytest
from pydantic import ValidationError

from safeloop.config import Settings, load_settings


def test_secure_defaults_and_limits():
    settings = Settings()
    assert settings.max_steps == 8
    assert settings.max_read_bytes == 65536
    assert settings.pytest_timeout_seconds == 30
    assert ".py" in settings.allowed_extensions


def test_reject_out_of_range_step_limit():
    with pytest.raises(ValidationError):
        Settings(max_steps=21)


def test_normalizes_allowed_extensions():
    settings = Settings(allowed_extensions=("py", ".PY", ".py"))
    assert settings.allowed_extensions == (".py",)


def test_load_validated_yaml_overrides(tmp_path: Path):
    path = tmp_path / "safeloop.yaml"
    path.write_text(
        "max_steps: 4\npytest_timeout_seconds: 12\n", encoding="utf-8"
    )
    settings = load_settings(path)
    assert settings.max_steps == 4
    assert settings.pytest_timeout_seconds == 12


def test_yaml_rejects_unknown_settings(tmp_path: Path):
    path = tmp_path / "safeloop.yaml"
    path.write_text("arbitrary_shell: true\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        load_settings(path)
