import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from archive_pipeline import ArchivePipeline
from transcript import TranscriptStore


class ArchivePipelineTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.transcript = TranscriptStore(self.db)
        self.when = datetime(2026, 12, 11, 20, tzinfo=UTC)
        self.tmp = tempfile.TemporaryDirectory()
        self.archive_dir = Path(self.tmp.name) / "archives"

    def tearDown(self):
        self.tmp.cleanup()
        self.db.close()

    def add(self, mid, uid, login, text):
        self.transcript.record("stream-42", mid, uid, login, text, self.when)

    def pipeline(self):
        def local_model(messages, records):
            return {"summary": "Viewers discussed a current event as opinion.",
                    "viewpoints": [{"text": "A viewpoint", "source_ids": [records[0]["message_id"]]},
                                   {"text": "bad citation", "source_ids": ["invented"]}]}
        return ArchivePipeline(self.db, self.archive_dir, client=local_model)

    def test_exports_clean_text_and_validates_digest_sources(self):
        self.add("m1", "u1", "alice", "Hi 😀\nwe discussed it")
        self.add("m2", "u2", "bob", "Another line")
        pipeline = self.pipeline()
        self.assertTrue(pipeline.queue("stream-42"))
        self.assertTrue(pipeline.finish("stream-42", now_utc=self.when.isoformat()))
        path = Path(self.db.execute("SELECT export_path FROM transcript_archive_runs").fetchone()[0])
        self.assertTrue(path.exists())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.archive_dir.stat().st_mode & 0o777, 0o700)
        rows = path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(rows[0], "alice: Hi we discussed it")
        digest = pipeline.get_digest("stream-42")
        self.assertFalse(digest["is_verified_truth"])
        self.assertEqual(digest["viewpoints"], [{"text": "A viewpoint", "source_ids": ["m1"]}])
        self.assertEqual(pipeline._ollama.__name__, "_ollama")

    def test_source_deletions_invalidate_file_and_digest(self):
        self.add("m1", "u1", "alice", "discussion")
        self.add("m2", "u2", "bob", "another")
        pipeline = self.pipeline()
        self.assertTrue(pipeline.finish("stream-42"))
        path = Path(self.db.execute("SELECT export_path FROM transcript_archive_runs").fetchone()[0])
        self.assertTrue(path.exists())
        self.transcript.opt_out("u1")
        self.assertFalse(path.exists())
        self.assertIsNone(pipeline.get_digest("stream-42"))

    def test_restart_retries_pending_job(self):
        self.add("m1", "u1", "alice", "discussion")
        pipeline = self.pipeline()
        self.assertTrue(pipeline.queue("stream-42"))
        self.assertEqual(pipeline.recover_pending(), ["stream-42"])
        self.assertEqual(pipeline.get_digest("stream-42")["summary"],
                         "Viewers discussed a current event as opinion.")

    def test_optout_during_local_generation_cannot_publish_stale_export(self):
        self.add("m1", "u1", "alice", "discussion")
        self.transcript.record("stream-42", "m2", "u2", "bob", "follow up", self.when)
        def racing_model(messages, records):
            self.transcript.opt_out("u1")
            return {"summary": "Stale generated text", "viewpoints": []}
        pipeline = ArchivePipeline(self.db, self.archive_dir, client=racing_model)
        self.assertTrue(pipeline.queue("stream-42"))
        self.assertFalse(pipeline.finish("stream-42"))
        self.assertEqual(list(self.archive_dir.glob("stream-*.txt")) if self.archive_dir.exists() else [], [])
        self.assertIsNone(pipeline.get_digest("stream-42"))

    def test_export_is_complete_beyond_model_batch_limit(self):
        for i in range(2001):
            self.transcript.record("stream-42", f"m{i:04}", f"u{i%3}", f"user{i%3}", f"message {i}", self.when)
        calls = []
        def model(messages, records):
            calls.append(len(messages))
            return {"summary": f"batch {len(calls)}", "viewpoints": []}
        pipeline = ArchivePipeline(self.db, self.archive_dir, client=model)
        self.assertTrue(pipeline.queue("stream-42"))
        self.assertTrue(pipeline.finish("stream-42"))
        path = Path(self.db.execute("SELECT export_path FROM transcript_archive_runs").fetchone()[0])
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2001)
        self.assertEqual(lines[-1], "user2: message 2000")
        self.assertGreater(len(calls), 1)
        self.assertLessEqual(max(calls), 80)
        self.assertEqual(len(pipeline.get_digest("stream-42")["source_message_ids"]), 2001)

    def test_local_model_failure_keeps_full_export_recoverable(self):
        self.add("m1", "u1", "alice", "discussion")
        def broken_model(messages, records):
            raise ConnectionError("local model unavailable")
        pipeline = ArchivePipeline(self.db, self.archive_dir, client=broken_model)
        self.assertTrue(pipeline.queue("stream-42"))
        self.assertFalse(pipeline.finish("stream-42"))
        status, path = self.db.execute("SELECT status,export_path FROM transcript_archive_runs").fetchone()
        self.assertEqual(status, "exported")
        self.assertEqual(Path(path).read_text(encoding="utf-8"), "alice: discussion\n")
        self.assertIsNone(pipeline.get_digest("stream-42"))

    def test_rejects_public_ollama_endpoint(self):
        with self.assertRaises(ValueError):
            ArchivePipeline(self.db, self.archive_dir, ollama_url="https://example.com")


if __name__ == "__main__":
    unittest.main()
