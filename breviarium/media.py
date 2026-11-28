import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path


class Cancelled(Exception):
    pass


class ProcessingError(Exception):
    def __init__(self, message="", *, code=None):
        super().__init__(message)
        self.code = code


def command(args, *, cancel=None, timeout=600, check=True, env=None):
    process = subprocess.Popen(
        [str(a) for a in args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        start_new_session=os.name != "nt",
    )
    start = time.monotonic()
    while True:
        try:
            stdout, stderr = process.communicate(timeout=0.25)
            break
        except subprocess.TimeoutExpired:
            if (cancel and cancel.is_set()) or time.monotonic() - start > timeout:
                if os.name == "nt":
                    taskkill = Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"
                    try:
                        subprocess.run(
                            [taskkill, "/PID", str(process.pid), "/T", "/F"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4,
                        )
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                    process.kill()
                    try:
                        process.communicate(timeout=3)
                    except subprocess.TimeoutExpired:
                        pass
                else:
                    try:
                        os.killpg(process.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    try:
                        process.communicate(timeout=3)
                    except subprocess.TimeoutExpired:
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        process.communicate()
                if cancel and cancel.is_set():
                    raise Cancelled()
                raise ProcessingError(
                    "This step timed out. You can retry.",
                    code="timeout",
                )
    if check and process.returncode:
        raise ProcessingError(
            "The local component stopped during this step.",
            code="tool_exit",
        )
    return stdout, stderr, process.returncode


def inspect_video(ffmpeg, path, cancel=None):
    _, stderr, _ = command(
        [ffmpeg, "-hide_banner", "-i", path], check=False, timeout=30, cancel=cancel
    )
    text = stderr.decode(errors="replace")
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if not match or not re.search(r"Stream[^\n]*Video:", text):
        raise ProcessingError(
            "Unable to read the video file. Try MP4, MOV or WebM.", code="invalid_media"
        )
    duration = int(match[1]) * 3600 + int(match[2]) * 60 + float(match[3])
    if duration > 900:
        raise ProcessingError(
            "Breviarium processes videos up to 15 minutes long. Split this video into shorter clips.",
            code="duration_limit",
        )
    if duration <= 0:
        raise ProcessingError("The video is empty.", code="invalid_media")
    return duration, bool(re.search(r"Stream[^\n]*Audio:", text))


def timestamp(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def speech(paths, source, temp, cancel):
    wav = temp / "audio.wav"
    command(
        [
            paths["ffmpeg"],
            "-v",
            "error",
            "-y",
            "-i",
            source,
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            wav,
        ],
        cancel=cancel,
    )
    # Avoid speech hallucinations on truly silent tracks.
    _, volume, _ = command(
        [paths["ffmpeg"], "-hide_banner", "-i", wav, "-af", "volumedetect", "-f", "null", "-"],
        cancel=cancel,
    )
    match = re.search(rb"max_volume:\s*(-?[\d.]+|\-inf) dB", volume)
    if match and (match[1] == b"-inf" or float(match[1]) < -48):
        return [], []
    prefix = temp / "speech"
    command(
        [
            paths["whisper"],
            "-m",
            paths["speech_model"],
            "-f",
            wav,
            "-l",
            "auto",
            "-ojf",
            "-of",
            prefix,
            "-t",
            "4",
            "-np",
            "-ml",
            "100",
            "-sow",
        ],
        cancel=cancel,
        timeout=5400,
    )
    payload = json.loads(prefix.with_suffix(".json").read_text(encoding="utf-8"))
    sources, warnings = [], []
    for i, segment in enumerate(payload.get("transcription", [])):
        text = segment.get("text", "").strip()
        if not text or re.fullmatch(r"[\[\(].*[\]\)]", text):
            continue
        seconds = segment.get("offsets", {}).get("from", 0) / 1000
        probabilities = [
            token.get("p", 1)
            for token in segment.get("tokens", [])
            if not token.get("text", "").startswith("[_")
        ]
        if probabilities and sum(probabilities) / len(probabilities) < 0.50:
            warnings.append(
                f"{timestamp(seconds)}: parlato riconosciuto con poca sicurezza; il passaggio è stato escluso dalla sintesi."
            )
            continue
        sources.append(
            {
                "id": f"a{i}",
                "seconds": seconds,
                "end_seconds": segment.get("offsets", {}).get("to", seconds * 1000 + 1000) / 1000,
                "kind": "audio",
                "text": text,
            }
        )
    return sources, warnings


def frames(paths, source, temp, root, cancel, progress=None):
    directory = temp / "frames"
    directory.mkdir()
    warnings = []
    if "quality_python" in paths:
        try:
            return quality_frames(paths, source, directory, root, cancel, progress)
        except ProcessingError:
            # OpenCV may fail on a file or codec that FFmpeg can still read.
            shutil.rmtree(directory)
            directory.mkdir()
            warnings.append(
                "L’estrazione avanzata delle immagini si è interrotta. È stata usata l’estrazione di riserva."
            )
    _, stderr, _ = command(
        [
            paths["ffmpeg"],
            "-hide_banner",
            "-y",
            "-i",
            source,
            "-an",
            "-vf",
            "select='eq(n,0)+gt(scene,0.015)+gte(t-prev_selected_t,1)',scale='min(960,iw)':-2,showinfo",
            "-fps_mode",
            "vfr",
            "-q:v",
            "3",
            directory / "frame-%05d.jpg",
        ],
        cancel=cancel,
        timeout=300,
    )
    times = [float(t) for t in re.findall(rb"\bpts_time:([\d.]+)", stderr)]
    files = sorted(directory.glob("*.jpg"))
    if not files:
        raise ProcessingError("Unable to read frames from the video.")
    records = read_candidate_text(
        [{"file": str(file)} for file in files], vision_reader(paths, root), cancel, progress
    )
    selected = []
    for index, record in enumerate(records):
        record["seconds"] = times[index] if index < len(times) else index * 2
        normalized = re.sub(r"\s+", " ", record["text"]).strip().lower()
        same = any(
            normalized == old["normalized"]
            and (int(record["hash"]) ^ int(old["hash"])).bit_count() <= 5
            for old in selected[-16:]
        )
        if not same:
            record["normalized"] = normalized
            selected.append(record)
    if len(selected) > 64:
        # Explicit partial result rather than silently claiming to cover unexamined frames.
        warnings.append(
            "Molti cambi di immagine: analizzati 64 fotogrammi distribuiti lungo il video. Alcuni dettagli visivi potrebbero mancare."
        )
        selected = [selected[round(i * (len(selected) - 1) / 63)] for i in range(64)]
    return selected, warnings


def vision_reader(paths, root):
    if "ocr" in paths:
        return [paths["python"], root / "resources/ocr_windows.py", paths["ocr"]]
    vision = root / "runtime/vision"
    if not vision.is_file():
        raise ProcessingError(
            "The local image reader is missing. Run the component installer."
        )
    return [vision]


def read_candidate_text(candidates, reader, cancel, progress=None):
    # Byte-identical frames have the same OCR text, boxes, hash and confidence.
    # Keep each frame's own timestamp and scene, including repeated slides.
    keys = {}
    representatives = {}
    for candidate in candidates:
        if cancel and cancel.is_set():
            raise Cancelled()
        file = candidate["file"]
        with Path(file).open("rb") as picture:
            key = hashlib.file_digest(picture, "sha256").digest()
        keys[file] = key
        representatives.setdefault(key, file)

    reader = [reader] if isinstance(reader, (str, Path)) else reader
    observations = {}
    unique = list(representatives.items())
    for start in range(0, len(unique), 24):
        batch = unique[start : start + 24]
        output, _, _ = command([*reader, *[file for _, file in batch]], cancel=cancel, timeout=300)
        read = json.loads(output)
        if len(read) != len(batch):
            raise ProcessingError("On-screen text recognition did not finish.")
        for (key, _), record in zip(batch, read):
            observations[key] = {k: v for k, v in record.items() if k != "file"}
        if progress:
            count = len(observations)
            progress(
                "frames", 40 + 14 * count // len(unique),
                f"Reading on-screen text · {count} of {len(unique)} frames",
            )
    return [dict(c, **observations[keys[c["file"]]]) for c in candidates]


def quality_frames(paths, source, directory, root, cancel, progress=None):
    command(
        [paths["quality_python"], root / "resources/frame_candidates.py", source, directory],
        cancel=cancel,
        timeout=1800,
    )
    candidates = json.loads((directory / "candidates.json").read_text())
    if not candidates:
        raise ProcessingError("Unable to read frames from the video.")
    records = read_candidate_text(candidates, root / "runtime/vision", cancel, progress)
    # Similar hashes alone cannot distinguish a repeated slide from a changed diagram.
    selected = deduplicate_frames(paths, records, directory, root, cancel)
    metadata = directory / "selected.json"
    metadata.write_text(json.dumps(selected))
    command(
        [paths["quality_python"], root / "resources/classify_frames.py", metadata],
        cancel=cancel,
        timeout=300,
    )
    selected = json.loads(metadata.read_text())
    return selected, []


def deduplicate_frames(paths, records, temp, root, cancel, *, gallery=False):
    if len(records) < 2 or "quality_python" not in paths:
        return records
    metadata = Path(temp) / ("dedup-gallery.json" if gallery else "dedup-evidence.json")
    metadata.write_text(json.dumps(records, ensure_ascii=False))
    command(
        [
            paths["quality_python"],
            root / "resources/dedupe_frames.py",
            metadata,
            *(["--gallery"] if gallery else []),
        ],
        cancel=cancel,
        timeout=600,
    )
    result = json.loads(metadata.read_text())
    if not isinstance(result, dict) or "frames" not in result:
        raise ProcessingError("Image analysis failed. You can retry.")
    return result["frames"]
