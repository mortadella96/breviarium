"""Strict social-post URLs, platform names and isolated session files."""

import os
import re
import time
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit

HOSTS = {
    "tiktok": {"tiktok.com", "www.tiktok.com", "m.tiktok.com", "vm.tiktok.com", "vt.tiktok.com"},
    "instagram": {"instagram.com", "www.instagram.com", "m.instagram.com"},
}
NAMES = {"tiktok": "TikTok", "instagram": "Instagram"}
SESSION_NAMES = {
    "tiktok": {"sessionid", "sessionid_ss", "sid_tt"},
    "instagram": {"sessionid"},
}
TIKTOK_LOGIN = "In attesa di accesso a TikTok. Completa l’accesso nelle impostazioni di Breviarium."


def platform_for_url(url):
    if not isinstance(url, str) or len(url) > 4096 or any(ord(c) < 32 for c in url):
        raise ValueError("Il link contiene caratteri non validi.")
    try:
        parsed = urlsplit(url.strip())
        port = parsed.port
    except ValueError:
        raise ValueError("Il link non è valido.") from None
    if parsed.scheme != "https" or parsed.username or parsed.password or port not in (None, 443):
        raise ValueError("Inserisci un link HTTPS di TikTok o Instagram.")
    for platform, hosts in HOSTS.items():
        if (parsed.hostname or "").lower() in hosts:
            return platform
    raise ValueError("Inserisci un link TikTok o Instagram, oppure carica il file video.")


def instagram_post_code(url):
    path = urlsplit(url).path
    if path.startswith("/share/"):
        return ""
    match = re.fullmatch(r"/(?:[A-Za-z0-9_.]+/)?(?:p|reels?|tv)/([A-Za-z0-9_-]{1,64})/?", path)
    return match.group(1) if match else ""


def canonical_post(url):
    platform = platform_for_url(url)
    parsed = urlsplit(url.strip())
    if platform == "instagram":
        code = instagram_post_code(url)
        if code:
            return "instagram:" + code
        if re.fullmatch(r"/share/(?:reels?/|p/|tv/)?[A-Za-z0-9_-]{1,64}/?", parsed.path):
            return "url:https://www.instagram.com" + parsed.path.rstrip("/") + "/"
        raise ValueError(
            "Incolla il link di un reel o di un post Instagram, non il profilo o le storie."
        )
    match = re.search(r"/(?:video|photo)/(\d+)", parsed.path)
    return (
        "tiktok:" + match.group(1)
        if match
        else "url:" + parsed._replace(query="", fragment="").geturl()
    )


def normalize_post_url(url):
    canonical_post(url)
    parsed = urlsplit(url.strip())
    if platform_for_url(url) == "instagram":
        code = instagram_post_code(url)
        return (
            "https://www.instagram.com/p/" + code + "/"
            if code
            else "https://www.instagram.com" + parsed.path
        )
    return url.strip()


def cookie_path(data, platform):
    if platform not in HOSTS:
        raise ValueError("Piattaforma non supportata.")
    return Path(data) / "private" / (platform + "-cookies.txt")


def has_session(cookies, platform):
    names = SESSION_NAMES[platform]
    site = platform + ".com"
    now = time.time()
    for line in cookies.splitlines():
        fields = line.split("\t")
        if len(fields) != 7 or fields[5] not in names or not fields[6].strip():
            continue
        domain = fields[0].removeprefix("#HttpOnly_").lstrip(".").lower()
        if domain == site or domain.endswith("." + site):
            with suppress(ValueError):
                expires = int(fields[4])
                if expires == 0 or expires > now:
                    return True
    return False


def session_timestamp(path, platform):
    """Return the age marker of a plausible authenticated session, without validating remotely."""
    try:
        with path.open(encoding="utf-8") as source:
            modified = os.fstat(source.fileno()).st_mtime
            cookies = source.read(90_001)
        if len(cookies) <= 90_000 and has_session(cookies, platform):
            return modified
    except (OSError, UnicodeError):
        pass
    return None


def display_platform(url):
    try:
        return NAMES[platform_for_url(url)]
    except ValueError:
        return "Video"
