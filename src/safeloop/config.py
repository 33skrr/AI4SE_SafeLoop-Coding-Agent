"""Validated application settings."""

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


DEFAULT_ALLOWED_EXTENSIONS = (
    ".py",
    ".toml",
    ".ini",
    ".cfg",
    ".txt",
    ".md",
    ".yaml",
    ".yml",
)
DEFAULT_SENSITIVE_PATTERNS = (
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    ".git/config",
)


class Settings(BaseModel):
    """Safe defaults for the agent loop and its controlled tools."""

    model_config = ConfigDict(extra="forbid")

    max_steps: int = Field(default=8, ge=1, le=20)
    max_read_bytes: int = Field(default=65_536, gt=0, le=65_536)
    max_write_bytes_without_approval: int = Field(
        default=65_536,
        gt=0,
        le=65_536,
    )
    max_write_bytes: int = Field(default=1_048_576, gt=0, le=1_048_576)
    max_tool_output_chars: int = Field(default=20_000, gt=0, le=20_000)
    pytest_timeout_seconds: int = Field(default=30, gt=0, le=30)
    allowed_extensions: tuple[str, ...] = DEFAULT_ALLOWED_EXTENSIONS
    sensitive_patterns: tuple[str, ...] = DEFAULT_SENSITIVE_PATTERNS
    openai_model: str | None = None
    public_demo: bool = False

    @model_validator(mode="after")
    def validate_write_limits(self) -> "Settings":
        if self.max_write_bytes_without_approval > self.max_write_bytes:
            raise ValueError(
                "max_write_bytes_without_approval cannot exceed max_write_bytes"
            )
        return self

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
        if not set(normalized).issubset(DEFAULT_ALLOWED_EXTENSIONS):
            raise ValueError("allowed_extensions can only restrict secure defaults")
        return tuple(normalized)

    @field_validator("sensitive_patterns", mode="before")
    @classmethod
    def preserve_sensitive_defaults(cls, value: object) -> tuple[str, ...]:
        if not isinstance(value, (list, tuple)):
            raise ValueError("sensitive_patterns must be a sequence")
        normalized = tuple(
            pattern.strip()
            for pattern in value
            if isinstance(pattern, str) and pattern.strip()
        )
        if len(normalized) != len(value):
            raise ValueError("sensitive patterns must be non-empty strings")
        missing = set(DEFAULT_SENSITIVE_PATTERNS).difference(normalized)
        if missing:
            raise ValueError("sensitive_patterns cannot remove secure defaults")
        return tuple(dict.fromkeys(normalized))


def load_settings(path: str | Path) -> Settings:
    """Load a YAML mapping and validate it as application settings."""

    with Path(path).open(encoding="utf-8") as stream:
        payload = yaml.safe_load(stream)
    return Settings.model_validate(payload)
