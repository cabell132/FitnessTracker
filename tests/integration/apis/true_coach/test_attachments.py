"""True Coach viewer URL regressions and idempotent attachment replacement."""

from copy import deepcopy
from hashlib import sha256
from unittest.mock import Mock

import pytest

from fitness_tracker.apis.true_coach.attachments import TrueCoachAttachments


def graph(tmp_path):
    content = b"test-png-content"
    path = tmp_path / f"fitness-tracker-heart-rate-slot-{sha256(content).hexdigest()}.png"
    path.write_bytes(content)
    return path


class ItemSession:
    def __init__(self, attachments):
        self.item = {"attachments": attachments, "result": "400m in 3 min\nStopped: calf pain"}
        self.writes = []

    def make_request(self, method, endpoint, **kwargs):
        if method == "PUT":
            self.writes.append(deepcopy(kwargs["json"]))
            self.item.update(kwargs["json"]["workout_item"])
        return {"workout_item": deepcopy(self.item)}


def test_uses_sanitized_s3_filename_and_preserves_notes_and_unrelated_files(tmp_path, monkeypatch):
    path = graph(tmp_path)
    unrelated = {"name": "athlete-video", "attachmentUrl": "video-url"}
    obsolete = {"name": "fitness-tracker-heart-rate-slot-oldhash.png", "attachmentUrl": "old"}
    session = ItemSession([unrelated, obsolete])
    post = Mock(return_value=Mock(json=lambda: {"file": "uuid"}))

    def get(url, **kwargs):
        if url.endswith("/info/"):
            return Mock(
                json=lambda: {
                    "is_ready": True,
                    "s3_bucket": "com-thefitbot-uploadcare-data",
                    "filename": "sanitizedfilename.png",
                }
            )
        assert url == "https://truecoachcdn.com/uuid/sanitizedfilename.png"
        return Mock(status_code=200, content=path.read_bytes())

    monkeypatch.setattr("fitness_tracker.apis.true_coach.attachments.requests.post", post)
    monkeypatch.setattr("fitness_tracker.apis.true_coach.attachments.requests.get", get)
    api = TrueCoachAttachments(session)
    attachment = api.attach_graph(42, path)
    assert (
        attachment["attachmentUrl"]
        == "https://com-thefitbot-uploadcare-data.s3.amazonaws.com/uuid/sanitizedfilename.png"
    )
    assert session.item["attachments"] == [unrelated, attachment]
    assert session.item["result"] == "400m in 3 min\nStopped: calf pain"
    assert list(session.writes[0]["workout_item"]) == ["attachments"]
    assert api.attach_graph(42, path) == attachment
    assert post.call_count == 1
    assert len(session.writes) == 1


def test_refuses_to_attach_when_viewer_returns_different_image(tmp_path, monkeypatch):
    path = graph(tmp_path)
    session = ItemSession([])
    monkeypatch.setattr(
        "fitness_tracker.apis.true_coach.attachments.requests.post",
        Mock(return_value=Mock(json=lambda: {"file": "uuid"})),
    )

    def get(url, **kwargs):
        if url.endswith("/info/"):
            return Mock(
                json=lambda: {
                    "is_ready": True,
                    "s3_bucket": "com-thefitbot-uploadcare-data",
                    "filename": "graph.png",
                }
            )
        return Mock(status_code=200, content=b"wrong")

    monkeypatch.setattr("fitness_tracker.apis.true_coach.attachments.requests.get", get)
    with pytest.raises(RuntimeError, match="viewer"):
        TrueCoachAttachments(session).attach_graph(42, path)
    assert not session.writes


def test_rejects_tampered_graph_before_network_access(tmp_path):
    path = graph(tmp_path)
    path.write_bytes(b"tampered")
    session = Mock()
    with pytest.raises(ValueError, match="SHA-256"):
        TrueCoachAttachments(session).attach_graph(42, path)
    session.make_request.assert_not_called()


def test_retain_graphs_removes_old_layout_and_preserves_other_attachments(tmp_path):
    replacement = {"name": graph(tmp_path).name}
    video = {"name": "athlete-video", "attachmentUrl": "video"}
    old = [
        {"name": "fitness-tracker-pace-1-old.png"},
        {"name": "fitness-tracker-heart-rate-old.png"},
    ]
    session = ItemSession([*old, video, replacement])
    api = TrueCoachAttachments(session)
    api.retain_graphs(42, [replacement["name"]])
    assert session.item["attachments"] == [video, replacement]
    assert session.item["result"] == "400m in 3 min\nStopped: calf pain"
    api.retain_graphs(42, [replacement["name"]])
    assert len(session.writes) == 1


@pytest.mark.parametrize("names", [[], ["athlete-video"], ["fitness-tracker-pace-missing.png"]])
def test_cleanup_refuses_empty_invalid_or_missing_replacements(names):
    old = {"name": "fitness-tracker-pace-old.png"}
    session = ItemSession([old])
    with pytest.raises(ValueError, match=r"replacement|generated"):
        TrueCoachAttachments(session).retain_graphs(42, names)
    assert session.item["attachments"] == [old]
    assert session.writes == []
