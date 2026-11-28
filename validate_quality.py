"""Offline smoke checks; activate only after every installed component works."""

import argparse
import hashlib
import json
import math
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from breviarium.engine import VISION_SCHEMA
from breviarium.media import command, speech
from breviarium.models import QualityModels
from breviarium.quality import normalize

ROOT = Path(__file__).resolve().parent
MODES = ("whisper", "asr", "align", "separate", "ocr", "vision", "embedding", "rerank")
SENTENCE = "Studia per venticinque minuti. Poi fai una pausa di cinque minuti."


def verify(modes=MODES):
    pending = ROOT / "runtime/quality-paths.pending.json"
    active = ROOT / "runtime/quality-paths.json"
    config = pending if pending.exists() else active
    raw = json.loads(config.read_text())
    model = QualityModels(ROOT)
    model.paths = {k: str(ROOT / v) for k, v in raw.items()}
    cancel = threading.Event()
    results = {}
    (ROOT / "work").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="quality-check-", dir=ROOT / "work") as folder:
        temp = Path(folder)
        command(["/usr/bin/say", "-v", "Alice", "-o", temp / "voice.aiff", SENTENCE])
        command(
            [
                model.paths["ffmpeg"],
                "-v",
                "error",
                "-y",
                "-i",
                temp / "voice.aiff",
                "-ac",
                "1",
                "-ar",
                "16000",
                temp / "voice.wav",
            ]
        )
        command(
            [
                model.paths["quality_python"],
                "-c",
                "from PIL import Image,ImageDraw,ImageFont; import sys; "
                'im=Image.new("RGB",(800,600),"white"); d=ImageDraw.Draw(im); '
                'f=ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc",42); '
                'd.multiline_text((50,70),"Sessione di studio\\n\\nStudia 25 minuti.\\nFai una pausa di 5 minuti.",font=f,fill="black",spacing=20); im.save(sys.argv[1])',
                temp / "slide.png",
            ]
        )
        try:
            for mode in modes:
                started = time.monotonic()
                print("Checking: " + mode, flush=True)
                model.release()
                if mode == "whisper":
                    words, _ = speech(model.paths, temp / "voice.wav", temp, cancel)
                    text = " ".join(w["text"] for w in words)
                    assert {"25", "5"}.issubset(normalize(text)), "Whisper: numeri non riconosciuti"
                elif mode == "asr":
                    value = model.call("asr", {"audio": str(temp / "voice.wav")})
                    assert {"25", "5"}.issubset(normalize(value["text"])), (
                        "ASR: numeri non riconosciuti"
                    )
                elif mode == "align":
                    value = model.call(
                        "align",
                        {"audio": str(temp / "voice.wav"), "text": SENTENCE, "language": "Italian"},
                    )
                    assert len(value["words"]) >= 8, "Allineamento incompleto"
                    assert all(0 <= w["start"] <= w["end"] for w in value["words"])
                elif mode == "separate":
                    out = temp / "separated"
                    out.mkdir()
                    value = model.call(
                        "separate",
                        {"audio": str(temp / "voice.wav"), "directory": str(out)},
                        timeout=1200,
                    )
                    assert value["files"] and all(
                        Path(p).is_file() and Path(p).stat().st_size > 1000 for p in value["files"]
                    )
                elif mode == "ocr":
                    value = model.call(
                        "ocr",
                        {"prompt": "OCR:", "images": [str(temp / "slide.png")], "max_tokens": 500},
                    )
                    assert {"25", "5"}.issubset(normalize(value["text"])), "OCR: testo non letto"
                    assert not value.get("truncated")
                elif mode == "vision":
                    value = model.chat(
                        "Leggi la slide: riporta le scritte visibili senza aggiungere informazioni.",
                        VISION_SCHEMA,
                        image=temp / "slide.png",
                    )
                    assert {"25", "5"}.issubset(normalize(value["visible_text"])), (
                        "Visione: testo non letto"
                    )
                elif mode == "embedding":
                    values = model.call(
                        "embedding",
                        {
                            "texts": [
                                "Una sessione di studio",
                                "Una sessione di studio",
                                "Preparare una torta",
                            ]
                        },
                    )["vectors"]
                    assert len(values) == 3 and len(values[0]) >= 128
                    assert all(math.isfinite(x) for vector in values for x in vector)
                    dot = lambda a, b: sum(x * y for x, y in zip(a, b))
                    assert dot(values[0], values[1]) > 0.99 and dot(values[0], values[2]) < 0.99
                else:
                    scores = model.call(
                        "rerank",
                        {
                            "query": "Studiare 25 minuti e fare una pausa di 5 minuti",
                            "documents": [
                                "Il metodo di studio alterna 25 minuti di concentrazione a 5 minuti di pausa.",
                                "Per preparare la pasta, porta a ebollizione una pentola di acqua.",
                            ],
                        },
                    )["scores"]
                    assert len(scores) == 2 and scores[0] > scores[1] and scores[0] > 0.65, (
                        "Ordinamento non pertinente"
                    )
                results[mode] = {"passed": True, "seconds": round(time.monotonic() - started, 2)}
                print(mode + " · OK", flush=True)
        finally:
            model.stop()
    return raw, results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--activate", action="store_true")
    parser.add_argument("--modes", default=",".join(MODES))
    args = parser.parse_args()
    modes = tuple(args.modes.split(","))
    if any(mode not in MODES for mode in modes):
        parser.error("Componente sconosciuto")
    raw, results = verify(modes)
    report = {
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "checks": results,
        "worker_sha256": hashlib.sha256(
            (ROOT / "resources/quality_worker.py").read_bytes()
        ).hexdigest(),
    }
    (ROOT / "runtime/quality-validation.json").write_text(json.dumps(report, indent=2))
    if args.activate:
        if set(modes) != set(MODES):
            raise SystemExit("All checks must pass before activation.")
        temporary = ROOT / "runtime/quality-paths.verified.json"
        temporary.write_text(json.dumps(raw, indent=2))
        temporary.replace(ROOT / "runtime/quality-paths.json")
        print("Advanced processing is enabled. Open or restart Breviarium.", flush=True)
