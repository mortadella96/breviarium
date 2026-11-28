"""Read frame text with a locally installed Tesseract executable."""

import csv
import io
import json
import subprocess
import sys
from itertools import groupby

from PIL import Image


def read_frame(tool, languages, filename):
    with Image.open(filename) as image:
        width, height = image.size
        pixels = image.convert("L").resize((9, 8)).tobytes()
    fingerprint = 0
    for y in range(8):
        for x in range(8):
            offset = y * 9 + x
            fingerprint = (fingerprint << 1) | (pixels[offset] > pixels[offset + 1])
    output = subprocess.check_output(
        [tool, filename, "stdout", "-l", languages, "--psm", "11", "tsv"],
        stderr=subprocess.DEVNULL,
        timeout=12,
    )
    words = [
        row for row in csv.DictReader(io.StringIO(output.decode("utf-8")), delimiter="\t")
        if row["level"] == "5" and row["text"].strip()
    ]

    def line_id(row):
        return row["block_num"], row["par_num"], row["line_num"]

    text = "\n".join(" ".join(word["text"].strip() for word in line)
                     for _, line in groupby(words, key=line_id))
    boxes = []
    for row in words:
        x, y, w, h = (int(row[key]) for key in ("left", "top", "width", "height"))
        boxes.append([x / width, (height - y - h) / height, w / width, h / height])
    confidence = sum(float(row["conf"]) for row in words) / (100 * len(words)) if words else 1.0
    return {"file": filename, "text": text, "hash": str(fingerprint),
            "confidence": confidence, "boxes": boxes}


def main():
    tool, *files = sys.argv[1:]
    available = subprocess.check_output([tool, "--list-langs"], timeout=10).decode(
        "utf-8", errors="replace"
    ).splitlines()
    languages = "+".join(language for language in ("ita", "eng") if language in available)
    if not languages:
        raise SystemExit("Installa i dati di lingua inglese o italiana per Tesseract.")
    print(json.dumps([read_frame(tool, languages, filename) for filename in files]))


if __name__ == "__main__":
    main()
