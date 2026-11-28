import contextlib
import json
import secrets
import tempfile
import threading
import unittest
from unittest.mock import patch, Mock
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

from app import Application, WINDOWS, handler_for
from breviarium.store import Store


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        app = Application.__new__(Application)
        app.data = Path(self.temp.name)
        app.store = Store(app.data)
        app.token = secrets.token_hex(24)
        app.settings = {"vault_path": "", "export_folder": "breviarium", "auto_export": False}
        app.settings_file = app.data / "settings.json"
        app.config_lock = threading.RLock()
        app.model = SimpleNamespace(status={"ready": True})
        self.enqueued = []
        app.worker = SimpleNamespace(
            enqueue=self.enqueued.append, cancel=lambda _: True,
            estimated_progress=lambda item: item["progress"],
            move_to_front=app.store.move_to_front,
        )
        self.app = app
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(app))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.app.store.close()
        self.temp.cleanup()

    def post(self, path, data, headers=None, raw=False):
        supplied = {
            "Content-Type": "application/octet-stream" if raw else "application/json",
            "X-Breviarium-Token": self.app.token,
        }
        if headers:
            supplied.update(headers)
        request = urllib.request.Request(
            self.base + path, data=data if raw else json.dumps(data).encode(), headers=supplied
        )
        with urllib.request.urlopen(request) as response:
            return json.load(response)

    def test_external_page_cannot_submit_requests(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.post(
                "/api/jobs",
                {"url": "https://www.tiktok.com/@a/video/123"},
                {"Origin": "https://external.example"},
            )
        self.assertEqual(error.exception.code, 403)
        error.exception.close()
        self.assertEqual(self.enqueued, [])

    @unittest.skipUnless(WINDOWS, "Comportamento specifico di Windows")
    def test_windows_uses_imported_sessions_and_fast_mode(self):
        with urllib.request.urlopen(self.base + "/") as response:
            self.assertIn(b'data-platform="windows"', response.read())
        for route, payload, code in (
            ("/api/tiktok-login", {}, 501),
            ("/api/instagram-login", {}, 501),
            ("/api/jobs", {"url": "https://www.tiktok.com/@a/video/123", "analysis_mode": "deep"}, 400),
        ):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.post(route, payload)
            self.assertEqual(error.exception.code, code)
            error.exception.close()
        self.assertEqual(self.enqueued, [])

    def test_missing_session_token_is_rejected(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.post(
                "/api/jobs",
                {"url": "https://www.tiktok.com/@a/video/123"},
                {"X-Breviarium-Token": ""},
            )
        self.assertEqual(error.exception.code, 403)
        error.exception.close()

    def test_duplicate_link_is_not_enqueued_twice(self):
        first = self.post("/api/jobs", {"url": "https://www.tiktok.com/@a/video/123?x=1"})
        second = self.post("/api/jobs", {"url": "https://m.tiktok.com/@a/video/123"})
        self.assertFalse(first["duplicate"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(first["item"]["id"], second["item"]["id"])
        self.assertEqual(len(self.enqueued), 1)

    def test_manual_description_is_saved_with_a_new_link_and_a_file(self):
        first = self.post(
            "/api/jobs",
            {"url": "https://www.tiktok.com/@a/video/123", "description": "Testo del post."},
        )["item"]
        self.assertEqual(first["description"], "Testo del post.")
        self.assertEqual(first["description_origin"], "manual")
        upload = self.post("/api/uploads?filename=video.mp4", b"video", raw=True)
        second = self.post(
            "/api/jobs", {"upload_id": upload["upload_id"], "description": "Descrizione del file."}
        )["item"]
        self.assertEqual(second["description"], "Descrizione del file.")

    def test_description_can_be_saved_without_reprocessing_video_and_not_while_running(self):
        item, _ = self.app.store.add(source_kind="file", title="Video")
        self.app.store.update(item["id"], status="completed")
        saved = self.post(
            "/api/items/" + item["id"] + "/description", {"description": "Nuovo testo."}
        )["item"]
        self.assertEqual(saved["description"], "Nuovo testo.")
        self.assertEqual(self.enqueued, [])
        self.app.store.update(item["id"], status="running")
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.post(
                "/api/items/" + item["id"] + "/description", {"description": "Non applicare."}
            )
        error.exception.close()
        self.assertEqual(self.app.store.get(item["id"])["description"], "Nuovo testo.")

    def test_refreshing_post_description_uses_metadata_only_and_does_not_change_creator(self):
        item, _ = self.app.store.add(
            source_kind="link",
            title="Video",
            creator="@manual",
            source_url="https://vm.tiktok.com/example/",
        )
        self.app.store.update(item["id"], status="completed")
        self.app.model.paths = {"python": "python", "ffmpeg": "ffmpeg"}
        value = {"creator": "@different", "description": "Testo scritto dal creator."}
        with patch("app.command", return_value=(json.dumps(value).encode(), b"", 0)) as command:
            updated = self.post("/api/items/" + item["id"] + "/refresh-description", {})["item"]
        self.assertEqual(updated["description"], value["description"])
        self.assertEqual(updated["creator"], "@manual")
        self.assertEqual(updated["description_origin"], "tiktok")
        self.assertIn("--metadata-only", command.call_args.args[0])

    def test_saving_description_can_update_only_derived_caption_information(self):
        item, _ = self.app.store.add(source_kind="file", title="Video")
        r = {
            "title": "Video",
            "summary": [],
            "points": [],
            "lists": [],
            "topics": [],
            "frames": [],
            "warnings": [],
            "sources": [],
            "processing_seconds": 20,
        }
        self.app.store.complete(item["id"], r)
        self.app.model.session = lambda: contextlib.nullcontext()
        updated = dict(r, description_points=[{"text": "Nuova informazione.", "sources": ["d0"]}])
        with (
            patch("breviarium.quality.refine_description", return_value=updated) as refine,
            patch(
                "breviarium.quality.organize_topics",
                side_effect=lambda model, result: dict(result, taxonomy_version=1),
            ),
        ):
            item = self.post(
                "/api/items/" + item["id"] + "/description",
                {"description": "Nuova informazione.", "analyze": True},
            )["item"]
        self.assertEqual(item["result"]["processing_seconds"], 20)
        self.assertEqual(self.enqueued, [])
        self.assertTrue(refine.called)
        self.assertEqual(item["result"]["description_points"], updated["description_points"])

    def test_duplicate_upload_returns_existing_result(self):
        payload = b"video content"
        first = self.post("/api/uploads?filename=first.mp4", payload, raw=True)
        result = self.post("/api/jobs", {"upload_id": first["upload_id"]})
        duplicate = self.post("/api/uploads?filename=renamed.mp4", payload, raw=True)
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(result["item"]["id"], duplicate["item"]["id"])
        self.assertEqual(len(list((self.app.data / "uploads").glob("*.mp4"))), 1)

    def test_arbitrary_web_urls_are_rejected(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.post("/api/jobs", {"url": "https://127.0.0.1/private"})
        self.assertEqual(error.exception.code, 400)
        error.exception.close()
        self.assertEqual(self.enqueued, [])

    def test_running_progress_matches_in_queue_and_detail(self):
        item, _ = self.app.store.add(source_kind="file", title="Example")
        self.app.store.update(item["id"], status="running", progress=42)
        self.app.worker.estimated_progress = lambda item: item["progress"] + 3
        with urllib.request.urlopen(self.base + "/api/state") as response:
            self.assertEqual(json.load(response)["items"][0]["progress"], 45)
        with urllib.request.urlopen(self.base + "/api/items/" + item["id"]) as response:
            self.assertEqual(json.load(response)["progress"], 45)
        self.assertEqual(self.app.store.get(item["id"])["progress"], 42)

    def test_queue_priority_updates_both_positions_and_rejects_running_items(self):
        first, _ = self.app.store.add(source_kind="file", title="First")
        second, _ = self.app.store.add(source_kind="file", title="Second")
        active, _ = self.app.store.add(source_kind="file", title="Active")
        self.app.store.update(active["id"], status="running")
        path = "/api/items/" + second["id"]
        with urllib.request.urlopen(self.base + path) as response:
            self.assertEqual(json.load(response)["queue_position"], 2)
        self.post(path + "/prioritize", {})
        with urllib.request.urlopen(self.base + path) as response:
            self.assertEqual(json.load(response)["queue_position"], 1)
        with urllib.request.urlopen(self.base + "/api/state") as response:
            positions = {item["id"]: item["queue_position"] for item in json.load(response)["items"]}
        self.assertEqual(positions, {first["id"]: 2, second["id"]: 1, active["id"]: None})
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.post("/api/items/" + active["id"] + "/prioritize", {})
        self.assertEqual(error.exception.code, 409)
        error.exception.close()

    def test_deletion_removes_analysis_from_state_and_restores_it(self):
        value = self.post("/api/jobs", {"url": "https://www.tiktok.com/@a/video/987"})
        item_id = value["item"]["id"]
        self.post("/api/items/" + item_id + "/delete", {})
        with urllib.request.urlopen(self.base + "/api/state") as response:
            state = json.load(response)
        self.assertEqual(state["items"], [])
        self.assertEqual(state["trash"][0]["id"], item_id)
        self.post("/api/items/" + item_id + "/restore", {})
        self.assertIsNone(self.app.store.get(item_id)["deleted_at"])

    def test_invalid_analysis_mode_is_rejected(self):
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.post(
                "/api/jobs",
                {"url": "https://www.tiktok.com/@a/video/123", "analysis_mode": "invalid"},
            )
        self.assertEqual(error.exception.code, 400)
        error.exception.close()

    def test_anonymous_tiktok_cookies_do_not_replace_saved_session(self):
        header = "# Netscape HTTP Cookie File\n"
        valid = header + ".tiktok.com\tTRUE\t/\tTRUE\t0\tsessionid\tfixture\n"
        self.post("/api/tiktok-session", {"cookies": valid})
        for invalid in (valid.replace("sessionid", "ttwid"), valid.replace("\t0\t", "\t1\t")):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.post("/api/tiktok-session", {"cookies": invalid})
            self.assertEqual(error.exception.code, 400)
            error.exception.close()
        loc = self.app.data / "private" / "tiktok-cookies.txt"
        self.assertEqual(loc.read_text(), valid)

    def test_session_import_keeps_only_tiktok_cookies_locally(self):
        value = "# Netscape HTTP Cookie File\n.tiktok.com\tTRUE\t/\tTRUE\t2147483647\tsessionid\tFAKE_TEST_COOKIE\n.example.org\tTRUE\t/\tTRUE\t2147483647\tsecret\tNOT_TIKTOK\n"
        self.post("/api/tiktok-session", {"cookies": value})
        path = self.app.data / "private/tiktok-cookies.txt"
        self.assertIn("FAKE_TEST_COOKIE", path.read_text())
        self.assertNotIn("NOT_TIKTOK", path.read_text())
        if not WINDOWS:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.post("/api/tiktok-session", {"remove": True})
        self.assertFalse(path.exists())

    @unittest.skipIf(WINDOWS, "La finestra di accesso è un componente Mac")
    def test_tiktok_login_opens_isolated_window_owned_by_this_app(self):
        process = Mock()
        process.poll.return_value = None
        helper_root = self.app.data / "application"
        (helper_root / "runtime/breviarium-tiktok.app").mkdir(parents=True)
        with (
            patch("app.ROOT", helper_root),
            patch("app.subprocess.Popen", return_value=process) as launch,
        ):
            self.assertTrue(self.post("/api/tiktok-login", {})["started"])
            args = launch.call_args.args[0]
            self.assertEqual(args[:4], ["/usr/bin/open", "-n", "-W", "-a"])
            self.assertEqual(Path(args[4]).name, "breviarium-tiktok.app")
            self.assertEqual(Path(args[6]), self.app.data / "private/tiktok-cookies.txt")
            self.assertTrue(str(args[7]).isdigit())
            self.post("/api/tiktok-login", {})
            self.assertEqual(launch.call_count, 1)
        self.assertEqual((self.app.data / "private").stat().st_mode & 0o777, 0o700)

    def test_existing_wrong_username_is_refreshed_without_changing_the_analysis(self):
        self.app.model.paths = {
            "python": "python",
            "downloader_python": "python",
            "ffmpeg": "ffmpeg",
        }
        (self.app.data / "tmp").mkdir()
        item, _ = self.app.store.add(
            source_kind="link",
            source_url="https://vm.tiktok.com/example/",
            title="Video salvato",
            creator="@7521943257589580855",
        )
        self.app.store.update(item["id"], status="completed")
        result = {"creator": "@real_name", "creator_id": "7521943257589580855"}
        with patch("app.command", return_value=(json.dumps(result).encode(), b"", 0)) as command:
            refreshed = self.post("/api/items/" + item["id"] + "/refresh-creator", {})["item"]
        self.assertEqual(refreshed["creator"], "@real_name")
        self.assertEqual(refreshed["title"], "Video salvato")
        self.assertEqual(refreshed["status"], "completed")
        self.assertIn("--metadata-only", command.call_args.args[0])

    def test_failed_username_refresh_preserves_the_existing_name(self):
        self.app.model.paths = {"python": "python", "ffmpeg": "ffmpeg"}
        (self.app.data / "tmp").mkdir()
        item, _ = self.app.store.add(
            source_kind="link",
            source_url="https://vm.tiktok.com/example/",
            title="Video salvato",
            creator="@manual_name",
        )
        self.app.store.update(item["id"], status="completed")
        with patch("app.command", return_value=(b"", b'{"error":"TikTok non disponibile"}', 2)):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.post("/api/items/" + item["id"] + "/refresh-creator", {})
            error.exception.close()
        self.assertEqual(self.app.store.get(item["id"])["creator"], "@manual_name")

    def test_entering_a_username_removes_only_the_obsolete_creator_warning(self):
        item, _ = self.app.store.add(source_kind="file", title="Video")
        warning = "Creator non indicato: puoi aggiungerlo prima di inviare la nota a Obsidian."
        result = {
            "title": "Video",
            "warnings": [warning, "Una scritta è poco leggibile."],
            "summary": [],
            "frames": [],
        }
        self.app.store.complete(item["id"], result)
        updated = self.post("/api/items/" + item["id"] + "/creator", {"creator": "@real_name"})[
            "item"
        ]
        self.assertEqual(updated["result"]["warnings"], ["Una scritta è poco leggibile."])
        self.assertEqual(updated["status"], "review")

    def test_social_links_use_one_jobs_endpoint_and_instagram_aliases_are_duplicates(self):
        first = self.post("/api/jobs", {"url": "https://www.instagram.com/reel/Ab_Cd-12/?igsh=1"})
        repeated = self.post("/api/jobs", {"url": "https://instagram.com/p/Ab_Cd-12/"})
        tiktok = self.post("/api/jobs", {"url": "https://www.tiktok.com/@name/video/1234"})
        self.assertEqual(first["item"]["platform"], "instagram")
        self.assertTrue(repeated["duplicate"])
        self.assertEqual(first["item"]["id"], repeated["item"]["id"])
        self.assertEqual(tiktok["item"]["platform"], "tiktok")
        self.assertEqual(len(self.enqueued), 2)

    def test_instagram_session_import_is_isolated_and_private(self):
        cookies = "# Netscape HTTP Cookie File\n.instagram.com\tTRUE\t/\tTRUE\t0\tsessionid\ttest-value\n.tiktok.com\tTRUE\t/\tTRUE\t0\tsessionid\tother-value\n"
        self.post("/api/instagram-session", {"cookies": cookies})
        path = self.app.data / "private/instagram-cookies.txt"
        self.assertIn("instagram.com", path.read_text())
        self.assertNotIn("tiktok.com", path.read_text())
        if not WINDOWS:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertFalse((self.app.data / "private/tiktok-cookies.txt").exists())
        self.post("/api/instagram-session", {"remove": True})
        self.assertFalse(path.exists())

    def test_instagram_description_refresh_preserves_platform_origin(self):
        item, _ = self.app.store.add(
            source_kind="link",
            source_url="https://www.instagram.com/p/ABC/",
            title="Post",
            keys=["instagram:ABC"],
        )
        self.app.store.update(item["id"], status="failed")
        with patch.object(
            self.app,
            "read_post_metadata",
            return_value={"description": "Una descrizione originale."},
        ) as metadata:
            result = self.app.refresh_description(self.app.store.get(item["id"]))
        self.assertEqual(result["description_origin"], "instagram")
        self.assertEqual(result["description"], "Una descrizione originale.")
        metadata.assert_called_once()


if __name__ == "__main__":
    unittest.main()
