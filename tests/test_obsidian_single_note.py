import contextlib
import hashlib
import json
import tempfile
import threading
import unittest
from pathlib import Path

from app import Application
from breviarium.obsidian import (
    export, export_linked, note_filename, refresh_analysis_properties, registry_path,
)
from breviarium.store import Store


class SingleNoteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.vault = self.root / "vault"
        self.vault.mkdir()
        self.data = self.root / "data"
        self.data.mkdir()
        self.item = {
            "id": "0123456789abcdef",
            "title": "Nebula",
            "creator": "@creator",
            "source_url": "",
            "attempt": 1,
            "result": {
                "title": "Nebula",
                "summary": [{"text": "Mostra il plugin Nebula.", "sources": ["v0"]}],
                "points": [],
                "lists": [],
                "topics": ["Nebula", "Obsidian", "BRAT"],
                "warnings": [],
                "frames": [],
            },
        }

    def tearDown(self):
        self.temp.cleanup()

    def legacy(self):
        new = Path(export(self.item, self.data, self.vault))
        old = new.with_name(self.item["id"] + ".md")
        new.rename(old)
        reg = registry_path(self.data, old)
        reg.write_text(json.dumps({"sha256": hashlib.sha256(old.read_bytes()).hexdigest()}))
        return old

    def test_one_readable_note_includes_topics_and_creator_without_empty_hubs(self):
        note = Path(export(self.item, self.data, self.vault))
        text = note.read_text()
        self.assertEqual(note.name, "Nebula.md")
        self.assertEqual(
            [p.resolve() for p in (self.vault / "breviarium").rglob("*.md")], [note.resolve()]
        )
        self.assertIn("Creator: @creator", text)
        self.assertIn("**Argomenti:** Nebula, Obsidian, BRAT", text)
        self.assertIn("argomento/nebula", text)
        self.assertIn("creator/creator", text)
        self.assertNotIn("/Creator/", text)
        self.assertNotIn("/Argomenti/", text)

    def test_refresh_adds_analysis_properties_without_rewriting_personal_edits(self):
        note = Path(export(self.item, self.data, self.vault))
        registry = registry_path(self.data, note)
        body = note.read_text().replace("data_analisi: null\n", "").replace(
            'stato: "pronto"', 'stato: "da-rivedere"'
        ) + "\nUna mia aggiunta e un [[collegamento]].\n"
        note.write_text(body)
        old_registry = registry.read_bytes()
        item = dict(
            self.item, obsidian_path=str(note), analyzed_at="2026-11-25T14:35:18+00:00",
            result=dict(self.item["result"], warnings=["Avviso"])
        )
        refresh_analysis_properties(item, self.data, self.vault.resolve())
        revised = note.read_text()
        self.assertIn('data_analisi: "2026-11-25T14:35:18+00:00"', revised)
        self.assertIn('stato: "completato"', revised)
        self.assertEqual(revised.split("\n---\n", 1)[1], body.split("\n---\n", 1)[1])
        self.assertEqual(registry.read_bytes(), old_registry)
        refresh_analysis_properties(item, self.data, self.vault.resolve())
        self.assertEqual(note.read_text(), revised)

    def test_app_title_edit_renames_existing_note_preserves_backlinks_and_survives_retry(self):
        app = Application.__new__(Application)
        app.data = self.data
        app.config_lock = threading.RLock()
        app.settings = {"vault_path": str(self.vault), "export_folder": "breviarium"}
        app.store = Store(self.data)
        self.addCleanup(app.store.close)
        item, _ = app.store.add(source_kind="file", title="Nebula")
        app.store.complete(item["id"], self.item["result"])
        current = app.store.get(item["id"])
        old = Path(export(current, self.data, self.vault))
        app.store.update(item["id"], obsidian_path=str(old))
        other = self.vault / "Personale.md"
        other.write_text(
            "[[Nebula#Riassunto|Nota]] e [appunto](breviarium/Video/Nebula.md#Riassunto).\n"
            "\x60[[Nebula]]\x60\n"
        )
        with old.open("a", encoding="utf-8") as note:
            note.write("\nUna mia aggiunta.\n")
        (self.vault / "GUIDA Nebula.md").write_text("Titolo già usato.")

        saved = app.save_title(item["id"], "GUIDA Nebula")
        new = Path(saved["obsidian_path"])
        self.assertEqual(saved["title"], "GUIDA Nebula")
        self.assertEqual(saved["result"]["title"], "GUIDA Nebula")
        self.assertEqual(new.name, "GUIDA Nebula (2).md")
        self.assertFalse(old.exists())
        self.assertIn('title: "GUIDA Nebula"', new.read_text())
        self.assertIn("# GUIDA Nebula\n", new.read_text())
        self.assertIn("Una mia aggiunta.", new.read_text())
        self.assertIn("[[GUIDA Nebula (2)#Riassunto|Nota]]", other.read_text())
        self.assertIn("(breviarium/Video/GUIDA%20Nebula%20%282%29.md#Riassunto)", other.read_text())
        self.assertIn("\x60[[Nebula]]\x60", other.read_text())
        with self.assertRaisesRegex(ValueError, "modificata in Obsidian"):
            export(saved, self.data, self.vault)
        app.store.complete(item["id"], dict(self.item["result"], title="Altro titolo automatico"))
        reprocessed = app.store.get(item["id"])
        self.assertEqual(reprocessed["title"], "GUIDA Nebula")
        self.assertEqual(reprocessed["result"]["title"], "GUIDA Nebula")

    def test_equal_titles_keep_both_videos_without_using_internal_ids(self):
        first = Path(export(self.item, self.data, self.vault))
        self.item["id"] = "fedcba9876543210"
        second = Path(export(self.item, self.data, self.vault))
        self.assertEqual(first.name, "Nebula.md")
        self.assertEqual(second.name, "Nebula (2).md")
        self.assertTrue(first.is_file())
        self.assertTrue(second.is_file())

    def test_existing_personal_note_with_different_case_is_not_overwritten(self):
        folder = self.vault / "breviarium/Video"
        folder.mkdir(parents=True)
        personal = folder / "nebula.md"
        personal.write_text("Appunti personali")
        note = Path(export(self.item, self.data, self.vault))
        self.assertEqual(note.name, "Nebula (2).md")
        self.assertEqual(personal.read_text(), "Appunti personali")

    def test_matching_personal_note_elsewhere_does_not_create_an_ambiguous_self_link(self):
        personal = self.vault / "Nebula.md"
        personal.write_text("Una nota personale pertinente.")
        note = Path(export(self.item, self.data, self.vault))
        self.assertEqual(note.name, "Nebula (2).md")
        self.assertIn("[[Nebula]]", note.read_text())
        self.assertEqual(personal.read_text(), "Una nota personale pertinente.")

    def test_legacy_id_is_renamed_and_original_can_be_recovered(self):
        old = self.legacy()
        before = old.read_bytes()
        note = Path(export(self.item, self.data, self.vault))
        self.assertEqual(note.name, "Nebula.md")
        self.assertFalse(old.exists())
        backup = self.vault / ".trash/breviarium" / self.item["id"] / old.name
        self.assertEqual(backup.read_bytes(), before)
        self.assertEqual(export(self.item, self.data, self.vault), str(note))

    def test_edited_legacy_note_is_preserved(self):
        old = self.legacy()
        old.write_text(old.read_text() + "\nUn mio appunto.")
        with self.assertRaises(ValueError):
            export(self.item, self.data, self.vault)
        self.assertIn("Un mio appunto.", old.read_text())
        self.assertFalse((old.parent / "Nebula.md").exists())

    def test_legacy_rename_does_not_break_existing_personal_backlinks(self):
        old = self.legacy()
        personal = self.vault / "Mappa.md"
        personal.write_text("Vedi [[" + old.stem + "]].")
        with self.assertRaisesRegex(ValueError, "collegamenti in entrata"):
            export(self.item, self.data, self.vault)
        self.assertTrue(old.exists())
        self.assertIn(old.stem, personal.read_text())

    def test_reexport_accepts_legacy_windows_line_endings_without_accepting_edits(self):
        note = Path(export(self.item, self.data, self.vault))
        exported = note.read_bytes()
        note.write_bytes(exported.replace(b"\n", b"\r\n"))
        self.assertEqual(export(self.item, self.data, self.vault), str(note))
        self.assertEqual(note.read_bytes(), exported)

        edited = exported.replace(b"\n", b"\r\n") + b"\r\nNota personale.\r\n"
        note.write_bytes(edited)
        with self.assertRaisesRegex(ValueError, "modificata in Obsidian"):
            export(self.item, self.data, self.vault)
        self.assertEqual(note.read_bytes(), edited)

    def test_reexport_does_not_link_the_note_to_itself_or_to_old_empty_hubs(self):
        note = Path(export(self.item, self.data, self.vault))
        hub = self.vault / "breviarium/Argomenti/nebula.md"
        hub.parent.mkdir()
        hub.write_text("# Nebula")
        existing = self.vault / "Una nota.md"
        existing.write_text("Informazioni correlate")
        export(
            self.item,
            self.data,
            self.vault,
            related=["breviarium/Video/Nebula", "breviarium/Argomenti/nebula", "Una nota"],
        )
        text = note.read_text()
        self.assertIn("[[Una nota]]", text)
        self.assertNotIn("[[breviarium/Video/Nebula]]", text)
        self.assertNotIn("[[breviarium/Argomenti/", text)

    def test_verified_links_are_reciprocal_and_keep_the_prior_reasons_on_reexport(self):
        old = Path(export(self.item, self.data, self.vault, related={}))
        second = {
            **self.item,
            "id": "second-analysis",
            "result": {
                **self.item["result"],
                "title": "Grafo di Obsidian come galassia",
                "summary": [{"text": "Una galassia visualizza il grafo delle note.", "sources": ["v0"]}],
            },
        }
        old_relative = "breviarium/Video/Nebula"
        reason = "visualizzazione delle note come galassia"
        new = Path(export(second, self.data, self.vault, related={old_relative: reason}))
        reverse = "[[breviarium/Video/Grafo di Obsidian come galassia]]"
        self.assertIn(f"[[{old_relative}]] — {reason}", new.read_text())
        self.assertIn(f"{reverse} — {reason}", old.read_text())
        self.assertEqual(Path(export(self.item, self.data, self.vault, related={})), old)
        self.assertEqual(Path(export(second, self.data, self.vault, related={})), new)
        export(second, self.data, self.vault, related={old_relative: reason})
        self.assertEqual(old.read_text().count(reverse), 1)
        self.assertEqual(new.read_text().count(f"[[{old_relative}]]"), 1)

    def test_linking_respects_manual_edits_to_an_existing_export(self):
        old = Path(export(self.item, self.data, self.vault, related={}))
        edited = old.read_text() + "\nAggiunta personale.\n"
        old.write_text(edited)
        second = {
            **self.item,
            "id": "second-analysis",
            "result": {**self.item["result"], "title": "Visualizzare un vault"},
        }
        new = Path(export(
            second, self.data, self.vault,
            related={"breviarium/Video/Nebula": "visualizzazione delle note di Obsidian"},
        ))
        self.assertIn("[[breviarium/Video/Nebula]]", new.read_text())
        self.assertEqual(old.read_text(), edited)

    def test_linked_export_uses_two_passages_and_ignores_metadata_only_overlap(self):
        related = self.vault / "Grafo.md"
        related_body = "# Grafo\n\nIl grafo di Obsidian diventa una galassia di note.\n"
        related.write_text(related_body)
        (self.vault / "Obsidian.md").write_text(
            "---\ntitle: Obsidian\n---\n# Obsidian\n\nOggi annoto le fatture di casa.\n"
        )
        (self.vault / "Altre note.md").write_text(
            "# Altre note\n\nTengo le ricette di famiglia.\n\n"
            "## Collegamenti tematici\n\n- [[Grafo]] — grafo di Obsidian come galassia\n"
        )
        self.item["result"]["summary"] = [
            {"text": "Nebula trasforma il grafo delle note in una galassia.", "sources": ["v0"]}
        ]

        class Model:
            paths = {"quality_python": True}

            def session(self, cancel=None):
                return contextlib.nullcontext()

            def chat(self, prompt, schema, **kwargs):
                assert "fatture" not in prompt and "ricette" not in prompt
                return {"links": [
                    {"id": 0, "reason": "visualizzazione del grafo come galassia",
                     "from_new": "il grafo delle note in una galassia",
                     "from_existing": "il grafo di Obsidian diventa una galassia di note"},
                    {"id": 42, "reason": "riferimento senza nota",
                     "from_new": "stelle", "from_existing": "stelle"},
                ]}

        note = Path(export_linked(Model(), self.item, self.data, self.vault))
        self.assertIn("[[Grafo]] — visualizzazione del grafo come galassia", note.read_text())
        self.assertNotIn("[[Obsidian]]", note.read_text())
        self.assertNotIn("[[Altre note]]", note.read_text())
        self.assertEqual(related.read_text(), related_body)

    def test_unsupported_link_quotes_are_rejected(self):
        old = self.vault / "Grafo.md"
        old.write_text("Il grafo di Obsidian rende visibili le note collegate.")
        self.item["result"]["summary"] = [
            {"text": "Il grafo delle note appare in Obsidian.", "sources": ["v0"]}
        ]

        class Model:
            paths = {"quality_python": True}

            def session(self, cancel=None):
                return contextlib.nullcontext()

            def chat(self, *args, **kwargs):
                return {"links": [{"id": 0, "reason": "organizzazione del grafo di Obsidian",
                    "from_new": "il grafo delle note appare in Obsidian",
                    "from_existing": "il grafo usa un nuovo plugin sperimentale"}]}

        note = Path(export_linked(Model(), self.item, self.data, self.vault))
        self.assertNotIn("[[Grafo]]", note.read_text())

    def test_note_titles_cannot_become_paths_or_invalid_obsidian_targets(self):
        for title in ("../../Nebula", "[Nebula] #tag: test", "😀" * 200, "..."):
            name = note_filename(title)
            self.assertTrue(name)
            self.assertLessEqual(len(name.encode()), 220)
            self.assertFalse(any(c in name for c in "/\\[]#^:"))


if __name__ == "__main__":
    unittest.main()
