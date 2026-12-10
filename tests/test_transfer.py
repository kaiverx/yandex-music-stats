import json
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from musicstats import connect, ingest, push
from app.services.stats import artist_detail, personal_track_chart, statistics, track_key


def event(i, kind="TRACK_STARTED", seconds=0):
    return dict(event_id=str(i), device_id="android-test", source="yandex_music", event_type=kind,
                track_id=None, title="Ёлки", artist="Группа", position_ms=None, duration_ms=100000,
                playback_state="PLAYING", occurred_at=(datetime(2025,1,1,tzinfo=timezone.utc) +
                                                       timedelta(seconds=seconds)).isoformat())


class Transfer(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.file = Path(self.temp.name) / "phone.jsonl"
        self.path = Path(self.temp.name) / "pc.sqlite3"
        self.db = connect(self.path)
        self.addCleanup(lambda: self.db.close())

    def write(self, *rows):
        self.file.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")

    def test_import_twice_reopen_and_conflict(self):
        a,b = event(1),event(2)
        self.write(a,b)
        self.assertEqual(ingest(self.db,self.file),(2,0))
        self.db.close()
        self.db = connect(self.path)
        self.assertEqual(ingest(self.db,self.file),(0,2))
        self.write(event(3), dict(b,artist="Другой"))
        with self.assertRaisesRegex(ValueError, "line 2"):
            ingest(self.db,self.file)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0],2)

    def test_incomplete_file_rolls_back(self):
        self.write(event(1))
        with self.file.open("a",encoding="utf-8") as f:
            f.write('{"event_id":')
        with self.assertRaisesRegex(ValueError,"line 2"):
            ingest(self.db,self.file)
        self.assertEqual(self.db.execute("SELECT count(*) FROM events").fetchone()[0],0)

    def test_ack_loss_then_replay(self):
        self.write(event(1),event(2))
        ingest(self.db,self.file)
        stored, calls = {}, []
        class Server(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_POST(self):
                self.server.test.assertEqual(self.path, "/api/v1/events")
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                key = body["event_id"]
                status = "duplicate" if key in stored else "saved"
                stored[key] = body
                calls.append((key,status))
                # Simulate stored data with a lost ACK, followed by an invalid ACK.
                if len(calls) == 1:
                    self.close_connection = True
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"status":status,"event_id":"wrong" if len(calls)==2 else key}).encode())
        server = ThreadingHTTPServer(("127.0.0.1",0),Server)
        server.test = self
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        with self.assertRaises(OSError):
            push(self.db,url)
        with self.assertRaises(ValueError):
            push(self.db,url)
        self.assertEqual(push(self.db,url),2)
        self.assertEqual(push(self.db,url),0)
        self.assertEqual(calls,[("1","saved"),("1","duplicate"),("1","duplicate"),("2","saved")])
        self.assertEqual(len(stored),2)


class Stats(unittest.TestCase):
    def test_personal_chart_moves_tracks_and_marks_new_and_dropped(self):
        now = datetime(2025, 1, 15, tzinfo=timezone.utc)
        fixtures = [
            (12, "A", "One, Two", 60), (11, "B", "Other", 50),
            (10, "B", "Other", 50), (9, "C", "Other", 40),
            (6, "A", "Two feat. One", 60), (5, "A", "One, Two", 50),
            (4, "B", "Other", 50), (3, "D", "New", 35),
            (2, "C", "Other", 10),
        ]
        rows = []
        for days, title, artist, duration in fixtures:
            at = now - timedelta(days=days)
            rows.extend([dict(event(len(rows)), title=title, artist=artist, occurred_at=at),
                         dict(event(len(rows) + 1, "TRACK_ENDED"), title=title, artist=artist,
                              occurred_at=at + timedelta(seconds=duration))])
        chart = personal_track_chart(rows, now)
        self.assertEqual([(t["title"], t["rank"], t["change"], t["count"], t["listened_ms"]) for t in chart],
                         [("A", 1, 1, 2, 110000), ("B", 2, -1, 1, 50000),
                          ("D", 3, None, 1, 35000), ("C", None, None, 0, 10000)])

    def test_artist_rank_uses_listening_time_and_preserves_ties(self):
        stats = {"artist_stats": [
            {"artist": "Алиса", "count": 10, "listened_ms": 40000},
            {"artist": "Боб", "count": 2, "listened_ms": 60000},
            {"artist": "Виктор", "count": 1, "listened_ms": 60000},
        ]}
        self.assertEqual(artist_detail(stats, "  боб ")["rank"], 1)
        self.assertEqual(artist_detail(stats, "Алиса")["rank"], 3)
        self.assertIsNone(artist_detail(stats, "Гость")["rank"])

    def test_track_totals_match_reordered_credits_without_counting_other_artists(self):
        rows = [
            dict(event(1), artist="Алиса, Боб"),
            event(2, "PLAYBACK_PAUSED", 60),
            event(3, "PLAYBACK_RESUMED", 80),
            event(4, "TRACK_ENDED", 120),
            dict(event(5, seconds=121), artist="Другой артист"),
            event(6, "TRACK_ENDED", 221),
        ]
        for row in rows:
            row["occurred_at"] = datetime.fromisoformat(row["occurred_at"])
        stats = statistics(rows, datetime(2025, 1, 2, tzinfo=timezone.utc), timezone.utc, "all",
                           only_track=track_key("  ёлки ", "боб feat. АЛИСА"))
        self.assertEqual((stats["listens"], stats["complete"], stats["listened_ms"]), (1, 1, 100000))

    def test_collaborators_get_individual_counts_and_full_listening_time(self):
        rows = [
            dict(event(1), artist="Swanky Tunes, Монеточка, Noize MC"),
            event(2, "TRACK_ENDED", 100),
            dict(event(3, seconds=100), title="Соло", artist="монеточка"),
            event(4, "TRACK_ENDED", 140),
            dict(event(5, seconds=140), title="Другой фит", artist="Noize MC feat. Гость; NOIZE MC"),
            event(6, "TRACK_CHANGED", 150),
        ]
        for row in rows:
            row["occurred_at"] = datetime.fromisoformat(row["occurred_at"])
        stats = statistics(rows, datetime(2025, 1, 2, tzinfo=timezone.utc), timezone.utc, "all")
        self.assertEqual(stats["listens"], 2)
        self.assertEqual(stats["listened_ms"], 150000)
        self.assertEqual(stats["unique_artists"], 3)
        self.assertEqual(stats["new_artists"], ["Гость", "Noize MC", "Монеточка", "Swanky Tunes"])
        self.assertEqual(stats["months"], {"2025-01": "Монеточка"})
        self.assertEqual(stats["artist_stats"], [
            {"artist": "Монеточка", "count": 2, "listened_ms": 140000},
            {"artist": "Noize MC", "count": 1, "listened_ms": 110000},
            {"artist": "Swanky Tunes", "count": 1, "listened_ms": 100000},
            {"artist": "Гость", "count": 0, "listened_ms": 10000},
        ])

    def test_pause_skip_unknown_and_seek(self):
        rows = [event(i, kind, t) for i,(kind,t) in enumerate([
            ("TRACK_STARTED",0),("PLAYBACK_PAUSED",20),("PLAYBACK_RESUMED",80),
            ("TRACK_CHANGED",90),("TRACK_STARTED",90),("TRACK_CHANGED",91),
            ("TRACK_STARTED",91),("TRACK_ENDED",181),("TRACK_STARTED",182)])]
        rows[3]["position_ms"] = 99000
        for row in rows:
            row["occurred_at"] = datetime.fromisoformat(row["occurred_at"])
        stats = statistics(rows,datetime(2025,1,2,tzinfo=timezone.utc),timezone.utc,"all")
        self.assertEqual([stats[k] for k in ("listened_ms","listens","repeats","skips","complete","open")],
                         [121000,2,1,1,1,1])
        self.assertIsNone(stats["skip_positions"][0]["position_ms"])
