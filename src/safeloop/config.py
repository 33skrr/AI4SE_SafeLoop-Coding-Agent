"""Validated application settings."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator


class Settings(BaseModel):
    """Safe defaults for the agent loop and its controlled tools."""

    model_config = ConfigDict(extra="forbid")

    max_steps: int = Field(default=8, ge=1, le=20)
    max_read_bytes: int = Field(default=65_536, gt=0)
    max_write_bytes_without_approval: int = Field(default=65_536, gt=0)
    max_tool_output_chars: int = Field(default=20_000, gt=0)
    pytest_timeout_seconds: int = Field(default=30, gt=0)
    allowed_extensions: tuple[str, ...] = (
        ".py",
        ".toml",
        ".ini",
        ".cfg",
        ".txt",
        ".md",
        ".yaml",
        ".yml",
    )
    sensitive_patterns: tuple[str, ...] = (
        ".env",
        ".env.*",
        "*.pem",
        "*.key",
        ".git/config",
    )
    openai_model: str | None = None
    public_demo: bool = False

    @field_validator("allowed_extensions", mode="before")
    @classmethod
    def normalize_allowed_extensions(cls, value: object) -> tuple[str, ...]:
        if not isinstance(value, (list, tuple)):
            raise ValueError("allowed_extensions must be a sequence")
        normalized = []
        for extension in value:
            if not isinstance(extension, str) or not extension.strip():
                raise ValueError("allowed extensions must be non-empty strings")
            item = extension.strip().lower()
            if not item.startswith("."):
                item = f".{item}"
            if item not in normalized:
                normalized.append(item)
        return tuple(normalized)


def load_settings(path: str | Path) -> Settings:
    """Load a YAML mapping and validate it as application settings."""

    with Path(path).open(encoding="utf-8") as stream:
        payload = yaml.safe_load(stream)
    return Settings.model_validate(payload)
