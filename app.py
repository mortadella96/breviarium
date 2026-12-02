#!/usr/bin/env python3
"""breviarium local application. No cloud inference, analytics or external assets."""

import argparse
import io
import json
import mimetypes
import os
import secrets
import signal
import socket
import subprocess
import sys
import threading
import tempfile
import uuid
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from breviarium.engine import LocalModel, Worker
from breviarium.local_system import WINDOWS, archive_path, lock_archive
from breviarium.media import ProcessingError, Cancelled, command
from breviarium.obsidian import (
    atomic_write,
    export_linked,
    local_markdown,
    refresh_analysis_properties,
    rename_exported_note,
)
from breviarium.store import Store, canonical_video, fingerprint, is_trashed_queue_item, now, result_status
from breviarium.descriptions import clean_description, description_signature
from breviarium.platforms import (
    NAMES,
    cookie_path,
    display_platform,
    has_session,
    platform_for_url,
    session_timestamp,
)
from breviarium.telegram import TelegramInbox

ROOT = Path(__file__).resolve().parent
ANALYSIS_MODES = ("fast",) if WINDOWS else ("fast", "deep")
MAX_UPLOAD = 512 * 1024 * 1024
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}


class LocalHTTPServer(ThreadingHTTPServer):
    """Bound concurrent clients as well as individual request read times."""

    request_queue_size = 16
    allow_reuse_address = not WINDOWS

    def __init__(self, *args, **kwargs):
        self.clients = threading.BoundedSemaphore(24)
        super().__init__(*args, **kwargs)

    def server_bind(self):
        if WINDOWS:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request, address):
        if not self.clients.acquire(blocking=False):
            try:
                request.sendall(
                    b"HTTP/1.0 503 Service Unavailable\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.clients.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.clients.release()


class Application:
    def __init__(self, data_root=None):
        self.data = Path(data_root or archive_path(ROOT)).resolve()
        self.data.mkdir(parents=True, exist_ok=True)
        os.chmod(self.data, 0o700)
        try:
            self.instance_lock = lock_archive(self.data)
        except OSError:
            raise ProcessingError(
                "Another copy of Breviarium is using this archive. Close it before continuing."
            )
        self.store = Store(self.data)
        self.config_lock = threading.RLock()
        self.settings_file = self.data / "settings.json"
        self.settings = {
            "vault_path": "",
            "export_folder": "breviarium",
            "auto_export": False,
            "analysis_mode": "fast",
            "queue_paused": False,
        }
        if self.settings_file.is_file():
            self.settings.update(json.loads(self.settings_file.read_text(encoding="utf-8")))
        if WINDOWS:
            self.settings["analysis_mode"] = "fast"
        if not self.settings["vault_path"] and self.settings["export_folder"] == "Clipnote":
            self.settings["export_folder"] = "breviarium"
            atomic_write(
                self.settings_file, json.dumps(self.settings, ensure_ascii=False, indent=2)
            )
        if self.settings["vault_path"]:
            vault = Path(self.settings["vault_path"]).expanduser().resolve()
            missed = []
            if vault.is_dir():
                for item in self.store.items():
                    try:
                        refresh_analysis_properties(item, self.data, vault)
                    except (OSError, ValueError):
                        missed.append(item["id"])
            if missed:
                self.store.event(
                    missed[0], "export_error",
                    f"Impossibile aggiornare data e stato in {len(missed)} note di Obsidian.",
                )
        self.token = secrets.token_urlsafe(32)
        self.login_process = None
        self.instagram_login_process = None
        if not WINDOWS and (ROOT / "runtime/quality-paths.json").is_file():
            from breviarium.models import QualityModels

            self.model = QualityModels(ROOT)
        else:
            self.model = LocalModel(ROOT)
        self.worker = Worker(ROOT, self.store, self.model, self.get_settings)
        threading.Thread(target=self.model.start, daemon=True).start()
        self.telegram = TelegramInbox(self.data, self.add_telegram_link, self.store.get)
        self.telegram.start()

    def get_settings(self):
        with self.config_lock:
            return dict(self.settings)

    def save_settings(self, payload):
        path = str(payload.get("vault_path", "")).strip()
        folder = str(payload.get("export_folder", "breviarium")).strip()
        import re

        if not re.fullmatch(r"[A-Za-z0-9 _-]{1,60}", folder):
            raise ValueError("Choose a simple folder name, such as breviarium.")
        if path and not Path(path).expanduser().is_dir():
            raise ValueError("The Obsidian folder does not exist. Check the path.")
        settings = {
            "vault_path": str(Path(path).expanduser().resolve()) if path else "",
            "export_folder": folder,
            "auto_export": bool(payload.get("auto_export")) and bool(path),
            "analysis_mode": payload.get(
                "analysis_mode", self.settings.get("analysis_mode", "fast")
            ),
            "queue_paused": self.settings.get("queue_paused", False),
        }
        if settings["analysis_mode"] not in ANALYSIS_MODES:
            raise ValueError("Invalid analysis mode.")
        with self.config_lock:
            atomic_write(self.settings_file, json.dumps(settings, ensure_ascii=False, indent=2))
            self.settings = settings
        return settings

    def add_link(self, url, *, creator="", description="", analysis_mode=None):
        mode = analysis_mode or self.get_settings().get("analysis_mode", "fast")
        if mode not in ANALYSIS_MODES:
            raise ValueError("Invalid analysis mode.")
        url = url.strip()
        key = canonical_video(url)
        item, duplicate = self.store.add(
            source_kind="link",
            title="Post " + display_platform(url),
            creator=creator,
            source_url=url,
            keys=[key],
            analysis_mode=mode,
            description=description,
        )
        if not duplicate:
            self.worker.enqueue(item["id"])
        return item, duplicate

    def add_telegram_link(self, url):
        item, duplicate = self.add_link(url)
        if duplicate and item["status"] == "failed" and item["stage"] == "download":
            self.worker.enqueue(item["id"])
            return self.store.get(item["id"]), False
        return item, duplicate

    def close(self):
        self.telegram.close()
        for platform, attribute in (
            ("tiktok", "login_process"),
            ("instagram", "instagram_login_process"),
        ):
            process = getattr(self, attribute, None)
            if process and process.poll() is None:
                cookie_path(self.data, platform).with_suffix(".txt.cancel").touch()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.terminate()
        self.worker.stop()
        if not self.worker.thread.is_alive():
            self.store.close()
            if getattr(self, "instance_lock", None):
                self.instance_lock.close()

    def read_post_metadata(self, item):
        if item["source_kind"] != "link" or not item["source_url"]:
            raise ValueError("Post details can only be refreshed from a link.")
        if item["status"] in ("running", "queued", "pausing"):
            raise ValueError(
                "Wait for the analysis to finish before refreshing post details."
            )
        paths = self.model.paths
        (self.data / "tmp").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="creator-", dir=self.data / "tmp") as folder:
            cookie = cookie_path(self.data, platform_for_url(item["source_url"]))
            output, errors, code = command(
                [
                    paths.get("downloader_python", paths["python"]),
                    ROOT / "resources/download_video.py",
                    item["source_url"],
                    folder,
                    paths["ffmpeg"],
                    *([cookie] if cookie.is_file() else []),
                    "--metadata-only",
                ],
                timeout=150,
                check=False,
            )
            if code:
                try:
                    message = json.loads(errors.decode().splitlines()[-1])["error"]
                except (ValueError, KeyError, IndexError):
                    message = (
                        "The platform did not provide a username. The existing name was kept."
                    )
                raise ProcessingError(message)
            metadata = json.loads(output)
        return metadata

    def refresh_creator(self, item):
        metadata = self.read_post_metadata(item)
        creator = metadata.get("creator")
        if not creator:
            raise ValueError(
                "La piattaforma non ha fornito uno username pubblico. Puoi inserirlo manualmente."
            )
        return self.save_creator(item, creator)

    def save_description(
        self, item, description, *, analyze=False, origin="manual", truncated=False
    ):
        if item["status"] in ("running", "queued", "pausing"):
            raise ValueError("Wait for this analysis to finish.")
        description = clean_description(description)
        self.store.update(
            item["id"],
            description=description,
            description_origin=origin,
            description_checked_at=now(),
            description_truncated=int(truncated),
        )
        item = self.store.get(item["id"])
        if analyze and item.get("result"):
            from breviarium.quality import refine_description, organize_topics

            before = json.dumps(item["result"], sort_keys=True)
            changed = item["result"].get("description_signature") != description_signature(
                description
            )
            with self.model.session():
                result = (
                    refine_description(self.model, item["result"], description)
                    if changed
                    else dict(item["result"])
                )
                if changed or result.get("taxonomy_version", 0) < 2:
                    result = organize_topics(self.model, result)
            current = self.store.get(item["id"])
            if (
                current["status"] in ("running", "queued", "pausing")
                or current.get("deleted_at")
                or current["description"] != description
                or json.dumps(current["result"], sort_keys=True) != before
            ):
                raise ValueError(
                    "The video changed during the check. The new analysis was kept. Please retry."
                )
            result["description_origin"] = origin
            result["warnings"] = [
                w
                for w in result.get("warnings", [])
                if not w.startswith(
                    (
                        "Descrizione TikTok non recuperabile:",
                        "Descrizione del post non recuperabile:",
                    )
                )
                and not w.startswith("La descrizione è molto lunga:")
            ]
            if truncated:
                result["warnings"].append(
                    "La descrizione è molto lunga: sono stati letti i primi 20.000 caratteri."
                )
            values = {"result_json": json.dumps(result, ensure_ascii=False), "obsidian_path": None}
            if current["status"] in ("completed", "review"):
                values.update(result_status(bool(result["warnings"])))
            self.store.update(item["id"], **values)
        return self.store.get(item["id"])

    def refresh_description(self, item):
        metadata = self.read_post_metadata(item)
        return self.save_description(
            self.store.get(item["id"]),
            metadata.get("description", ""),
            analyze=True,
            origin=platform_for_url(item["source_url"]),
            truncated=bool(metadata.get("description_truncated")),
        )

    def prepare_export(self, item):
        if (
            item["result"].get("taxonomy_version", 0) < 2 or not item["result"].get("macro_topic")
        ) and "quality_python" in getattr(self.model, "paths", {}):
            from breviarium.quality import organize_topics

            before = json.dumps(item["result"], sort_keys=True)
            with self.model.session():
                result = organize_topics(self.model, item["result"])
            with self.store.lock:
                current = self.store.get(item["id"])
                if json.dumps(current["result"], sort_keys=True) != before:
                    raise ValueError(
                        "The analysis changed while organizing topics. Try exporting it again."
                    )
                self.store.update(item["id"], result_json=json.dumps(result, ensure_ascii=False))
                item = self.store.get(item["id"])
        return item

    def save_creator(self, item, creator):
        values = {"creator": creator, "obsidian_path": None}
        if creator and item.get("result"):
            result = item["result"]
            obsolete = {
                "Creator non indicato: puoi aggiungerlo prima di inviare la nota a Obsidian.",
                "Username del creator da completare: il precedente valore era un ID interno di TikTok.",
            }
            warnings = [w for w in result.get("warnings", []) if w not in obsolete]
            if warnings != result.get("warnings", []):
                result = dict(result, warnings=warnings)
                values["result_json"] = json.dumps(result, ensure_ascii=False)
                if item["status"] in ("review", "completed"):
                    values.update(result_status(bool(warnings)))
        self.store.update(item["id"], **values)
        return self.store.get(item["id"])

    def save_title(self, item_id, value):
        if not isinstance(value, str) or any(ord(char) < 32 for char in value):
            raise ValueError("Enter a title on one line.")
        title = " ".join(value.split())
        if not title or len(title) > 120:
            raise ValueError("Enter a title between 1 and 120 characters.")
        settings = self.get_settings()
        with self.store.lock:
            item = self.store.get(item_id)
            if not item or item.get("deleted_at") or not item.get("result"):
                raise ValueError("Complete the analysis first.")
            if item["status"] in ("running", "queued", "pausing", "paused"):
                raise ValueError("Wait for the current analysis to finish.")
            path = rename_exported_note(
                item, self.data, settings["vault_path"], settings["export_folder"], title
            )
            result = dict(item["result"], title=title)
            self.store.update(
                item_id, title=title, manual_title=title, obsidian_path=path,
                result_json=json.dumps(result, ensure_ascii=False),
            )
            return self.store.get(item_id)


def handler_for(app):
    class Handler(BaseHTTPRequestHandler):
        server_version = "breviarium"
        sys_version = ""

        def setup(self):
            super().setup()
            self.connection.settimeout(30)

        def log_message(self, *args):
            pass

        def trusted_host(self):
            origins = {
                f"http://127.0.0.1:{self.server.server_port}",
                f"http://localhost:{self.server.server_port}",
            }
            return (
                len(self.headers.get_all("Host", [])) == 1
                and self.headers.get("Host")
                in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
                and self.headers.get("Sec-Fetch-Site", "none") in ("same-origin", "none")
                and (not self.headers.get("Origin") or self.headers["Origin"] in origins)
            )

        def secure_mutation(self):
            origin = self.headers.get("Origin")
            valid_origin = not origin or origin in {
                f"http://127.0.0.1:{self.server.server_port}",
                f"http://localhost:{self.server.server_port}",
            }
            return valid_origin and secrets.compare_digest(
                self.headers.get("X-Breviarium-Token", ""), app.token
            )

        def send(self, data, content_type="application/json; charset=utf-8", status=200, **headers):
            if isinstance(data, (dict, list)):
                data = json.dumps(data, ensure_ascii=False).encode()
            elif isinstance(data, str):
                data = data.encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            )
            for key, value in headers.items():
                self.send_header(key.replace("_", "-"), value)
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def error(self, message, status=400):
            self.send({"error": message}, status=status)

        def do_GET(self):
            if not self.trusted_host():
                return self.error("Access denied.", 403)
            route = urlsplit(self.path).path
            if route == "/":
                page = (
                    (ROOT / "static/index.html")
                    .read_text(encoding="utf-8")
                    .replace("__BREVIARIUM_TOKEN__", app.token)
                    .replace("__BREVIARIUM_PLATFORM__", "windows" if WINDOWS else "macos")
                )
                return self.send(page, "text/html; charset=utf-8")
            if route.startswith("/static/"):
                path = (ROOT / route.lstrip("/")).resolve()
                if path.parent != ROOT / "static" or not path.is_file():
                    return self.error("File not found.", 404)
                return self.send(
                    path.read_bytes(), mimetypes.guess_type(path)[0] or "application/octet-stream"
                )
            if route == "/api/state":
                with app.store.lock:
                    items = [item for item in app.store.items() if item["status"] != "duplicate"]
                    waiting = app.store.queued_ids()
                for item in items:
                    if item["status"] == "running":
                        item["progress"] = app.worker.estimated_progress(item)
                    result = item.pop("result", None)
                    item["description_available"] = bool(item.pop("description", ""))
                    item["topics"] = (
                        (
                            [
                                result.get("macro_topic", ""),
                                *result.get("topics", []),
                                *result.get("micro_topics", []),
                            ]
                        )
                        if result
                        else []
                    )
                    item["thumbnail"] = (
                        result["frames"][0]["file"] if result and result.get("frames") else None
                    )
                    item["preview"] = (
                        " ".join(c["text"] for c in result.get("summary", []))[:600]
                        if result
                        else ""
                    )
                positions = {item_id: index + 1 for index, item_id in enumerate(waiting)}
                for item in items:
                    item["queue_position"] = positions.get(item["id"])
                trash = [
                    {"id": i["id"], "title": i["title"], "deleted_at": i["deleted_at"]}
                    for i in app.store.items(include_deleted=True)
                    if i.get("deleted_at")
                ]
                return self.send(
                    {
                        "items": items,
                        "trash": trash,
                        "events": app.store.events(),
                        "settings": app.get_settings(),
                        "engine": app.model.status,
                        "app": {"name": "breviarium", "version": "0.10.9"},
                        "queue": {
                            "paused": getattr(app.worker, "paused", False),
                            "pending": len(waiting),
                            "can_prioritize": True,
                        },
                        "telegram": app.telegram.status() if hasattr(app, "telegram") else {},
                        "instagram_session": cookie_path(app.data, "instagram").is_file(),
                        "instagram_login_running": bool(
                            getattr(app, "instagram_login_process", None)
                            and app.instagram_login_process.poll() is None
                        ),
                        "tiktok_session": session_timestamp(
                            cookie_path(app.data, "tiktok"), "tiktok"
                        ) is not None,
                        "tiktok_cookie_file": cookie_path(app.data, "tiktok").is_file(),
                        "tiktok_login_running": bool(
                            getattr(app, "login_process", None) and app.login_process.poll() is None
                        ),
                    }
                )
            if route.startswith("/api/items/"):
                parts = route.strip("/").split("/")
                with app.store.lock:
                    item = app.store.get(parts[2]) if len(parts) >= 3 else None
                    if item and len(parts) == 3 and item["status"] == "queued":
                        waiting = app.store.queued_ids()
                        item["queue_position"] = waiting.index(item["id"]) + 1 if item["id"] in waiting else None
                if not item:
                    return self.error("Analysis not found.", 404)
                if len(parts) == 3:
                    if item["status"] == "running":
                        item["progress"] = app.worker.estimated_progress(item)
                    return self.send(item)
                if parts[3] == "download" and item["result"]:
                    buffer = io.BytesIO()
                    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                        archive.writestr("Appunto.md", local_markdown(item))
                        for frame in item["result"].get("frames", []):
                            path = (app.data / frame["file"]).resolve()
                            if path.is_relative_to(app.data / "results") and path.is_file():
                                archive.write(path, frame["file"])
                    return self.send(
                        buffer.getvalue(),
                        "application/zip",
                        Content_Disposition=f'attachment; filename="breviarium-{item["id"]}.zip"',
                    )
            if route.startswith("/assets/"):
                path = (app.data / unquote(route[len("/assets/") :])).resolve()
                if (
                    not path.is_relative_to(app.data / "results")
                    or not path.is_file()
                    or path.suffix != ".jpg"
                ):
                    return self.error("Image not found.", 404)
                return self.send(path.read_bytes(), "image/jpeg")
            return self.error("Page not found.", 404)

        def read_json(self):
            if self.headers.get_content_type() != "application/json":
                raise ValueError("Send valid JSON.")
            length = self.body_length()
            if length <= 0 or length > 100000:
                raise ValueError("Invalid request.")
            data = self.rfile.read(length)
            if len(data) != length:
                raise ValueError("Incomplete request.")
            payload = json.loads(data)
            if not isinstance(payload, dict):
                raise ValueError("Invalid request.")
            return payload

        def body_length(self):
            if (
                self.headers.get("Transfer-Encoding")
                or len(self.headers.get_all("Content-Length", [])) != 1
            ):
                raise ValueError("Invalid request size.")
            value = self.headers["Content-Length"]
            if not value.isascii() or not value.isdecimal():
                raise ValueError("Invalid request size.")
            return int(value)

        def do_POST(self):
            if not self.trusted_host() or not self.secure_mutation():
                return self.error("Access denied. Reopen Breviarium.", 403)
            parsed = urlsplit(self.path)
            route = parsed.path
            try:
                if route == "/api/uploads":
                    return self.upload(parse_qs(parsed.query))
                payload = self.read_json()
                if route == "/api/jobs":
                    return self.add_job(payload)
                if route == "/api/telegram/connect":
                    return self.send(app.telegram.connect(payload.get("token")))
                if route == "/api/telegram/pair":
                    return self.send(app.telegram.pair())
                if route == "/api/telegram/disconnect":
                    app.telegram.disconnect()
                    return self.send({"ok": True})
                if route == "/api/settings":
                    return self.send(app.save_settings(payload))
                if route == "/api/events/seen":
                    app.store.acknowledge()
                    return self.send({"ok": True})
                if route == "/api/queue":
                    paused = bool(payload.get("paused"))
                    app.worker.set_paused(paused)
                    with app.config_lock:
                        app.settings["queue_paused"] = paused
                        atomic_write(
                            app.settings_file,
                            json.dumps(app.settings, ensure_ascii=False, indent=2),
                        )
                    return self.send({"paused": paused})
                if route in ("/api/tiktok-login", "/api/instagram-login"):
                    if WINDOWS:
                        return self.error("On Windows, import a session file.", 501)
                    platform = "instagram" if route == "/api/instagram-login" else "tiktok"
                    name = NAMES[platform]
                    attribute = (
                        "instagram_login_process" if platform == "instagram" else "login_process"
                    )
                    process = getattr(app, attribute, None)
                    if process and process.poll() is None:
                        return self.send({"started": True})
                    helper = ROOT / "runtime" / ("breviarium-" + platform + ".app")
                    if not helper.is_dir():
                        raise ValueError(
                            f"Finish installing the components to open the {name} sign-in window."
                        )
                    private = app.data / "private"
                    private.mkdir(exist_ok=True)
                    os.chmod(private, 0o700)
                    cookie_path(app.data, platform).with_suffix(".txt.cancel").unlink(
                        missing_ok=True
                    )
                    process = subprocess.Popen(
                        [
                            "/usr/bin/open",
                            "-n",
                            "-W",
                            "-a",
                            helper,
                            "--args",
                            cookie_path(app.data, platform),
                            str(os.getpid()),
                            platform,
                        ],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                    setattr(app, attribute, process)
                    return self.send({"started": True})
                if route in ("/api/tiktok-session", "/api/instagram-session"):
                    platform = "instagram" if route == "/api/instagram-session" else "tiktok"
                    name = NAMES[platform]
                    attribute = (
                        "instagram_login_process" if platform == "instagram" else "login_process"
                    )
                    process = getattr(app, attribute, None)
                    path = cookie_path(app.data, platform)
                    if payload.get("remove"):
                        if process and process.poll() is None:
                            path.with_name(path.name + ".cancel").touch()
                            try:
                                process.wait(timeout=3)
                            except subprocess.TimeoutExpired:
                                process.terminate()
                        path.unlink(missing_ok=True)
                        return self.send({"configured": False})
                    text = str(payload.get("cookies", ""))
                    if len(text) > 90000 or "Netscape HTTP Cookie File" not in text:
                        raise ValueError(
                            "Choose a Netscape cookie file exported from your browser."
                        )
                    lines = ["# Netscape HTTP Cookie File"]
                    for line in text.splitlines():
                        if not line or (line.startswith("#") and not line.startswith("#HttpOnly_")):
                            continue
                        fields = line.split("\t")
                        if len(fields) != 7:
                            continue
                        domain = fields[0].removeprefix("#HttpOnly_").lstrip(".").lower()
                        if domain == platform + ".com" or domain.endswith("." + platform + ".com"):
                            lines.append(line)
                    if not has_session("\n".join(lines), platform):
                        raise ValueError(
                            f"The file does not contain a valid {name} session. Sign in again and export a new session."
                        )
                    path.parent.mkdir(exist_ok=True)
                    os.chmod(path.parent, 0o700)
                    atomic_write(path, "\n".join(lines) + "\n")
                    os.chmod(path, 0o600)
                    return self.send({"configured": True})
                if route == "/api/pick-vault":
                    picker = [
                        sys.executable, "-X", "utf8", "-c",
                        "from tkinter import Tk, filedialog; root = Tk(); root.withdraw(); "
                        "root.attributes('-topmost', True); "
                        "print(filedialog.askdirectory(parent=root)); root.destroy()",
                    ] if WINDOWS else [
                        "/usr/bin/osascript",
                        "-e",
                        'POSIX path of (choose folder with prompt "Choose your Obsidian vault folder")',
                    ]
                    process = subprocess.run(
                        picker,
                        capture_output=True,
                        encoding="utf-8",
                        timeout=120,
                    )
                    return self.send(
                        {"path": process.stdout.strip() if process.returncode == 0 else ""}
                    )
                if route.startswith("/api/items/"):
                    parts = route.strip("/").split("/")
                    item = app.store.get(parts[2]) if len(parts) > 3 else None
                    if not item:
                        return self.error("Analysis not found.", 404)
                    action = parts[3]
                    if action == "delete":
                        app.worker.cancel(item["id"])
                        app.store.trash(item["id"])
                        return self.send({"ok": True})
                    if action == "restore":
                        restored = (
                            app.worker.restore_queued(item["id"])
                            if is_trashed_queue_item(item)
                            else app.store.restore(item["id"])
                        )
                        return self.send({"item": restored})
                    if item.get("deleted_at"):
                        return self.error("This analysis is in the trash.", 410)
                    if action == "remove-from-queue":
                        if not app.worker.trash_queued(item["id"]):
                            return self.error("Only a waiting video can be removed from the queue.", 409)
                        return self.send({"ok": True})
                    if action == "prioritize":
                        if not app.worker.move_to_front(item["id"]):
                            return self.error("Only an analysis waiting in the queue can be moved.", 409)
                        return self.send({"ok": True})
                    if action == "pause":
                        if not app.worker.pause_analysis(item["id"]):
                            return self.error("This analysis is no longer running.", 409)
                        return self.send({"item": app.store.get(item["id"])})
                    if action == "resume":
                        if not app.worker.resume_analysis(item["id"]):
                            return self.error("Pause the analysis before resuming it.", 409)
                        return self.send({"item": app.store.get(item["id"])})
                    if action == "retry":
                        target = (
                            app.store.get(item["duplicate_of"]) if item["duplicate_of"] else item
                        )
                        if not target or target.get("deleted_at"):
                            return self.error("Analysis not found.", 404)
                        if target["status"] in ("running", "queued", "pausing", "paused"):
                            return self.error("Open the queue to manage this analysis.", 409)
                        fallback_mode = "fast" if WINDOWS else target.get("analysis_mode", "fast")
                        mode = payload.get("analysis_mode", fallback_mode)
                        if mode not in ANALYSIS_MODES:
                            raise ValueError("Invalid analysis mode.")
                        app.store.update(target["id"], analysis_mode=mode)
                        app.worker.enqueue(target["id"])
                        return self.send({"item": app.store.get(target["id"])})
                    if action == "cancel":
                        app.worker.cancel(item["id"])
                        return self.send({"ok": True})
                    if action == "creator":
                        creator = str(payload.get("creator", "")).strip()[:100]
                        return self.send({"item": app.save_creator(item, creator)})
                    if action == "title":
                        return self.send({"item": app.save_title(item["id"], payload.get("title"))})
                    if action == "refresh-creator":
                        return self.send({"item": app.refresh_creator(item)})
                    if action == "description":
                        return self.send(
                            {
                                "item": app.save_description(
                                    item,
                                    payload.get("description", ""),
                                    analyze=bool(payload.get("analyze")),
                                )
                            }
                        )
                    if action == "refresh-description":
                        return self.send({"item": app.refresh_description(item)})
                    if action == "export":
                        if not item["result"]:
                            return self.error("Complete the analysis first.")
                        settings = app.get_settings()
                        if not settings["vault_path"]:
                            return self.error("Choose an Obsidian folder in Settings.")
                        item = app.prepare_export(item)
                        path = export_linked(
                            app.model,
                            item,
                            app.data,
                            settings["vault_path"],
                            settings["export_folder"],
                            store=app.store,
                        )
                        relative = Path(path).relative_to(settings["vault_path"]).as_posix()
                        uri = (
                            "obsidian://open?vault="
                            + quote(Path(settings["vault_path"]).name, safe="")
                            + "&file="
                            + quote(relative, safe="")
                        )
                        return self.send({"path": path, "uri": uri})
                return self.error("Operation unavailable.", 404)
            except (json.JSONDecodeError, UnicodeError, KeyError):
                return self.error("Invalid input. Check the links, files and settings.")
            except ValueError as error:
                return self.error(str(error)[:400] or "Invalid input.")
            except ProcessingError as error:
                return self.error(str(error)[:400], 503)
            except Cancelled:
                return self.error("Operation canceled. The result remains in the archive.", 409)
            except (OSError, subprocess.TimeoutExpired):
                return self.error(
                    "Unable to access the file or folder. Check the path and permissions."
                )
            except Exception:
                return self.error(
                    "The operation failed. Previously saved results were kept.", 500
                )

        def upload(self, query):
            name = Path(query.get("filename", ["video.mp4"])[0]).name
            extension = Path(name).suffix.lower()
            if extension not in VIDEO_EXTENSIONS:
                return self.error("Choose an MP4, MOV, M4V, WebM, MKV or AVI video.")
            length = self.body_length()
            if not 0 < length <= MAX_UPLOAD:
                return self.error("The video must be smaller than 512 MB.", 413)
            uploads = app.data / "uploads"
            uploads.mkdir(exist_ok=True)
            upload_id = uuid.uuid4().hex
            path = uploads / (upload_id + extension)
            remaining = length
            try:
                self.connection.settimeout(90)
                with path.open("wb") as output:
                    while remaining:
                        chunk = self.rfile.read(min(1024 * 1024, remaining))
                        if not chunk:
                            raise ValueError("Upload incomplete.")
                        output.write(chunk)
                        remaining -= len(chunk)
                key = "sha256:" + fingerprint(path)
                duplicate = app.store.lookup(key)
                if duplicate:
                    path.unlink()
                    return self.send({"duplicate": True, "item": duplicate})
                atomic_write(
                    uploads / (upload_id + ".json"),
                    json.dumps({"name": name, "path": str(path), "key": key}),
                )
                return self.send({"upload_id": upload_id, "name": name})
            except Exception:
                path.unlink(missing_ok=True)
                raise

        def add_job(self, payload):
            creator = str(payload.get("creator", "")).strip()[:100]
            description = clean_description(payload.get("description", ""))
            mode = payload.get("analysis_mode", app.get_settings().get("analysis_mode", "fast"))
            if mode not in ANALYSIS_MODES:
                raise ValueError("Invalid analysis mode.")
            if payload.get("url"):
                item, duplicate = app.add_link(
                    str(payload["url"]),
                    creator=creator,
                    description=description,
                    analysis_mode=mode,
                )
                return self.send({"duplicate": duplicate, "item": item})
            elif payload.get("upload_id"):
                upload_id = str(payload["upload_id"])
                if len(upload_id) != 32 or not all(c in "0123456789abcdef" for c in upload_id):
                    raise ValueError()
                manifest = app.data / "uploads" / (upload_id + ".json")
                info = json.loads(manifest.read_text())
                source = Path(info["path"])
                if (
                    source.is_symlink()
                    or source.resolve().parent != (app.data / "uploads").resolve()
                    or not source.is_file()
                ):
                    raise ValueError()
                replacement = payload.get("replace_item")
                if replacement:
                    item = app.store.get(str(replacement))
                    if not item or item["status"] in ("running", "queued", "pausing", "paused"):
                        return self.error("This analysis cannot be replaced right now.", 409)
                    duplicate = app.store.bind_keys(item["id"], [info["key"]])
                    if duplicate:
                        source.unlink(missing_ok=True)
                        manifest.unlink(missing_ok=True)
                        return self.send({"duplicate": True, "item": duplicate})
                    app.store.update(
                        item["id"],
                        media_path=str(source),
                        filename=info["name"],
                        creator=creator or item["creator"],
                        analysis_mode=mode,
                    )
                    if description:
                        app.store.update(
                            item["id"],
                            description=description,
                            description_origin="manual",
                            description_checked_at=now(),
                        )
                    app.worker.enqueue(item["id"])
                    manifest.unlink(missing_ok=True)
                    return self.send({"duplicate": False, "item": app.store.get(item["id"])})
                item, duplicate = app.store.add(
                    source_kind="file",
                    title=Path(info["name"]).stem,
                    creator=creator,
                    filename=info["name"],
                    media_path=str(source),
                    keys=[info["key"]],
                    analysis_mode=mode,
                    description=description,
                )
                if duplicate:
                    source.unlink(missing_ok=True)
                manifest.unlink(missing_ok=True)
            else:
                raise ValueError()
            if not duplicate:
                app.worker.enqueue(item["id"])
            return self.send({"duplicate": duplicate, "item": item})

    return Handler


def main():
    parser = argparse.ArgumentParser(description="breviarium · local notes from your videos")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--open-browser", action="store_true")
    args = parser.parse_args()
    try:
        server = LocalHTTPServer(("127.0.0.1", args.port), BaseHTTPRequestHandler)
    except OSError:
        print(
            "The port is already in use. If Breviarium is running, visit http://127.0.0.1:"
            + str(args.port)
        )
        if args.open_browser:
            webbrowser.open(f"http://127.0.0.1:{args.port}")
        return
    app = Application(args.data_dir)
    server.RequestHandlerClass = handler_for(app)
    print(f"Breviarium is ready: http://127.0.0.1:{server.server_port}", flush=True)
    if args.open_browser:
        webbrowser.open(f"http://127.0.0.1:{server.server_port}")

    def shutdown(*_):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    try:
        server.serve_forever(poll_interval=0.3)
    finally:
        server.server_close()
        app.close()


if __name__ == "__main__":
    main()
