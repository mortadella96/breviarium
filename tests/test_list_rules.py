import copy
import threading
import unittest
from breviarium.engine import sanitize_result
from breviarium.obsidian import section_lines
from breviarium.quality import (
    compact_sources,
    focus_sources,
    ground_labels,
    literals_supported,
    review_lists,
    tidy_result,
)
from breviarium.structure import ocr_layout, prominent_text


def claim(text, source="a0"):
    return {"text": text, "sources": [source]}


def result(**parts):
    return dict(
        {"title": "Video", "summary": [], "points": [], "lists": [], "topics": [], "warnings": []},
        **parts,
    )


class ListRulesTests(unittest.TestCase):
    def test_changed_panel_reading_keeps_its_own_labels_and_specialist_text(self):
        sources = [
            {
                "id": "v0",
                "kind": "visual",
                "seconds": 0,
                "literal_text": "GPU temp\n59°C",
                "ocr_rows": ["sinistra: GPU temp | destra: 59°C"],
                "document_text": "GPU temp: 59°C",
            },
            {
                "id": "v1",
                "kind": "visual",
                "seconds": 1,
                "literal_text": "GPU temp\n61°C",
                "ocr_rows": ["sinistra: GPU temp | destra: 61°C"],
                "document_text": "GPU temp: 61°C",
            },
        ]
        compact = compact_sources(sources)
        self.assertIn("GPU temp", compact[1]["text"])
        self.assertIn("61°C", compact[1]["text"])
        self.assertIn("Lettura specializzata", compact[1]["text"])

    def test_ocr_rows_preserve_separate_memory_and_temperature_readings(self):
        frame = {
            "text": "Unified memory\n24 GB\nGPU temp\n59°C",
            "boxes": [
                [0.1, 0.8, 0.3, 0.02],
                [0.7, 0.8, 0.2, 0.02],
                [0.1, 0.7, 0.3, 0.02],
                [0.7, 0.7, 0.2, 0.02],
            ],
        }
        rows = ocr_layout(frame)
        self.assertEqual(len(rows), 2)
        source = {
            "id": "v0",
            "kind": "visual",
            "text": frame["text"],
            "literal_text": frame["text"],
            "ocr_rows": rows,
        }
        self.assertFalse(literals_supported(claim("Unified memory: 59°C", "v0"), [source]))
        self.assertTrue(literals_supported(claim("GPU temp: 59°C", "v0"), [source]))
        self.assertTrue(literals_supported(claim("Unified memory: 24 GB", "v0"), [source]))

    def test_incomplete_ocr_instruction_is_not_accepted_as_a_fact(self):
        source = {"id": "v0", "kind": "visual", "text": "Scroll to", "literal_text": "Scroll to"}
        self.assertFalse(literals_supported(claim("Scroll to", "v0"), [source]))

    def test_incidental_menu_inventory_does_not_become_a_list(self):
        class Model:
            def chat(self, prompt, schema, **kwargs):
                return {"accepted": []}

        note = result(
            title="Nebula",
            lists=[
                {
                    "title": "Elementi citati",
                    "kind": "items",
                    "basis_sources": ["v0"],
                    "items": [
                        claim("General", "v0"),
                        claim("Editor", "v0"),
                        claim("Appearance", "v0"),
                    ],
                }
            ],
        )
        sources = [
            {
                "id": "v0",
                "kind": "visual",
                "seconds": 0,
                "text": "Settings sidebar: General Editor Appearance.",
            }
        ]
        review_lists(Model(), note, sources, threading.Event())
        self.assertEqual(note["lists"], [])
        # Rejected grouping does not bypass the later per-claim audit.
        self.assertEqual([c["text"] for c in note["points"]], ["General", "Editor", "Appearance"])

    def test_an_intentional_list_uses_the_grouping_evidence(self):
        calls = []

        class Model:
            def chat(self, prompt, schema, **kwargs):
                calls.append(prompt)
                return {
                    "accepted": [0],
                    "proofs": [
                        {"source": "a0", "quote": "Two tools: Claude Obsidian and AI Second Brain."}
                    ],
                }

        note = result(
            lists=[
                {
                    "title": "Strumenti citati",
                    "kind": "items",
                    "basis_sources": ["a0"],
                    "items": [claim("Claude Obsidian"), claim("AI Second Brain")],
                }
            ]
        )
        sources = [
            {
                "id": "a0",
                "seconds": 0,
                "kind": "audio",
                "text": "Two tools: Claude Obsidian and AI Second Brain.",
            }
        ]
        review_lists(Model(), note, sources, threading.Event())
        self.assertEqual(len(note["lists"]), 1)
        self.assertIn("Two tools:", calls[0])

    def test_a_judge_cannot_approve_a_list_with_an_invented_grouping_quote(self):
        class Model:
            def chat(self, prompt, schema, **kwargs):
                return {
                    "accepted": [0],
                    "proofs": [
                        {"source": "v0", "quote": "The creator recommends General and Editor."}
                    ],
                }

        note = result(
            lists=[
                {
                    "title": "Elementi citati",
                    "kind": "items",
                    "basis_sources": ["v0"],
                    "items": [claim("General", "v0"), claim("Editor", "v0")],
                }
            ]
        )
        review_lists(
            Model(),
            note,
            [{"id": "v0", "seconds": 0, "kind": "visual", "text": "General\nEditor"}],
            threading.Event(),
        )
        self.assertEqual(note["lists"], [])

    def test_captioned_screen_recording_excludes_background_settings_from_claim_evidence(self):
        frame = {
            "text": "General\nEditor\nAppearance\nCheck for updates\nOpen Settings and turn on community plugins",
            "boxes": [
                [0.05, 0.65, 0.1, 0.018],
                [0.05, 0.6, 0.1, 0.018],
                [0.05, 0.55, 0.1, 0.018],
                [0.23, 0.58, 0.15, 0.018],
                [0.32, 0.04, 0.38, 0.034],
            ],
        }
        primary, overlay = prominent_text(frame)
        self.assertEqual(primary, "Open Settings and turn on community plugins")
        self.assertTrue(overlay)
        sources = [
            dict(
                id="v" + str(i),
                seconds=i,
                kind="visual",
                text=frame["text"],
                literal_text=frame["text"],
                primary_text=primary,
                caption_overlay=overlay,
                description_text="Schermata delle impostazioni.",
            )
            for i in range(2)
        ]
        focused = focus_sources(sources)
        self.assertTrue(focused)
        self.assertNotIn("Check for updates", str(focused))
        self.assertNotIn("Appearance", str(focused))
        self.assertIn("Open Settings", focused[0]["text"])
        self.assertFalse(literals_supported(claim("Apri Appearance.", "v0"), focused))
        slide = {"id": "v2", "seconds": 2, "kind": "visual", "text": "Passaggio senza didascalia"}
        self.assertIn(slide, focus_sources([*sources, slide]))

    def test_an_ordinary_slide_keeps_all_its_content_without_an_overlay(self):
        sources = [
            {
                "id": "v0",
                "seconds": 0,
                "kind": "visual",
                "text": "Two tools\nClaude Obsidian\nAI Second Brain",
            }
        ]
        self.assertEqual(focus_sources(sources), sources)

    def test_a_brief_intro_overlay_does_not_hide_the_rest_of_a_video(self):
        sources = [
            dict(
                id="v" + str(i),
                seconds=i,
                kind="visual",
                text="Content " + str(i),
                caption_overlay=i < 2,
                primary_text="Intro",
            )
            for i in range(20)
        ]
        self.assertEqual(focus_sources(sources), sources)

    def test_panel_measurements_and_full_instructions_do_not_become_topics(self):
        class Model:
            def chat(self, prompt, schema, **kwargs):
                return {
                    "title": "sparkDash",
                    "topics": [
                        "sparkDash",
                        "GPU",
                        "125 tok/s",
                        "Open Settings and turn on community plugins",
                    ],
                }

        note = result(title="125 tok/s", topics=["125 tok/s"])
        sources = [
            {
                "id": "v0",
                "kind": "visual",
                "seconds": 0,
                "text": "unused",
                "literal_text": "sparkDash GPU 125 tok/s Open Settings and turn on community plugins",
            }
        ]
        ground_labels(Model(), note, sources, threading.Event())
        self.assertEqual(note["title"], "sparkDash")
        self.assertEqual(note["topics"], ["sparkDash", "GPU"])

    def test_a_single_surviving_fact_does_not_leave_a_one_item_list(self):
        note = result(
            lists=[{"title": "Elenco", "items": [claim("Apri le impostazioni del programma.")]}]
        )
        tidy_result(note)
        self.assertEqual(note["lists"], [])
        self.assertEqual(note["points"][0]["text"], "Apri le impostazioni del programma.")

    def test_a_more_complete_point_replaces_the_same_repeated_sentence(self):
        short = claim("Versa lo zucchero raffinato nel contenitore con acqua fredda.")
        long = claim(
            "Versa lo zucchero raffinato nel contenitore con acqua fredda e mescola fino alla dissoluzione.",
            "a1",
        )
        note = result(points=[short, long])
        tidy_result(note)
        self.assertEqual(len(note["points"]), 1)
        self.assertIn("dissoluzione", note["points"][0]["text"])
        self.assertEqual(note["points"][0]["sources"], ["a0", "a1"])

    def test_short_instructions_already_in_the_overview_are_not_repeated_as_points_or_tags(self):
        note = result(
            summary=[
                claim(
                    "Scegliere un solo argomento, studiare per 25 minuti e fare una pausa di 5 minuti."
                )
            ],
            points=[
                claim("Scegliere un solo argomento."),
                claim("Studiare per 25 minuti."),
                claim("Fare una pausa di 5 minuti."),
                claim("Fare una pausa di 10 minuti."),
            ],
            topics=["Scegli un solo argomento", "Studia per 25 minuti", "Sessione di studio"],
        )
        tidy_result(note)
        self.assertEqual([c["text"] for c in note["points"]], ["Fare una pausa di 10 minuti."])
        self.assertEqual(note["topics"], ["Sessione di studio"])

    def test_changed_numbers_and_negations_are_never_deduplicated_as_the_same_fact(self):
        note = result(
            points=[
                claim("Attendi 25 minuti prima di aggiungere acqua."),
                claim("Attendi 20 minuti prima di aggiungere acqua."),
                claim("Non aggiungere acqua fredda nel contenitore della miscela."),
                claim("Aggiungere acqua fredda nel contenitore della miscela."),
            ]
        )
        tidy_result(note)
        self.assertEqual(len(note["points"]), 4)

    def test_numbering_is_used_only_for_an_ordered_procedure(self):
        note = result(
            lists=[
                {
                    "title": "Strumenti citati",
                    "kind": "items",
                    "items": [claim("Claude Obsidian"), claim("AI Second Brain")],
                },
                {
                    "title": "Passaggi mostrati",
                    "kind": "steps",
                    "items": [claim("Apri le impostazioni."), claim("Attiva il plugin.")],
                },
            ]
        )
        text = "\n".join(section_lines(note))
        self.assertIn("- Claude Obsidian", text)
        self.assertIn("1. Apri le impostazioni.", text)
        self.assertNotIn("1. Claude Obsidian", text)

    def test_parts_of_the_same_procedure_form_one_list_without_repeating_steps(self):
        note = result(
            lists=[
                {
                    "title": "Passaggi mostrati",
                    "kind": "steps",
                    "items": [claim("Apri le impostazioni."), claim("Attiva il plugin.")],
                },
                {
                    "title": "Passaggi mostrati",
                    "kind": "steps",
                    "items": [claim("Attiva il plugin."), claim("Apri la visualizzazione.")],
                },
            ]
        )
        tidy_result(note)
        self.assertEqual(len(note["lists"]), 1)
        self.assertEqual(
            [c["text"] for c in note["lists"][0]["items"]],
            ["Apri le impostazioni.", "Attiva il plugin.", "Apri la visualizzazione."],
        )


if __name__ == "__main__":
    unittest.main()
