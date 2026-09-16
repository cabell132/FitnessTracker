"""Upload and replace generated graphs using True Coach's image storage convention."""

from hashlib import sha256
from pathlib import Path
from time import sleep
from typing import Any
from urllib.parse import quote

import requests

from fitness_tracker.apis.session import APISession

_PUBLIC_KEY = "07d4743044b38236364a"
_UPLOAD_URL = "https://upload.uploadcare.com"
_BUCKET = "com-thefitbot-uploadcare-data"
_PREFIX = "fitness-tracker-heart-rate-"


class TrueCoachAttachments:
    """Own upload readiness, viewer compatibility and generated-graph replacement."""

    def __init__(self, session: APISession) -> None:
        """Use the same authenticated API session as Workout Items.

        Args:
            session (APISession): True Coach session.
        """
        self._session = session

    def attach_graph(self, item_id: int, path: Path) -> dict[str, Any]:
        """Attach one generated PNG, preserving other files and all result text.

        Args:
            item_id (int): Reviewed True Coach target.
            path (Path): Content-addressed graph from a result review.

        Returns:
            dict[str, Any]: Persisted attachment metadata.

        Raises:
            ValueError: If the graph filename does not match its contents.
        """
        content = path.read_bytes()
        if not path.name.startswith((_PREFIX, "fitness-tracker-pace-")) or not path.stem.endswith(
            sha256(content).hexdigest()
        ):
            msg = "Graph filename must contain its content SHA-256"
            raise ValueError(msg)
        endpoint = f"workout_items/{item_id}"
        current = self._item(endpoint)
        existing = next((a for a in current["attachments"] if a["name"] == path.name), None)
        if existing is not None:
            _verify_viewer(existing["attachmentUrl"], content)
            return existing
        attachment = _upload(path)
        # Re-read after the upload so another attachment added in the meantime survives.
        current = self._item(endpoint)
        slot = path.stem.rsplit("-", 1)[0] + "-"
        attachments = [a for a in current["attachments"] if not a["name"].startswith(slot)]
        attachments.append(attachment)
        self._save(endpoint, attachments)
        return attachment

    def retain_graphs(self, item_id: int, filenames: list[str]) -> None:
        """Remove obsolete generated charts only after every replacement is attached.

        Args:
            item_id (int): Reviewed True Coach target.
            filenames (list[str]): Complete nonempty set of verified replacement filenames.

        Raises:
            ValueError: If replacements are missing or not generated chart names.
        """
        prefixes = (_PREFIX, "fitness-tracker-pace-")
        if not filenames or any(not name.startswith(prefixes) for name in filenames):
            msg = "Graph replacement requires nonempty generated filenames"
            raise ValueError(msg)
        endpoint = f"workout_items/{item_id}"
        current = self._item(endpoint)["attachments"]
        keep = set(filenames)
        if not keep.issubset({a["name"] for a in current}):
            msg = "All replacement graphs must be attached before removing old charts"
            raise ValueError(msg)
        retained = [a for a in current if not a["name"].startswith(prefixes) or a["name"] in keep]
        if retained != current:
            self._save(endpoint, retained)

    def _save(self, endpoint: str, attachments: list[dict[str, Any]]) -> None:
        result = self._session.make_request(
            "PUT", endpoint, json={"workout_item": {"attachments": attachments}}
        )
        if result is None or result["workout_item"]["attachments"] != attachments:
            msg = "True Coach did not persist the graph attachment"
            raise RuntimeError(msg)
        if self._item(endpoint)["attachments"] != attachments:
            msg = "True Coach graph attachment read-back failed"
            raise RuntimeError(msg)

    def _item(self, endpoint: str) -> dict[str, Any]:
        result = self._session.make_request("GET", endpoint)
        if result is None:
            msg = "True Coach Workout Item was not returned"
            raise RuntimeError(msg)
        return result["workout_item"]


def _upload(path: Path) -> dict[str, Any]:
    with path.open("rb") as file:
        response = requests.post(
            f"{_UPLOAD_URL}/base/",
            data={"UPLOADCARE_PUB_KEY": _PUBLIC_KEY, "UPLOADCARE_STORE": "auto"},
            files={"file": (path.name, file, "image/png")},
            timeout=30,
        )
    response.raise_for_status()
    file_id = response.json()["file"]
    metadata = _wait_for_upload(file_id)
    url = f"https://{_BUCKET}.s3.amazonaws.com/{file_id}/{quote(metadata['filename'], safe='')}"
    _verify_viewer(url, path.read_bytes())
    return {
        "name": path.name,
        "attachmentUrl": url,
        "type": "image/png",
        "size": path.stat().st_size,
    }


def _wait_for_upload(file_id: str) -> dict[str, Any]:
    for attempt in range(10):
        if attempt:
            sleep(1)
        response = requests.get(
            f"{_UPLOAD_URL}/info/", params={"pub_key": _PUBLIC_KEY, "file_id": file_id}, timeout=15
        )
        response.raise_for_status()
        metadata = response.json()
        if metadata.get("is_ready") and metadata.get("s3_bucket") == _BUCKET:
            return metadata
    msg = "Upload did not become ready in True Coach storage"
    raise RuntimeError(msg)


def _verify_viewer(url: str, content: bytes) -> None:
    prefix = f"https://{_BUCKET}.s3.amazonaws.com/"
    if not url.startswith(prefix):
        msg = "Attachment URL is incompatible with the True Coach viewer"
        raise ValueError(msg)
    viewer_url = "https://truecoachcdn.com/" + url.removeprefix(prefix)
    for attempt in range(10):
        if attempt:
            sleep(1)
        response = requests.get(viewer_url, timeout=15)
        if response.status_code == 200:
            if response.content == content:
                return
            break
        if response.status_code not in (403, 404):
            response.raise_for_status()
    msg = "True Coach viewer did not return the uploaded PNG"
    raise RuntimeError(msg)
