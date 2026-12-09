"""Portable JSONL contract. Canonical times use the precision of MongoDB dates."""
from datetime import datetime, timezone

TYPES = ("TRACK_STARTED", "TRACK_CHANGED", "PLAYBACK_PAUSED", "PLAYBACK_RESUMED",
         "TRACK_ENDED", "PLAYBACK_STOPPED")
TEXT = ("event_id", "device_id", "source", "event_type", "track_id", "title", "artist", "playback_state")
FIELDS = {*TEXT, "position_ms", "duration_ms", "occurred_at"}


def normalize(data):
    if not isinstance(data, dict) or set(data) - FIELDS:
        raise ValueError("Expected an event object with known keys")
    event = {k: data.get(k) for k in FIELDS}
    for key in ("event_id", "device_id", "event_type", "occurred_at"):
        if not isinstance(event[key], str) or not event[key].strip():
            raise ValueError(f"Missing {key}")
    event["source"] = data.get("source", "yandex_music")
    if event["source"] != "yandex_music" or event["event_type"] not in TYPES:
        raise ValueError("Unknown source or event_type")
    for key in TEXT:
        if event[key] is not None and not isinstance(event[key], str):
            raise ValueError(f"Invalid {key}")
    for key in ("position_ms", "duration_ms"):
        value = event[key]
        if value is not None and (type(value) is not int or not 0 <= value <= 2**63 - 1):
            raise ValueError(f"Invalid {key}")
    dt = datetime.fromisoformat(event["occurred_at"].replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("occurred_at requires a timezone")
    event["occurred_at"] = dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return event
