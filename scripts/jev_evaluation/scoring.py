"""Score bounded decision answers against independent reference labels."""

from math import isclose

from pydantic import JsonValue

from scripts.jev_evaluation.models import Answer, Case, Question, Response


def score(case: Case, response: Response) -> list[dict[str, JsonValue]]:
    """Score decisions; Noul uses an explicitly fixed 0.5 threshold.

    Args:
        case (Case): Frozen case with independent reference labels.
        response (Response): Validated provider response.

    Returns:
        list[dict[str, JsonValue]]: Per-question agreement and probability measurements.

    Raises:
        ValueError: Source evidence, labels or answer values fail validation.
    """
    rows: list[dict[str, JsonValue]] = []
    for key, question in case.questions.items():
        answer = response.answers[key]
        if answer.type != question.type:
            message = "Answer primitive differs from question primitive"
            raise ValueError(message)
        if answer.type == "noul":
            if answer.noul is None or not 0 <= answer.noul <= 1:
                message = "Invalid Noul probability"
                raise ValueError(message)
            predicted: str | bool = answer.noul >= 0.5
            strength = max(answer.noul, 1 - answer.noul)
            brier: float | None = (answer.noul - int(case.expected[key])) ** 2
        else:
            predicted, strength = _choice_prediction(answer, question)
            brier = None
        rows.append(
            {
                "case_id": case.id,
                "cohort": case.cohort,
                "task": case.task,
                "workout_id": case.workout_id,
                "question_id": key,
                "expected": case.expected[key],
                "predicted": predicted,
                "correct": predicted == case.expected[key],
                "selected_probability": strength,
                "confidence": answer.confidence,
                "brier": brier,
            }
        )
    return rows


def _choice_prediction(answer: Answer, question: Question) -> tuple[str, float]:
    """Validate the full distribution before selecting the offered Choice.

    Args:
        answer (Answer): Provider answer for the offered question.
        question (Question): Question with its permitted answer options.

    Returns:
        tuple[str, float]: Selected choice and its probability.

    Raises:
        ValueError: Source evidence, labels or answer values fail validation.
    """
    probabilities = answer.probabilities or {}
    if set(probabilities) != set(question.criteria or {}):
        message = "Choice distribution differs from offered options"
        raise ValueError(message)
    if not all(0 <= value <= 1 for value in probabilities.values()):
        message = "Invalid Choice probability"
        raise ValueError(message)
    if not isclose(sum(probabilities.values()), 1, abs_tol=0.01):
        message = "Choice probabilities do not sum to one"
        raise ValueError(message)
    if answer.choice not in probabilities:
        message = "Choice is outside the offered options"
        raise ValueError(message)
    return answer.choice, probabilities[answer.choice]
