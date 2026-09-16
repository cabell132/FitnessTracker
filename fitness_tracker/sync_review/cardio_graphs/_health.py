"""Read minute-level Apple Health evidence without losing export provenance."""

from datetime import date
from io import BytesIO

import dropbox
from dropbox.exceptions import ApiError
import pandas as pd

_FOLDER = "/apps/health auto export/health auto export/health app data"
_COLUMNS = {
    "Heart Rate [Avg] (count/min)": "mean",
    "Heart Rate [Min] (count/min)": "min",
    "Heart Rate [Max] (count/min)": "max",
}


class DropboxHealthExports:
    """Read one daily export from the Athlete's existing Dropbox integration."""

    def __init__(self, client: dropbox.Dropbox) -> None:
        """Store the configured client.

        Args:
            client (dropbox.Dropbox): Authenticated Dropbox client.
        """
        self._client = client

    def read_day(self, day: date) -> bytes | None:
        """Download a dated CSV; absence is different from an authentication failure.

        Args:
            day (date): Export date in Europe/London.

        Returns:
            bytes | None: Raw CSV, or None when that export has not arrived.

        Raises:
            ApiError: On Dropbox failures other than a missing export.
        """
        try:
            _, response = self._client.files_download(f"{_FOLDER}/healthmetrics-{day}.csv")
        except ApiError as exc:
            if exc.error.is_path() and exc.error.get_path().is_not_found():
                return None
            raise
        return response.content


def read_health_day(data: bytes | None) -> pd.DataFrame:
    """Parse valid, finite minute aggregates, rejecting ambiguous DST timestamps.

    Args:
        data (bytes | None): Daily Health Auto Export CSV.

    Returns:
        pd.DataFrame: UTC-indexed mean/min/max heart rate.

    Raises:
        ValueError: If the export lacks the required columns.
    """
    if data is None:
        return pd.DataFrame(
            columns=pd.Index(_COLUMNS.values()), index=pd.DatetimeIndex([], tz="UTC")
        )
    frame = pd.read_csv(
        BytesIO(data), usecols=lambda name: name in {"Date/Time", *_COLUMNS}
    ).rename(columns=_COLUMNS)
    if not {"Date/Time", "mean", "min", "max"}.issubset(frame.columns):
        msg = "Apple Health export is missing minute heart-rate columns; graph omitted"
        raise ValueError(msg)
    times = pd.to_datetime(frame.pop("Date/Time"), errors="coerce")
    frame.index = times.dt.tz_localize(
        "Europe/London", ambiguous="NaT", nonexistent="NaT"
    ).dt.tz_convert("UTC")
    frame = frame.apply(pd.to_numeric, errors="coerce")
    valid = frame.notna().all(axis=1) & (frame > 0).all(axis=1) & (frame < float("inf")).all(axis=1)
    valid &= (frame["min"] <= frame["mean"]) & (frame["mean"] <= frame["max"])
    valid &= frame.index.notna() & ~frame.index.duplicated(keep=False)
    return frame.loc[valid]
