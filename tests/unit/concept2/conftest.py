"""Small Concept2 source payloads for isolated client tests."""

import pytest


@pytest.fixture
def payload():
    return {
        "id": 123,
        "user_id": 42,
        "type": "skierg",
        "date": "2026-09-10 08:19:00",
        "date_utc": "2026-09-10 07:19:00",
        "timezone": "Europe/London",
        "time": 977,
        "distance": 400,
        "workout_type": "FixedDistanceSplits",
        "drag_factor": 154,
        "metadata": {"data": {"serial_number": "monitor-123", "pm_version": 5}},
        "workout": {"splits": [{"time": 247, "distance": 100}]},
        "future_field": {"keep": True},
    }
