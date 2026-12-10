"""Loopback HTTP service for the standalone Windows app."""

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from threading import Thread
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from musicstats import connect, ingest, normalize, store_event
from app.services.stats import artist_detail, personal_track_chart, statistics, track_key


ASSET_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
               ".css": "text/css; charset=utf-8"}


def ordered_events(db, device=None, limit=None, since=None):
    order = "DESC" if limit is not None else "ASC"
    filters, params = [], []
    if device:
        filters.append("json_extract(body, '$.device_id') = ?")
        params.append(device)
    if since is not None:
        filters.append("json_extract(body, '$.occurred_at') >= ?")
        params.append(since.isoformat(timespec="milliseconds").replace("+00:00", "Z"))
    where = " WHERE " + " AND ".join(filters) if filters else ""
    tail = " LIMIT ?" if limit is not None else ""
    if limit is not None:
        params.append(limit)
    for (body,) in db.execute(
        f"SELECT body FROM events{where} ORDER BY json_extract(body, '$.occurred_at') {order}, seq {order}{tail}",
        params,
    ):
        row = json.loads(body)
        row["occurred_at"] = datetime.fromisoformat(row["occurred_at"])
        yield row


def make_handler(database, assets):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(8)

        def reply(self, body, content_type="application/json; charset=utf-8", code=200):
            if not isinstance(body, bytes):
                body = json.dumps(body, default=datetime.isoformat, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def local_host(self):
            if self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}":
                return True
            self.send_error(HTTPStatus.FORBIDDEN)
            return False

        def do_GET(self):
            if not self.local_host():
                return
            url = urlsplit(self.path)
            if url.path == "/health":
                self.reply({"status": "ok", "mode": "desktop", "pid": os.getpid()})
                return
            if url.path == "/" or re.fullmatch(r"/assets/[\w.-]+", url.path):
                asset = assets / (url.path.removeprefix("/") or "index.html")
                if asset.is_file():
                    self.reply(asset.read_bytes(), ASSET_TYPES.get(asset.suffix, "application/octet-stream"))
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
                return

            options = parse_qs(url.query)
            def parameter(name, fallback=None):
                return options.get(name, [fallback])[0]

            try:
                with closing(connect(database)) as db:
                    device = parameter("device_id")
                    if url.path == "/api/v1/events":
                        limit = int(parameter("limit", 50))
                        if not 1 <= limit <= 500:
                            raise ValueError("Invalid limit")
                        result = list(ordered_events(db, device, limit))
                    elif url.path == "/api/v1/devices":
                        result = [row[0] for row in db.execute(
                            "SELECT DISTINCT json_extract(body, '$.device_id') AS device FROM events ORDER BY device"
                        )]
                    elif url.path == "/api/v1/stats":
                        period = parameter("period", "week")
                        if period not in {"day", "week", "month", "year", "all"}:
                            raise ValueError("Invalid period")
                        zone = ZoneInfo(parameter("tz", "UTC"))
                        result = statistics(ordered_events(db, device), datetime.now(timezone.utc), zone, period)
                    elif url.path == "/api/v1/stats/track":
                        title = parameter("title")
                        if not title:
                            raise ValueError("Missing title")
                        stats = statistics(ordered_events(db), datetime.now(timezone.utc), timezone.utc, "all",
                                           only_track=track_key(title, parameter("artist")))
                        result = {field: stats[field] for field in ("listens", "complete", "listened_ms")}
                    elif url.path == "/api/v1/stats/artist":
                        artist = parameter("artist")
                        if not artist:
                            raise ValueError("Missing artist")
                        stats = statistics(ordered_events(db), datetime.now(timezone.utc), timezone.utc, "all")
                        result = artist_detail(stats, artist)
                    elif url.path == "/api/v1/stats/chart":
                        now = datetime.now(timezone.utc)
                        result = personal_track_chart(ordered_events(db, device, since=now - timedelta(days=14)), now)
                    else:
                        self.send_error(HTTPStatus.NOT_FOUND)
                        return
                self.reply(result)
            except (ValueError, KeyError) as error:
                self.reply({"detail": str(error)}, code=422)
            except sqlite3.Error:
                self.reply({"detail": "Local storage unavailable"}, code=503)

        def do_POST(self):
            if not self.local_host():
                return
            if self.path != "/api/v1/events":
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            if self.headers.get_content_type() != "application/json":
                self.send_error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 65_536:
                    raise ValueError("Invalid event size")
                event = normalize(json.loads(self.rfile.read(size)))
            except (ValueError, OverflowError) as error:
                self.reply({"detail": str(error)}, code=422)
                return
            try:
                with closing(connect(database)) as db, db:
                    status = store_event(db, event)
                self.reply({"status": status, "event_id": event["event_id"]})
            except ValueError as error:
                self.reply({"detail": str(error)}, code=409)
            except sqlite3.Error:
                self.reply({"detail": "Local storage unavailable"}, code=503)

        def log_message(self, *_):
            pass

    return Handler


def watch_parent(server, pid):
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = wintypes.DWORD, wintypes.BOOL, wintypes.DWORD
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = wintypes.HANDLE, wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x00100000, False, pid)
    if handle:
        kernel.WaitForSingleObject(handle, 0xFFFFFFFF)
        kernel.CloseHandle(handle)
    server.shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--import-file", type=Path)
    parser.add_argument("--port", type=int, default=18081)
    parser.add_argument("--parent", type=int)
    parser.add_argument("--assets", type=Path, default=Path(__file__).parent / "dashboard")
    args = parser.parse_args()
    args.db.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(args.db)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE INDEX IF NOT EXISTS event_time ON events(json_extract(body, '$.occurred_at'), seq)")
        if args.import_file:
            saved, duplicate = ingest(db, args.import_file)
            print(json.dumps({"saved": saved, "duplicate": duplicate}), flush=True)
            return
    if not (args.assets / "index.html").is_file():
        parser.exit(1, "The dashboard assets are missing.\n")
    with ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(args.db, args.assets)) as server:
        if args.parent and sys.platform == "win32":
            Thread(target=watch_parent, args=(server, args.parent), daemon=True).start()
        server.serve_forever()


if __name__ == "__main__":
    main()
