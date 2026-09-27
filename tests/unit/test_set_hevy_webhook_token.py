"""The local token helper keeps unrelated secrets and refuses unsafe files."""

from pathlib import Path

import pytest

from scripts.set_hevy_webhook_token import save_token


def test_save_token_preserves_other_values_and_private_permissions(tmp_path: Path) -> None:
    env_file = tmp_path / ".env.local"
    env_file.write_text("OTHER_SECRET=keep-this\nHEVY_WEBHOOK_AUTH_TOKEN=\n", encoding="utf-8")
    env_file.chmod(0o644)

    assert save_token(env_file, "generated-token")
    assert env_file.read_text(encoding="utf-8") == (
        "OTHER_SECRET=keep-this\nHEVY_WEBHOOK_AUTH_TOKEN=generated-token\n"
    )
    assert env_file.stat().st_mode & 0o777 == 0o600
    assert not save_token(env_file, "replacement-token")
    assert "replacement-token" not in env_file.read_text(encoding="utf-8")


def test_save_token_refuses_symlink(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.write_text("OTHER_SECRET=keep-this\n", encoding="utf-8")
    env_file = tmp_path / ".env.local"
    env_file.symlink_to(target)

    with pytest.raises(ValueError, match="symlinked"):
        save_token(env_file, "generated-token")
    assert target.read_text(encoding="utf-8") == "OTHER_SECRET=keep-this\n"
