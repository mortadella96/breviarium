"""Instagram post metadata and ordered media via a separate gallery-dl process."""

import http.cookiejar
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit
from .creators import public_handle
from .descriptions import clean_description, MAX_DESCRIPTION
from .platforms import canonical_post, instagram_post_code, normalize_post_url

MAX_ASSETS = 20
MAX_BYTES = 512 * 1024 * 1024


class InstagramError(Exception):
    pass


def failure_message(text):
    text = str(text).lower()
    if any(w in text for w in ("certificate", "ssl", "cert_verify")):
        return "La connessione sicura a Instagram non è riuscita. Controlla i certificati del Mac."
    if any(w in text for w in ("429", "rate limit", "too many")):
        return "Instagram sta limitando le richieste. Attendi e riprova più tardi."
    if any(w in text for w in ("timeout", "timed out", "connection", "resolve")):
        return "Instagram non risponde. Controlla la connessione e riprova."
    return "Instagram richiede l’accesso oppure il post non è disponibile. Accedi a Instagram nelle impostazioni e riprova."


def allowed_asset_url(url, domains=("cdninstagram.com", "fbcdn.net")):
    try:
        p = urlsplit(url)
        host = (p.hostname or "").lower()
    except (TypeError, ValueError):
        return False
    try:
        return (
            p.scheme == "https"
            and not p.username
            and not p.password
            and p.port in (None, 443)
            and any(host == d or host.endswith("." + d) for d in domains)
        )
    except ValueError:
        return False


def parse_gallery(messages, url):
    if not isinstance(messages, list):
        raise InstagramError("Risposta Instagram incomprensibile.")
    metadata = {}
    assets = []
    standalone_audio = 0
    for message in messages:
        if not isinstance(message, list) or len(message) < 2:
            continue
        if message[0] == -1:
            raise InstagramError(failure_message(message[-1]))
        if message[0] == 2 and isinstance(message[-1], dict):
            metadata.update(message[-1])
        if message[0] == 3 and len(message) == 3 and isinstance(message[2], dict):
            data = message[2]
            if data.get("audio_url"):
                standalone_audio += 1
                continue
            if data.get("num", len(assets) + 1) != len(assets) + 1:
                raise InstagramError(
                    "L’ordine del post Instagram è incompleto. Riprova: nessuna parte è stata analizzata."
                )
            metadata.update(data)
            extension = str(data.get("extension", "")).lower()
            kind = (
                "video"
                if extension in ("mp4", "webm", "mov")
                else "image"
                if extension in ("jpg", "jpeg", "png", "webp")
                else ""
            )
            if not kind or not allowed_asset_url(message[1]):
                raise InstagramError(
                    "Instagram ha restituito un file non supportato o un indirizzo non valido."
                )
            assets.append(
                {"url": message[1], "kind": kind, "extension": extension, "index": len(assets) + 1}
            )
    if not assets:
        raise InstagramError(
            "Instagram richiede l’accesso oppure il post non è disponibile. Accedi a Instagram nelle impostazioni e riprova."
        )
    if len(assets) > MAX_ASSETS:
        raise InstagramError(
            "Questo post supera il limite di 20 elementi: nessuna parte è stata analizzata."
        )
    code = (
        metadata.get("post_shortcode")
        or metadata.get("sidecar_shortcode")
        or instagram_post_code(url)
    )
    if (
        not isinstance(code, str)
        or not code
        or canonical_post("https://www.instagram.com/p/" + code + "/") != "instagram:" + code
    ):
        raise InstagramError("Identificativo del post Instagram non valido.")
    requested = instagram_post_code(url)
    if requested and requested != code:
        raise InstagramError("Instagram ha restituito un post diverso da quello richiesto.")
    count = metadata.get("count")
    if count is not None and count != len(assets) + standalone_audio:
        raise InstagramError(
            "Il post Instagram è incompleto. Nessuna parte è stata analizzata: riprova."
        )
    caption = metadata.get("description") or ""
    if not isinstance(caption, str):
        caption = ""
    return {
        "id": code,
        "platform": "instagram",
        "creator": public_handle(metadata.get("username")),
        "title": "Post Instagram",
        "description": clean_description(caption, strict=False),
        "description_truncated": len(caption) > MAX_DESCRIPTION,
        "source_url": "https://www.instagram.com/p/" + code + "/",
        "assets": assets,
    }


def extract_metadata(url, destination, cookies=None):
    destination = Path(destination)
    config = destination / "instagram-config.json"
    options = {
        "extractor": {
            # gallery-dl counts standalone audio even when it hides it. List it
            # in the JSON so we can verify the count without downloading it.
            "instagram": {"videos": "merged", "previews": False, "audio": "merged"},
            "timeout": 20,
            "retries": 1,
        },
        "cache": {"file": str(destination / "instagram-cache.sqlite3")},
    }
    if cookies:
        options["extractor"]["instagram"]["cookies"] = str(cookies)
    config.write_text(json.dumps(options))
    os.chmod(config, 0o600)
    args = [
        sys.executable,
        "-m",
        "gallery_dl",
        "--config-ignore",
        "--no-input",
        "-j",
        "-c",
        str(config),
        normalize_post_url(url),
    ]
    try:
        result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=100)
        text = result.stderr.decode(errors="replace").lower()
        if "missing media in post" in text:
            raise InstagramError(
                "Instagram non ha fornito tutti gli elementi del post. Riprova: nessuna parte è stata analizzata."
            )
        if result.returncode:
            raise InstagramError(failure_message(text))
        return parse_gallery(json.loads(result.stdout), url)
    except (subprocess.TimeoutExpired, json.JSONDecodeError):
        raise InstagramError(
            "Instagram non risponde o ha fornito dati incomprensibili. Puoi riprovare."
        ) from None


def download_assets(
    metadata, destination, cookies=None, *, allowed=allowed_asset_url, platform="Instagram"
):
    import requests

    session = requests.Session()
    if cookies:
        jar = http.cookiejar.MozillaCookieJar(str(cookies))
        jar.load(ignore_discard=True, ignore_expires=False)
        session.cookies.update(jar)
    total = 0
    downloaded = []
    try:
        for asset in metadata["assets"]:
            url = asset["url"]
            target = Path(destination) / f"source-{asset['index']:03d}.{asset['extension']}"
            for redirect in range(6):
                if not allowed(url):
                    raise InstagramError(f"Il file {platform} punta a un indirizzo non consentito.")
                with session.get(
                    url, stream=True, allow_redirects=False, timeout=(15, 30)
                ) as response:
                    if response.status_code in (301, 302, 303, 307, 308):
                        from urllib.parse import urljoin

                        url = urljoin(url, response.headers.get("Location", ""))
                        continue
                    if response.status_code != 200:
                        raise InstagramError(
                            f"{platform} non permette di recuperare tutti i file del post. Rileggi il link dopo l’accesso."
                        )
                    mime = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
                    if not (
                        mime.startswith(asset["kind"] + "/") or mime == "application/octet-stream"
                    ):
                        raise InstagramError(
                            f"{platform} non ha restituito un file multimediale leggibile."
                        )
                    length = response.headers.get("Content-Length", "")
                    if length.isdecimal() and total + int(length) > MAX_BYTES:
                        raise InstagramError("Il post supera il limite complessivo di 512 MB.")
                    with target.open("wb") as output:
                        for chunk in response.iter_content(1024 * 1024):
                            if not chunk:
                                continue
                            total += len(chunk)
                            if total > MAX_BYTES:
                                raise InstagramError(
                                    "Il post supera il limite complessivo di 512 MB."
                                )
                            output.write(chunk)
                    if not target.stat().st_size:
                        raise InstagramError(
                            f"{platform} ha restituito un file vuoto. Nessuna parte è stata analizzata."
                        )
                    downloaded.append(
                        {"path": str(target), "kind": asset["kind"], "index": asset["index"]}
                    )
                    break
            else:
                raise InstagramError("Troppi reindirizzamenti durante il recupero del post.")
        return downloaded
    except Exception:
        for p in Path(destination).glob("source-*"):
            p.unlink(missing_ok=True)
        raise
    finally:
        session.close()


def retrieve(url, destination, cookies=None, metadata_only=False):
    metadata = extract_metadata(url, destination, cookies)
    assets = metadata.pop("assets")
    if not metadata_only:
        metadata["assets"] = download_assets(dict(metadata, assets=assets), destination, cookies)
    return metadata
