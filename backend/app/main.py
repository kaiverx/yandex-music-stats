import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, model_validator
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import DuplicateKeyError
from pymongo.write_concern import WriteConcern

from .models.contract import normalize
from .services.stats import artist_detail, personal_track_chart, statistics, track_key


class MusicEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: str
    device_id: str
    source: Literal["yandex_music"] = "yandex_music"
    event_type: Literal["TRACK_STARTED", "TRACK_CHANGED", "PLAYBACK_PAUSED", "PLAYBACK_RESUMED", "TRACK_ENDED", "PLAYBACK_STOPPED"]
    track_id: str | None = None
    title: str | None = None
    artist: str | None = None
    position_ms: int | None = None
    duration_ms: int | None = None
    playback_state: str | None = None
    occurred_at: datetime

    @model_validator(mode="before")
    @classmethod
    def validate_wire(cls, data):
        return normalize(data)


@asynccontextmanager
async def lifespan(app):
    client = MongoClient(os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017"), tz_aware=True,
                         serverSelectionTimeoutMS=5000)
    try:
        col = client[os.getenv("MONGODB_DATABASE", "musicstats")].get_collection(
            "events", write_concern=WriteConcern(w="majority", j=True))
        col.create_index("event_id", unique=True)
        col.create_index([("occurred_at", ASCENDING), ("_id", ASCENDING)])
        col.create_index([("device_id", ASCENDING), ("occurred_at", ASCENDING)])
        app.state.events = col
        yield
    finally:
        client.close()


app = FastAPI(title="MusicStats", lifespan=lifespan)


@app.get("/health")
def health():
    app.state.events.database.command("ping")
    return {"status": "ok"}


@app.post("/api/v1/events")
def receive_event(event: MusicEvent):
    row = event.model_dump()
    try:
        app.state.events.insert_one(row.copy())
    except DuplicateKeyError:
        old = app.state.events.find_one({"event_id": event.event_id}, {"_id": 0})
        if old != row:
            raise HTTPException(409, "event_id belongs to another payload")
        return {"status": "duplicate", "event_id": event.event_id}
    return {"status": "saved", "event_id": event.event_id}


@app.get("/api/v1/events")
def events(device_id: str | None = None, limit: int = Query(50, ge=1, le=500)):
    filters = {"device_id": device_id} if device_id else {}
    return list(app.state.events.find(filters, {"_id": 0}).sort(
        [("occurred_at", DESCENDING), ("_id", DESCENDING)]).limit(limit))


@app.get("/api/v1/devices")
def devices():
    return sorted(app.state.events.distinct("device_id"))


@app.get("/api/v1/stats/track")
def track_stats(title: str = Query(min_length=1), artist: str = ""):
    rows = app.state.events.find({}, {"_id": 0}).sort([("occurred_at", ASCENDING), ("_id", ASCENDING)])
    result = statistics(rows, datetime.now(timezone.utc), timezone.utc, "all",
                        only_track=track_key(title, artist))
    return {field: result[field] for field in ("listens", "complete", "listened_ms")}


@app.get("/api/v1/stats/artist")
def artist_stats(artist: str = Query(min_length=1)):
    rows = app.state.events.find({}, {"_id": 0}).sort([("occurred_at", ASCENDING), ("_id", ASCENDING)])
    return artist_detail(statistics(rows, datetime.now(timezone.utc), timezone.utc, "all"), artist)


@app.get("/api/v1/stats/chart")
def track_chart(device_id: str | None = None):
    now = datetime.now(timezone.utc)
    filters = {"occurred_at": {"$gte": now - timedelta(days=14)}}
    if device_id:
        filters["device_id"] = device_id
    rows = app.state.events.find(filters, {"_id": 0}).sort([("occurred_at", ASCENDING), ("_id", ASCENDING)])
    return personal_track_chart(rows, now)


@app.get("/api/v1/stats")
def stats(period: Literal["day", "week", "month", "year", "all"] = "week",
          device_id: str | None = None, tz: str = "UTC"):
    try:
        zone = ZoneInfo(tz)
    except (ValueError, ZoneInfoNotFoundError):
        raise HTTPException(422, "Unknown timezone")
    filters = {"device_id": device_id} if device_id else {}
    rows = app.state.events.find(filters, {"_id": 0}).sort([("occurred_at", ASCENDING), ("_id", ASCENDING)])
    return statistics(rows, datetime.now(timezone.utc), zone, period)
