import json

import pytest

from scripts.provision_milvus_worker_identity import (
    ROLE,
    SERVICE_ACCOUNT,
    TOKEN_ENVIRONMENT_KEY,
    _write_token,
    provision_identity,
)


class _Client:
    def __init__(self) -> None:
        self.users: list[str] = []
        self.roles: list[str] = []
        self.calls: list[tuple[str, str, str | None]] = []

    def list_users(self) -> list[str]:
        return self.users

    def list_roles(self) -> list[str]:
        return self.roles

    def create_user(self, *, user_name: str, password: str) -> None:
        self.calls.append(("create_user", user_name, password))
        self.users.append(user_name)

    def create_role(self, *, role_name: str) -> None:
        self.calls.append(("create_role", role_name, None))
        self.roles.append(role_name)

    def grant_role(self, *, user_name: str, role_name: str) -> None:
        self.calls.append(("grant_role", user_name, role_name))


def test_provisions_exact_worker_identity_without_collection_privileges() -> None:
    client = _Client()

    assert provision_identity(client=client, password="x" * 32)

    assert client.calls == [
        ("create_user", SERVICE_ACCOUNT, "x" * 32),
        ("create_role", ROLE, None),
        ("grant_role", SERVICE_ACCOUNT, ROLE),
    ]
    assert all("privilege" not in call[0] for call in client.calls)


def test_refuses_to_rotate_existing_identity() -> None:
    client = _Client()
    provision_identity(client=client, password="x" * 32)

    assert not provision_identity(client=client, password="y" * 32)
    assert len(client.calls) == 3


def test_writes_token_only_to_local_env_and_private_artifact(tmp_path) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text("OTHER=value\n", encoding="utf-8")
    credentials_path = tmp_path / "private" / "identity.json"

    _write_token(env_path=env_path, credentials_path=credentials_path, password="x" * 32)

    assert f"{TOKEN_ENVIRONMENT_KEY}={SERVICE_ACCOUNT}:{'x' * 32}" in env_path.read_text(
        encoding="utf-8"
    )
    payload = json.loads(credentials_path.read_text(encoding="utf-8"))
    assert payload["collection_privileges"] == []
    with pytest.raises(ValueError, match=TOKEN_ENVIRONMENT_KEY):
        _write_token(env_path=env_path, credentials_path=tmp_path / "another.json", password="y" * 32)
