"""Conservative pixel-based deduplication of real video frames; no model inference."""

import difflib
from functools import lru_cache
import json
from pathlib import Path
import re
import sys
import unicodedata
import cv2
import numpy as np


def text_key(text):
    text = unicodedata.normalize("NFKD", str(text).casefold())
    return re.sub(r"[\W_]+", "", text, flags=re.UNICODE)


def features(frame):
    image = cv2.imread(frame["file"])
    if image is None:
        raise ValueError("Fotogramma non leggibile")
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    dct = cv2.dct(small)[:8, :8].ravel()[1:]
    phash = 0
    for bit in dct > np.median(dct):
        phash = (phash << 1) | int(bit)
    return {
        "hash": phash,
        "ratio": image.shape[1] / image.shape[0],
        "thumb": cv2.resize(image, (96, 96), interpolation=cv2.INTER_AREA),
        "text": text_key(frame.get("text", "")),
        "numbers": re.findall(r"\d+(?:[.,]\d+)?", frame.get("text", "")),
        "negations": set(
            re.findall(r"\b(?:no|non|not|never|senza|without)\b", frame.get("text", "").casefold())
        ),
        "file": frame["file"],
        "seconds": frame.get("seconds", 0),
    }


@lru_cache(maxsize=48)
def gray_image(path):
    image = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    return cv2.resize(image, (192, 192), interpolation=cv2.INTER_AREA).astype(np.float32)


def similarity(a, b, nearby=False):
    if abs(a["ratio"] / b["ratio"] - 1) > 0.01 or (a["hash"] ^ b["hash"]).bit_count() > 8:
        return None
    difference = np.abs(a["thumb"].astype(np.float32) - b["thumb"].astype(np.float32))
    mae = float(difference.mean())
    adjacent = nearby and abs(a["seconds"] - b["seconds"]) <= 0.08
    if mae > (10.0 if adjacent else 4.0):
        return None
    # OCR noise may vary, but changed numbers or negations always keep the image.
    if a["numbers"] != b["numbers"] or a["negations"] != b["negations"]:
        return None
    same_text = a["text"] == b["text"]
    if (
        not same_text
        and difflib.SequenceMatcher(None, a["text"], b["text"], autojunk=False).ratio() < 0.94
    ):
        return None
    x = gray_image(a["file"])
    y = gray_image(b["file"])
    blur = lambda v: cv2.GaussianBlur(v, (11, 11), 1.5)
    mx = blur(x)
    my = blur(y)
    vx = blur(x * x) - mx * mx
    vy = blur(y * y) - my * my
    cov = blur(x * y) - mx * my
    ssim = ((2 * mx * my + 6.5025) * (2 * cov + 58.5225)) / (
        (mx * mx + my * my + 6.5025) * (vx + vy + 58.5225)
    )
    score = float(ssim.mean())
    # Local checks keep a changed diagram or a small new label on a flat slide.
    tiles = ssim.reshape(6, 32, 6, 32).mean(axis=(1, 3))
    minimum = float(tiles.min())
    if score >= (0.985 if same_text else 0.995) and minimum >= (0.90 if same_text else 0.97):
        return {"ssim": round(score, 6), "mae": round(mae, 4), "local_min": round(minimum, 6)}
    if adjacent and same_text:
        return adjacent_similarity(a, b)
    return None


def adjacent_similarity(a, b):
    """Scene-boundary sampling may save almost the same view two frames apart."""
    images = []
    for source in (a, b):
        im = cv2.imread(source["file"], cv2.IMREAD_GRAYSCALE)
        scale = 512 / max(im.shape)
        images.append(cv2.resize(im, (round(im.shape[1] * scale), round(im.shape[0] * scale))))
    x, y = images
    if x.shape != y.shape:
        return None
    orb = cv2.ORB_create(nfeatures=1000)
    kx, dx = orb.detectAndCompute(x, None)
    ky, dy = orb.detectAndCompute(y, None)
    if dx is None or dy is None or min(len(dx), len(dy)) < 40:
        return None
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(dx, dy, k=2)
    good = [
        m for pair in pairs if len(pair) == 2 for m, n in [pair] if m.distance < 0.75 * n.distance
    ]
    if len(good) < 60:
        return None
    px = np.float32([kx[m.queryIdx].pt for m in good])
    py = np.float32([ky[m.trainIdx].pt for m in good])
    matrix, inliers = cv2.estimateAffinePartial2D(
        px, py, method=cv2.RANSAC, ransacReprojThreshold=2
    )
    if matrix is None or inliers.mean() < 0.7:
        return None
    height, width = x.shape
    scale = float(np.hypot(matrix[0, 0], matrix[1, 0]))
    if (
        not 0.97 <= scale <= 1.03
        or abs(matrix[0, 1]) > 0.04
        or abs(matrix[0, 2]) > width * 0.04
        or abs(matrix[1, 2]) > height * 0.04
    ):
        return None
    aligned = cv2.warpAffine(x, matrix, (width, height)).astype(np.float32)
    target = y.astype(np.float32)
    mask = cv2.warpAffine(np.ones_like(x), matrix, (width, height))
    mask = cv2.erode(mask, np.ones((13, 13), np.uint8)).astype(bool)
    if mask.mean() < 0.90:
        return None
    blur = lambda value: cv2.GaussianBlur(value, (11, 11), 1.5)
    mx = blur(aligned)
    my = blur(target)
    vx = blur(aligned * aligned) - mx * mx
    vy = blur(target * target) - my * my
    cov = blur(aligned * target) - mx * my
    ssim = ((2 * mx * my + 6.5025) * (2 * cov + 58.5225)) / (
        (mx * mx + my * my + 6.5025) * (vx + vy + 58.5225)
    )
    score = float(ssim[mask].mean())
    mae = float(np.abs(aligned - target)[mask].mean())
    if score < 0.85 or mae > 8:
        return None
    return {"ssim": round(score, 6), "mae": round(mae, 4), "aligned_adjacent": True}


def deduplicate(frames, nearby=False):
    selected = []
    signatures = []
    aliases = {}
    matches = []
    for frame in sorted(frames, key=lambda f: f.get("seconds", 0)):
        signature = features(frame)
        found = None
        for index, old in enumerate(signatures):
            score = similarity(signature, old, nearby=nearby)
            if score is not None:
                found = (index, score)
                break
        if found is None:
            selected.append(frame)
            signatures.append(signature)
            continue
        index, score = found
        old = selected[index]
        # Prefer the clearest original, while keeping its own timestamp intact.
        better = frame.get("confidence", 0) > old.get("confidence", 0) + 0.05 or (
            abs(frame.get("confidence", 0) - old.get("confidence", 0)) <= 0.05
            and frame.get("sharpness", 0) > old.get("sharpness", 0) * 1.2
        )
        kept, removed = (frame, old) if better else (old, frame)
        if better:
            selected[index] = frame
            signatures[index] = signature
        for key, value in list(aliases.items()):
            if value == removed["file"]:
                aliases[key] = kept["file"]
        aliases[removed["file"]] = kept["file"]
        matches.append({"removed": removed["file"], "kept": kept["file"], **score})
    return {
        "frames": sorted(selected, key=lambda f: f.get("seconds", 0)),
        "aliases": aliases,
        "matches": matches,
    }


if __name__ == "__main__":
    path = Path(sys.argv[1])
    result = deduplicate(json.loads(path.read_text()), nearby="--gallery" in sys.argv[2:])
    path.write_text(json.dumps(result, ensure_ascii=False))
