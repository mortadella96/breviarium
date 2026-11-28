import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from breviarium.gallery import select_gallery
from breviarium.media import read_candidate_text
from breviarium.obsidian import note_filename
from breviarium.quality import choose_note_title
from breviarium.titles import format_note_title


class NoteQualityTests(unittest.TestCase):
    def test_title_uses_verified_subject_and_normalizes_case(self):
        claims = [{"text": "I repository GitHub raccolgono risorse e API per lo sviluppo web."}]
        result = {"title": "SCHERMATA INIZIALE", "topics": ["Repository GitHub"], "summary": claims}
        chosen = choose_note_title(
            "REPOSITORY GITHUB PER LO SVILUPPO WEB", result, basis=["Repository GitHub"]
        )
        self.assertEqual(format_note_title(chosen), "Repository GitHub per lo sviluppo web")
        rejected = choose_note_title(
            "Repository GitHub gratis per 30 giorni", result, basis=["Repository GitHub"]
        )
        self.assertEqual(rejected, "Repository GitHub")
        self.assertEqual(format_note_title("🔧 **API PER GITHUB**"), "API per GitHub")
        self.assertEqual(format_note_title("OCR"), "Appunti su OCR")
        self.assertEqual(format_note_title("Tutorial di C#"), "Tutorial di C#")
        self.assertEqual(format_note_title("LEGDAY CON BILANCIERE"), "Leg day con bilanciere")
        self.assertEqual(format_note_title("Forearm routine"), "Routine avambraccio")
        self.assertEqual(format_note_title("Routine per l’antibraccio"), "Routine per l’avambraccio")
        session = {
            "title": "Scegli un solo argomento",
            "topics": ["Scegli un solo argomento"],
            "summary": [{"text": "Per organizzare una sessione di studio, scegli un solo argomento."}],
        }
        self.assertEqual(
            format_note_title(choose_note_title("Scegli un solo argomento", session)),
            "Organizzare una sessione di studio",
        )
        self.assertEqual(note_filename("TITOLO / SECONDA PARTE"), "Titolo seconda parte")

    def test_title_can_paraphrase_the_central_subject_and_ignores_caption_only_topics(self):
        result = {
            "title": "Attiva la sincronizzazione",
            "summary": [{"text": "Il video mostra come sistemare gli appunti in Obsidian."}],
            "points": [{"text": "La sincronizzazione è una delle impostazioni mostrate."}],
            "topics": ["sincronizzazione", "appunti in Obsidian"],
            "description_points": [{"text": "La descrizione annuncia un corso di scrittura."}],
        }
        self.assertEqual(
            choose_note_title(
                "Come organizzare le note in Obsidian", result, basis=["sistemare gli appunti"]
            ),
            "Come organizzare le note in Obsidian",
        )
        for title, basis in (
            ("Impostazioni di sincronizzazione", "sincronizzazione"),
            ("Corso di scrittura", "corso di scrittura"),
            ("Come organizzare le note in Notion", "sistemare gli appunti"),
        ):
            with self.subTest(title=title):
                self.assertEqual(
                    choose_note_title(title, result, basis=[basis]), "appunti in Obsidian"
                )

    def test_title_falls_back_to_neutral_when_only_isolated_details_remain(self):
        result = {
            "title": "La scarpa pesa 215 grammi",
            "summary": [],
            "points": [
                {"text": "La scarpa pesa 215 grammi."},
                {"text": "La suola è blu."},
            ],
            "topics": ["215 grammi", "suola blu"],
        }
        self.assertEqual(
            choose_note_title("Peso di 215 grammi", result, basis=["215 grammi"]), "Appunto video"
        )
        self.assertEqual(
            choose_note_title(
                "Peso e aspetto di una scarpa",
                result,
                basis=["215 grammi", "la suola è blu"],
            ),
            "Peso e aspetto di una scarpa",
        )

    def test_fallback_uses_an_overview_and_details_shared_across_the_note(self):
        result = {
            "title": "Esercizio iniziale con piede su gradino",
            "summary": [
                {"text": "L'esercizio iniziale si svolge su un gradino."},
                {
                    "text": "La routine include esercizi su panca con bilanciere e manubri, "
                    "oltre allo stretching."
                },
            ],
            "points": [{"text": "La seconda serie si svolge con bilanciere e manubri."}],
        }
        self.assertEqual(
            format_note_title(choose_note_title("", result)), "Routine con bilanciere e manubri"
        )
        result["points"] = [{"text": "La seconda serie si svolge con un elastico."}]
        self.assertEqual(choose_note_title("", result), "Appunto video")

    def test_title_rejects_a_minor_detail_or_an_unrelated_candidate_with_valid_evidence(self):
        result = {
            "summary": [
                {"text": "La routine include esercizi con bilanciere e manubri, e stiramenti."},
            ],
            "points": [
                {"text": "La serie si svolge con bilanciere e manubri."},
                {"text": "Esegue Bulgarian split squats."},
                {"text": "Poi svolge alcuni stiramenti."},
                {"text": "Conclude con gli step-up."},
            ],
            "topics": ["Stiramenti"],
        }
        for title, basis in (
            ("Stiramenti", ["e stiramenti"]),
            ("Preparare la marmellata", ["esercizi con bilanciere e manubri"]),
            ("Routine con bilanciere (es", ["esercizi con bilanciere e manubri"]),
        ):
            with self.subTest(title=title):
                self.assertEqual(
                    format_note_title(choose_note_title(title, result, basis=basis)),
                    "Routine con bilanciere e manubri",
                )

    def test_image_selection_prioritizes_distinct_claims_and_keeps_chronology(self):
        def frame(i, text, confidence, **other):
            return {
                "source_id": f"v{i}",
                "seconds": i,
                "scene": i,
                "kind": "slide",
                "text": text,
                "confidence": confidence,
                "caption": "Slide illustrata",
                **other,
            }

        frames = [
            frame(0, "Slide di introduzione", 1),
            frame(1, "Schema con incisivi e molari", 0.6),
            frame(2, "Schema con incisivi e molari", 0.9),
            frame(3, "Schema del cavo orale", 0.7),
            frame(4, "Passaggio pronunciato e sottotitolato", 0.9, caption_overlay=True),
        ]
        frames[4].update(kind="scene", caption="Persona che parla")
        note = {
            "title": "Anatomia",
            "summary": [
                {"text": "La prima slide illustra i tipi di denti.", "sources": ["v1", "v2"]},
                {"text": "La seconda mostra il cavo orale.", "sources": ["v3"]},
                {"text": "Il relatore introduce l’argomento.", "sources": ["a0", "v4"]},
            ],
        }
        self.assertEqual([f["source_id"] for f in select_gallery(frames, note)], ["v2", "v3"])

    def test_ocr_reuses_identical_bytes_and_retains_timestamps(self):
        with tempfile.TemporaryDirectory() as temp:
            candidates = []
            for i, content in enumerate(
                (b"prima immagine", b"prima immagine", b"seconda immagine")
            ):
                location = Path(temp) / f"{i}.jpg"
                location.write_bytes(content)
                candidates.append({"file": str(location), "seconds": i, "scene": i})

            def command(args, **kwargs):
                self.assertEqual(args[1:], [candidates[0]["file"], candidates[2]["file"]])
                observed = [
                    {"file": p, "text": Path(p).read_text(), "confidence": 1} for p in args[1:]
                ]
                return json.dumps(observed).encode(), b"", 0

            with patch("breviarium.media.command", side_effect=command):
                results = read_candidate_text(candidates, "vision", threading.Event())
            self.assertEqual([r["seconds"] for r in results], [0, 1, 2])
            self.assertEqual([r["scene"] for r in results], [0, 1, 2])
            self.assertEqual(
                [r["text"] for r in results],
                ["prima immagine", "prima immagine", "seconda immagine"],
            )
