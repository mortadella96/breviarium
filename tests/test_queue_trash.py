import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from breviarium.engine import TikTokLoginRequired, Worker
from breviarium.media import Cancelled
from breviarium.store import Store


class QueueTrashTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = Store(self.root / "data")

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_trash_restore_preserves_result_and_a_new_upload_can_reuse_the_video(self):
        item, _ = self.store.add(source_kind="file", title="Originale", keys=["sha256:original"])
        result = {
            "title": "Risultato",
            "summary": [{"text": "Testo presente nel video.", "sources": ["a0"]}],
            "warnings": [],
        }
        self.store.complete(item["id"], result)
        self.store.trash(item["id"])
        self.assertEqual(self.store.items(), [])
        self.assertIsNone(self.store.lookup("sha256:original"))
        self.assertEqual(self.store.get(item["id"])["result"], result)
        restored = self.store.restore(item["id"])
        self.assertEqual(restored["status"], "completed")
        self.assertEqual(self.store.lookup("sha256:original")["id"], item["id"])
        self.store.trash(item["id"])
        new, duplicate = self.store.add(source_kind="file", title="Nuovo", keys=["sha256:original"])
        self.assertFalse(duplicate)
        self.assertNotEqual(new["id"], item["id"])
        self.assertEqual(self.store.lookup("sha256:original")["id"], new["id"])

    def test_link_restore_cannot_create_duplicate_of_a_new_active_analysis(self):
        url = "https://www.tiktok.com/@creator/video/12345"
        item, _ = self.store.add(
            source_kind="link", source_url=url, title="Uno", keys=["tiktok:12345"]
        )
        self.store.trash(item["id"])
        self.store.add(source_kind="link", source_url=url, title="Due", keys=["tiktok:12345"])
        with self.assertRaises(ValueError):
            self.store.restore(item["id"])

    def test_waiting_video_can_be_trashed_and_restored_at_end_of_queue(self):
        first, _ = self.store.add(source_kind="file", title="First")
        second, _ = self.store.add(source_kind="file", title="Second")
        model = SimpleNamespace(status={"ready": True, "state": "ready"}, paths={}, stop=lambda: None)
        worker = Worker(self.root, self.store, model, lambda: {"queue_paused": True})
        try:
            self.assertTrue(worker.move_to_front(second["id"]))
            self.assertTrue(worker.trash_queued(second["id"]))
            self.assertFalse(worker.trash_queued(second["id"]))
            self.assertEqual(self.store.queued_ids(), [first["id"]])
            self.assertNotIn(second["id"], worker.cancel_flags)
            restored = worker.restore_queued(second["id"])
            self.assertEqual(restored["status"], "queued")
            self.assertEqual(self.store.queued_ids(), [first["id"], second["id"]])
            self.assertIn(second["id"], worker.cancel_flags)
            self.store.update(first["id"], status="running")
            self.assertFalse(worker.trash_queued(first["id"]))
            self.assertIsNone(self.store.get(first["id"])["deleted_at"])
        finally:
            worker.stop()

    def test_previous_analysis_time_survives_retry_and_is_backfilled_for_saved_results(self):
        item, _ = self.store.add(source_kind="file", title="Video")
        self.store.complete(item["id"], {"title": "Risultato", "warnings": ["Avviso"]})
        saved = self.store.get(item["id"])
        self.assertEqual(saved["analyzed_at"], saved["finished_at"])
        self.assertEqual(saved["message"], "Completed with warnings")
        self.store.update(item["id"], status="queued", stage="queued", finished_at=None)
        self.assertEqual(self.store.get(item["id"])["analyzed_at"], saved["analyzed_at"])
        with self.store.db:
            self.store.db.execute("ALTER TABLE items DROP COLUMN analyzed_at")
        self.store.close()
        self.store = Store(self.root / "data")
        previous = self.store.get(item["id"])
        self.assertEqual(previous["analyzed_at"], self.store.events()[0]["created_at"])
        self.store.update(item["id"], status="failed", finished_at="2026-11-25T15:00:00+00:00")
        self.assertEqual(self.store.get(item["id"])["analyzed_at"], previous["analyzed_at"])

    def test_pause_persists_fifo_order_and_cancelled_waiting_job_is_not_run(self):
        first, _ = self.store.add(source_kind="file", title="Primo")
        second, _ = self.store.add(source_kind="file", title="Secondo")
        third, _ = self.store.add(source_kind="file", title="Terzo")
        visited = []
        done = threading.Event()

        class TestWorker(Worker):
            def process(inner, item_id, cancel):
                visited.append(item_id)
                inner.store.update(item_id, status="completed")
                if len(visited) == 2:
                    done.set()

        model = SimpleNamespace(status={"ready": True, "state": "ready"}, paths={}, stop=lambda: None)
        worker = TestWorker(self.root, self.store, model, lambda: {"queue_paused": True})
        try:
            self.assertTrue(worker.paused)
            self.assertEqual(visited, [])
            worker.cancel(second["id"])
            worker.set_paused(False)
            self.assertTrue(done.wait(3))
            self.assertEqual(visited, [first["id"], third["id"]])
            self.assertEqual(self.store.get(second["id"])["status"], "interrupted")
        finally:
            worker.stop()

    def test_tiktok_login_wait_is_retried_only_after_session_refresh(self):
        url = "https://www.tiktok.com/@creator/video/12345"
        item, _ = self.store.add(source_kind="link", source_url=url, title="TikTok")
        cookie_file = self.store.root / "private" / "tiktok-cookies.txt"
        cookie_file.parent.mkdir(exist_ok=True)
        authenticated = ".tiktok.com\tTRUE\t/\tTRUE\t0\tsessionid\tfixture\n"
        cookie_file.write_text(authenticated)
        os.utime(cookie_file, (time.time() - 20, time.time() - 20))
        completed = threading.Event()
        visits = []

        class TestWorker(Worker):
            def _process(inner, identity, cancel):
                visits.append(identity)
                if len(visits) == 1:
                    raise TikTokLoginRequired()
                inner.store.complete(identity, {"title": "Ripreso", "warnings": []})
                completed.set()

        model = SimpleNamespace(status={"ready": True, "state": "ready"}, paths={}, stop=lambda: None)
        worker = TestWorker(self.root, self.store, model, lambda: {})
        try:
            for _ in range(70):
                if self.store.get(item["id"])["status"] == "waiting_login":
                    break
                time.sleep(0.025)
            self.assertEqual(self.store.get(item["id"])["status"], "waiting_login")
            cookie_file.write_text(authenticated.replace("sessionid", "ttwid"))
            self.assertFalse(completed.wait(0.65))
            self.assertEqual(visits, [item["id"]])
            cookie_file.write_text(authenticated)
            self.assertTrue(completed.wait(3))
            self.assertEqual(visits, [item["id"], item["id"]])
            self.assertEqual(self.store.get(item["id"])["status"], "completed")
        finally:
            worker.stop()

    def test_pause_releases_worker_and_resume_restarts_after_reopening(self):
        first, _ = self.store.add(source_kind="file", title="Primo")
        second, _ = self.store.add(source_kind="file", title="Secondo")
        self.store.update(second["id"], status="interrupted")
        item_id = first["id"]
        original = {"title": "Risultato precedente", "summary": [], "warnings": []}
        self.store.complete(item_id, original)
        started = threading.Event()
        cleanup = threading.Event()
        next_finished = threading.Event()
        resumed = threading.Event()
        visits = []
        model = SimpleNamespace(status={"ready": True, "state": "ready"}, paths={}, stop=lambda: None)

        class TestWorker(Worker):
            def _process(inner, identity, cancel):
                item = inner.store.get(identity)
                inner.store.update(identity, status="running", attempt=item["attempt"] + 1)
                visits.append(identity)
                if identity == item_id and visits.count(item_id) == 1:
                    inner.progress(identity, "summary", 76, "Checking the note")
                    started.set()
                    if cancel.wait(3):
                        cleanup.wait(3)
                        raise Cancelled()
                    raise RuntimeError("Pausa non ricevuta")
                inner.store.complete(identity, {"title": "Nuovo", "summary": [], "warnings": []})
                (resumed if identity == item_id else next_finished).set()

        worker = TestWorker(self.root, self.store, model, lambda: {"queue_paused": True})
        try:
            worker.enqueue(item_id)
            worker.set_paused(False)
            self.assertTrue(started.wait(4))
            worker.enqueue(second["id"])
            with worker.guard:
                worker.active_progress[1].since -= 120
            current = self.store.get(item_id)
            estimate = worker.estimated_progress(current)
            self.assertGreater(estimate, current["progress"])
            self.assertTrue(worker.pause_analysis(item_id))
            pausing = self.store.get(item_id)
            self.assertEqual(pausing["status"], "pausing")
            self.assertEqual(pausing["progress"], estimate)
            self.assertFalse(worker.resume_analysis(item_id))
            cleanup.set()
            self.assertTrue(next_finished.wait(4))
            item = self.store.get(item_id)
            self.assertEqual(item["status"], "paused")
            self.assertEqual(worker.estimated_progress(item), estimate)
            self.assertEqual(item["result"], original)
            self.assertTrue(item["finished_at"])
            self.assertNotIn("interrupted", [event["kind"] for event in self.store.events()])
        finally:
            cleanup.set()
            worker.stop()

        worker = TestWorker(self.root, self.store, model, lambda: {"queue_paused": True})
        try:
            self.assertEqual(self.store.get(item_id)["status"], "paused")
            self.assertTrue(worker.resume_analysis(item_id))
            self.assertFalse(worker.resume_analysis(item_id))
            self.assertEqual(self.store.get(item_id)["status"], "queued")
            worker.set_paused(False)
            self.assertTrue(resumed.wait(4))
            self.assertEqual(visits, [item_id, second["id"], item_id])
            self.assertEqual(self.store.get(item_id)["result"]["title"], "Nuovo")
        finally:
            worker.stop()

    def test_recovery_finishes_an_in_progress_pause_without_requeuing(self):
        item, _ = self.store.add(source_kind="file", title="Pausa da recuperare")
        self.store.update(item["id"], status="pausing", started_at="2026-01-01T10:00:00+00:00")
        self.store.recover()
        recovered = self.store.get(item["id"])
        self.assertEqual(recovered["status"], "paused")
        self.assertTrue(recovered["finished_at"])
        self.assertEqual(self.store.events(), [])

    def test_attempt_timer_is_saved_on_error_and_does_not_include_waiting_time(self):
        item, _ = self.store.add(source_kind="file", title="Prova")
        worker = Worker.__new__(Worker)
        worker.store = self.store
        worker.model = SimpleNamespace(paths={})
        worker.guard = threading.RLock()

        def fail(item_id, cancel):
            worker.progress(item_id, "audio", 10, "Test")
            raise RuntimeError("controlled failure")

        worker._process = fail
        with self.assertRaises(RuntimeError):
            worker.process(item["id"], threading.Event())
        item = self.store.get(item["id"])
        self.assertTrue(item["started_at"])
        self.assertTrue(item["finished_at"])
        self.assertGreaterEqual(item["elapsed_seconds"], 0)
        self.assertLess(item["elapsed_seconds"], 2)

    def test_progress_is_monotonic_within_an_attempt_and_resets_for_a_new_attempt(self):
        item, _ = self.store.add(source_kind="file", title="Example")
        worker = Worker.__new__(Worker)
        worker.store = self.store
        worker.model = SimpleNamespace(paths={})
        worker.guard = threading.RLock()
        observed = []

        def analyze(item_id, cancel):
            for stage, checkpoint in (("read", 12), ("frames", 44), ("audio", 16), ("saving", 100)):
                worker.progress(item_id, stage, checkpoint, stage)
                saved = self.store.get(item_id)
                observed.append(saved["progress"])

        worker._process = analyze
        worker.process(item["id"], threading.Event())
        worker.process(item["id"], threading.Event())
        first, frames, lower, last = observed[:4]
        self.assertLess(first, frames)
        self.assertEqual(frames, lower)
        self.assertEqual(last, 99)
        self.assertEqual(observed[:4], observed[4:])

    def test_slow_summary_uses_history_and_moves_gradually_between_checkpoints(self):
        from breviarium.progress import AnalysisProgress

        history = [{"download": 6, "audio": 18, "frames": 125, "vision": 220,
                    "audio_filter": 40, "summary": 390, "saving": 6}] * 4
        progress = AnalysisProgress(history, "quick", 0)
        progress.advance(76, 10)
        start = progress.value(10)
        self.assertLess(start, 55)
        self.assertLess(start, progress.value(40))
        self.assertLess(progress.value(40), progress.value(100))
        self.assertLessEqual(progress.value(3000), start + 6)
        before_next_checkpoint = progress.value(3010)
        progress.advance(77, 3010)
        self.assertGreaterEqual(progress.value(3010), before_next_checkpoint)
        progress.advance(95, 3020)
        self.assertLess(progress.value(3020), 100)

    def test_paused_queue_keeps_manual_priority_after_reopening(self):
        first, _ = self.store.add(source_kind="file", title="Primo")
        second, _ = self.store.add(source_kind="file", title="Secondo")
        third, _ = self.store.add(source_kind="file", title="Terzo")
        expected = [third["id"], first["id"], second["id"]]
        model = SimpleNamespace(status={"ready": True, "state": "ready"}, paths={}, stop=lambda: None)
        worker = Worker(self.root, self.store, model, lambda: {"queue_paused": True})
        try:
            self.assertTrue(worker.move_to_front(third["id"]))
            self.assertTrue(worker.move_to_front(third["id"]))
            self.assertEqual(self.store.queued_ids(), expected)
            self.assertEqual(self.store.get(third["id"])["queued_at"], third["queued_at"])
        finally:
            worker.stop()
        self.store.close()
        self.store = Store(self.root / "data")
        self.assertEqual(self.store.queued_ids(), expected)
        self.store.update(third["id"], status="running", stage="queued")

        visited = []
        done = threading.Event()

        class TestWorker(Worker):
            def process(inner, item_id, cancel):
                visited.append(item_id)
                inner.store.update(item_id, status="completed")
                if len(visited) == 3:
                    done.set()

        worker = TestWorker(self.root, self.store, model, lambda: {})
        try:
            self.assertTrue(done.wait(3))
            self.assertEqual(visited, expected)
        finally:
            worker.stop()

    def test_recovery_does_not_count_hours_while_the_app_was_closed(self):
        item, _ = self.store.add(source_kind="file", title="Interrotto")
        self.store.db.execute(
            "UPDATE items SET status='running',started_at=?,updated_at=? WHERE id=?",
            ("2026-01-01T10:00:00+00:00", "2026-01-01T10:00:12+00:00", item["id"]),
        )
        self.store.db.commit()
        self.store.recover()
        recovered = self.store.get(item["id"])
        self.assertEqual(recovered["elapsed_seconds"], 12)
        self.assertEqual(recovered["elapsed_estimated"], 1)
        self.assertEqual(recovered["status"], "interrupted")

    def test_old_database_receives_new_fields_without_losing_notes(self):
        self.store.close()
        c = sqlite3.connect(self.root / "data/archive.sqlite3")
        for col in [
            "deleted_at",
            "analysis_mode",
            "queued_at",
            "queue_priority",
            "started_at",
            "finished_at",
            "elapsed_seconds",
        ]:
            c.execute("ALTER TABLE items DROP COLUMN " + col)
        c.commit()
        c.close()
        self.store = Store(self.root / "data")
        item, _ = self.store.add(source_kind="file", title="Archivio migrato")
        self.assertEqual(item["analysis_mode"], "fast")
        self.assertEqual(item["queue_priority"], 0)
        self.assertIsNone(item["deleted_at"])


if __name__ == "__main__":
    unittest.main()
