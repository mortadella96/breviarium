"""Normalize a still image in its own bounded decoder process; honor EXIF orientation."""

import sys
import warnings
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 40_000_000
warnings.simplefilter("error", Image.DecompressionBombWarning)
with Image.open(sys.argv[1]) as source:
    if source.width * source.height > 40_000_000:
        raise ValueError("Immagine troppo grande")
    image = ImageOps.exif_transpose(source).convert("RGB")
    image.thumbnail((2560, 2560))
    image.save(sys.argv[2], quality=95)
