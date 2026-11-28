import copy
import contextlib
import io
import json
import os
import runpy
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from breviarium.descriptions import clean_description, description_signature, description_sources
from breviarium.engine import sanitize_result
from breviarium.obsidian import export
from breviarium.quality import (
    ensure_summary,
    literal_sources,
    literals_supported,
    organize_topics,
    refine_description,
    summarize,
)
from breviarium.store import Store
from breviarium.taxonomy import tidy_taxonomy


def claim(text, source):
    return {"text": text, "sources": [source]}


def note():
    return {
        "title": "Nebula",
        "summary": [claim("Il video presenta Nebula per Obsidian.", "v0")],
        "points": [],
        "lists": [],
        "description_points": [],
        "topics": ["Nebula", "Obsidian", "BRAT"],
        "warnings": [],
        "frames": [],
        "sources": [{"id": "v0", "kind": "visual", "seconds": 4}],
        "processing_seconds": 35.5,
        "duration": 12,
    }


class DescriptionTaxonomyTests(unittest.TestCase):
    def run_downloader(self, description, metadata_only):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, dict(os.environ)):
            target = Path(folder) / "source.mp4"
            calls = []

            class Downloader:
                def __init__(self, options):
                    self.options = options

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    pass

                def extract_info(self, url, download):
                    calls.append(download)
                    if download:
                        target.write_bytes(b"video fixture")
                    return {
                        "id": "123",
                        "title": "Titolo distinto dalla descrizione",
                        "uploader": "creator",
                        "description": description,
                        "webpage_url": url,
                    }

                def prepare_filename(self, info):
                    return str(target)

            module = runpy.run_path(
                str(Path(__file__).resolve().parents[1] / "resources/download_video.py")
            )
            args = [
                "download_video.py",
                "https://www.tiktok.com/@creator/video/123",
                folder,
                "ffmpeg",
            ]
            if metadata_only:
                args.append("--metadata-only")
            output = io.StringIO()
            with (
                patch("yt_dlp.YoutubeDL", Downloader),
                patch.object(sys, "argv", args),
                contextlib.redirect_stdout(output),
            ):
                self.assertEqual(module["main"](), 0)
            return json.loads(output.getvalue()), calls

    def test_downloader_keeps_real_description_in_both_metadata_and_video_modes(self):
        for metadata_only in (True, False):
            with self.subTest(metadata_only=metadata_only):
                result, calls = self.run_downloader("Una descrizione concreta.", metadata_only)
                self.assertEqual(result["description"], "Una descrizione concreta.")
                self.assertNotEqual(result["description"], result["title"])
                self.assertEqual(calls, [not metadata_only])
                self.assertEqual("path" in result, not metadata_only)

    def test_missing_description_is_not_replaced_with_a_title_and_long_input_is_flagged(self):
        result, _ = self.run_downloader(None, True)
        self.assertEqual(result["description"], "")
        result, _ = self.run_downloader("x" * 20001, True)
        self.assertEqual(len(result["description"]), 20000)
        self.assertTrue(result["description_truncated"])

    def test_description_is_untimed_and_literal_numbers_and_names_are_supported(self):
        sources = description_sources("Nebula: piano gratuito, codice NEBULA20, 15 euro.")
        self.assertNotIn("seconds", sources[0])
        self.assertNotIn("seconds", literal_sources(sources)[0])
        self.assertTrue(
            literals_supported(claim("Il testo cita NEBULA20 e 15 euro.", "d0"), sources)
        )
        self.assertFalse(
            literals_supported(claim("Il testo cita NEBULA20 e 99 euro.", "d0"), sources)
        )

    def test_post_claims_cannot_be_presented_as_spoken_video_content(self):
        r = sanitize_result(
            {
                "title": "Nebula",
                "summary": [
                    claim("Il video presenta Nebula.", "v0"),
                    claim("Il codice è NEBULA20.", "d0"),
                ],
                "points": [],
                "lists": [
                    {"title": "Offerte", "kind": "items", "items": [claim("Costa 15 euro.", "d0")]}
                ],
            },
            {"v0", "d0"},
        )
        self.assertEqual([c["text"] for c in r["summary"]], ["Il video presenta Nebula."])
        self.assertEqual(len(r["description_points"]), 2)
        self.assertEqual(r["lists"], [])

    def test_description_does_not_become_a_fallback_video_summary(self):
        r = note()
        r["summary"] = []
        r["description_points"] = [claim("Il codice è NEBULA20.", "d0")]
        ensure_summary(r)
        self.assertEqual(r["summary"], [])

    def test_refining_only_description_keeps_video_images_and_original_timer(self):
        class Model:
            def chat(self, prompt, schema, **kwargs):
                if "supported" in schema["properties"]:
                    return {"supported": [0, 1, 2]}
                return {
                    "description_points": [
                        claim("Il codice è NEBULA20.", "d0"),
                        claim("Costa 99 euro.", "d0"),
                        claim("Il video presenta Nebula per Obsidian.", "d0"),
                    ]
                }

        prior = note()
        prior["frames"] = [{"file": "image.jpg", "seconds": 4}]
        before = copy.deepcopy(prior)
        r = refine_description(
            Model(), prior, "Il video presenta Nebula per Obsidian. Codice NEBULA20; costo 15 euro."
        )
        self.assertEqual(prior, before)
        self.assertEqual(r["frames"], prior["frames"])
        self.assertEqual(r["processing_seconds"], 35.5)
        self.assertEqual(r["summary"], prior["summary"])
        self.assertEqual([c["text"] for c in r["description_points"]], ["Il codice è NEBULA20."])
        self.assertEqual(r["sources"][-1], {"id": "d0", "kind": "description"})
        self.assertTrue(r["description_used"])
        self.assertEqual(
            r["description_signature"],
            description_signature(
                "Il video presenta Nebula per Obsidian. Codice NEBULA20; costo 15 euro."
            ),
        )

    def test_empty_description_clears_only_earlier_post_derived_content(self):
        class Model:
            def chat(self, *a, **k):
                raise AssertionError("An empty description needs no inference")

        r = note()
        r["description_points"] = [claim("Dato precedente.", "d0")]
        r["sources"].append({"id": "d0", "kind": "description"})
        updated = refine_description(Model(), r, "")
        self.assertEqual(updated["description_points"], [])
        self.assertEqual(updated["summary"], r["summary"])
        self.assertFalse(updated["description_used"])
        self.assertNotIn("d0", [s["id"] for s in updated["sources"]])

    def test_full_synthesis_accepts_description_and_taxonomy_without_inventing_a_timestamp(self):
        class Model:
            def chat(self, prompt, schema, **kwargs):
                if "supported" in schema["properties"]:
                    return {"supported": [0, 1]}
                return {
                    "title": "Nebula",
                    "macro_topic": "Software e applicazioni",
                    "topics": ["Obsidian"],
                    "micro_topics": ["Nebula", "BRAT"],
                    "summary": [claim("Il video presenta Nebula per Obsidian.", "a0")],
                    "points": [],
                    "lists": [],
                    "description_points": [claim("Il codice è NEBULA20.", "d0")],
                }

        sources = [
            {
                "id": "a0",
                "kind": "audio",
                "seconds": 0,
                "text": "Il video presenta Nebula per Obsidian con BRAT.",
            },
            *description_sources("Il codice è NEBULA20."),
        ]
        r = summarize(Model(), sources, threading.Event(), lambda *a: None, fast=True)
        self.assertEqual(r["macro_topic"], "Software e applicazioni")
        self.assertEqual(r["micro_topics"], ["Nebula", "BRAT"])
        self.assertEqual(r["description_points"][0]["sources"], ["d0"])
        self.assertEqual(r["summary"][0]["sources"], ["a0"])

    def test_legacy_classification_changes_no_facts_and_rejects_unsupported_specific_names(self):
        class Model:
            def chat(self, prompt, schema, **kwargs):
                return {
                    "macro_topic": "Software e applicazioni",
                    "topics": ["Obsidian"],
                    "micro_topics": ["Nebula", "BRAT", "An invented tool", "Open Settings"],
                }

        original = note()
        r = organize_topics(Model(), original)
        self.assertEqual(r["micro_topics"], ["Nebula", "BRAT"])
        self.assertEqual(r["taxonomy_version"], 2)
        self.assertEqual(r["summary"], original["summary"])
        self.assertEqual(r["processing_seconds"], 35.5)
        self.assertNotIn("taxonomy_version", original)
        cleaned = tidy_taxonomy(
            {"topics": ["sessione di studio"], "micro_topics": ["25 minuti", "5", "Qwen3.5", "3D"]}
        )
        self.assertEqual(cleaned["micro_topics"], ["Qwen3.5", "3D"])

    def test_explicit_platform_and_plugin_relationships_make_a_real_hierarchy_without_inference(
        self,
    ):
        class Model:
            def chat(self, *a, **k):
                raise AssertionError("Already explicit relationships need no model")

        r = note()
        r["summary"] = [
            claim("Il vault di Obsidian viene visualizzato usando il plugin Nebula.", "v0")
        ]
        r["points"] = [claim("Per installarlo, cercare BRAT.", "v1")]
        organized = organize_topics(Model(), r)
        self.assertEqual(organized["macro_topic"], "Software e applicazioni")
        self.assertEqual(organized["topics"], ["Obsidian"])
        self.assertEqual(organized["micro_topics"], ["Nebula", "BRAT"])
        self.assertEqual(organized["summary"], r["summary"])
        r["summary"] = [claim("Nel browser Firefox viene abilitata l’estensione ClearURLs.", "v0")]
        r["points"] = []
        organized = organize_topics(Model(), r)
        self.assertEqual(organized["topics"], ["Firefox"])
        self.assertEqual(organized["micro_topics"], ["ClearURLs"])

    def test_new_carousel_has_an_overall_title_and_labels_from_different_slides(self):
        class Model:
            def chat(self, prompt, schema, **kwargs):
                assert "carosello" in prompt
                assert all(name in prompt for name in ("PDF Tools", "OpenGym", "Taskee"))
                assert "title_basis" in schema["required"]
                return {
                    "title": "Tre app open source per documenti, palestra e impegni",
                    "title_basis": ["Tre app open source"],
                    "macro_topic": "Applicazioni Android",
                    "topics": ["App open source"],
                    "micro_topics": ["PDF Tools", "OpenGym", "Taskee", "Nome assente"],
                }

        result = note()
        result.update(
            title="PDF Tools",
            summary=[claim("Tre app open source per PDF, allenamento e attività.", "v0")],
            lists=[{"title": "Le app", "kind": "items", "items": [
                claim("PDF Tools aiuta a gestire i documenti.", "v1"),
                claim("OpenGym registra gli allenamenti.", "v2"),
                claim("Taskee gestisce attività e note.", "v3"),
            ]}],
        )
        organized = organize_topics(Model(), result, improve_title=True, collection=True)
        self.assertEqual(organized["title"], "Tre app open source per documenti, palestra e impegni")
        self.assertEqual(organized["macro_topic"], "Software e applicazioni")
        self.assertEqual(organized["micro_topics"], ["PDF Tools", "OpenGym", "Taskee"])
        self.assertEqual(organized["lists"], result["lists"])

    def test_creator_theme_is_used_only_when_two_video_claims_support_it(self):
        result = note()
        result.update(
            topics=["Legday"],
            summary=[claim("La routine include esercizi con bilanciere e manubri.", "v0")],
            points=[
                claim("Bulgarian split squats con manubri.", "v1"),
                claim("Step-up su un panchino.", "v2"),
            ],
            description_points=[claim("Legday una volta a settimana.", "d0")],
        )
        model = Mock()
        model.chat.return_value = {
            "title": "Leg day con bilanciere e manubri",
            "title_basis": ["Bulgarian split squats", "Step-up su un panchino"],
            "creator_theme": "Legday",
            "macro_topic": "Fitness e allenamento",
            "topics": ["Legday", "bilanciere e manubri"],
            "micro_topics": ["Bulgarian split squats"],
        }
        named = organize_topics(model, result, improve_title=True)
        self.assertEqual(named["title"], "Leg day con bilanciere e manubri")
        self.assertEqual(named["points"], result["points"])
        self.assertIn('"named_topics": ["Legday"]', model.chat.call_args.args[0])

        model.chat.return_value["title_basis"] = ["bilanciere e manubri", "Corso fitness"]
        named = organize_topics(model, result, improve_title=True)
        self.assertEqual(named["title"], "bilanciere e manubri")

        result["summary"] = [
            claim("La routine include esercizi su panca con bilanciere e manubri.", "v0"),
        ]
        result["points"] = [
            claim("Esercizio iniziale con piede su gradino.", "v1"),
            claim("Esercizio su panca supina con bilanciere e manubri.", "v2"),
        ]
        model.chat.return_value.update(
            title="Esercizio con piede su gradino",
            title_basis=["Esercizio con piede su gradino", "Esercizio su panca con bilanciere"],
        )
        named = organize_topics(model, result, improve_title=True)
        self.assertEqual(named["title"], "Leg day con bilanciere e manubri")

    def test_missing_title_retries_with_the_whole_note_and_without_classification(self):
        result = note()
        result["summary"] = [
            claim("La routine include esercizi con bilanciere e manubri.", "v0")
        ]
        model = Mock()
        model.chat.side_effect = [
            {"title": "", "title_basis": [], "macro_topic": "", "topics": [], "micro_topics": []},
            {
                "title": "Routine di allenamento con bilanciere e manubri",
                "title_basis": ["bilanciere e manubri"],
            },
        ]
        organized = organize_topics(model, result, improve_title=True)
        self.assertEqual(organized["title"], "Routine di allenamento con bilanciere e manubri")
        self.assertEqual(organized["summary"], result["summary"])
        prompt, schema = model.chat.call_args.args
        self.assertIn("esercizi con bilanciere e manubri", prompt)
        self.assertEqual(set(schema["properties"]), {"title", "title_basis"})

    def test_one_obsidian_note_orders_macro_topics_and_microtopics_and_labels_post_facts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            vault = root / "vault"
            vault.mkdir()
            data = root / "data"
            data.mkdir()
            result = note()
            result.update(
                macro_topic="Software e applicazioni",
                topics=["Obsidian"],
                micro_topics=["Nebula", "BRAT"],
                description_points=[claim("Il codice è NEBULA20.", "d0")],
                description_used=True,
            )
            item = {
                "id": "abc123",
                "creator": "@creator",
                "source_url": "",
                "result": result,
                "attempt": 1,
            }
            path = Path(export(item, data, vault))
            text = path.read_text()
            self.assertEqual(path.name, "Nebula.md")
            self.assertEqual(len(list(vault.rglob("*.md"))), 1)
            self.assertLess(text.index("macroargomento:"), text.index("argomenti:\n"))
            self.assertLess(text.index("**Macroargomento:**"), text.index("**Argomenti:**"))
            self.assertLess(text.index("**Argomenti:**"), text.index("**Microargomenti:**"))
            self.assertIn("## Dalla descrizione del contenuto", text)
            self.assertIn("NEBULA20", text)
            self.assertNotIn("00:00", text)
            self.assertNotIn("/Argomenti/", text)

    def test_description_validation_and_old_archive_migration(self):
        self.assertEqual(clean_description(" a\r\nb\x00 "), "a\nb")
        with self.assertRaises(ValueError):
            clean_description("x" * 20001)
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder))
            item, _ = store.add(source_kind="file", title="Originale")
            store.close()
            with sqlite3.connect(Path(folder) / "archive.sqlite3") as db:
                for field in (
                    "description",
                    "description_origin",
                    "description_checked_at",
                    "description_truncated",
                ):
                    db.execute("ALTER TABLE items DROP COLUMN " + field)
            store = Store(Path(folder))
            try:
                restored = store.get(item["id"])
                self.assertEqual(restored["title"], "Originale")
                self.assertEqual(restored["description"], "")
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
