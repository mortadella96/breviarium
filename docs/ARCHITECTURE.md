# Architecture

Breviarium uses a loopback-only Python server, a static web interface, and a
SQLite archive. macOS starts it from a native menu-bar launcher. Windows
starts it from a command file with a local Python environment.

```text
TikTok / Instagram URL ── platform router ── ordered media downloader ──┐
Video file ───────────────────────────────────────────────────────────┤
                                       ▼
                    persistent queue / duplicate check
                                       ▼
             temporary audio + original sampled video frames
                                       ▼
               offline ASR / OCR / selected-scene reading
                                       ▼
             source-grounded summary, useful lists and images
                    + separate post-description additions
                                       ▼
                macro topic → topics → micro topics
                                       ▼
              local archive / single-note Obsidian export
```

## Layout

- `app.py`: server, local access checks and application operations.
- `breviarium/`: store, queue, media processing, models, source grounding,
  description extraction, taxonomy and Obsidian exporter.
- `static/`: HTML, CSS, JavaScript and vector icons; no CDN or remote font.
- `resources/`: native Swift sources, video helpers and isolated model worker.
- `scripts/`: explicit maintenance operations.
- `tests/`: archive, HTTP, security, grounding and export regressions.
- `docs/`: installation, architecture and operating decisions.
- `.github/`: CI and issue template.

Generated `data/`, `runtime/`, `work/` and native app bundles stay outside Git.

## Source boundaries

Audio and images have temporary source IDs and timestamps. Post descriptions
have source ID `d0` with no invented timestamp. Description-only claims cannot
become spoken-video claims. Extraction is followed by source-support checks.
These checks compare claims with input; they do not determine real-world truth.

Topic classification happens after fact extraction. The macro topic is an
organizational abstraction; specific topic names must be grounded in the input.
Existing vault text is used only to find related notes, never to enrich summaries.

## Models and memory

On Windows x64, the base pipeline uses Whisper, llama.cpp and Tesseract on CPU.
Windows stores user data in the current user’s Local AppData directory.

On macOS, the active quality stack is configured by relative paths in
`runtime/quality-paths.json`. Model families run in separate, serialized processes
and are unloaded when switching families. Fast mode avoids the second ASR and
word alignment; deep mode compares recognizers and attenuates music where needed.

The full transcript, OCR text and intermediate model requests are temporary.
Video originals, image assets, derived notes and the creator's post description
are stored locally. Retrying a job preserves its previous result until completion.

## Obsidian

Each video has one readable Markdown note in `breviarium/Video/`, with creator,
three topic levels, summary, lists, optional post additions, and image embeds.
Assets are in `breviarium/Immagini/`. No empty topic or creator hubs are created.
An export registry protects manual edits. Filenames remain stable after export,
and same-title notes receive a numerical suffix.

Automatic and manual exports use the same thematic search. The app ranks
substantive local passages, then asks the local model for a short reason and
a quotation from both notes. It checks the quotations against those passages
before writing links. Tags, image captions, and existing links are excluded
from candidate search. The text read from the vault stays out of analysis.
A reciprocal edit requires the original export marker and registry hash.

## Instagram collections

`platforms.py` validates exact HTTPS platform hosts and post-only paths. Canonical
Instagram shortcodes unify `/p/`, `/reel/` and `/reels/` aliases without changing
case. Share tokens remain URL identities until the canonical post is resolved.
`instagram.py` invokes pinned gallery-dl as a separate process, without user-global
configuration, and receives ordered media metadata. Caption, public username and
shortcode are kept; signed CDN URLs and extraction caches stay temporary.

Media downloads allow only HTTPS `cdninstagram.com` / `fbcdn.net` hosts, recheck
every redirect, stream at most 512 MB per post and reject partial collections.
`collections.py` stores a manifest with per-asset SHA-256, validates containment
and integrity on reuse, and reads each photo/video separately. Photo decode uses
a bounded subprocess with EXIF orientation; original normalized images feed OCR
and the existing local VLM. Identical still images are removed before inference.
Audio recognition and video frame selection reuse the established fast/deep
pipelines. Model families remain serialized on 8 GB Macs.

Internal chronological offsets order mixed evidence only. Persisted photo
sources carry `media_index` without fictitious seconds; video sources use local
times and their carousel position. One summary, timer and Obsidian note represent
the entire post. Login apps use separate bundles and cookie files, filtered to
the corresponding platform domains; no session is supplied to an analysis model.
