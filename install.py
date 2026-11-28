"""Install breviarium's local engines inside this project, without system changes."""

import hashlib
from pathlib import Path
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import venv

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "runtime"
DATA = ROOT / "data"
SPEECH = (
    "https://huggingface.co/ggerganov/whisper.cpp/resolve/fb5ed9369c26eaf08392504d8446da431e0fffb9/ggml-small.bin",
    "1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b",
)
VISION = "https://huggingface.co/unsloth/Qwen3-VL-2B-Instruct-GGUF/resolve/8dcb98e52a1d1d02dce9249e5ab15bae8121c666/"
VISION_MODEL = (
    VISION + "Qwen3-VL-2B-Instruct-Q4_K_M.gguf",
    "858fcf2a39dc73b26dd86592cb0a5f949b59d1edb365d1dea98e46b02e955e56",
)
VISION_PROJECTOR = (
    VISION + "mmproj-F16.gguf",
    "cd5a851d3928697fa1bd76d459d2cc409b6cf40c9d9682b2f5c8e7c6a9f9630f",
)


def run(args, **kwargs):
    subprocess.run([str(a) for a in args], check=True, **kwargs)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(url, path, checksum, *, curl="/usr/bin/curl"):
    if path.is_file() and digest(path) == checksum:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".download-", dir=path.parent) as directory:
        partial = Path(directory) / path.name
        run([
            curl, "--proto", "=https", "--proto-redir", "=https",
            "--fail", "--silent", "--show-error", "--location", "--retry", "3",
            "--connect-timeout", "25", "--output", partial, url,
        ])
        if digest(partial) != checksum:
            raise ValueError(f"Checksum SHA-256 non valido per {path.name}.")
        partial.replace(path)


def ensure_whisper(env):
    source = RUNTIME / "whisper.cpp-1.9.5"
    binary = source / "build/bin/whisper-cli"
    if binary.is_file():
        try:
            probe = subprocess.run(
                [str(binary), "--help"], env=env, capture_output=True, timeout=15
            )
            if probe.returncode == 0:
                return binary
        except (OSError, subprocess.TimeoutExpired):
            pass
    if not (source / "CMakeLists.txt").is_file():
        archive = RUNTIME / "whisper-source.tar.gz"
        download(
            "https://github.com/ggml-org/whisper.cpp/archive/refs/tags/v1.9.5.tar.gz",
            archive,
            "ff1a9053feb509ff9d7729703355541ae9690073a6b1c40eb692c962e0dc1720",
        )
        with tarfile.open(archive) as tar:
            tar.extractall(RUNTIME, filter="data")

    cmake = RUNTIME / "venv/bin/cmake"
    # A clean, static build does not keep references to dylibs or a CMake cache
    # at the app's former location.
    with tempfile.TemporaryDirectory(prefix="whisper-build-", dir=RUNTIME) as folder:
        build = Path(folder)
        run(
            [
                cmake,
                "-S",
                source,
                "-B",
                build,
                "-DCMAKE_BUILD_TYPE=Release",
                "-DWHISPER_BUILD_TESTS=OFF",
                "-DBUILD_SHARED_LIBS=OFF",
                "-DGGML_METAL=ON",
            ],
            env=env,
        )
        run(
            [cmake, "--build", build, "--config", "Release", "-j", "4", "--target", "whisper-cli"],
            env=env,
        )
        candidate = build / "bin/whisper-cli"
        run([candidate, "--help"], env=env, capture_output=True)
        binary.parent.mkdir(parents=True, exist_ok=True)
        temporary = binary.with_name("whisper-cli.next")
        try:
            shutil.copy2(candidate, temporary)
            os.replace(temporary, binary)
        finally:
            temporary.unlink(missing_ok=True)
    return binary


def main():
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise SystemExit("Questa prima versione richiede un Mac con chip Apple Silicon.")
    RUNTIME.mkdir(exist_ok=True)
    (DATA / "models").mkdir(parents=True, exist_ok=True)
    print("1/5 · Preparazione degli strumenti video", flush=True)
    env = os.environ.copy()
    env["SSL_CERT_FILE"] = "/etc/ssl/cert.pem"
    env["PIP_CERT"] = "/etc/ssl/cert.pem"
    if not (RUNTIME / "venv/bin/python").exists():
        venv.create(RUNTIME / "venv", with_pip=True)
    py = RUNTIME / "venv/bin/python"
    run(
        [
            py,
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-cache-dir",
            "-r",
            ROOT / "requirements.txt",
        ],
        env=env,
    )
    ffmpeg = subprocess.check_output(
        [str(py), "-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"],
        env=env,
        text=True,
    ).strip()

    print("2/5 · Preparazione del riconoscimento vocale locale", flush=True)
    whisper = ensure_whisper(env)

    print("3/5 · Download del modello vocale multilingue (circa 466 MB)", flush=True)
    speech = DATA / "models/ggml-small.bin"
    download(SPEECH[0], speech, SPEECH[1])

    print("4/5 · Preparazione del motore locale per testo e immagini", flush=True)
    llama_dir = RUNTIME / "llama"
    llama_dir.mkdir(exist_ok=True)
    if not list(llama_dir.rglob("llama-server")):
        archive = RUNTIME / "llama-macos.tar.gz"
        download(
            "https://github.com/ggml-org/llama.cpp/releases/download/b12317/llama-b12317-bin-macos-arm64.tar.gz",
            archive,
            "ac453373fa09110df9edab032a00936dd834f85421c5333cb3a1ff9cbdc410ea",
        )
        with tarfile.open(archive) as tar:
            tar.extractall(llama_dir, filter="data")
    binary = next(llama_dir.rglob("llama-server"))
    print("5/5 · Download del modello testo e immagini (circa 1,8 GB)", flush=True)
    model = DATA / "models/Qwen3-VL-2B-Instruct-Q4_K_M.gguf"
    projector = DATA / "models/mmproj-F16.gguf"
    download(VISION_MODEL[0], model, VISION_MODEL[1])
    download(VISION_PROJECTOR[0], projector, VISION_PROJECTOR[1])
    if not (RUNTIME / "vision").is_file():
        run(
            [
                "/usr/bin/swiftc",
                "-module-cache-path",
                RUNTIME / "swift-cache",
                ROOT / "resources/vision.swift",
                "-o",
                RUNTIME / "vision",
            ],
            env=env,
        )
    paths = {
        "python": str(py),
        "ffmpeg": ffmpeg,
        "whisper": str(whisper),
        "speech_model": str(speech),
        "llama": str(binary),
        "model": str(model),
        "projector": str(projector),
    }
    paths = {key: str(Path(value).relative_to(ROOT)) for key, value in paths.items()}
    (RUNTIME / "paths.json").write_text(json.dumps(paths, indent=2))
    run([sys.executable, ROOT / "resources/build_app.py"], env=env)
    run([sys.executable, ROOT / "resources/build_login.py"], env=env)
    print("Tutti i componenti locali sono pronti.", flush=True)
    print("Apri “breviarium.app”. Tutti i file sono rimasti in questa cartella.", flush=True)


if __name__ == "__main__":
    main()
