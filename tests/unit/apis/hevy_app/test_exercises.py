"""Tests for Hevy exercise template endpoints."""

from __future__ import annotations

from typing import Any

from fitness_tracker.apis.hevy_app.exercises import HevyAppExercises


class FakeSession:
    """Record requests made by an API resource."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def make_request(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)


def test_delete_custom_template_uses_web_endpoint() -> None:
    rest_session = FakeSession()
    web_session = FakeSession()
    exercises = HevyAppExercises(session=rest_session, web_session=web_session)

    result = exercises.delete_custom_template("template-1")

    assert result is None
    assert rest_session.calls == []
    assert web_session.calls == [
        {
            "method": "DELETE",
            "endpoint": "/custom_exercise_template/template-1",
        }
    ]
