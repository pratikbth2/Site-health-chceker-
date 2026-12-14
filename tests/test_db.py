"""Tests for recent-checks storage, using a temporary SQLite file."""

import asyncio
import os
import tempfile
import unittest
from unittest import mock

import db


def response(url, score):
    return {"url": url, "final_url": url, "status": "up", "status_code": 200,
            "score": score, "response_time_ms": 120}


class TestHistory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {"DB_PATH": os.path.join(self.tmp.name, "test.db")}
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()
        os.environ.pop("DATABASE_URL", None)
        asyncio.run(db.init())

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_saves_and_returns_newest_first(self):
        asyncio.run(db.save_check(response("https://a.com", 90)))
        asyncio.run(db.save_check(response("https://b.com", 40)))
        rows = asyncio.run(db.recent_checks(10))
        self.assertEqual([r["url"] for r in rows], ["https://b.com", "https://a.com"])
        self.assertEqual(rows[0]["score"], 40)
        self.assertTrue(rows[0]["checked_at"])

    def test_limit(self):
        for i in range(5):
            asyncio.run(db.save_check(response(f"https://{i}.com", i)))
        self.assertEqual(len(asyncio.run(db.recent_checks(3))), 3)

    def test_storage_errors_do_not_raise(self):
        with mock.patch.dict(os.environ, {"DB_PATH": "/nonexistent-dir/x.db"}):
            asyncio.run(db.save_check(response("https://a.com", 90)))  # logged, not raised
            self.assertEqual(asyncio.run(db.recent_checks()), [])


if __name__ == "__main__":
    unittest.main()
