"""Application configuration loaded once at the composition root."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field

from pydantic import SecretStr


@dataclass(frozen=True)
class Config:
    """Immutable bundle of every configurable value in the application."""

    hevy_api_key: SecretStr
    openai_api_key: SecretStr
    truecoach_password: SecretStr
    dropbox_access_token: SecretStr
    email: str
    database_url: str = "sqlite:///fitness_tracker.db"
    hevy_web_api_key: SecretStr = field(default_factory=lambda: SecretStr(""))
    concept2_access_token: SecretStr = field(default_factory=lambda: SecretStr(""))
    vesync_email: str | None = None
    vesync_password: SecretStr = field(default_factory=lambda: SecretStr(""))
    vesync_athlete_mode: bool = False
    llm_model: str = "gpt-4o-mini-2024-07-18"
    llm_temperature: float = 0.0
    llm_max_tokens: int = 150

    @classmethod
    def required_env_vars(cls) -> tuple[str, ...]:
        """Return the required environment variable names.

        Returns:
            tuple[str, ...]: Required names in stable display order.
        """
        return (
            "DROPBOX_ACCESS_TOKEN",
            "EMAIL",
            "HEVY_API_KEY",
            "OPENAI_API_KEY",
            "TRUECOACH_PASSWORD",
        )

    @classmethod
    def from_env(cls) -> Config:
        """Read the environment injected by Varlock and validate required settings.

        Returns:
            Config: Fully populated application configuration.
        """
        missing = [name for name in cls.required_env_vars() if not os.environ.get(name)]
        if missing:
            sys.exit(
                "Missing required environment variables:\n"
                + "\n".join(f"  - {name}" for name in missing)
            )
        return cls(
            hevy_api_key=SecretStr(os.environ["HEVY_API_KEY"]),
            concept2_access_token=SecretStr(os.environ.get("CONCEPT2_ACCESS_TOKEN", "")),
            hevy_web_api_key=SecretStr(os.environ.get("HEVY_WEB_API_KEY", "")),
            openai_api_key=SecretStr(os.environ["OPENAI_API_KEY"]),
            truecoach_password=SecretStr(os.environ["TRUECOACH_PASSWORD"]),
            dropbox_access_token=SecretStr(os.environ["DROPBOX_ACCESS_TOKEN"]),
            email=os.environ["EMAIL"],
            database_url=os.environ.get("DATABASE_URL", cls.database_url),
            vesync_email=os.environ.get("VESYNC_EMAIL"),
            vesync_password=SecretStr(os.environ.get("VESYNC_PASSWORD", "")),
            vesync_athlete_mode=os.environ.get("VESYNC_ATHLETE_MODE", "false").lower()
            in {"true", "1"},
        )
