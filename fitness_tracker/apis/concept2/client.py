"""HTTPS-only, read-only Logbook requests with bounded retry and pagination."""

import time
from datetime import date

import requests
from pydantic import BaseModel, Field, JsonValue, SecretStr, TypeAdapter, ValidationError

from fitness_tracker.apis.exceptions import APIError
from fitness_tracker.apis.concept2.types import PositiveInt, ResultDocument

_ORIGIN = "https://log.concept2.com/api/users/me/results"
_JSON_OBJECT = TypeAdapter(dict[str, JsonValue])


class Concept2APIError(APIError):
    """Safe Concept2 error that never includes credentials or response bodies."""


class ResultIdentity(BaseModel):
    """A result reference from discovery."""

    id: PositiveInt


class Pagination(BaseModel):
    """Validate pagination without following server-supplied URLs."""

    current_page: PositiveInt
    total_pages: int = Field(ge=0, strict=True)


class PageMetadata(BaseModel):
    """Pagination resource wrapper."""

    pagination: Pagination


class ResultPage(BaseModel):
    """Required discovery contract; malformed responses are not empty successes."""

    data: list[ResultIdentity]
    meta: PageMetadata


class Concept2Client:
    """Fetch personal source results; no remote write interface is exposed."""

    def __init__(self, token: SecretStr, session: requests.Session | None = None) -> None:
        """Configure authenticated requests with injectable HTTP transport.

        Args:
            token (SecretStr): Personal Logbook read token.
            session (requests.Session | None): Optional transport for tests.
        """
        self._token = token
        self._session = session or requests.Session()

    def _get(
        self, path: str = "", params: dict[str, str | int] | None = None
    ) -> dict[str, JsonValue]:
        url = _ORIGIN + path
        for attempt in range(3):
            try:
                response = self._session.get(
                    url,
                    params=params,
                    headers={
                        "Authorization": f"Bearer {self._token.get_secret_value()}",
                        "Accept": "application/vnd.c2logbook.v1+json",
                    },
                    timeout=30,
                    allow_redirects=False,
                )
            except requests.RequestException:
                if attempt == 2:
                    msg = "Concept2 connection failed after three attempts."
                    raise Concept2APIError(msg, url) from None
            else:
                if response.status_code == 200:
                    return _decode(response, url)
                if response.status_code not in {429, 500, 502, 503, 504} or attempt == 2:
                    msg = f"Concept2 returned HTTP {response.status_code}."
                    raise Concept2APIError(msg, url, response.status_code)
            time.sleep(2**attempt)
        msg = "Unreachable retry state"
        raise AssertionError(msg)

    def get_result(self, result_id: int) -> ResultDocument:
        """Fetch result metadata and available strokes as one validated document.

        Args:
            result_id (int): Logbook result identity.

        Returns:
            ResultDocument: Complete source evidence or confirmed absent strokes.

        Raises:
            ValueError: If the result ID is not positive.
            Concept2APIError: If the response is invalid or the request fails.
        """
        if result_id <= 0:
            msg = "Concept2 result ID must be positive."
            raise ValueError(msg)
        raw = self._get(f"/{result_id}", {"include": "metadata"})
        try:
            strokes = self._get(f"/{result_id}/strokes")
        except Concept2APIError as error:
            if error.status_code != 404:
                raise
            strokes = None
        try:
            document = ResultDocument.parse(raw.get("data"), strokes)
        except ValidationError:
            msg = "Invalid Concept2 result payload."
            raise Concept2APIError(msg, _ORIGIN) from None
        if document.result.id != result_id:
            msg = "Concept2 returned a different result ID."
            raise Concept2APIError(msg, _ORIGIN)
        return document

    def results(
        self, *, from_date: date | None = None, to_date: date | None = None
    ) -> list[ResultDocument]:
        """Fetch every page and detail before callers commit an import batch.

        Args:
            from_date (date | None): Optional occurrence-date lower bound.
            to_date (date | None): Optional occurrence-date upper bound.

        Returns:
            list[ResultDocument]: Distinct results with complete available detail.
        """
        params: dict[str, str | int] = {"number": 250, "page": 1}
        if from_date:
            params["from"] = from_date.isoformat()
        if to_date:
            params["to"] = to_date.isoformat()
        ids: dict[int, None] = {}
        while True:
            page = self._page(params)
            ids.update((item.id, None) for item in page.data)
            if page.meta.pagination.current_page >= page.meta.pagination.total_pages:
                break
            params["page"] = page.meta.pagination.current_page + 1
        return [self.get_result(result_id) for result_id in ids]

    def _page(self, params: dict[str, str | int]) -> ResultPage:
        try:
            page = ResultPage.model_validate(self._get(params=params))
        except ValidationError:
            msg = "Invalid Concept2 pagination payload."
            raise Concept2APIError(msg, _ORIGIN) from None
        if page.meta.pagination.current_page != params["page"]:
            msg = "Concept2 pagination did not advance correctly."
            raise Concept2APIError(msg, _ORIGIN)
        return page


def _decode(response: requests.Response, url: str) -> dict[str, JsonValue]:
    try:
        return _JSON_OBJECT.validate_python(response.json())
    except (ValueError, ValidationError):
        msg = "Invalid Concept2 JSON response."
        raise Concept2APIError(msg, url) from None
