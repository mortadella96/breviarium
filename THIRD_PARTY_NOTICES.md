# Third-party components

Breviarium's repository contains application code, build scripts and dependency
manifests. It does not redistribute model weights, downloaded executables,
third-party source archives, personal videos, or Obsidian vaults.

Components are downloaded from their original publishers by the installer.
Their licenses and model cards remain authoritative for use and redistribution.

| Component | Purpose | Upstream |
| --- | --- | --- |
| yt-dlp | TikTok metadata and video retrieval | https://github.com/yt-dlp/yt-dlp |
| gallery-dl | Instagram post metadata, photos and ordered carousel retrieval; GPL-2.0 invoked as a separate program | https://github.com/mikf/gallery-dl |
| FFmpeg / imageio-ffmpeg | Video and audio conversion | https://ffmpeg.org/legal.html |
| whisper.cpp | Additional speech recognition | https://github.com/ggml-org/whisper.cpp |
| llama.cpp | Compatibility engine | https://github.com/ggml-org/llama.cpp |
| MLX VLM / MLX Audio / MLX Embeddings | Apple Silicon inference | https://github.com/Blaizzy/mlx-vlm |
| Qwen models | Speech, vision, synthesis and retrieval | https://huggingface.co/Qwen |
| PaddleOCR-VL | Document text recognition | https://huggingface.co/PaddlePaddle |
| audio-separator / BS-RoFormer | Music attenuation | https://github.com/nomadkaraoke/python-audio-separator |
| PySceneDetect / OpenCV | Scene and image selection | https://github.com/Breakthrough/PySceneDetect |
| Apple Vision / AppKit / WebKit | Native OCR and macOS UI | Apple's SDK terms |

Model snapshots are pinned by their saved revision manifests at installation.
Safetensors and available publisher SHA-256 checksums are verified. A private
repository is not a license to redistribute third-party weights or binaries.
