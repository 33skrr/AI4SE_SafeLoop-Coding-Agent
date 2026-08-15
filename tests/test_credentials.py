from pathlib import Path

import pytest

from safeloop.credentials import CredentialStore


def test_credential_status_never_returns_plaintext(fake_keyring) -> None:
    store = CredentialStore(keyring_backend=fake_keyring, environ={})
    store.set("placeholder-secret")
    assert store.status() == {
        "configured": True,
        "source": "keyring",
        "read_only": False,
    }
    assert "placeholder-secret" not in repr(store.status())
    store.clear()
    assert store.status() == {
        "configured": False,
        "source": None,
        "read_only": False,
    }


def test_credential_precedence_is_secret_keyring_then_environment(
    fake_keyring,
    tmp_path: Path,
) -> None:
    secret = tmp_path / "openai-secret"
    secret.write_text("sk-file\n", encoding="utf-8")
    fake_keyring.set_password("safeloop", "openai-api-key", "sk-keyring")
    store = CredentialStore(
        keyring_backend=fake_keyring,
        secret_file=secret,
        environ={"OPENAI_API_KEY": "sk-env"},
    )
    assert store.get() == "sk-file"
    assert store.status() == {
        "configured": True,
        "source": "secret_file",
        "read_only": True,
    }
    secret.unlink()
    assert store.get() == "sk-keyring"
    fake_keyring.delete_password("safeloop", "openai-api-key")
    assert store.get() == "sk-env"
    assert store.status()["read_only"] is True


def test_keyring_mutation_does_not_mask_read_only_secret_source(
    fake_keyring,
    tmp_path: Path,
) -> None:
    secret = tmp_path / "openai-secret"
    secret.write_text("file-value\n", encoding="utf-8")
    store = CredentialStore(
        keyring_backend=fake_keyring,
        secret_file=secret,
        environ={},
    )

    store.set("keyring-fallback")
    assert store.get() == "file-value"
    assert store.status() == {
        "configured": True,
        "source": "secret_file",
        "read_only": True,
    }
    store.clear()
    assert store.get() == "file-value"


def test_public_demo_disables_mutating_credentials(fake_keyring) -> None:
    store = CredentialStore(
        keyring_backend=fake_keyring,
        environ={},
        public_demo=True,
    )
    with pytest.raises(PermissionError):
        store.set("sk-secret")
    with pytest.raises(PermissionError):
        store.clear()
