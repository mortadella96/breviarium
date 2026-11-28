import array
import json
import queue
import sys
import tempfile
import threading
import time
import unittest
import wave
import subprocess
import venv
from pathlib import Path
from unittest.mock import patch

from breviarium.engine import SCHEMA
from breviarium.media import Cancelled, ProcessingError, quality_frames
from breviarium.models import QualityModels
from breviarium.quality import (
    agreement,
    audit_batches,
    chunks_from_wave,
    enhanced_speech,
    evidence_batches,
    ground_labels,
    literals_supported,
    screen_audio,
    summarize,
)
from breviarium.obsidian import export


class QualityTests(unittest.TestCase):
    def test_forearm_captions_keep_their_italian_names_and_written_repetitions(self):
        class Model:
            def chat(inner, prompt, schema, **kwargs):
                if "supported" in schema["properties"]:
                    return {"supported": [0]}
                return {
                    "title": "Routine antibraccio",
                    "summary": [{"text": "Routine per l’antibraccio.", "sources": ["v0"]}],
                    "points": [], "lists": [], "topics": [],
                }

        captions = [
            "Forearm routine\n(3 movements)", "Reverse curls\n2x6-8",
            "Wrist flexions\n2 × 6–8", "Wrist extensions\n2x6-8",
            "Reverse curls | 5x9-10",
        ]
        sources = [
            {"id": f"v{i}", "kind": "visual", "seconds": i * 10,
             "text": text, "literal_text": text, "ocr_rows": text.splitlines()}
            for i, text in enumerate(captions)
        ]
        result = summarize(Model(), sources, threading.Event(), lambda *_: None, fast=True)
        self.assertEqual(result["summary"][0]["text"], "Routine per l’avambraccio.")
        self.assertEqual([claim["text"] for claim in result["points"]], [
            "Curl inverso — 2 serie da 6–8 ripetizioni.",
            "Flessioni del polso — 2 serie da 6–8 ripetizioni.",
            "Estensioni del polso — 2 serie da 6–8 ripetizioni.",
        ])
        self.assertTrue(literals_supported(
            {"text": "Flessioni del polso: 2 serie da 6–8 ripetizioni.", "sources": ["v2"]}, sources,
        ))
        self.assertFalse(literals_supported(
            {"text": "Flessioni del polso: 6 serie da 2–8 ripetizioni.", "sources": ["v2"]}, sources,
        ))
        self.assertFalse(literals_supported(
            {"text": "Flessioni del polso: 2 serie da 6–8 ripetizioni.", "sources": ["v3"]}, sources,
        ))

    def test_unrelated_spoken_track_cannot_override_the_written_subject(self):
        class Model:
            def chat(inner, prompt, schema, **kwargs):
                if "Inputs:\n" in prompt:
                    batch = json.loads(prompt.split("Inputs:\n", 1)[1])
                    self.assertEqual([segment["id"] for segment in batch], ["a0", "a1"])
                    return {"segments": [
                        {"id": "a0", "written_subject": "Luna", "spoken_subject": "Calcio",
                         "different_subject": True},
                        {"id": "a1", "written_subject": "Luna", "spoken_subject": "Binocolo",
                         "different_subject": False},
                    ]}
                evidence = json.loads(prompt.split("\n", 1)[1])
                self.assertIn("unrelated", prompt)
                self.assertIn("Osserva la Luna", " ".join(evidence[0]["written_topic"]))
                self.assertEqual(evidence[0]["onscreen"], [])
                self.assertEqual(evidence[0]["sound"]["speech_peak"], 0.99)
                self.assertEqual(evidence[2]["written_topic"], [])
                return {"segments": [
                    {"id": "a0", "role": "speech", "spoken": ""},
                    {"id": "a1", "role": "speech", "spoken": ""},
                    {"id": "a2", "role": "unrelated", "spoken": ""},
                ]}

        audio = [
            {"id": "a0", "seconds": 0, "end_seconds": 3, "media_index": 1,
             "text": "La squadra ha vinto il campionato.",
             "sound": {"speech_peak": 0.99, "singing_peak": 0, "music_fraction": 0}},
            {"id": "a1", "seconds": 8, "end_seconds": 10, "media_index": 1,
             "text": "Puoi iniziare con un binocolo."},
            {"id": "a2", "seconds": 20, "end_seconds": 25, "media_index": 2,
             "text": "L’osservazione a occhio nudo è un’altra possibilità."},
        ]
        visual = [
            {"seconds": 9, "media_index": 1, "literal_text": "Osserva la Luna al primo quarto."},
            {"seconds": 11, "media_index": 1, "primary_text": "Scegli una serata con il cielo sereno."},
        ]
        retained, _ = screen_audio(Model(), audio, visual, threading.Event(), lambda *_: None)
        self.assertEqual([source["id"] for source in retained], ["a1", "a2"])

    def test_soundtrack_is_excluded_and_narration_without_matching_captions_is_retained(self):
        class Model:
            def chat(self, prompt, schema, **kwargs):
                if "Inputs:\n" in prompt:
                    return {"segments": [
                        {"id": key, "written_subject": "Domande", "spoken_subject": "Fogli",
                         "different_subject": False}
                        for key in ("a1", "a2")
                    ]}
                context = json.loads(prompt.split("\n", 1)[1])
                self.context = context
                return {"segments": [
                    {"id": "a0", "role": "speech", "spoken": ""},
                    {"id": "a1", "role": "speech", "spoken": ""},
                    {"id": "a2", "role": "mixed", "spoken": "Metti da parte il primo foglio."},
                ]}

        model = Model()
        sound = {"speech_peak": 0.06, "singing_peak": 0.96, "music_fraction": 0.82}
        audio = [
            {"id": "a0", "seconds": 0, "end_seconds": 5, "text": "I am dreaming in the moonlight.",
             "sound": sound},
            {"id": "a1", "seconds": 5, "end_seconds": 9, "text": "Usa due fogli."},
            {"id": "a2", "seconds": 9, "end_seconds": 12,
             "text": "Metti da parte il primo foglio. Dreaming in the moonlight."},
        ]
        visual = [{"seconds": 2, "literal_text": "Scrivi tre domande."}]
        retained, warnings = screen_audio(model, audio, visual, threading.Event(), lambda *_: None)
        self.assertEqual([s["text"] for s in retained], ["Usa due fogli.", "Metti da parte il primo foglio."])
        self.assertIn("Scrivi tre domande.", model.context[0]["onscreen"])
        self.assertEqual(warnings, [])

    def test_runtime_keeps_the_virtual_environment_packages(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            runtime = root / "runtime"
            runtime.mkdir()
            environment = runtime / "test-venv"
            venv.EnvBuilder(with_pip=False, symlinks=True).create(environment)
            python = environment / "bin/python"
            packages = next((environment / "lib").glob("python*/site-packages"))
            (packages / "breviarium_environment_marker.py").write_text(
                'VALUE="correct-environment"'
            )
            (runtime / "vision").touch()
            (runtime / "tool").touch()
            paths = {
                key: "runtime/tool"
                for key in ("ffmpeg", "whisper", "speech_model", "separator_model")
            }
            paths.update(
                python="runtime/test-venv/bin/python", quality_python="runtime/test-venv/bin/python"
            )
            for key in (
                "asr_model",
                "aligner_model",
                "vision_model",
                "ocr_model",
                "embedding_model",
                "reranker_model",
            ):
                model_dir = runtime / key
                model_dir.mkdir()
                (model_dir / "model.safetensors").touch()
                paths[key] = "runtime/" + key
            (runtime / "quality-paths.json").write_text(json.dumps(paths))
            model = QualityModels(root)
            model.start()
            self.assertTrue(model.status["ready"])
            output = subprocess.check_output(
                [
                    model.paths["quality_python"],
                    "-c",
                    "import breviarium_environment_marker as m; print(m.VALUE)",
                ],
                text=True,
            )
            self.assertEqual(output.strip(), "correct-environment")

    def test_numbers_and_negations_are_not_treated_as_harmless_variants(self):
        self.assertEqual(agreement("Aspetta venticinque minuti.", "Aspetta 25 minuti"), 1)
        self.assertLess(
            agreement("Aspetta 25 minuti prima di iniziare", "Aspetta 20 minuti prima di iniziare"),
            0.60,
        )
        self.assertLess(
            agreement("Non aggiungere acqua alla miscela", "Aggiungere acqua alla miscela"), 0.60
        )

    def test_translated_numbers_keep_the_values_actually_spoken(self):
        sources = [
            {
                "id": "a0",
                "kind": "audio",
                "text": "Work for twenty-five minutes, then rest for five minutes.",
            }
        ]
        self.assertTrue(
            literals_supported(
                {"text": "Lavora per 25 minuti e riposa per cinque minuti.", "sources": ["a0"]},
                sources,
            )
        )
        self.assertFalse(
            literals_supported({"text": "Lavora per 20 minuti.", "sources": ["a0"]}, sources)
        )

    def test_new_technical_names_are_not_authorized_by_semantic_similarity(self):
        sources = [
            {
                "id": "a0",
                "kind": "audio",
                "text": "Work for twenty-five minutes, then rest for five minutes.",
            },
            {
                "id": "v0",
                "kind": "visual",
                "text": "A Pomodoro timer is visible.",
                "literal_text": "",
            },
        ]
        self.assertFalse(
            literals_supported(
                {"text": "Il metodo Pomodoro alterna lavoro e pause.", "sources": ["a0", "v0"]},
                sources,
            )
        )
        sources.append({"id": "a1", "kind": "audio", "text": "Claude works with Obsidian."})
        self.assertTrue(
            literals_supported({"text": "Usa Claude con Obsidian.", "sources": ["a1"]}, sources)
        )
        self.assertFalse(
            literals_supported({"text": "Usa Claude con Obsidian.", "sources": ["a0"]}, sources)
        )

    def test_audio_cuts_cover_every_sample_and_silence_is_skipped(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            audio = root / "audio.wav"
            samples = array.array("h", [0] * 16000 + [1000] * 16000 * 51 + [0] * 16000)
            with wave.open(str(audio), "wb") as out:
                out.setparams((1, 2, 16000, 0, "NONE", ""))
                out.writeframes(samples.tobytes())
            chunks = chunks_from_wave(audio, root)
            recovered = b""
            for chunk in chunks:
                with wave.open(chunk["path"]) as part:
                    recovered += part.readframes(part.getnframes())
            self.assertEqual(recovered, samples.tobytes())
            self.assertEqual(chunks[0]["start"], 0)
            self.assertEqual(chunks[-1]["end"], 53)
            self.assertTrue(all(a["end"] == b["start"] for a, b in zip(chunks, chunks[1:])))
            with wave.open(str(audio), "wb") as out:
                out.setparams((1, 2, 16000, 0, "NONE", ""))
                out.writeframes(bytes(32000))
            self.assertEqual(chunks_from_wave(audio, root), [])

    def test_dense_slide_is_not_truncated_and_audit_context_is_bounded(self):
        text = "Una frase visibile. " * 3000 + "ULTIMO DETTAGLIO"
        sources = [{"id": "v0", "text": text, "kind": "visual", "seconds": 0}]
        pieces = evidence_batches(sources)
        self.assertEqual("".join(s["text"] for b in pieces for s in b), text)
        claims = [{"text": "Ultimo dettaglio", "sources": ["v0"]}]
        audit = list(audit_batches(claims, sources))
        self.assertGreater(len(audit), 1)
        self.assertTrue(
            all(len(json.dumps({"claims": c, "evidence": e})) < 15000 for c, e in audit)
        )
        self.assertIn("ULTIMO DETTAGLIO", audit[-1][1][-1]["text"])

    def test_synthesis_removes_claim_not_supported_by_video(self):
        class Model:
            def chat(self, prompt, schema, **kwargs):
                if "supported" in schema["properties"]:
                    return {"supported": [0]}
                return {
                    "title": "Pausa",
                    "summary": [{"text": "Fare una pausa", "sources": ["a0"]}],
                    "points": [{"text": "Bere due litri di acqua", "sources": ["a0"]}],
                    "lists": [],
                    "topics": ["Pausa"],
                }

        result = summarize(
            Model(),
            [{"id": "a0", "text": "Fare una pausa", "seconds": 0, "kind": "audio"}],
            threading.Event(),
            lambda *args: None,
        )
        self.assertEqual(result["points"], [])
        self.assertEqual(len(result["summary"]), 1)
        self.assertTrue(result["warnings"])

    def test_parent_refuses_unvalidated_model_output(self):
        model = QualityModels(".")
        with patch.object(
            model, "call", return_value={"text": '{"title": 9, "summary": "wrong"}'}
        ) as call:
            with self.assertRaises(ProcessingError):
                model.chat("Video", SCHEMA)
        self.assertEqual(call.call_count, 2)

    def test_labels_cannot_inherit_inferred_names_from_visual_interpretation(self):
        class Model:
            def chat(self, *args, **kwargs):
                return {
                    "title": "Una sessione di studio",
                    "topics": ["Sessione di studio", "Pausa attiva"],
                }

        sources = [
            {
                "id": "v0",
                "seconds": 0,
                "kind": "visual",
                "text": "Sembra una presentazione sul Metodo Pomodoro. Pausa attiva.",
                "literal_text": "Una sessione di studio\nStudia per 25 minuti. Fai una pausa di 5 minuti.",
            }
        ]
        result = {
            "title": "Metodo Pomodoro",
            "topics": ["Metodo Pomodoro", "25 minuti", "Pausa attiva"],
            "lists": [{"title": "Benefici del Metodo Pomodoro", "items": []}],
            "warnings": [],
        }
        ground_labels(Model(), result, sources, threading.Event())
        self.assertEqual(result["title"], "Una sessione di studio")
        self.assertEqual(result["topics"], ["Sessione di studio"])
        self.assertEqual(result["lists"][0]["title"], "Elementi citati")
        self.assertNotIn("literal_text", evidence_batches(sources)[0][0])

    def test_invalid_repair_cannot_bypass_literal_label_check(self):
        class Model:
            def chat(self, *args, **kwargs):
                return {"title": "Terapia miracolosa", "topics": ["Salute garantita"]}

        result = {"title": "Terapia miracolosa", "topics": [], "lists": [], "warnings": []}
        ground_labels(
            Model(),
            result,
            [{"id": "a0", "kind": "audio", "seconds": 0, "text": "Bevo acqua."}],
            threading.Event(),
        )
        self.assertEqual(result["title"], "Appunto video")
        self.assertEqual(result["topics"], [])

    def test_rejected_overview_is_replaced_only_with_audited_content(self):
        class Model:
            def chat(self, prompt, schema, **kwargs):
                if "supported" in schema["properties"]:
                    return {"supported": [1, 2]}
                return {
                    "title": "Pausa",
                    "summary": [{"text": "Garantisce risultati migliori.", "sources": ["a0"]}],
                    "points": [
                        {"text": "Studia 25 minuti.", "sources": ["a0"]},
                        {"text": "Fai una pausa di 5 minuti.", "sources": ["a0"]},
                    ],
                    "lists": [],
                    "topics": ["Pausa"],
                }

        result = summarize(
            Model(),
            [
                {
                    "id": "a0",
                    "seconds": 0,
                    "kind": "audio",
                    "text": "Studia 25 minuti. Fai una pausa di 5 minuti.",
                }
            ],
            threading.Event(),
            lambda *args: None,
        )
        self.assertEqual(
            result["summary"],
            [{"text": "Studia 25 minuti. Fai una pausa di 5 minuti.", "sources": ["a0"]}],
        )
        self.assertNotIn("migliori", str(result))

    def test_repeating_same_recognizer_does_not_resolve_independent_disagreement(self):
        class Model:
            paths = {"ffmpeg": "unused"}

            def release(self):
                pass

            def call(self, mode, payload, **kwargs):
                if mode == "asr":
                    return {"text": "Aspetta 25 minuti prima di iniziare", "language": "Italian"}
                if mode == "separate":
                    file = Path(payload["directory"]) / "vocals.wav"
                    file.write_bytes(b"fixture")
                    return {"files": [str(file)]}
                raise AssertionError("Uncertain words must not be aligned or published")

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            baseline = [
                {
                    "id": "a0",
                    "seconds": 0,
                    "end_seconds": 5,
                    "text": "Aspetta 20 minuti prima di iniziare",
                }
            ]
            with (
                patch("breviarium.quality.speech", return_value=(baseline, [])),
                patch(
                    "breviarium.quality.chunks_from_wave",
                    return_value=[{"path": "test", "start": 0, "end": 5}],
                ),
                patch("breviarium.quality.command"),
            ):
                sources, warnings = enhanced_speech(
                    Model(), "test", root, threading.Event(), lambda *args: None
                )
        self.assertEqual(sources, [])
        self.assertTrue(any("escluso" in w for w in warnings))

    def test_cancellation_releases_worker_process_promptly(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "resources").mkdir()
            (root / "runtime").mkdir()
            (root / "resources/quality_worker.py").write_text(
                'import json,sys,time\nprint(json.dumps({"ready":True}),flush=True)\n'
                "for line in sys.stdin: time.sleep(60)\n"
            )
            model = QualityModels(root)
            model.paths = {"quality_python": sys.executable, "asr_model": "unused"}
            cancel = threading.Event()
            timer = threading.Timer(0.5, cancel.set)
            start = time.monotonic()
            timer.start()
            try:
                with self.assertRaises(Cancelled):
                    model.call("asr", {"audio": "unused"}, cancel=cancel)
                self.assertIsNone(model.process)
                self.assertLess(time.monotonic() - start, 5)
            finally:
                timer.cancel()
                model.stop()

    def test_waiting_job_can_be_cancelled_without_stopping_the_current_job(self):
        model = QualityModels(".")
        entered = threading.Event()
        leave = threading.Event()

        def hold():
            with model.guard:
                entered.set()
                leave.wait(5)

        holder = threading.Thread(target=hold)
        holder.start()
        entered.wait(2)
        cancel = threading.Event()
        timer = threading.Timer(0.2, cancel.set)
        timer.start()
        try:
            with patch.object(model, "release") as release:
                with self.assertRaises(Cancelled), model.session(cancel=cancel):
                    self.fail("Cancelled job entered the model session")
                release.assert_not_called()
        finally:
            leave.set()
            holder.join()
            timer.cancel()

    def test_more_than_64_distinct_slides_remain_available(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            records = [
                {"file": str(root / f"{i}.jpg"), "seconds": i, "sharpness": 100} for i in range(80)
            ]
            for record in records:
                Path(record["file"]).write_bytes(record["file"].encode())
            (root / "candidates.json").write_text(json.dumps(records))

            def run(args, **kwargs):
                if str(args[0]).endswith("vision"):
                    values = [
                        {"text": Path(p).stem, "hash": "0", "confidence": 1} for p in args[1:]
                    ]
                    return json.dumps(values).encode(), b"", 0
                if str(args[1]).endswith("dedupe_frames.py"):
                    metadata = Path(args[2])
                    metadata.write_text(json.dumps({"frames": json.loads(metadata.read_text())}))
                return b"", b"", 0

            with patch("breviarium.media.command", side_effect=run):
                result, warnings = quality_frames(
                    {"quality_python": "python"}, "video", root, root, threading.Event()
                )
            self.assertEqual(len(result), 80)
            self.assertEqual(warnings, [])

    def test_semantic_links_cannot_add_external_or_nonexistent_notes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            vault = root / "vault"
            vault.mkdir()
            data = root / "data"
            data.mkdir()
            note = vault / "Tecnica.md"
            note.write_text("La mia nota, da non cambiare.")
            outside = root / "Fuori.md"
            outside.write_text("Esterno")
            item = {
                "id": "test",
                "creator": "@autore",
                "source_url": "",
                "attempt": 1,
                "result": {
                    "title": "Video",
                    "summary": [{"text": "Contenuto del video", "sources": ["a0"]}],
                    "points": [],
                    "lists": [],
                    "topics": [],
                    "warnings": [],
                    "frames": [],
                },
            }
            path = Path(export(item, data, vault, related=["Tecnica", "../Fuori", "Non esiste"]))
            text = path.read_text()
            self.assertIn("[[Tecnica]]", text)
            self.assertNotIn("[[../Fuori]]", text)
            self.assertNotIn("[[Non esiste]]", text)
            self.assertNotIn("La mia nota", text)
            self.assertEqual(note.read_text(), "La mia nota, da non cambiare.")


if __name__ == "__main__":
    unittest.main()
