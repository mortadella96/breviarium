"""Retrieve a single TikTok photo post using the existing gallery extractor."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from .creators import public_handle
from .descriptions import MAX_DESCRIPTION, clean_description
from .instagram import MAX_ASSETS, InstagramError, allowed_asset_url, download_assets
from .platforms import platform_for_url


class TikTokPhotoError(Exception):
    def __init__(self, message, *, login_required=False):
        super().__init__(message)
        self.login_required = login_required


def photo_post_id(url):
    try:
        if platform_for_url(url) == "tiktok":
            match = re.fullmatch(r"/(?:@[\w.-]+|share)/photo/(\d{1,24})/?", urlsplit(url).path)
            if match:
                return match[1]
    except ValueError:
        pass
    return None


def allowed_photo_asset(url):
    return allowed_asset_url(url, ("tiktokcdn.com", "tiktokcdn-eu.com", "tiktokcdn-us.com"))


def parse_photos(messages, url):
    post_id = photo_post_id(url)
    post = None
    assets = []
    if not isinstance(messages, list) or not post_id:
        raise TikTokPhotoError("I dati del carosello TikTok non sono validi.")
    for entry in messages:
        if not isinstance(entry, list) or len(entry) < 2 or not isinstance(entry[-1], dict):
            continue
        mode, data = entry[0], entry[-1]
        if mode not in (2, 3):
            continue
        if str(data.get("id")) != post_id or data.get("post_type") != "image":
            raise TikTokPhotoError("TikTok ha restituito un post diverso dal carosello richiesto.")
        if mode == 2:
            post = data
            continue
        extension = str(data.get("extension", "")).lower()
        index = len(assets) + 1
        if (
            len(entry) != 3
            or data.get("type") != "image"
            or data.get("num") != index
            or extension not in ("jpg", "jpeg", "png", "webp")
            or not allowed_photo_asset(entry[1])
        ):
            raise TikTokPhotoError("Il carosello contiene immagini mancanti o non leggibili.")
        assets.append({"url": entry[1], "index": index, "kind": "image", "extension": extension})
    if len(assets) > MAX_ASSETS:
        raise TikTokPhotoError(f"Questo carosello supera il limite di {MAX_ASSETS} immagini.")
    image_post = post.get("imagePost") if post else None
    expected = image_post.get("images") if isinstance(image_post, dict) else None
    if not assets or not isinstance(expected, list) or len(assets) != len(expected):
        raise TikTokPhotoError(
            "TikTok non ha fornito tutte le immagini del carosello. Verifica che il post sia visibile con la tua sessione."
        )
    author = post.get("author")
    handle = public_handle(author.get("uniqueId")) if isinstance(author, dict) else ""
    caption = post.get("desc") or ""
    if not isinstance(caption, str):
        caption = ""
    return {
        "id": post_id,
        "platform": "tiktok",
        "title": "Carosello TikTok",
        "creator": handle,
        "description": clean_description(caption, strict=False),
        "description_truncated": len(caption) > MAX_DESCRIPTION,
        "source_url": url,
        "assets": assets,
    }


def retrieve_photos(url, destination, cookies=None, metadata_only=False):
    destination = Path(destination)
    config_path = destination / "tiktok-gallery-config.json"
    tiktok = {"photos": True, "videos": False, "audio": False, "covers": False}
    if cookies:
        tiktok["cookies"] = str(cookies)
    config_path.write_text(
        json.dumps(
            {
                "extractor": {"tiktok": tiktok, "timeout": 15, "retries": 1},
                "cache": {"file": str(destination / "tiktok-gallery-cache.sqlite3")},
            }
        )
    )
    os.chmod(config_path, 0o600)
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "gallery_dl",
                "--config-ignore",
                "--no-input",
                "-j",
                "-c",
                str(config_path),
                url,
            ],
            capture_output=True,
            timeout=85,
        )
        diagnostic = result.stderr.decode("utf-8", errors="replace").casefold()
        if any(
            phrase in diagnostic
            for phrase in ("redirect to login", "login required", "log in to", "sign in to")
        ):
            raise TikTokPhotoError("TikTok richiede l’accesso.", login_required=True)
        if result.returncode:
            raise TikTokPhotoError(
                "TikTok non ha aperto il carosello. Controlla la connessione o la sessione TikTok."
            )
        metadata = parse_photos(json.loads(result.stdout), url)
        if metadata_only:
            metadata.pop("assets")
        else:
            metadata["assets"] = download_assets(
                metadata, destination, allowed=allowed_photo_asset, platform="TikTok"
            )
        return metadata
    except (subprocess.TimeoutExpired, json.JSONDecodeError):
        raise TikTokPhotoError("La lettura del carosello TikTok è scaduta o incompleta.") from None
    except InstagramError as error:
        raise TikTokPhotoError(str(error)) from None
