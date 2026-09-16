import pytest
from fitness_tracker.sync_review.workout_backfill_performed_work import _omitted_movement_names


@pytest.mark.parametrize(
    ("comment", "expected"),
    [
        ("W/o Bike", {"bike": "W/o Bike"}),
        ("2 Rounds w/o Bike", {"bike": "w/o Bike"}),
        ("2 Rounds\nwithout Bike", {"bike": "without Bike"}),
    ],
)
def test_omitted_movement_names_extracts_comment_suffixes(
    comment: str,
    expected: dict[str, str],
) -> None:
    assert _omitted_movement_names(comment) == expected
