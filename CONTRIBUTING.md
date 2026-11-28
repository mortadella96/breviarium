# Contributing

Breviarium runs locally on macOS and Windows. Start with [architecture](docs/ARCHITECTURE.md),
[installation](docs/INSTALLATION.md), and [security](SECURITY.md).

- Keep TikTok links and video files available.
- Derive facts only from the supplied video and post description. No fact-checking
  or external research during analysis. Vault text is for finding links only.
- Keep audio/OCR evidence temporary; never log transcripts, cookies or prompts.
- Export one readable note per video; avoid empty creator/topic hub notes.
- Preserve images, video facts and original timers during metadata-only updates.
- Serialize model families on machines with limited memory.
- Add regression tests for security, persistence and irreversible behavior.
- Do not commit data/, runtime/, work/, secrets or model weights.

Run `python3 -m unittest discover -s tests -v` in the prepared base environment.
The native OCR/image tests need macOS and the optional installed components;
CI runs the portable application and security suite without model downloads.
