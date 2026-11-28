import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from breviarium.platforms import canonical_post, platform_for_url, cookie_path
from breviarium.instagram import (
    parse_gallery,
    allowed_asset_url,
    retrieve,
    download_assets,
    InstagramError,
)
from breviarium.collections import (
    persist_media,
    read_manifest,
    read_collection,
    public_source,
    source_label,
)
from breviarium.media import ProcessingError, Cancelled
from breviarium.store import Store, fingerprint
from breviarium.engine import Worker
from breviarium.obsidian import export

URL = "https://www.instagram.com/reel/Ab_Cd-12/"


def messages(kinds=("jpg", "mp4", "png")):
    base = {
        "post_shortcode": "Ab_Cd-12",
        "username": "real.handle",
        "user_id": 123,
        "full_name": "Nome visualizzato",
        "description": "La descrizione originale.",
    }
    return [[2, "", base]] + [
        [3, f"https://scontent.cdninstagram.com/{i}.{ext}", dict(base, extension=ext)]
        for i, ext in enumerate(kinds)
    ]


class InstagramTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_aliases_use_case_sensitive_post_identity(self):
        for path in ("p/Ab_Cd-12", "reel/Ab_Cd-12/", "reels/Ab_Cd-12/", "name/p/Ab_Cd-12/"):
            self.assertEqual(
                canonical_post("https://www.instagram.com/" + path + "?igsh=x"),
                "instagram:Ab_Cd-12",
            )
        self.assertNotEqual(canonical_post(URL), canonical_post(URL.lower()))
        self.assertTrue(canonical_post("https://instagram.com/share/reel/ABC/").startswith("url:"))

    def test_rejects_profile_story_feed_and_host_spoofing(self):
        for url in (
            "https://instagram.com/name/",
            "https://instagram.com/stories/name/1/",
            "https://instagram.com/direct/inbox/",
            "https://instagram.com.evil.test/p/ABC/",
            "https://user@instagram.com/p/ABC/",
            "https://instagram.com:8000/p/ABC/",
            "http://instagram.com/p/ABC/",
            "https://instagram.com/p/../",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                canonical_post(url)

    def test_gallery_in_band_errors_do_not_masquerade_as_success(self):
        for text, expected in (
            ("SSL certificate error", "certificates"),
            ("429 rate limit", "rate-limiting"),
            ("AuthorizationError login required", "sign-in"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(InstagramError, expected):
                parse_gallery([[-1, {"error": text}]], URL)

    def test_separate_session_files(self):
        self.assertEqual(platform_for_url(URL), "instagram")
        self.assertNotEqual(cookie_path(self.root, "instagram"), cookie_path(self.root, "tiktok"))
        with self.assertRaises(ValueError):
            cookie_path(self.root, "../private")

    def test_mixed_carousel_keeps_order_caption_and_handle(self):
        data = parse_gallery(messages(), URL)
        self.assertEqual(data["creator"], "@real.handle")
        self.assertEqual(data["description"], "La descrizione originale.")
        self.assertEqual([a["kind"] for a in data["assets"]], ["image", "video", "image"])
        self.assertEqual([a["index"] for a in data["assets"]], [1, 2, 3])

    def test_owner_id_and_display_name_are_not_guessed_as_handle(self):
        rows = messages(("jpg",))
        for row in rows:
            row[-1].pop("username", None)
        self.assertEqual(parse_gallery(rows, URL)["creator"], "")

    def test_incomplete_oversized_or_untrusted_post_fails_as_whole(self):
        for rows in (
            [],
            messages(("jpg",) * 21),
            [[3, "https://localhost/private", {"extension": "jpg"}]],
            [[3, "https://scontent.cdninstagram.com/x", {"extension": "exe"}]],
        ):
            with self.assertRaises(InstagramError):
                parse_gallery(rows, URL)

    def test_mismatched_post_or_incomplete_carousel_is_rejected(self):
        rows = messages()
        rows[-1][-1]["count"] = 4
        with self.assertRaises(InstagramError):
            parse_gallery(rows, URL)
        with self.assertRaises(InstagramError):
            parse_gallery(messages(), URL.replace("Ab_Cd-12", "different"))

    def test_gallery_counts_standalone_music_but_keeps_only_carousel_slides(self):
        rows = messages(("jpg", "mp4"))
        for index, row in enumerate(rows):
            row[-1].update(count=3)
            if index:
                row[-1].update(num=index)
        music_url = "https://scontent.cdninstagram.com/soundtrack.mp4"
        rows.append([3, music_url, {"num": 3, "extension": "mp4", "audio_url": music_url}])
        data = parse_gallery(rows, URL)
        self.assertEqual([a["kind"] for a in data["assets"]], ["image", "video"])
        self.assertEqual([a["index"] for a in data["assets"]], [1, 2])
        self.assertEqual(data["description"], "La descrizione originale.")

        with self.assertRaisesRegex(InstagramError, "incomplete"):
            parse_gallery(rows[:2] + rows[3:], URL)

    def test_gallery_extraction_asks_for_complete_video_with_audio(self):
        from breviarium.instagram import extract_metadata

        def run(args, **kwargs):
            config = json.loads((self.root / "instagram-config.json").read_text())
            self.assertEqual(
                config["extractor"]["instagram"],
                {"videos": "merged", "previews": False, "audio": "merged"},
            )
            self.assertIn("--config-ignore", args)
            return SimpleNamespace(returncode=0, stdout=json.dumps(messages()).encode(), stderr=b"")

        with patch("breviarium.instagram.subprocess.run", side_effect=run):
            extract_metadata(URL, self.root)

    def test_cdn_allowlist_checks_scheme_host_credentials_and_port(self):
        for url in ("https://cdninstagram.com/x", "https://scontent.fbcdn.net/x"):
            self.assertTrue(allowed_asset_url(url))
        for url in (
            "http://cdninstagram.com/x",
            "https://cdninstagram.com.evil.test/x",
            "https://127.0.0.1/x",
            "https://cdninstagram.com:8080/x",
            "https://u@fbcdn.net/x",
        ):
            self.assertFalse(allowed_asset_url(url))

    def test_metadata_only_does_not_download_media(self):
        with (
            patch(
                "breviarium.instagram.extract_metadata", return_value=parse_gallery(messages(), URL)
            ),
            patch("breviarium.instagram.download_assets") as download,
        ):
            result = retrieve(URL, self.root, metadata_only=True)
        download.assert_not_called()
        self.assertNotIn("assets", result)

    def response(self, status, headers):
        response = Mock(status_code=status, headers=headers)
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        return response

    def test_redirect_cannot_contact_private_host(self):
        session = Mock()
        session.get.return_value = self.response(302, {"Location": "http://127.0.0.1/private"})
        with patch("requests.Session", return_value=session), self.assertRaises(InstagramError):
            download_assets(parse_gallery(messages(("jpg",)), URL), self.root)
        self.assertEqual(session.get.call_count, 1)
        self.assertEqual(list(self.root.glob("source-*")), [])

    def test_size_error_removes_partial_download(self):
        response = self.response(200, {"Content-Type": "image/jpeg"})
        response.iter_content.return_value = iter([b"123", b"456"])
        session = Mock()
        session.get.return_value = response
        with (
            patch("requests.Session", return_value=session),
            patch("breviarium.instagram.MAX_BYTES", 5),
            self.assertRaises(InstagramError),
        ):
            download_assets(parse_gallery(messages(("jpg",)), URL), self.root)
        self.assertEqual(list(self.root.glob("source-*")), [])

    def collection(self, name, kinds=("image", "video")):
        folder = self.root / name
        folder.mkdir()
        assets = []
        for i, kind in enumerate(kinds, 1):
            file = folder / (str(i) + (".jpg" if kind == "image" else ".mp4"))
            file.write_bytes(kind.encode() + str(i).encode())
            assets.append({"path": str(file), "kind": kind, "index": i})
        return persist_media({"assets": assets}, folder, self.root / "media", name)

    def test_collection_cache_detects_changed_or_missing_asset(self):
        manifest = self.collection("first")
        records = read_manifest(manifest)
        self.assertEqual([r["kind"] for r in records], ["image", "video"])
        records[0]["path"].write_bytes(b"changed")
        with self.assertRaises(ProcessingError):
            read_manifest(manifest)

    def test_duplicate_identity_includes_all_content_and_order(self):
        a, b = self.collection("first"), self.collection("second")
        self.assertEqual(fingerprint(a), fingerprint(b))
        changed = self.collection("third", ("video", "image"))
        self.assertNotEqual(fingerprint(a), fingerprint(changed))

    def test_missing_slide_is_not_silently_skipped(self):
        manifest = self.collection("first")
        read_manifest(manifest)[1]["path"].unlink()
        with self.assertRaises(ProcessingError):
            read_manifest(manifest)

    def test_manifest_cannot_escape_collection(self):
        manifest = self.collection("first")
        data = json.loads(manifest.read_text())
        data["assets"][0]["file"] = "../outside.jpg"
        manifest.write_text(json.dumps(data))
        with self.assertRaises(ProcessingError):
            read_manifest(manifest)

    def test_downloaded_media_cannot_escape_temporary_folder(self):
        outside = self.root / "outside.mp4"
        outside.write_bytes(b"video")
        temp = self.root / "temp"
        temp.mkdir()
        with self.assertRaises(ProcessingError):
            persist_media({"path": str(outside)}, temp, self.root / "media", "id")

    def test_photo_reference_and_local_video_time(self):
        photo = {
            "id": "v0",
            "kind": "visual",
            "seconds": 12,
            "media_kind": "image",
            "media_index": 3,
        }
        video = {
            "id": "a0",
            "kind": "audio",
            "seconds": 13,
            "end_seconds": 15,
            "media_kind": "video",
            "media_index": 4,
            "local_seconds": 1,
            "local_end_seconds": 3,
        }
        self.assertNotIn("seconds", public_source(photo))
        self.assertEqual(source_label(photo), "Immagine 3")
        self.assertEqual(public_source(video)["seconds"], 1)
        self.assertEqual(public_source(video)["end_seconds"], 3)
        self.assertEqual(source_label(video), "Video 4 · 00:01")

    def test_mixed_reading_keeps_global_order_and_local_references(self):
        manifest = self.collection("first")
        temp = self.root / "reading"
        temp.mkdir()

        def command(args, **kwargs):
            if str(args[0]) == "ffmpeg":
                Path(args[-1]).write_bytes(b"photo")
                return b"", b"", 0
            return (
                json.dumps(
                    [
                        {
                            "file": str(args[-1]),
                            "text": "Slide originale",
                            "hash": "1",
                            "confidence": 1,
                        }
                    ]
                ).encode(),
                b"",
                0,
            )

        model = SimpleNamespace(paths={"ffmpeg": "ffmpeg"})
        with (
            patch("breviarium.collections.command", side_effect=command),
            patch("breviarium.collections.vision_reader", return_value=["vision"]),
            patch("breviarium.collections.inspect_video", return_value=(3, True)),
            patch(
                "breviarium.quality.read_video_audio",
                return_value=(
                    [{"id": "a0", "kind": "audio", "seconds": 1, "text": "Parlato originale"}],
                    [],
                ),
            ),
            patch(
                "breviarium.collections.frames",
                return_value=(
                    [
                        {
                            "file": "frame.jpg",
                            "seconds": 1,
                            "text": "Video",
                            "hash": "2",
                            "confidence": 1,
                        }
                    ],
                    [],
                ),
            ),
        ):
            audio, visual, duration, _ = read_collection(
                model, manifest, temp, self.root, threading.Event(), lambda *a: None, True
            )
        self.assertEqual(duration, 3)
        self.assertEqual(visual[0]["media_index"], 1)
        self.assertEqual(audio[0]["media_index"], 2)
        self.assertEqual(audio[0]["local_seconds"], 1)
        self.assertGreater(audio[0]["seconds"], visual[0]["seconds"])
        self.assertNotIn("seconds", public_source(visual[0]))

    def test_cancellation_prevents_reading_next_asset(self):
        manifest = self.collection("first")
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(Cancelled):
            read_collection(
                SimpleNamespace(paths={}),
                manifest,
                self.root,
                self.root,
                cancel,
                lambda *a: None,
                True,
            )

    def test_worker_saves_distinct_photos_and_one_obsidian_note(self):
        manifest = self.collection("first", ("image", "image", "image"))
        store = Store(self.root / "data")
        item, _ = store.add(
            source_kind="link",
            title="Post Instagram",
            source_url=URL,
            creator="@real.handle",
            media_path=str(manifest),
            keys=[canonical_post(URL)],
            description="Descrizione originale.",
        )
        worker = Worker.__new__(Worker)
        worker.store, worker.data, worker.root = store, store.root, self.root
        worker.guard = threading.RLock()
        worker.settings_getter = lambda: {}
        (store.root / "tmp").mkdir()
        selected = []
        for i, content in enumerate((b"first", b"second", b"first"), 1):
            file = self.root / f"photo-{i}.jpg"
            file.write_bytes(content)
            selected.append(
                {
                    "file": str(file),
                    "seconds": i - 1,
                    "text": f"Slide {i}",
                    "hash": str(i),
                    "confidence": 1,
                    "scene": i,
                    "media_kind": "image",
                    "media_index": i,
                }
            )

        def chat(prompt, schema, **kwargs):
            if kwargs.get("image"):
                return {
                    "kind": "photo",
                    "description": "Oggetto visibile.",
                    "visible_text": "",
                    "unclear": False,
                }
            if "title_basis" in schema["properties"]:
                self.assertIn("carosello", prompt)
                return {
                    "title": "Appunti di studio",
                    "title_basis": ["appunti di studio"],
                    "topics": ["Studio"],
                    "micro_topics": [],
                    "macro_topic": "Formazione",
                }
            return {
                "title": "Slide 1",
                "summary": [{"text": "Slide con appunti di studio.", "sources": ["v0"]}],
                "points": [],
                "lists": [],
                "topics": ["Studio"],
                "micro_topics": [],
                "macro_topic": "Formazione",
                "description_points": [],
                "warnings": [],
            }

        worker.model = SimpleNamespace(paths={}, chat=chat)
        with patch("breviarium.engine.read_collection", return_value=([], selected, 0, [])):
            worker.process(item["id"], threading.Event())
        result = store.get(item["id"])["result"]
        self.assertEqual(result["title"], "Appunti di studio")
        self.assertEqual(len(result["frames"]), 2)
        self.assertEqual([f["timestamp"] for f in result["frames"]], ["Immagine 1", "Immagine 2"])
        self.assertTrue(all("seconds" not in f for f in result["frames"]))
        self.assertTrue(all("seconds" not in s for s in result["sources"] if s["kind"] == "visual"))
        vault = self.root / "vault"
        vault.mkdir()
        note = Path(export(store.get(item["id"]), store.root, vault))
        self.assertEqual(note.stem, "Appunti di studio")
        self.assertIn("Immagine 1", note.read_text())
        self.assertEqual(len(list(vault.rglob("*.md"))), 1)
        store.close()
