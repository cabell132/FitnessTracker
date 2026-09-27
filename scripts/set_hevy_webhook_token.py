"""Generate and save a private Hevy webhook token when run by the operator."""

import os
import re
import secrets
import sys
import tempfile
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parents[1] / ".env.local"
ASSIGNMENT = re.compile(r"^HEVY_WEBHOOK_AUTH_TOKEN\s*=")


def save_token(path: Path, token: str) -> bool:  # noqa: PLR0915 - One atomic file update.
    """Save one token without changing other environment values.

    Args:
        path (Path): Gitignored local environment file.
        token (str): Newly generated URL-safe token.

    Returns:
        bool: True if saved, False if a token was already configured.

    Raises:
        ValueError: If the file is a symlink or contains duplicate entries.
    """
    if path.is_symlink():
        message = "Refusing to replace a symlinked environment file"
        raise ValueError(message)
    if path.exists():
        with path.open("r", encoding="utf-8", newline="") as source:
            contents = source.read()
    else:
        contents = ""
    lines = contents.splitlines(keepends=True)
    matches = [index for index, line in enumerate(lines) if ASSIGNMENT.match(line)]
    if len(matches) > 1:
        message = "Duplicate HEVY_WEBHOOK_AUTH_TOKEN entries; resolve them manually"
        raise ValueError(message)
    if matches:
        index = matches[0]
        if lines[index].split("=", 1)[1].strip():
            return False
        ending = "\r\n" if lines[index].endswith("\r\n") else "\n"
        lines[index] = f"HEVY_WEBHOOK_AUTH_TOKEN={token}{ending}"
    else:
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += "\n"
        lines.append(f"HEVY_WEBHOOK_AUTH_TOKEN={token}\n")

    descriptor, temporary_name = tempfile.mkstemp(prefix=".env.local.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as output:
            output.writelines(lines)
            output.flush()
            os.fsync(output.fileno())
        temporary.chmod(0o600)
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()
    return True


if __name__ == "__main__":
    try:
        saved = save_token(ENV_FILE, secrets.token_urlsafe(48))
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from None
    if saved:
        sys.stdout.write("Saved HEVY_WEBHOOK_AUTH_TOKEN in .env.local; value was not displayed.\n")
    else:
        sys.stdout.write("HEVY_WEBHOOK_AUTH_TOKEN is already set; no changes made.\n")
