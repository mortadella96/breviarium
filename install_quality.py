"""Install the quality pipeline in this folder; activate only after validation."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
import hashlib
import json
import os
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "runtime"
MODELS = ROOT / "data/models/quality"
REPOSITORIES = {
    "asr_model": "mlx-community/Qwen3-ASR-1.7B-8bit",
    "vision_model": "mlx-community/Qwen3.5-4B-4bit",
    "aligner_model": "mlx-community/Qwen3-ForcedAligner-0.6B-8bit",
    "ocr_model": "mlx-community/PaddleOCR-VL-1.6-5bit",
    "embedding_model": "mlx-community/Qwen3-Embedding-0.6B-8bit",
    "reranker_model": "Qwen/Qwen3-Reranker-0.6B",
}


def run(args, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, **kwargs)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def download(url, path, size=None, sha=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and (size is None or path.stat().st_size == size):
        if sha is None or digest(path) == sha:
            return
    part = path.with_name(path.name + ".part")
    if part.is_file() and size is not None:
        if part.stat().st_size > size:
            part.unlink()
        elif part.stat().st_size == size:
            if sha is None or digest(part) == sha:
                part.replace(path)
                return
            part.unlink()
    # A new curl invocation resumes the existing partial; internal retries can truncate it.
    for attempt in range(8):
        response = subprocess.run(
            [
                "/usr/bin/curl",
                "--proto",
                "=https",
                "--proto-redir",
                "=https",
                "--fail",
                "--silent",
                "--show-error",
                "--location",
                "--connect-timeout",
                "30",
                "--speed-time",
                "120",
                "--speed-limit",
                "1000",
                "--continue-at",
                "-",
                "--output",
                str(part),
                url,
            ]
        )
        if response.returncode == 0:
            break
        if attempt == 7:
            raise RuntimeError("Download interrotto, riprendi l’installazione: " + path.name)
        time.sleep(min(2**attempt, 20))
    if size is not None and part.stat().st_size != size:
        raise RuntimeError("Download incompleto: " + path.name)
    if sha and digest(part) != sha:
        part.unlink()
        raise RuntimeError(
            "Il file non supera il controllo di integrità. Ripeti l’installazione: " + path.name
        )
    part.replace(path)


def snapshot(repo):
    directory = MODELS / repo.split("/")[-1]
    directory.mkdir(parents=True, exist_ok=True)
    manifest = directory / "breviarium-manifest.json"
    metadata = json.loads((ROOT / "model-revisions.json").read_text())[repo]
    manifest.write_text(json.dumps(metadata, indent=2))
    files = [
        f
        for f in metadata["siblings"]
        if f["rfilename"].endswith((".safetensors", ".json", ".jinja", ".txt", ".model"))
        or f["rfilename"] in ("LICENSE", "README.md")
    ]

    def get(f):
        name = f["rfilename"]
        target = (directory / name).resolve()
        if not target.is_relative_to(directory.resolve()):
            raise ValueError("Invalid model file")
        sha = f.get("lfs", {}).get("sha256")
        download(
            "https://huggingface.co/" + repo + "/resolve/" + metadata["sha"] + "/" + quote(name),
            target,
            f.get("size"),
            sha,
        )

    # Large tensors download alone; small tokenizer/config files in parallel.
    small = [f for f in files if not f["rfilename"].endswith(".safetensors")]
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(get, small))
    for f in files:
        if f not in small:
            print("Download " + repo + " · " + f["rfilename"], flush=True)
            get(f)
    return directory


def whisper_model():
    name = "ggml-large-v3-q5_0.bin"
    manifest = RUNTIME / "whisper-large-manifest.json"
    metadata = json.loads((ROOT / "model-revisions.json").read_text())["ggerganov/whisper.cpp"]
    manifest.write_text(json.dumps(metadata))
    record = next(f for f in metadata["siblings"] if f["rfilename"] == name)
    target = ROOT / "data/models" / name
    download(
        "https://huggingface.co/ggerganov/whisper.cpp/resolve/" + metadata["sha"] + "/" + name,
        target,
        record["size"],
        record["lfs"]["sha256"],
    )
    return target


def main():
    MODELS.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update(
        UV_CACHE_DIR=str(RUNTIME / "uv-cache"),
        UV_PYTHON_INSTALL_DIR=str(RUNTIME / "python"),
        UV_PYTHON_BIN_DIR=str(RUNTIME / "python-bin"),
        SSL_CERT_FILE="/etc/ssl/cert.pem",
        UV_HTTP_TIMEOUT="180",
        UV_CONCURRENT_DOWNLOADS="3",
        HF_HOME=str(RUNTIME / "quality-cache/huggingface"),
        XDG_CACHE_HOME=str(RUNTIME / "quality-cache"),
    )
    uv = RUNTIME / "bootstrap/bin/uv"
    if not uv.exists():
        import venv

        venv.create(RUNTIME / "bootstrap", with_pip=True)
        run(
            [
                RUNTIME / "bootstrap/bin/python",
                "-m",
                "pip",
                "install",
                "--no-cache-dir",
                "uv==0.13.7",
            ],
            env=env,
        )
    python = RUNTIME / "quality-venv/bin/python"
    if not python.exists():
        run([uv, "python", "install", "3.13"], env=env)
        run([uv, "venv", "--python", "3.13", RUNTIME / "quality-venv"], env=env)
    if "--models-only" not in sys.argv:
        requirements = ROOT / "requirements-quality.lock"
        if not requirements.exists():
            requirements = ROOT / "requirements-quality.txt"
        run([uv, "pip", "install", "--python", python, "-r", requirements], env=env)
        with (RUNTIME / "quality-requirements.lock").open("w") as output:
            run([uv, "pip", "freeze", "--python", python], stdout=output, env=env)
    old = json.loads((RUNTIME / "paths.json").read_text())
    paths = {k: v for k, v in old.items() if k in ("python", "ffmpeg", "whisper")}
    paths["quality_python"] = str(python.relative_to(ROOT))
    paths["downloader_python"] = str(python.relative_to(ROOT))

    def prepare(entry):
        key, repo = entry
        print("Preparazione " + repo, flush=True)
        return key, str(snapshot(repo).relative_to(ROOT))

    with ThreadPoolExecutor(2) as pool:
        paths.update(pool.map(prepare, REPOSITORIES.items()))
    whisper = whisper_model()
    paths["speech_model"] = str(whisper.relative_to(ROOT))
    separator = MODELS / "separator"
    separator.mkdir(exist_ok=True)
    # audio-separator resolves this official UVR model and its matching config.
    env.update(
        MPLCONFIGDIR=str(RUNTIME / "quality-cache/matplotlib"),
        NUMBA_CACHE_DIR=str(RUNTIME / "quality-cache/numba"),
        TORCH_HOME=str(RUNTIME / "quality-cache/torch"),
    )
    run([python, ROOT / "resources/setup_separator.py", separator], env=env)
    paths["separator_model"] = str(
        (separator / "model_bs_roformer_ep_317_sdr_12.9755.ckpt").relative_to(ROOT)
    )
    binaries = RUNTIME / "quality-bin"
    binaries.mkdir(exist_ok=True)
    link = binaries / "ffmpeg"
    if not link.exists():
        link.symlink_to((ROOT / paths["ffmpeg"]).resolve())
    pending = RUNTIME / "quality-paths.pending.json"
    pending.write_text(json.dumps(paths, indent=2))
    run([sys.executable, ROOT / "resources/build_login.py"], env=env)
    with (RUNTIME / "quality-requirements.lock").open("w") as output:
        run([uv, "pip", "freeze", "--python", python], stdout=output, env=env)
    print(
        "Modelli scaricati. Ora esegui validate_quality.py --activate, oppure usa Installa componenti.command.",
        flush=True,
    )


if __name__ == "__main__":
    main()
