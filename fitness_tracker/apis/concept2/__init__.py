"""Read-only Concept2 Logbook integration."""

from fitness_tracker.apis.concept2.types import ResultDocument
from fitness_tracker.apis.concept2.client import Concept2APIError, Concept2Client

__all__ = ["Concept2APIError", "Concept2Client", "ResultDocument"]
