"""Select the images that help explain the finished note."""

import re
from collections import defaultdict


def words(text):
    return set(re.findall(r"[^\W_]+", text.casefold()))


def select_gallery(frames, result, *, limit=8):
    """Prefer sharp, complementary visual sources for claims that actually survived review."""
    references = defaultdict(set)
    claims = (
        result.get("summary", [])
        + result.get("points", [])
        + [claim for group in result.get("lists", []) for claim in group["items"]]
    )
    for index, claim in enumerate(claims):
        for source in claim.get("sources", ()):
            references[source].add(index)

    useful = []
    for frame in frames:
        cited = references.get(frame["source_id"], set())
        still = frame.get("media_kind") == "image"
        literal = words(frame.get("text", ""))
        has_text = len(literal) >= 3 and (
            frame.get("confidence", 0) >= 0.5 or frame.get("specialized_text")
        )
        visible = frame.get("kind") in ("slide", "photo") and bool(frame.get("caption"))
        # Subtitles on their own normally repeat speech. Preserve visual evidence from the same
        # frame when it is actually a diagram, slide or photograph.
        relevant = still or (
            bool(cited) and (visible or (has_text and not frame.get("caption_overlay")))
        )
        if relevant:
            useful.append((frame, cited, literal))

    selected = []
    covered = set()
    while useful and len(selected) < limit:

        def ranking(candidate):
            frame, cited, literal = candidate
            new_refs = cited - covered
            novel_photo = frame.get("media_kind") == "image"
            return (
                len(new_refs),
                novel_photo,
                frame.get("kind") in ("slide", "photo"),
                min(len(literal), 18),
                frame.get("confidence", 0),
                frame.get("sharpness", 0),
            )

        best = max(useful, key=ranking)
        useful.remove(best)
        frame, cited, literal = best
        if not (cited - covered) and frame.get("media_kind") != "image":
            break
        if literal and any(
            old["scene"] == frame["scene"] and old_words == literal and refs == cited
            for old, old_words, refs in selected
        ):
            continue
        selected.append((frame, literal, cited))
        covered.update(cited)

    # Videos made of slides can be useful even if the app grounded its wording in the spoken
    # track. Keep a couple of distinctive slides if their text matches the verified topic.
    if not selected and claims:
        subject = set()
        for label in [result["title"], *result.get("topics", [])]:
            subject.update(word for word in words(label) if len(word) >= 4)
        slides = [
            f
            for f in frames
            if f.get("kind") in ("slide", "text")
            and not f.get("caption_overlay")
            and f.get("confidence", 0) >= 0.65
            and len(words(f.get("text", "")) & subject) >= min(2, len(subject))
            and subject
        ]
        for frame in sorted(slides, key=lambda f: f.get("confidence", 0), reverse=True):
            literal = words(frame.get("text", ""))
            if not any(
                (frame["scene"] == old["scene"] or literal == old_words)
                for old, old_words, _ in selected
            ):
                selected.append((frame, literal, set()))
            if len(selected) >= min(limit, 2):
                break

    return sorted((frame for frame, _, _ in selected), key=lambda f: f["seconds"])
