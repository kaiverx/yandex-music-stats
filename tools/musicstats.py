"""PC archive and uploader. Python 3.11+, standard library only."""
import argparse
import json
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.models.contract import normalize


def connect(path):
    db = sqlite3.connect(path, timeout=30)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS cursors(endpoint TEXT PRIMARY KEY, seq INTEGER NOT NULL);
    """)
    return db


def store_event(db, event):
    body = json.dumps(event, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    inserted = db.execute("INSERT INTO events(id,body) VALUES(?,?) ON CONFLICT(id) DO NOTHING",
                          (event["event_id"], body)).rowcount
    if inserted:
        return "saved"
    if db.execute("SELECT body FROM events WHERE id=?", (event["event_id"],)).fetchone()[0] == body:
        return "duplicate"
    raise ValueError("event_id conflicts with a different payload")


def ingest(db, path):
    saved = duplicates = 0
    with path.open(encoding="utf-8-sig") as src, db:
        for i, line in enumerate(src, 1):
            try:
                event = normalize(json.loads(line))
                if store_event(db, event) == "saved":
                    saved += 1
                else:
                    duplicates += 1
            except (ValueError, OverflowError) as exc:
                raise ValueError(f"{path}, line {i}: {exc}") from exc
    return saved, duplicates


def push(db, base):
    base = base.rstrip("/")
    row = db.execute("SELECT seq FROM cursors WHERE endpoint=?", (base,)).fetchone()
    after = row[0] if row else 0
    count = 0
    for seq, event_id, body in db.execute("SELECT seq,id,body FROM events WHERE seq>? ORDER BY seq", (after,)):
        req = urllib.request.Request(base + "/api/v1/events", body.encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as response:
            ack = json.load(response)
            if response.status != 200 or not isinstance(ack, dict) or ack.get("event_id") != event_id or ack.get("status") not in ("saved", "duplicate"):
                raise ValueError(f"Missing acknowledgement for {event_id}")
        with db:
            db.execute("INSERT INTO cursors VALUES(?,?) ON CONFLICT(endpoint) DO UPDATE SET seq=max(seq,excluded.seq)",
                       (base, seq))
        count += 1
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="musicstats-phone.sqlite3", help="local PC archive")
    commands = parser.add_subparsers(dest="cmd", required=True)
    commands.add_parser("import").add_argument("file", type=Path)
    commands.add_parser("sync").add_argument("--server", default="http://127.0.0.1:8000")
    commands.add_parser("status")
    args = parser.parse_args()
    db = connect(args.db)
    try:
        if args.cmd == "import":
            saved, dup = ingest(db, args.file)
            print(f"saved={saved} duplicate={dup}")
        elif args.cmd == "sync":
            print(f"acknowledged={push(db, args.server)}")
        else:
            print("events=" + str(db.execute("SELECT count(*) FROM events").fetchone()[0]))
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(1, str(exc) + "\n")
    finally:
        db.close()


if __name__ == "__main__":
    main()
