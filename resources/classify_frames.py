"""Skip VLM only for flat-background screens whose foreground is entirely OCR text."""

import json
import sys
from pathlib import Path
import cv2
import numpy as np


def text_only(frame):
    if (
        frame.get("confidence", 0) < 0.9
        or len(frame.get("text", "").strip()) < 25
        or not frame.get("boxes")
    ):
        return False
    image = cv2.imread(frame["file"])
    if image is None:
        return False
    image = cv2.resize(image, (256, 256), interpolation=cv2.INTER_AREA)
    quantized = (image // 16).astype(np.int32)
    codes = quantized[:, :, 0] + 16 * quantized[:, :, 1] + 256 * quantized[:, :, 2]
    counts = np.bincount(codes.ravel(), minlength=4096)
    dominant = counts.argmax()
    if counts[dominant] / codes.size < 0.72:
        return False
    background = np.median(image[codes == dominant], axis=0)
    foreground = np.max(np.abs(image.astype(np.float32) - background), axis=2) > 35
    mask = np.zeros((256, 256), dtype=bool)
    for x, y, w, h in frame["boxes"]:
        x0 = max(0, int(x * 256) - 3)
        x1 = min(256, int((x + w) * 256) + 4)
        y0 = max(0, int((1 - y - h) * 256) - 3)
        y1 = min(256, int((1 - y) * 256) + 4)
        mask[y0:y1, x0:x1] = True
    # An object, diagram, photo or substantial shape outside the text keeps VLM enabled.
    return bool(np.count_nonzero(foreground & ~mask) / mask.size < 0.004)


if __name__ == "__main__":
    path = Path(sys.argv[1])
    frames = json.loads(path.read_text())
    for frame in frames:
        frame["text_only"] = text_only(frame)
    path.write_text(json.dumps(frames))
