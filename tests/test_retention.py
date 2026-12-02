import tempfile
import time
import unittest
from pathlib import Path

from rss_addon.store import Article, Store


class RetentionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "rss.db", retention_days=1)
        self.stream = self.store.put_source("news", "News", "rss", {"url": "https://example.com/feed"})["stream"]
        self.now = int(time.time())
        self.old = self.now - 2 * 86400

    def add(self, key, observed):
        self.store.ingest(self.stream, [Article(key, key, "News", "https://example.com/" + key, observed)],
                          observed=observed)

    def read(self, checkpoint=None, **args):
        return self.store.headlines([self.stream], since=0, checkpoint=checkpoint, **args)

    def test_checkpoint_continues_after_retention_including_legacy_expired(self):
        self.add("old", self.old)
        pending = self.read("pending")
        acked = self.read("acked")
        self.store.acknowledge(acked["batch_id"])
        # An existing installation can contain a historically expired checkpoint.
        with self.store._db(write=True) as db:
            db.execute("UPDATE checkpoints SET expired=1 WHERE name='pending'")
        self.assertEqual(1, self.store.prune(now=self.now, force=True)["articles"])
        self.add("new", self.now)
        self.store.acknowledge(pending["batch_id"])
        new = self.read("pending")
        self.assertEqual([[2, "new"]], new["sources"]["News"])
        self.store.acknowledge(new["batch_id"])
        self.store.acknowledge(pending["batch_id"])
        self.assertEqual(0, self.read("pending")["count"])
        self.assertEqual(1, self.read("acked")["count"])
        self.assertIsNone(self.store.article(1))

    def test_still_visible_entry_preserves_identity(self):
        self.add("old", self.old)
        first = self.read("news")
        self.store.acknowledge(first["batch_id"])
        self.add("old", self.now)
        self.assertEqual(0, self.store.prune(now=self.now, force=True)["articles"])
        self.assertEqual(0, self.read("news")["count"])
        self.assertEqual(1, self.read()["sources"]["News"][0][0])

    def test_page_continues_over_surviving_rows_after_prune(self):
        self.add("first", self.now)
        self.add("old", self.old)
        self.add("last", self.now)
        page = self.read(limit=1)
        self.assertTrue(page["has_more"])
        self.store.prune(now=self.now, force=True)
        self.add("outside-page", self.now)
        continued = self.read(after=page["next_after"], until=page["until"])
        self.assertEqual([[3, "last"]], continued["sources"]["News"])
        self.assertFalse(continued["has_more"])

    def test_prune_rate_limit(self):
        self.assertTrue(self.store.prune(now=self.now)["pruned"])
        self.assertFalse(self.store.prune(now=self.now+60)["pruned"])
