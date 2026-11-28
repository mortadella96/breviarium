"""Use sentence case for note headings while respecting names and acronyms."""

import re
import unicodedata
from .structure import normalize_italian

ACRONYMS = frozenset(
    "AI IA API ASR AVI C CDN CLI CPU CSS DNS EPUB GPU GPT HDR HTML HTTP HTTPS ID IDE IP ISO JSON "
    "KV LCD LLM MLX MP4 NLP OCR OLED PDF PNG R RAM RAG REST RGB SDK SDR SEO SQL SSD SSH "
    "TCP TLS UI URL USB UX UUID VLM VPN YAML XML".split()
)
BRANDS = {
    "github": "GitHub",
    "gitlab": "GitLab",
    "tiktok": "TikTok",
    "obsidian": "Obsidian",
    "instagram": "Instagram",
    "iphone": "iPhone",
    "ipad": "iPad",
    "ios": "iOS",
    "macos": "macOS",
    "youtube": "YouTube",
    "chatgpt": "ChatGPT",
    "openai": "OpenAI",
    "postgresql": "PostgreSQL",
}


def format_note_title(value):
    text = normalize_italian(unicodedata.normalize("NFC", str(value or "")))
    text = "".join(
        " " if c.isspace() or unicodedata.category(c) == "Cc" else c
        for c in text
        if unicodedata.category(c) not in ("Cf", "So") and c not in "\ufe0e\ufe0f"
    )
    text = re.sub(r"^[\s#*_>|\-–—]+", "", text)
    text = re.sub(r"\s+", " ", text).strip(" \"'«»“”*!?./:–—")
    text = re.sub(r"\bleg[ -]?day\b", "leg day", text, flags=re.I)
    if text.casefold() == "forearm routine":
        return "Routine avambraccio"
    if not text:
        return "Appunto video"

    def spelling(match):
        word = match.group()
        if word.casefold() in BRANDS:
            return BRANDS[word.casefold()]
        if word.upper() in ACRONYMS:
            return word.upper()
        return word.lower() if word.isupper() else word

    text = re.sub(r"\b[^\W_]+\b", spelling, text)
    if text.isupper():
        return "Appunti su " + text
    first = re.match(r"[^\W_]+", text)
    if first and first.group() not in BRANDS.values() and first.group() not in ACRONYMS:
        text = text[0].upper() + text[1:]
    return text
