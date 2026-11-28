"""Export Markdown and images and keep title changes synchronized with Obsidian."""

import hashlib
import json
import os
import re
import shutil
import tempfile
import time
import threading
import unicodedata
from pathlib import Path
from urllib.parse import quote, unquote
from .media import Cancelled
from .store import analysis_datetime
from .taxonomy import tidy_taxonomy
from .titles import format_note_title


def classification_lines(result):
    labels = tidy_taxonomy(dict(result))
    lines = []
    for key, title in (
        ("macro_topic", "Macroargomento"),
        ("topics", "Argomenti"),
        ("micro_topics", "Microargomenti"),
    ):
        value = labels[key]
        if value:
            lines += [
                "**"
                + title
                + ":** "
                + plain(value if isinstance(value, str) else ", ".join(value)),
                "",
            ]
    return lines


def slug(value):
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    value = re.sub(r"[^a-z0-9_-]+", "-", value).strip("-_")
    return value[:70] or "senza-nome"


def safe_text(value):
    return (
        str(value)
        .replace("\r", " ")
        .replace("\n", " ")
        .replace("[[", "［［")
        .replace("]]", "］］")
        .replace("|", "&#124;")
    )


def plain(value):
    text = safe_text(value).replace("\\", "\\\\").replace("<", "&lt;").replace(">", "&gt;")
    for character in ("[", "]", "*", "_", "`", "!"):
        text = text.replace(character, "\\" + character)
    return text


def section_lines(result):
    lines = ["## Riassunto", ""]
    lines += [plain(claim["text"]) + "\n" for claim in result.get("summary", [])]
    if result.get("points"):
        lines += (
            ["## Punti importanti", ""] + ["- " + plain(c["text"]) for c in result["points"]] + [""]
        )
    for block in result.get("lists", []):
        lines += ["## " + plain(block["title"]), ""]
        lines += [
            (f"{i}. " if block.get("kind") == "steps" else "- ")
            + plain(re.sub(r"^\s*\d+[.)]\s+", "", c["text"]))
            for i, c in enumerate(block["items"], 1)
        ] + [""]
    if result.get("description_points"):
        lines += [
            "## Dalla descrizione del contenuto",
            "",
            "Informazioni ricavate dal testo del post, distinte dal parlato e dalle immagini.",
            "",
        ]
        lines += ["- " + plain(c["text"]) for c in result["description_points"]] + [""]
    if result.get("warnings"):
        lines += ["## Avvisi dell’analisi", ""] + ["- " + plain(w) for w in result["warnings"]] + [""]
    return lines


def local_markdown(item):
    result = item["result"]
    lines = [
        "# " + plain(note_title(item)),
        "",
        *classification_lines(result),
        f"Creator: {plain(item['creator']) or 'Non indicato'}",
    ]
    if item["source_url"]:
        lines += ["Fonte: " + item["source_url"]]
    if item.get("analyzed_at"):
        lines += ["Analizzato il " + analysis_datetime(item["analyzed_at"])]
    if result.get("processing_seconds") is not None:
        lines += [f"Tempo di analisi: {round(result['processing_seconds'], 1)} secondi"]
    lines += ["", *section_lines(result)]
    if result.get("frames"):
        lines += ["## Immagini del contenuto", ""]
        for frame in result["frames"]:
            lines += [
                f"![{plain(frame.get('caption', 'Fotogramma'))}]({frame['file']})",
                f"{frame['timestamp']} · {plain(frame.get('caption', ''))}",
                "",
            ]
    return "\n".join(lines)


def atomic_write(path, text):
    path = Path(path)
    if path.is_symlink():
        raise ValueError("La destinazione non può essere un collegamento simbolico.")
    descriptor, name = tempfile.mkstemp(
        prefix="." + path.name + ".", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as output:
            output.write(text)
            output.flush()
            os.fsync(output.fileno())
        for delay in (0.01, 0.02, 0.04, 0.08, 0.16, 0):
            if path.is_symlink():
                raise ValueError("La destinazione è cambiata durante il salvataggio.")
            try:
                os.replace(name, path)
                break
            except PermissionError as error:
                # Windows can temporarily deny replacement when a file is in use.
                if not delay or getattr(error, "winerror", None) not in (5, 32, 33):
                    raise
                time.sleep(delay)
    finally:
        Path(name).unlink(missing_ok=True)


def note_title(item):
    return item.get("manual_title") or format_note_title(item["result"]["title"])


def note_filename(title, *, manual=False):
    """A readable Obsidian filename, with no path or link syntax in the name."""
    title = title if manual else format_note_title(title)
    name = re.sub(r'[\x00-\x1f/\\:*?"<>|#\[\]^]', " ", str(title))
    name = re.sub(r"\s+", " ", name).strip(" .")
    name = name.encode("utf-8")[:220].decode("utf-8", errors="ignore").strip(" .")
    if re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|(?:COM|LPT)[1-9¹²³])", name.split(".")[0].rstrip()):
        name = "Appunto " + name
    return name or "Appunto video"


def note_path(item, notes):
    marker = "<!-- breviarium:" + item["id"] + " -->"
    owned = [
        p
        for p in notes.glob("*.md")
        if not p.is_symlink()
        and p.resolve().parent == notes.resolve()
        and marker in p.read_text(encoding="utf-8")
    ]
    if len(owned) > 1:
        raise ValueError(
            "Esistono più esportazioni dello stesso video. Conservale prima di esportare di nuovo."
        )
    existing = owned[0] if owned else None
    # Preserve a readable existing name, even if the analysis title changes.
    if existing and existing.stem != item["id"]:
        return existing, existing
    name = note_filename(note_title(item), manual=bool(item.get("manual_title")))
    used = {p.name.casefold() for p in notes.iterdir()}
    vault = notes.parent.parent
    folder = notes.parent.name
    # A basename unique in the vault also keeps short wikilinks unambiguous.
    for p in vault.rglob("*.md"):
        parts = p.relative_to(vault).parts
        if any(x.startswith(".") for x in parts) or parts[:2] in (
            (folder, "Creator"),
            (folder, "Argomenti"),
        ):
            continue
        used.add(p.name.casefold())
    candidate = notes / (name + ".md")
    index = 2
    while candidate.name.casefold() in used:
        candidate = notes / (name + f" ({index}).md")
        index += 1
    return candidate, existing


def registry_path(data_root, note):
    return Path(data_root) / "exports" / (hashlib.sha256(str(note).encode()).hexdigest() + ".json")


THEMATIC_HEADING = "## Collegamenti tematici"
THEMATIC_BLOCK = re.compile(
    rf"^{THEMATIC_HEADING}\n(?P<links>.*?)(?=^## |^---$|\Z)", re.M | re.S
)
THEMATIC_LINE = re.compile(r"^- \[\[([^|#\[\]\r\n]+)(?:\|[^\]\r\n]+)?\]\](?: — .+)?$")
EXPORT_LOCK = threading.Lock()
WIKI_TARGET = re.compile(r"(?<=\[\[)[^|#\[\]\r\n]+(?=[|#\]])")
MARKDOWN_TARGET = re.compile(
    r"(?<=\]\()(?P<open><)?(?P<path>[^<>\s)#]+\.md)(?=[#)>\s])", re.I
)
MARKDOWN_CODE = re.compile(r"(^[ \t]*\x60{3,}.*?^[ \t]*\x60{3,}[^\n]*|"
                           r"^[ \t]*~{3,}.*?^[ \t]*~{3,}[^\n]*|\x60+[^\r\n]*?\x60+)",
                           re.M | re.S)


def path_key(value):
    return unicodedata.normalize("NFC", str(value)).casefold()


def retitle_markdown(body, marker, title):
    metadata = re.match(r"\A---\r?\n(.*?)^---(?=\r?$)", body, re.S | re.M)
    if metadata:
        field = "title: " + json.dumps(title, ensure_ascii=False)
        fields, changed = re.subn(
            r"^title:[^\r\n]*(?:\r?\n[ \t]+[^\r\n]+)*", lambda _: field, metadata[1],
            count=1, flags=re.M,
        )
        if not changed:
            fields += field + ("\r\n" if "\r\n" in body else "\n")
        body = body[:metadata.start(1)] + fields + body[metadata.end(1):]
    start = body.index(marker) + len(marker)
    heading = "# " + plain(title)
    tail, changed = re.subn(r"^# [^\r\n]+", lambda _: heading, body[start:], count=1, flags=re.M)
    newline = "\r\n" if "\r\n" in body else "\n"
    return body[:start] + (tail if changed else newline * 2 + heading + body[start:])


def retitle_links(body, referring, old, new, vault, unique_stem):
    old_relative = old.relative_to(vault).with_suffix("").as_posix()
    new_relative = new.relative_to(vault).with_suffix("").as_posix()

    def wiki(match):
        value = match[0]
        plain_target = value.removesuffix(".md")
        if unique_stem and path_key(plain_target) == path_key(old.stem):
            name = new.stem
        elif path_key(plain_target.lstrip("/")) == path_key(old_relative):
            name = ("/" if plain_target.startswith("/") else "") + new_relative
        else:
            return value
        return name + (".md" if value.endswith(".md") else "")

    def markdown(match):
        encoded = match["path"]
        if re.match(r"^[a-z][a-z0-9+.-]*:", encoded, re.I) or encoded.startswith("//"):
            return match[0]
        decoded = unquote(encoded)
        if "\x00" in decoded:
            return match[0]
        relative_origin = vault if decoded.startswith("/") else referring.parent
        if path_key((relative_origin / decoded.lstrip("/")).resolve()) != path_key(old):
            return match[0]
        path = Path(os.path.relpath(new, relative_origin)).as_posix()
        return (match["open"] or "") + ("/" if decoded.startswith("/") else "") + quote(path)

    chunks = MARKDOWN_CODE.split(body)
    return "".join(
        text if i % 2 else MARKDOWN_TARGET.sub(markdown, WIKI_TARGET.sub(wiki, text))
        for i, text in enumerate(chunks)
    )


def rename_exported_note(item, data_root, vault, folder, title):
    """Change the owned export in place, including its filename and incoming links."""
    if not vault:
        if item.get("obsidian_path"):
            raise ValueError("Configura il vault di Obsidian per aggiornare la nota esportata.")
        return None
    vault = Path(vault).expanduser().resolve()
    if not vault.is_dir():
        if item.get("obsidian_path"):
            raise ValueError("La cartella scelta per Obsidian non è disponibile.")
        return None
    with EXPORT_LOCK:
        marker = f'<!-- breviarium:{item["id"]} -->'
        notes = [
            p for p in vault.rglob("*.md")
            if p.resolve() == p and not any(x.startswith(".") for x in p.relative_to(vault).parts)
        ]
        preferred = vault / folder / "Video"
        recorded = item.get("obsidian_path")
        recorded = Path(recorded) if recorded else None
        candidates = [p for p in notes if p == recorded or p.parent == preferred]
        owned = [p for p in candidates if marker in p.read_text(encoding="utf-8", errors="replace")]
        if not owned:
            owned = [
                p for p in notes if p not in candidates
                and marker in p.read_text(encoding="utf-8", errors="replace")
            ]
        if not owned and not recorded:
            return None
        if len(owned) != 1:
            raise ValueError("Impossibile identificare un’unica nota esportata nel vault.")
        old = owned[0]
        used = {path_key(p.name) for p in notes if p != old}
        name = note_filename(title, manual=True)
        new = old.with_name(name + ".md")
        index = 2
        while path_key(new.name) in used or (
            (new.exists() or new.is_symlink()) and (new.is_symlink() or not old.samefile(new))
        ):
            new = old.with_name(name + f" ({index}).md")
            index += 1

        changes = {}
        for path in notes if new != old else [old]:
            try:
                body = path.read_bytes().decode("utf-8")
            except UnicodeDecodeError:
                if path == old:
                    raise
                continue
            after = retitle_markdown(body, marker, title) if path == old else body
            if new != old:
                after = retitle_links(after, path, old, new, vault, path_key(old.name) not in used)
            if after == body and (path != old or old == new):
                continue
            changes[path] = (body, after)
            registry = registry_path(data_root, path)
            if registry.is_symlink():
                raise ValueError("Il registro delle esportazioni non è valido.")
            if registry.is_file():
                previous = registry.read_text(encoding="utf-8")
                record = json.loads(previous)
                if record.get("path", str(path)) != str(path):
                    continue
                if matches_registered_checksum(body.encode("utf-8"), record.get("sha256")):
                    record["sha256"] = hashlib.sha256(after.encode("utf-8")).hexdigest()
                # Keep the old checksum for edited notes, so a future export protects their text.
                destination = registry_path(data_root, new) if path == old else registry
                record["path"] = str(new if path == old else path)
                if path == old:
                    record["item_id"] = item["id"]
                changes[destination] = (
                    destination.read_text(encoding="utf-8") if destination.is_file() else None,
                    json.dumps(record),
                )
        written = []
        moved = False
        try:
            for path, (before, after) in changes.items():
                current = path.read_bytes().decode("utf-8", errors="surrogateescape") if path.is_file() else None
                if path.is_symlink() or current != before:
                    raise ValueError("Una nota è cambiata durante il salvataggio. Riprova.")
                atomic_write(path, after)
                written.append(path)
            if new != old:
                if new.is_symlink() or (new.exists() and not new.samefile(old)):
                    raise ValueError("Esiste già una nota con questo nome. Riprova.")
                old.rename(new)
                moved = True
                registry_path(data_root, old).unlink(missing_ok=True)
        except Exception:
            if moved:
                new.rename(old)
            for path in reversed(written):
                before = changes[path][0]
                if before is None:
                    path.unlink(missing_ok=True)
                else:
                    atomic_write(path, before)
            raise
        return str(new)


def thematic_links(markdown):
    section = THEMATIC_BLOCK.search(markdown)
    if not section:
        return {}
    return {
        match[1]: line
        for line in section["links"].splitlines()
        if (match := THEMATIC_LINE.fullmatch(line))
    }


def target_note(vault, root, target):
    if not isinstance(target, str) or not target or any(c in target for c in "[]|#^\n\r"):
        return None
    relative = Path(target + ".md")
    if relative.is_absolute() or any(part.startswith(".") for part in relative.parts):
        return None
    candidate = vault / relative
    if candidate.resolve() != candidate or not candidate.is_file():
        return None
    if candidate.is_relative_to(root) and candidate.relative_to(root).parts[0] in (
        "Creator", "Argomenti"
    ):
        return None
    return candidate


def matches_registered_checksum(content, checksum):
    if hashlib.sha256(content).hexdigest() == checksum:
        return True
    # Older Windows exports wrote CRLF while recording the digest of the LF text.
    return b"\r\n" in content and hashlib.sha256(
        content.replace(b"\r\n", b"\n")
    ).hexdigest() == checksum


def write_registered(note, registry, body, item_id, previous):
    atomic_write(note, body)
    try:
        atomic_write(
            registry,
            json.dumps({
                "sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
                "item_id": item_id,
                "path": str(note),
            }),
        )
    except Exception:
        # Restore the prior export if the registry write fails.
        if note.is_file() and note.read_bytes() == body.encode("utf-8"):
            if previous is None:
                note.unlink()
            else:
                atomic_write(note, previous)
        raise


def refresh_analysis_properties(item, data_root, vault):
    """Update the exported properties while preserving the note body and edit detection."""
    if not item.get("result") or not item.get("analyzed_at") or not item.get("obsidian_path"):
        return
    note = Path(item["obsidian_path"])
    if (
        not note.is_absolute() or not note.is_relative_to(vault)
        or note.resolve() != note or note.suffix != ".md" or not note.is_file()
        or any(part.startswith(".") for part in note.relative_to(vault).parts)
    ):
        return
    marker = f'<!-- breviarium:{item["id"]} -->'
    with EXPORT_LOCK:
        original = note.read_bytes()
        body = original.decode("utf-8")
        front = re.match(r"\A---(\r?\n)(.*?)(?=^---\r?$)", body, re.S | re.M)
        if not front or marker not in body[front.end():].splitlines():
            return
        newline, fields = front.groups()
        properties = {
            "data_analisi": item["analyzed_at"],
            "stato": "completato" if item["result"].get("warnings") else "pronto",
        }
        for key, value in properties.items():
            field = f"{key}: {json.dumps(value, ensure_ascii=False)}"
            fields, found = re.subn(
                rf"^{key}:[^\r\n]*(?:\r?\n[ \t]+[^\r\n]+)*",
                lambda _: field,
                fields,
                count=1,
                flags=re.M,
            )
            if not found:
                fields += field + newline
        revised = body[:front.start(2)] + fields + body[front.end(2):]
        if revised == body:
            return
        registry = registry_path(data_root, note)
        record = {}
        if registry.is_file() and not registry.is_symlink():
            saved = json.loads(registry.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                record = saved
        if note.resolve() != note or note.read_bytes() != original:
            raise ValueError("La nota è cambiata durante l’aggiornamento delle proprietà.")
        if (
            record.get("path") == str(note)
            and record.get("item_id") == item["id"]
            and matches_registered_checksum(original, record.get("sha256"))
        ):
            write_registered(note, registry, revised, item["id"], body)
        else:
            atomic_write(note, revised)


def add_reciprocal_link(vault, root, data_root, target, note, reason):
    if target.parent != root / "Video":
        return
    registry = registry_path(data_root, target)
    try:
        if not registry.is_file() or registry.is_symlink():
            return
        record = json.loads(registry.read_text())
        item_id = record.get("item_id")
        if not isinstance(item_id, str) or not item_id or record.get("path") != str(target):
            return
        original = target.read_bytes()
        if not matches_registered_checksum(original, record.get("sha256")):
            return
        original_body = original.decode("utf-8")
        body = original_body.replace("\r\n", "\n")
        if f"<!-- breviarium:{item_id} -->" not in body:
            return
        relative = note.relative_to(vault).with_suffix("").as_posix()
        if relative in thematic_links(body):
            return
        line = f"- [[{relative}]] — {reason}"
        existing = THEMATIC_BLOCK.search(body)
        if existing:
            position = existing.end()
        else:
            footer = re.search(r"^## Immagini del contenuto$|^---\nSintesi del contenuto", body, re.M)
            if not footer:
                return
            position = footer.start()
            line = THEMATIC_HEADING + "\n\n" + line
        spacing = "\n" if existing else "\n\n"
        revised = body[:position].rstrip() + spacing + line + "\n\n" + body[position:]
        if target.read_bytes() == original:
            write_registered(target, registry, revised, item_id, original_body)
    except (ValueError, OSError, AttributeError):
        # The forward link is visible as a backlink in Obsidian even if the target is unavailable.
        return


def export_linked(model, item, data_root, vault, folder="breviarium", cancel=None, *, store=None):
    from .links import related_notes

    related = related_notes(model, item, vault, folder, cancel)
    if cancel is not None and cancel.is_set():
        raise Cancelled()
    if store is None:
        return export(item, data_root, vault, folder, related=related)
    with store.lock:
        item = store.get(item["id"])
        if item.get("deleted_at") or not item.get("result") or (cancel and cancel.is_set()):
            raise Cancelled()
        path = export(item, data_root, vault, folder, related=related)
        store.update(item["id"], obsidian_path=path)
        return path


def export(item, data_root, vault, folder="breviarium", *, related=None):
    with EXPORT_LOCK:
        return _export(item, data_root, vault, folder, related)


def _export(item, data_root, vault, folder, related):
    vault = Path(vault).expanduser().resolve()
    if not vault.is_dir():
        raise ValueError("La cartella scelta per Obsidian non esiste.")
    if not re.fullmatch(r"[A-Za-z0-9 _-]{1,60}", folder):
        raise ValueError(
            "Il nome della cartella deve contenere solo lettere, numeri, spazi o trattini."
        )
    root = vault / folder
    root.mkdir(exist_ok=True)
    if root.resolve().parent != vault:
        raise ValueError(
            "La cartella di esportazione non può essere un collegamento a un’altra posizione."
        )
    notes, assets = (root / name for name in ("Video", "Immagini"))
    for directory in (notes, assets):
        directory.mkdir(exist_ok=True)
        if directory.resolve().parent != root.resolve():
            raise ValueError("Una cartella di destinazione non è valida.")
    result = item["result"]
    note, previous = note_path(item, notes)
    marker = "<!-- breviarium:" + item["id"] + " -->"
    if previous and marker not in previous.read_text(encoding="utf-8"):
        raise ValueError("Esiste già una nota personale con questo nome. Non è stata sovrascritta.")
    export_registry = Path(data_root) / "exports"
    export_registry.mkdir(exist_ok=True)
    registry = registry_path(data_root, note)
    previous_body = None
    if previous:
        prior_registry = registry_path(data_root, previous)
        expected = (
            json.loads(prior_registry.read_text()).get("sha256")
            if prior_registry.exists()
            else None
        )
        previous_bytes = previous.read_bytes()
        previous_body = previous_bytes.decode("utf-8")
        actual = hashlib.sha256(previous_bytes).hexdigest()
        if not matches_registered_checksum(previous_bytes, expected):
            raise ValueError(
                "La nota è stata modificata in Obsidian: le modifiche sono conservate. Sposta la nota modificata prima di esportare una nuova versione."
            )
        if previous != note:
            # A normal Obsidian rename updates backlinks. Do not leave broken
            # personal links when upgrading an old ID-based export outside it.
            targets = {previous.stem, previous.relative_to(vault).with_suffix("").as_posix()}
            for candidate in vault.rglob("*.md"):
                if candidate == previous or any(
                    p.startswith(".") for p in candidate.relative_to(vault).parts
                ):
                    continue
                links = re.findall(
                    r"\[\[([^\]|#\n]+)", candidate.read_text(encoding="utf-8", errors="replace")
                )
                if any(link.removesuffix(".md") in targets for link in links):
                    raise ValueError(
                        "Questa vecchia nota ha collegamenti in entrata. Rinominala prima in Obsidian per conservare quei collegamenti."
                    )
    creator = item["creator"]
    creator_slug = slug(creator.lstrip("@")) if creator else None
    labels = tidy_taxonomy(dict(result))
    topics = labels["topics"]
    micros = labels["micro_topics"]
    macro = labels["macro_topic"]
    source_tag = "fonte/instagram" if item.get("platform") == "instagram" else "fonte/video"
    tags = ["breviarium", source_tag] + (["creator/" + creator_slug] if creator else [])
    tags += ["argomento/" + slug(topic) for topic in topics]
    if macro:
        tags += ["macroargomento/" + slug(macro)]
    tags += ["microargomento/" + slug(topic) for topic in micros]
    metadata = {
        "macroargomento": macro or None,
        "argomenti": topics,
        "microargomenti": micros,
        "breviarium_id": item["id"],
        "title": note_title(item),
        "creator": creator or None,
        "fonte": item["source_url"] or None,
        "descrizione_utilizzata": bool(result.get("description_used")),
        "data_analisi": item.get("analyzed_at"),
        "tempo_analisi_secondi": result.get("processing_seconds"),
        "modalita": result.get("analysis_mode"),
        "stato": "completato" if result.get("warnings") else "pronto",
        "tags": tags,
    }
    lines = ["---"]
    for key, value in metadata.items():
        if isinstance(value, list) and value:
            lines += [key + ":"] + ["  - " + json.dumps(v, ensure_ascii=False) for v in value]
        else:
            lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
    lines += ["---", marker, "", "# " + plain(note_title(item)), ""]
    lines += classification_lines(result)
    if creator:
        lines += ["Creator: " + plain(creator), ""]
    if item.get("analyzed_at"):
        lines += ["Analizzato il " + analysis_datetime(item["analyzed_at"]), ""]
    lines += section_lines(result)
    # Re-export keeps checked relationships, including manually curated archive links.
    candidates = {}
    for target, line in thematic_links(previous_body or "").items():
        candidate = target_note(vault, root, target)
        if candidate and candidate not in (note, previous):
            candidates[target] = line
    backlinks = {}
    new_links = related.items() if isinstance(related, dict) else (
        (target, "") for target in (related or ())
    )
    for target, reason in new_links:
        candidate = target_note(vault, root, target)
        if candidate and candidate not in (note, previous):
            line = f"- [[{target}]]"
            if reason:
                clean_reason = plain(reason)
                line += " — " + clean_reason
                backlinks[candidate] = clean_reason
            candidates.setdefault(target, line)
    if related is None:
        # Retain exact-title matching for the low-level exporter used by older callers.
        wanted = {slug(t) for t in [macro, *topics, *micros] if t}
        for candidate in vault.rglob("*.md"):
            if root in candidate.parents or slug(candidate.stem) not in wanted:
                continue
            target = candidate.relative_to(vault).with_suffix("").as_posix()
            if target_note(vault, root, target):
                candidates.setdefault(target, f"- [[{target}]]")
            if len(candidates) >= 12:
                break
    if candidates:
        lines += [THEMATIC_HEADING, "", *candidates.values(), ""]
    if result.get("frames"):
        lines += ["## Immagini del contenuto", ""]
        target_assets = assets / item["id"] / str(item["attempt"])
        target_assets.mkdir(parents=True, exist_ok=True)
        if not target_assets.resolve().is_relative_to(assets.resolve()):
            raise ValueError("La cartella delle immagini non è valida.")
        for frame in result["frames"]:
            source = (Path(data_root) / frame["file"]).resolve()
            if (
                not source.is_relative_to((Path(data_root) / "results").resolve())
                or not source.is_file()
                or source.suffix.lower() != ".jpg"
            ):
                continue
            target = target_assets / source.name
            if target.is_symlink():
                raise ValueError("La destinazione di un’immagine non è valida.")
            if (
                not target.exists()
                or hashlib.sha256(target.read_bytes()).digest()
                != hashlib.sha256(source.read_bytes()).digest()
            ):
                shutil.copy2(source, target)
            relative = target.relative_to(vault).as_posix()
            lines += [
                f"![[{relative}]]",
                f"{frame['timestamp']} · {plain(frame.get('caption', ''))}",
                "",
            ]
    lines += [
        "---",
        "Sintesi del contenuto e della sua descrizione, quando disponibile. Nessuna ricerca esterna.",
        "",
    ]
    archive = None
    if previous and previous != note:
        archive = vault / ".trash" / "breviarium" / item["id"]
        if not archive.resolve().is_relative_to(vault):
            raise ValueError("La cartella di recupero non è valida.")
        archive.mkdir(parents=True, exist_ok=True)
        if hashlib.sha256(previous.read_bytes()).hexdigest() != actual:
            raise ValueError(
                "La nota è cambiata durante l’esportazione. Le modifiche sono state conservate: riprova."
            )
    if previous and hashlib.sha256(previous.read_bytes()).hexdigest() != actual:
        raise ValueError("La nota è cambiata durante l’esportazione. Riprova.")
    write_registered(
        note, registry, "\n".join(lines), item["id"], previous_body if previous == note else None
    )
    for candidate, reason in backlinks.items():
        add_reciprocal_link(vault, root, data_root, candidate, note, reason)
    if archive:
        # Keep the old export recoverable and invisible to the graph.
        backup = archive / previous.name
        index = 2
        while backup.exists():
            backup = archive / (previous.stem + f" ({index}).md")
            index += 1
        shutil.move(str(previous), str(backup))
    return str(note)
