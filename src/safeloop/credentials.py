"""Credential lookup without plaintext status or persistence in application data."""

from collections.abc import Mapping
import os
from pathlib import Path
from typing import Any

import keyring


class CredentialStore:
    SERVICE = "safeloop"
    USERNAME = "openai-api-key"

    def __init__(
        self,
        *,
        keyring_backend: Any = keyring,
        secret_file: Path | None = None,
        environ: Mapping[str, str] | None = None,
        public_demo: bool = False,
    ) -> None:
        self.keyring_backend = keyring_backend
        self.environ = environ if environ is not None else os.environ
        configured_secret = self.environ.get("SAFELOOP_OPENAI_SECRET_FILE")
        self.secret_file = (
            Path(secret_file)
            if secret_file is not None
            else Path(configured_secret) if configured_secret else None
        )
        self.public_demo = public_demo

    def get(self) -> str | None:
        value, _ = self._resolve()
        return value

    def status(self) -> dict[str, bool | str | None]:
        value, source = self._resolve()
        return {
            "configured": value is not None,
            "source": source,
            "read_only": source in {"secret_file", "environment"},
        }

    def set(self, value: str) -> None:
        if self.public_demo:
            raise PermissionError("credential changes are disabled in public demo mode")
        secret = value.strip()
        if not secret:
            raise ValueError("credential must not be empty")
        self.keyring_backend.set_password(self.SERVICE, self.USERNAME, secret)

    def clear(self) -> None:
        if self.public_demo:
            raise PermissionError("credential changes are disabled in public demo mode")
        try:
            existing = self.keyring_backend.get_password(self.SERVICE, self.USERNAME)
            if existing is not None:
                self.keyring_backend.delete_password(self.SERVICE, self.USERNAME)
        except Exception as exc:
            raise RuntimeError("could not clear keyring credential") from exc

    def _resolve(self) -> tuple[str | None, str | None]:
        if self.secret_file is not None and self.secret_file.is_file():
            try:
                value = self.secret_file.read_text(encoding="utf-8").strip()
            except OSError:
                value = ""
            if value:
                return value, "secret_file"

        try:
            value = self.keyring_backend.get_password(self.SERVICE, self.USERNAME)
        except Exception:
            value = None
        if value and value.strip():
            return value.strip(), "keyring"

        value = self.environ.get("OPENAI_API_KEY", "").strip()
        if value:
            return value, "environment"
        return None, None
