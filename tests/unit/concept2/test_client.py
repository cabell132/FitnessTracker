"""HTTP boundary tests for authentication, pagination, and missing stroke detail."""

from unittest.mock import Mock

import pytest
from pydantic import SecretStr

from fitness_tracker.apis.concept2 import Concept2APIError, Concept2Client


def response(status, data=None):
    return Mock(status_code=status, json=Mock(return_value=data))


def test_metadata_and_missing_strokes_are_valid(payload):
    session = Mock()
    session.get.side_effect = [response(200, {"data": payload}), response(404)]
    document = Concept2Client(SecretStr("test-only"), session).get_result(123)
    assert document.result.metadata.data.serial_number == "monitor-123"
    assert document.raw_strokes is None
    for call in session.get.call_args_list:
        assert call.args[0].startswith("https://log.concept2.com/api/users/me/results")
        assert call.kwargs["allow_redirects"] is False
        assert call.kwargs.get("verify", True) is True


def test_discovery_fetches_every_page_and_ignores_external_links(payload):
    session = Mock()

    def page(number, data):
        return response(
            200,
            {
                "data": data,
                "meta": {
                    "pagination": {
                        "current_page": number,
                        "total_pages": 2,
                        "links": {"next": "https://untrusted.example"},
                    }
                },
            },
        )

    session.get.side_effect = [
        page(1, [{"id": 123}]),
        page(2, [{"id": 124}]),
        response(200, {"data": payload}),
        response(404),
        response(200, {"data": dict(payload, id=124)}),
        response(200, {"data": []}),
    ]
    documents = Concept2Client(SecretStr("test-only"), session).results()
    assert [document.result.id for document in documents] == [123, 124]
    assert all("untrusted" not in call.args[0] for call in session.get.call_args_list)


@pytest.mark.parametrize("status", [401, 403, 302])
def test_auth_and_redirect_failures_do_not_retry_or_expose_token(status):
    session = Mock()
    session.get.return_value = response(status)
    with pytest.raises(Concept2APIError) as failure:
        Concept2Client(SecretStr("test-only"), session).get_result(123)
    assert "test-only" not in str(failure.value)
    assert session.get.call_count == 1


def test_retry_is_bounded(monkeypatch):
    session = Mock()
    session.get.return_value = response(503)
    sleeps = []
    monkeypatch.setattr("fitness_tracker.apis.concept2.client.time.sleep", sleeps.append)
    with pytest.raises(Concept2APIError):
        Concept2Client(SecretStr("test-only"), session).get_result(123)
    assert session.get.call_count == 3
    assert sleeps == [1, 2]


def test_malformed_result_is_not_a_success(payload):
    session = Mock()
    session.get.side_effect = [response(200, {"data": dict(payload, time=-1)}), response(404)]
    with pytest.raises(Concept2APIError, match="Invalid Concept2 result"):
        Concept2Client(SecretStr("test-only"), session).get_result(123)
