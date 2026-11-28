"""The creator's post description is a separate, untimed source, never instructions."""

import hashlib
import re

MAX_DESCRIPTION = 20000


def clean_description(value, *, strict=True):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("La descrizione deve essere un testo.")
    text = re.sub(
        r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value.replace("\r\n", "\n").replace("\r", "\n")
    ).strip()
    if strict and len(text) > MAX_DESCRIPTION:
        raise ValueError("La descrizione deve contenere al massimo 20.000 caratteri.")
    return text[:MAX_DESCRIPTION]


def description_signature(text):
    return hashlib.sha256(clean_description(text).encode("utf-8")).hexdigest()


def description_sources(text):
    text = clean_description(text)
    return [{"id": "d0", "kind": "description", "text": text, "literal_text": text}] if text else []


def route_description_claims(result):
    """Do not present a caption-only statement as something heard/shown in the video."""
    description = list(result.get("description_points", []))
    for key in ("summary", "points"):
        kept = []
        for claim in result.get(key, []):
            if "d0" in claim.get("sources", []):
                description.append(claim)
            else:
                kept.append(claim)
        result[key] = kept
    for block in result.get("lists", []):
        kept = []
        for claim in block.get("items", []):
            if "d0" in claim.get("sources", []):
                description.append(claim)
            else:
                kept.append(claim)
        block["items"] = kept
    result["lists"] = [b for b in result.get("lists", []) if b["items"]]
    result["description_points"] = []
    for claim in description:
        if "d0" in claim.get("sources", []):
            result["description_points"].append(claim)
        else:
            result["points"].append(claim)
