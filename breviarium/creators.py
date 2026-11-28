"""TikTok public handles are distinct from numeric IDs and display names."""

import re
from urllib.parse import unquote, urlsplit


def public_handle(value):
    if not isinstance(value, str):
        return ""
    value = value.strip().removeprefix("@")
    if not re.fullmatch(r"[A-Za-z0-9_.]{1,100}", value) or value.startswith("MS4wLjAB"):
        return ""
    return "@" + value


def creator_from_metadata(info):
    # yt-dlp's TikTok uploader is author.uniqueId; uploader_id is author.id.
    handle = public_handle(info.get("uploader"))
    if handle:
        return handle
    # A video URL can contain an old or arbitrary handle; only author metadata counts.
    for key in ("uploader_url",):
        parsed = urlsplit(str(info.get(key) or ""))
        if parsed.hostname not in ("www.tiktok.com", "tiktok.com", "m.tiktok.com"):
            continue
        match = re.match(r"/@([^/]+)(?:/|$)", unquote(parsed.path))
        if match:
            handle = public_handle(match.group(1))
            # URLs can themselves fall back to an internal account ID.
            if handle and handle[1:] != str(info.get("uploader_id") or ""):
                return handle
    # A missing username stays missing; the nickname is never invented as a handle.
    return ""
