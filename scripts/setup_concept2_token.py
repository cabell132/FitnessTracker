"""Prompt for a Concept2 token and save a locally encrypted Varlock reference."""

import getpass
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


def prompt_encrypted_token() -> str:
    """Read a hidden token and return only its encrypted Varlock reference.

    Returns:
        str: Device-local encrypted reference suitable for Varlock configuration.
    """
    executable = shutil.which("varlock")
    if executable is None:
        sys.exit("Install Varlock first, then run this script again.")

    token = getpass.getpass("Paste Concept2 token (hidden), then press Enter: ").strip()
    if not token or any(character.isspace() for character in token):
        sys.exit("Expected a nonempty token without whitespace; nothing saved.")
    result = subprocess.run(  # noqa: S603 -- resolved Varlock executable; token goes through stdin.
        [executable, "encrypt"], input=token, text=True, capture_output=True, check=False
    )
    reference = re.search(
        r'^SOME_SENSITIVE_KEY=(varlock\("local:[A-Za-z0-9+/=]+"\))\s*$',
        result.stdout,
        re.MULTILINE,
    )
    if result.returncode != 0 or reference is None:
        sys.exit("Varlock encryption failed or returned an unexpected format; nothing saved.")
    return reference.group(1)


def main() -> None:
    """Save a token without printing it or replacing existing configuration."""
    if not sys.stdin.isatty():
        sys.exit("Run this script in an interactive terminal so the token stays hidden.")
    destination = Path(__file__).resolve().parents[1] / ".env.local"
    existing = destination.read_text() if destination.exists() else ""
    if re.search(r"^\s*(?:export\s+)?CONCEPT2_ACCESS_TOKEN\s*=", existing, re.MULTILINE):
        sys.exit("CONCEPT2_ACCESS_TOKEN already exists in .env.local; left it unchanged.")
    reference = prompt_encrypted_token()

    prefix = "\n" if existing and not existing.endswith("\n") else ""
    entry = f"{prefix}\n# @sensitive\nCONCEPT2_ACCESS_TOKEN={reference}\n"
    descriptor = os.open(destination, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(descriptor, "w") as output:
        output.write(entry)
    sys.stdout.write(
        "Saved encrypted Concept2 token to .env.local. Ready for a read-only preview.\n"
    )


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nCancelled; nothing saved.")
