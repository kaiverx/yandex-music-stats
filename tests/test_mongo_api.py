"""Opt-in integration test. Start a test MongoDB and install backend deps plus httpx."""
import os
import sys
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))


@unittest.skipUnless(os.getenv("MUSICSTATS_TEST_MONGO"), "set MUSICSTATS_TEST_MONGO to a test instance URI")
class MongoAPI(unittest.TestCase):
    def test_concurrent_replay_and_conflict(self):
        from fastapi.testclient import TestClient
        from pymongo import MongoClient
        from app.main import app
        uri = os.environ["MUSICSTATS_TEST_MONGO"]
        database = "musicstats_test_" + uuid.uuid4().hex
        row = dict(event_id="stable",device_id="android",event_type="TRACK_STARTED",
                   occurred_at="2025-01-03T08:01:02.321+08:00",title="Трек")
        with MongoClient(uri) as mongo, patch.dict(os.environ, MONGODB_URI=uri, MONGODB_DATABASE=database):
            try:
                with TestClient(app) as client:
                    self.assertEqual(client.get("/health").status_code,200)
                    def post(_):
                        response = client.post("/api/v1/events",json=row)
                        response.raise_for_status()
                        return response.json()["status"]
                    with ThreadPoolExecutor(4) as pool:
                        statuses = list(pool.map(post, range(8)))
                    self.assertEqual(statuses.count("saved"),1)
                    self.assertEqual(statuses.count("duplicate"),7)
                    self.assertEqual(client.post("/api/v1/events", json=dict(row,title="Другой")).status_code,409)
                    self.assertEqual(client.post("/api/v1/events", json=dict(row,event_type="OTHER")).status_code,422)
                    self.assertEqual(len(client.get("/api/v1/events").json()),1)
                    self.assertEqual(client.get("/api/v1/stats?period=all").json()["started"],1)
            finally:
                mongo.drop_database(database)
