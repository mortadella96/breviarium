"""Prepare Breviarium's CPU analysis tools in the local project on Windows x64."""

import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import venv
import zipfile

from install import ROOT, RUNTIME, SPEECH, VISION_MODEL, VISION_PROJECTOR, download, run

LLAMA = (
    "https://github.com/ggml-org/llama.cpp/releases/download/b12317/llama-b12317-bin-win-cpu-x64.zip",
    "96e5008bde3367ef049a0f327e0674b149a4e3385af90b3f046cc7fe0301d322",
)
WHISPER = (
    "https://github.com/ggml-org/whisper.cpp/releases/download/b5454/whisper-bin-x64.zip",
    "6ba69e3482d7826214f90a6a9c84ca07782aec1e1d0c6a7c30c994fd5d816ccb",
)

def download_verified(path, url, checksum):
    curl = Path(os.environ["SystemRoot"]) / "System32/curl.exe"
    download(url, path, checksum, curl=curl)


def binary_from_zip(name, executable, source):
    destination = RUNTIME / name
    installed = next(destination.rglob(executable), None)
    if installed is not None:
        return installed
    archive = RUNTIME / (name + ".zip")
    download_verified(archive, *source)
    with tempfile.TemporaryDirectory(dir=RUNTIME) as temporary:
        extracted = Path(temporary) / "extracted"
        with zipfile.ZipFile(archive) as package:
            package.extractall(extracted)
        binary = next(extracted.rglob(executable), None)
        if binary is None:
            raise ValueError(f"{executable} non è presente nel pacchetto.")
        relative = binary.relative_to(extracted)
        extracted.rename(destination)
    return destination / relative


def tesseract_path():
    candidates = [shutil.which("tesseract.exe")]
    candidates.extend(
        str(Path(os.environ[key]) / "Tesseract-OCR/tesseract.exe")
        for key in ("ProgramFiles", "LOCALAPPDATA") if key in os.environ
    )
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            result = subprocess.check_output(
                [candidate, "--list-langs"], text=True, encoding="utf-8", errors="replace", timeout=15
            )
            if {"eng", "ita"}.intersection(result.splitlines()):
                return Path(candidate).resolve()
    raise ValueError("Installa Tesseract OCR x64 con i dati di lingua inglese o italiana.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-tools", action="store_true",
                        help="Verifica i motori Windows, senza scaricare i modelli.")
    options = parser.parse_args()
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64"):
        parser.exit(1, "Questo installatore richiede Windows x64.\n")
    RUNTIME.mkdir(exist_ok=True)
    whisper = binary_from_zip("whisper-windows-b5454", "whisper-cli.exe", WHISPER)
    llama = binary_from_zip("llama-windows-b12317", "llama-server.exe", LLAMA)
    for tool in (whisper, llama):
        run([tool, "--help"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    if options.check_tools:
        return

    ocr = tesseract_path()
    python = RUNTIME / "venv/Scripts/python.exe"
    if not python.is_file():
        venv.create(RUNTIME / "venv", with_pip=True)
    run([python, "-m", "pip", "install", "--disable-pip-version-check", "-r",
         ROOT / "requirements-windows.txt"])
    ffmpeg = Path(subprocess.check_output(
        [python, "-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"],
        text=True, encoding="utf-8"
    ).strip())
    models = RUNTIME / "models"
    speech = models / "ggml-small.bin"
    vision = models / "Qwen3-VL-2B-Instruct-Q4_K_M.gguf"
    projector = models / "mmproj-F16.gguf"
    print("Scaricamento dei modelli locali (circa 2,4 GB)…", flush=True)
    download_verified(speech, *SPEECH)
    download_verified(vision, *VISION_MODEL)
    download_verified(projector, *VISION_PROJECTOR)
    paths = {
        "python": python, "ffmpeg": ffmpeg, "whisper": whisper, "speech_model": speech,
        "llama": llama, "model": vision, "projector": projector, "ocr": ocr,
    }
    config = RUNTIME / "paths.json"
    temporary = config.with_suffix(".next")
    temporary.write_text(json.dumps({
        key: str(value.relative_to(ROOT) if value.is_relative_to(ROOT) else value)
        for key, value in paths.items()
    }, indent=2), encoding="utf-8")
    temporary.replace(config)
    print("Installazione completata. Apri Avvia breviarium Windows.cmd.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Installazione Windows non riuscita: {error}")
