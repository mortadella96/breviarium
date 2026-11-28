"""Retrieve one supported social post; never read a profile, feed or saved collection."""

import argparse
import io
import json
import os
import sys
from importlib.util import find_spec
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from breviarium.creators import creator_from_metadata
from breviarium.descriptions import clean_description, MAX_DESCRIPTION
from breviarium.store import canonical_video
from breviarium.platforms import TIKTOK_LOGIN, platform_for_url
from breviarium.tiktok_photos import TikTokPhotoError, photo_post_id, retrieve_photos
from urllib.parse import urlsplit

# Use the Mac's trust store (also covers managed networks) without disabling TLS.
os.environ.setdefault("SSL_CERT_FILE", "/etc/ssl/cert.pem")
os.environ.setdefault("CURL_CA_BUNDLE", "/etc/ssl/cert.pem")
os.environ.setdefault("REQUESTS_CA_BUNDLE", "/etc/ssl/cert.pem")
import yt_dlp
from yt_dlp.networking.impersonate import ImpersonateTarget


class QuietLogger:
    def debug(self, *args):
        pass

    def warning(self, *args):
        pass

    def error(self, *args):
        pass


def login_required(error):
    return any(
        phrase in str(error).casefold() for phrase in (
            "requiring login", "login required", "sign in", "log in", "redirect to login",
        )
    )


def download_failure(error):
    text = str(error).lower()
    if "impersonate target" in text:
        return "download_component", "Il componente locale di rete di TikTok non è disponibile."
    if any(word in text for word in ("certificate", "ssl:", "cert_verify")):
        return "download_tls", "La connessione sicura a TikTok non è riuscita. Controlla la connessione o la configurazione dei certificati del Mac."
    if login_required(error):
        return "tiktok_login", TIKTOK_LOGIN
    if any(word in text for word in ("403", "429", "challenge", "blocked", "captcha")):
        return "download_blocked", "TikTok sta limitando il recupero automatico. Riprova più tardi oppure aggiorna la sessione TikTok nelle impostazioni."
    if any(word in text for word in ("no video formats", "no formats found", "requested format is not available")):
        return "download_no_format", "TikTok non offre un formato scaricabile per questo post. Se il video si apre nel browser, prova a caricare il file nella stessa analisi."
    if "unable to extract" in text or "unexpected response" in text:
        return "download_extractor", "Il componente di download non ha riconosciuto la risposta di TikTok. Se il post si apre nel browser, puoi usare il file video nella stessa analisi."
    if any(
        word in text for word in ("not available", "not found", "unavailable", "removed", "private video", "404")
    ):
        return "download_unavailable", "Questo video TikTok non è disponibile: può essere stato rimosso, essere privato o non accessibile dalla tua zona."
    if any(word in text for word in ("timed out", "timeout", "resolve", "network", "connection")):
        return "download_network", "TikTok non risponde. Controlla la connessione e riprova dalla stessa scheda."
    return "download_no_media", "TikTok non ha fornito un video scaricabile. Puoi riprovare o caricare il file nella stessa analisi."


def resolve_short_tiktok(ydl, url):
    parsed = urlsplit(url)
    if parsed.hostname not in ("vm.tiktok.com", "vt.tiktok.com") and not parsed.path.startswith(
        "/t/"
    ):
        return url
    resolved = ydl.extract_info(url, download=False, process=False, ie_key="TikTokVM")
    destination = resolved.get("url") if isinstance(resolved, dict) else None
    if platform_for_url(destination) != "tiktok":
        raise ValueError("Invalid TikTok redirect")
    parsed = urlsplit(destination)
    if parsed.hostname not in ("www.tiktok.com", "tiktok.com", "m.tiktok.com"):
        raise ValueError("Invalid TikTok redirect")
    return parsed._replace(query="", fragment="").geturl()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("destination", type=Path)
    parser.add_argument("ffmpeg")
    parser.add_argument("cookies", nargs="?")
    parser.add_argument("--metadata-only", action="store_true")
    args = parser.parse_args()
    url, destination, ffmpeg = args.url, args.destination, args.ffmpeg
    try:
        canonical_video(url)
    except ValueError:
        print(
            json.dumps({"error": "Inserisci un link HTTPS di TikTok o Instagram valido."}),
            file=sys.stderr,
        )
        return 2
    if platform_for_url(url) == "instagram":
        from breviarium.instagram import retrieve, InstagramError

        try:
            metadata = retrieve(url, destination, args.cookies, args.metadata_only)
            print(json.dumps(metadata, ensure_ascii=False))
            return 0
        except InstagramError as error:
            print(json.dumps({"error": str(error), "code": "instagram_download"}, ensure_ascii=False), file=sys.stderr)
            return 2
        except Exception:
            print(
                json.dumps(
                    {
                        "error": "Il post Instagram non è recuperabile. Puoi riprovare dopo l’accesso nelle impostazioni.",
                        "code": "instagram_download",
                    }
                ),
                file=sys.stderr,
            )
            return 2
    options = {
        "outtmpl": str(destination / "source.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "logger": QuietLogger(),
        "noplaylist": True,
        "restrictfilenames": True,
        "socket_timeout": 20,
        "retries": 1,
        "extractor_retries": 1,
        "max_filesize": 512 * 1024 * 1024,
        "format": "best[ext=mp4]/best",
        "ffmpeg_location": ffmpeg,
        "cachedir": False,
        "writesubtitles": False,
        "writeautomaticsub": False,
        "compat_opts": {"no-certifi"},
        "allowed_extractors": ["tiktok", "vm.tiktok"],
        "enable_file_urls": False,
    }
    if find_spec("curl_cffi") is not None:
        options["impersonate"] = ImpersonateTarget(client="chrome")
    try:
        if args.cookies and Path(args.cookies).is_file():
            # yt-dlp writes its cookie jar on close. Keep those changes in memory.
            options["cookiefile"] = io.StringIO(Path(args.cookies).read_text(encoding="utf-8"))
        with yt_dlp.YoutubeDL(options) as ydl:
            url = resolve_short_tiktok(ydl, url)
            if photo_post_id(url):
                metadata = retrieve_photos(url, destination, args.cookies, args.metadata_only)
                print(json.dumps(metadata, ensure_ascii=False))
                return 0
            info = ydl.extract_info(url, download=not args.metadata_only)
            if not info or info.get("_type") in ("playlist", "multi_video"):
                raise ValueError("Not a video")
            metadata = {
                "id": info.get("id"),
                "platform": "tiktok",
                "title": info.get("title"),
                "creator": creator_from_metadata(info),
                "creator_id": info.get("uploader_id"),
                "description": clean_description(info.get("description"), strict=False),
                "description_truncated": len(info.get("description") or "") > MAX_DESCRIPTION,
                "source_url": info.get("webpage_url") or url,
            }
            if args.metadata_only:
                print(json.dumps(metadata, ensure_ascii=False))
                return 0
            path = Path(ydl.prepare_filename(info))
            files = [
                p
                for p in destination.glob("source.*")
                if p.suffix in (".mp4", ".webm", ".mkv", ".mov")
            ]
            if not path.is_file() and files:
                path = files[0]
            if not path.is_file():
                raise ValueError("No media")
            print(json.dumps(dict(metadata, path=str(path)), ensure_ascii=False))
    except Exception as error:
        if login_required(error) or (isinstance(error, TikTokPhotoError) and error.login_required):
            payload = {"error": TIKTOK_LOGIN, "code": "tiktok_login"}
        else:
            code, message = (
                ("tiktok_carousel", str(error)) if isinstance(error, TikTokPhotoError)
                else download_failure(error)
            )
            payload = {"error": message, "code": code}
        print(json.dumps(payload, ensure_ascii=False), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
