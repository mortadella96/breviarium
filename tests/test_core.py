import json
import tempfile
import threading
import unittest
from pathlib import Path

from breviarium.engine import Worker, sanitize_result
from breviarium.media import ProcessingError
from breviarium.obsidian import export, local_markdown
from breviarium.store import Store, canonical_video, fingerprint


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = Store(self.root / "data")

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def item(self):
        return self.store.add(
            source_kind="file", title="Prova", creator="@creator", keys=["sha256:abc"]
        )[0]

    def result(self):
        return {
            "title": "Studio",
            "summary": [{"text": "Fare una pausa.", "sources": ["a0"]}],
            "points": [],
            "lists": [],
            "topics": ["Studio"],
            "warnings": [],
            "frames": [],
            "sources": [{"id": "a0", "seconds": 0, "kind": "audio"}],
        }

    def test_short_and_long_tiktok_urls_use_stable_id(self):
        a = canonical_video("https://www.tiktok.com/@alice/video/123456?is_from_webapp=1")
        b = canonical_video("https://m.tiktok.com/@bob/video/123456#section")
        self.assertEqual(a, b)
        for url in (
            "http://www.tiktok.com/@a/video/1",
            "https://tiktok.com.evil.test/video/1",
            "https://127.0.0.1/private",
            "https://www.tiktok.com:8080/video/1",
            "https://user@www.tiktok.com/video/1",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                canonical_video(url)

    def test_file_rename_does_not_create_another_record(self):
        first = self.root / "first.mp4"
        second = self.root / "second.mp4"
        first.write_bytes(b"original video")
        second.write_bytes(first.read_bytes())
        key = "sha256:" + fingerprint(first)
        item, _ = self.store.add(source_kind="file", title="First", keys=[key])
        duplicate, reused = self.store.add(
            source_kind="file", title="Second", keys=["sha256:" + fingerprint(second)]
        )
        self.assertTrue(reused)
        self.assertEqual(item["id"], duplicate["id"])
        self.assertEqual(len(self.store.items()), 1)

    def test_interrupted_rerun_preserves_previous_result(self):
        item = self.item()
        self.store.complete(item["id"], self.result())
        self.store.update(item["id"], status="running", attempt=2)
        self.store.recover()
        recovered = self.store.get(item["id"])
        self.assertEqual(recovered["status"], "interrupted")
        self.assertEqual(recovered["result"]["summary"][0]["text"], "Fare una pausa.")
        self.assertEqual(self.store.events()[0]["kind"], "interrupted")

    def test_result_rejects_invented_evidence_references(self):
        result = self.result()
        result["summary"].append({"text": "Aggiunta non supportata", "sources": ["unknown"]})
        result = sanitize_result(result, {"a0"})
        self.assertEqual(len(result["summary"]), 1)
        self.assertTrue(result["warnings"])

    def test_obsidian_creates_links_and_preserves_personal_notes(self):
        vault = self.root / "vault"
        vault.mkdir()
        existing = vault / "Studio.md"
        existing.write_text("Una mia nota personale.\n")
        item = self.item()
        self.store.complete(item["id"], self.result())
        item = self.store.get(item["id"])
        path = Path(export(item, self.store.root, vault))
        text = path.read_text()
        self.assertEqual(path.name, "Studio (2).md")
        self.assertIn("Creator: @creator", text)
        self.assertIn("**Argomenti:** Studio", text)
        self.assertNotIn("[[breviarium/Creator/", text)
        self.assertNotIn("[[breviarium/Argomenti/", text)
        self.assertFalse((vault / "breviarium/Creator").exists())
        self.assertFalse((vault / "breviarium/Argomenti").exists())
        self.assertIn("[[Studio]]", text)
        self.assertIn("creator/creator", text)
        self.assertEqual(existing.read_text(), "Una mia nota personale.\n")
        path.write_text(text + "\nUna modifica fatta a mano.\n")
        with self.assertRaises(ValueError):
            export(item, self.store.root, vault)
        self.assertIn("modifica fatta a mano", path.read_text())

    def test_obsidian_reexport_uses_same_file(self):
        vault = self.root / "vault"
        vault.mkdir()
        item = self.item()
        self.store.complete(item["id"], self.result())
        item = self.store.get(item["id"])
        first = export(item, self.store.root, vault)
        item["result"]["title"] = "Nuovo titolo"
        second = export(item, self.store.root, vault)
        self.assertEqual(first, second)
        self.assertIn("Nuovo titolo", Path(second).read_text())

    def test_markdown_does_not_embed_external_images_from_source(self):
        item = self.item()
        self.store.complete(item["id"], self.result())
        item = self.store.get(item["id"])
        item["result"]["summary"][0]["text"] = (
            "![leak](https://example.com/track) <script>x</script>"
        )
        text = local_markdown(item)
        self.assertNotIn("![leak]", text)
        self.assertNotIn("<script>", text)

    def test_failed_media_read_cleans_temporary_files(self):
        from types import SimpleNamespace

        root = Path(__file__).resolve().parents[1]
        paths_file = root / "runtime/paths.json"
        if not paths_file.exists():
            self.skipTest("Richiede i componenti video locali")
        paths = {
            key: str(root / Path(value))
            for key, value in json.loads(paths_file.read_text()).items()
        }
        broken = self.root / "broken.mp4"
        broken.write_bytes(b"not a video")
        item, _ = self.store.add(
            source_kind="file", title="File incomprensibile", media_path=str(broken)
        )
        worker = Worker.__new__(Worker)
        worker.root = root
        worker.data = self.store.root
        worker.store = self.store
        worker.model = SimpleNamespace(paths=paths)
        worker.guard = threading.RLock()
        (worker.data / "tmp").mkdir()
        with self.assertRaises(ProcessingError):
            worker.process(item["id"], threading.Event())
        self.assertEqual(list((worker.data / "tmp").iterdir()), [])

    def test_download_alias_is_mapped_to_original_item(self):
        original, _ = self.store.add(source_kind="file", title="Originale", keys=["sha256:same"])
        alias, _ = self.store.add(source_kind="link", title="Link", keys=["url:short"])
        self.store.merge_keys(alias["id"], original["id"])
        self.assertEqual(self.store.lookup("url:short")["id"], original["id"])


if __name__ == "__main__":
    unittest.main()
