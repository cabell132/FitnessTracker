"""HTTP receiver for Hevy saved-Workout notifications."""

import json
from collections.abc import Callable
from hmac import compare_digest
from uuid import UUID

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route
from starlette.concurrency import run_in_threadpool

MAX_BODY_BYTES = 4096


def _workout_id(body: bytes) -> str | None:
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    workout_id = payload.get("workoutId")
    if not isinstance(workout_id, str):
        return None
    try:
        UUID(workout_id)
    except ValueError:
        return None
    return workout_id


def create_app(secret: str, enqueue: Callable[[str], None]) -> Starlette:
    """Create a webhook app whose enqueue callback durably stores a Workout ID.

    Args:
        secret (str): Exact expected Authorization header value.
        enqueue (Callable[[str], None]): Durable inbox write callback.

    Returns:
        Starlette: Local webhook ASGI app.
    """

    async def receive(request: Request) -> Response:
        authorization = request.headers.getlist("authorization")
        if len(authorization) != 1 or not compare_digest(
            authorization[0].encode(), secret.encode()
        ):
            return Response(status_code=401)

        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BODY_BYTES:
                return Response(status_code=413)
            body.extend(chunk)

        workout_id = _workout_id(bytes(body))
        if workout_id is None:
            return Response(status_code=400)

        try:
            await run_in_threadpool(enqueue, workout_id)
        except Exception:  # noqa: BLE001 - Any enqueue failure must produce a retryable response.
            return Response(status_code=503)
        return Response(status_code=200)

    async def healthz(request: Request) -> Response:
        return Response(status_code=200)

    return Starlette(
        routes=[Route("/webhooks/hevy", receive, methods=["POST"]), Route("/healthz", healthz)]
    )
