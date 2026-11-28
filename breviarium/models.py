"""Offline model lifecycle, serialized inference, bounded memory and cancellation."""

import contextlib
import json
import os
import queue
import signal
import subprocess
import threading
import time
from pathlib import Path

from .media import Cancelled, ProcessingError


MODES = {
    "asr": "asr_model",
    "align": "aligner_model",
    "vision": "vision_model",
    "ocr": "ocr_model",
    "embedding": "embedding_model",
    "rerank": "reranker_model",
    "separate": "separator_model",
}


class QualityModels:
    def __init__(self, root):
        self.root = Path(root)
        self.paths = {}
        self.status = {
            "ready": False,
            "state": "checking",
            "message": "Controllo dei modelli locali…",
        }
        self.guard = threading.RLock()
        self.process = None
        self.mode = None
        self.responses = None
        self.stop_event = threading.Event()
        self.metrics = []

    def start(self):
        try:
            raw = json.loads((self.root / "runtime/quality-paths.json").read_text())
            if not isinstance(raw, dict):
                raise ValueError("Invalid model configuration")
            # Preserve the venv's executable symlink: resolving it bypasses its packages.
            self.paths = {k: os.path.abspath(self.root / Path(v)) for k, v in raw.items()}
            required = (
                "python",
                "quality_python",
                "ffmpeg",
                "whisper",
                "speech_model",
                *MODES.values(),
            )
            if any(not Path(self.paths.get(k, "/missing")).exists() for k in required):
                raise FileNotFoundError()
            for key in (
                "asr_model",
                "aligner_model",
                "vision_model",
                "ocr_model",
                "embedding_model",
                "reranker_model",
            ):
                if not list(Path(self.paths[key]).glob("*.safetensors")):
                    raise FileNotFoundError()
            if not (self.root / "runtime/vision").is_file():
                raise FileNotFoundError()
            self.status = {
                "ready": True,
                "state": "ready",
                "message": "Qualità avanzata · tutti i modelli sul tuo Mac",
            }
        except (OSError, ValueError, TypeError):
            self.status = {
                "ready": False,
                "state": "missing",
                "message": "Completa l’installazione dei modelli per la qualità avanzata.",
            }

    @contextlib.contextmanager
    def session(self, cancel=None):
        while True:
            if self.stop_event.is_set() or (cancel and cancel.is_set()):
                raise Cancelled()
            if self.guard.acquire(timeout=0.15):
                break
        try:
            if self.stop_event.is_set() or (cancel and cancel.is_set()):
                raise Cancelled()
            yield
        finally:
            self.release()
            self.guard.release()

    def environment(self):
        env = os.environ.copy()
        cache = self.root / "runtime/quality-cache"
        cache.mkdir(exist_ok=True)
        env.update(
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
            HF_HUB_DISABLE_TELEMETRY="1",
            HF_HOME=str(cache / "huggingface"),
            XDG_CACHE_HOME=str(cache),
            TORCH_HOME=str(cache / "torch"),
            NUMBA_CACHE_DIR=str(cache / "numba"),
            MPLCONFIGDIR=str(cache / "matplotlib"),
            TOKENIZERS_PARALLELISM="false",
            PYTHONDONTWRITEBYTECODE="1",
            OMP_NUM_THREADS="4",
            PATH=str(self.root / "runtime/quality-bin") + os.pathsep + env.get("PATH", ""),
        )
        return env

    def release(self, *, graceful=True):
        process = self.process
        self.process = None
        self.mode = None
        if process and process.poll() is None:
            if graceful:
                try:
                    process.stdin.close()
                    process.wait(timeout=1.5)
                except (subprocess.TimeoutExpired, OSError, ValueError):
                    pass
            try:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGTERM)
                    process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)
            except ProcessLookupError:
                pass
        if process:
            for stream in (process.stdin, process.stdout):
                if stream:
                    stream.close()

    def receive(self, cancel=None, timeout=900):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if self.stop_event.is_set() or (cancel and cancel.is_set()):
                self.release(graceful=False)
                raise Cancelled()
            try:
                message = self.responses.get(timeout=0.15)
            except queue.Empty:
                continue
            if message is None:
                self.release()
                raise ProcessingError(
                    "Il modello locale si è fermato. Chiudi le app più pesanti e riprova.",
                    code="model_stopped",
                )
            if message.get("error"):
                kind = message.get("type", "Errore")
                mode = self.mode
                self.release()
                raise ProcessingError(
                    f"Il componente {mode} non ha completato l’elaborazione ({kind}). Puoi riprovare.",
                    code="model_component",
                )
            return message
        self.release()
        raise ProcessingError(
            "Il modello locale sta impiegando troppo tempo. L’elaborazione può essere ripetuta.",
            code="timeout",
        )

    def ensure(self, mode, cancel=None):
        if self.stop_event.is_set() or (cancel and cancel.is_set()):
            raise Cancelled()
        if self.mode == mode and self.process and self.process.poll() is None:
            return
        self.release()
        responses = queue.Queue()
        self.responses = responses
        self.mode = mode
        self.process = subprocess.Popen(
            [
                self.paths["quality_python"],
                self.root / "resources/quality_worker.py",
                "--mode",
                mode,
                "--model",
                self.paths[MODES[mode]],
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=None if os.environ.get("BREVIARIUM_DEBUG") == "1" else subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            bufsize=1,
            start_new_session=True,
            env=self.environment(),
        )
        stdout = self.process.stdout

        def read():
            try:
                for line in stdout:
                    try:
                        responses.put(json.loads(line))
                    except ValueError:
                        continue
            except (OSError, ValueError):
                pass
            finally:
                responses.put(None)

        threading.Thread(target=read, daemon=True).start()
        if self.receive(cancel, timeout=300).get("ready") is not True:
            self.release()
            raise ProcessingError("Il modello locale non ha completato l’avvio. Puoi riprovare.")

    def call(self, mode, payload, *, cancel=None, timeout=900):
        with self.guard:
            started = time.monotonic()
            self.ensure(mode, cancel)
            try:
                self.process.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                self.process.stdin.flush()
            except (OSError, ValueError):
                self.release()
                raise ProcessingError("Il componente locale si è interrotto. Puoi riprovare.")
            result = self.receive(cancel, timeout).get("result", {})
            self.metrics.append(
                {
                    "mode": mode,
                    "seconds": round(time.monotonic() - started, 2),
                    "images": len(payload.get("images", [])),
                    **{
                        k: result[k]
                        for k in ("peak_memory_gb", "generation_tokens", "generation_tps")
                        if k in result
                    },
                }
            )
            self.metrics = self.metrics[-300:]
            return result

    def chat(
        self, prompt, schema, *, image=None, images=None, cancel=None, system="", max_tokens=3200
    ):
        from .engine import RULES

        system = system or RULES
        instructions = (
            prompt
            + "\n\nRispondi con un oggetto JSON conforme a questo schema:\n"
            + json.dumps(schema, ensure_ascii=False)
        )
        for attempt in range(2):
            reply = self.call(
                "vision",
                {
                    "system": system,
                    "prompt": instructions,
                    "images": [str(p) for p in images]
                    if images
                    else ([str(image)] if image else []),
                    "max_tokens": max_tokens,
                    "schema": schema,
                },
                cancel=cancel,
            )
            if isinstance(reply.get("validated"), dict):
                return reply["validated"]
            if reply.get("truncated"):
                max_tokens = min(4800, max_tokens * 2)
            instructions += "\nIl risultato precedente era incompleto o non conforme. Restituisci soltanto un oggetto JSON completo con tutti i campi richiesti."
        raise ProcessingError(
            "Il modello non ha restituito un appunto completo e leggibile. Puoi riprovare.",
            code="model_output",
        )

    def stop(self):
        self.stop_event.set()
        self.release(graceful=False)
