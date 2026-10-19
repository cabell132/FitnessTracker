"""Validated frozen evaluation cases and decision responses."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, JsonValue, model_validator

MODEL = "typesafe/jev-1.13"


class Question(BaseModel):
    """A bounded, text-only judgment sent to TypeSafe."""

    model_config = ConfigDict(extra="forbid")
    type: Literal["choice", "noul"]
    instructions: str
    criteria: dict[str, str] | None = None


class Case(BaseModel):
    """An independently labeled case; only state/questions enter the request."""

    model_config = ConfigDict(extra="forbid", strict=True)
    id: str
    cohort: Literal["real", "synthetic"]
    task: Literal["execution_mode", "template_choice", "timer_purpose", "set_role"]
    workout_id: int | None = None
    source_paths: list[str]
    label_basis: str
    state: dict[str, JsonValue]
    questions: dict[str, Question]
    expected: dict[str, str | bool]

    @model_validator(mode="after")
    def validate_labels(self) -> Case:
        """Reject missing labels and labels outside the offered answer set.

        Returns:
            Case: This case after label validation.

        Raises:
            ValueError: Source evidence, labels or answer values fail validation.
        """
        if not self.questions or self.questions.keys() != self.expected.keys():
            message = "Every question must have exactly one reference label"
            raise ValueError(message)
        for key, question in self.questions.items():
            expected = self.expected[key]
            if question.type == "choice":
                if not question.criteria or expected not in question.criteria:
                    message = "Choice label must be among the offered options"
                    raise ValueError(message)
            elif not isinstance(expected, bool):
                message = "Noul reference must be a boolean"
                raise ValueError(message)
        return self


class Answer(BaseModel):
    """Validated fields needed for scoring; never retain arbitrary API errors."""

    type: Literal["choice", "noul"]
    choice: str | None = None
    probabilities: dict[str, float] | None = None
    confidence: float | None = None
    noul: float | None = None


class Response(BaseModel):
    """Validated decision answers and usage returned by the provider."""

    model: str
    answers: dict[str, Answer]
    usage: dict[str, int | float]
    id: str | None = None
    provider: str | None = None
