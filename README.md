# breviarium

Breviarium turns TikTok videos, Instagram reels and posts, and local video files
into searchable notes on your computer. A note can include a summary, key
points, lists and frames from the original. Information from the post
description has its own source references. The analysis covers what the post
contains. External research and fact-checking are outside its scope.

## What it does

- Queues TikTok and Instagram links together and also accepts local video files.
- Detects duplicates and lets you open or reanalyze the existing result.
- Keeps useful images and slides while filtering duplicate frames.
- Separates the video evidence from information in the post description.
- Organizes notes into a broad topic, topics and subtopics.
- Exports one Obsidian note per post or video with the creator, tags, images
  and links to relevant notes already in your vault.
- Updates the description and topics without analyzing the audio and images again.
- Shows elapsed time, progress and notifications. You can pause, retry, remove
  and restore analyses.

Each installation runs its own models and a local web interface on
`127.0.0.1:8765`. Open that address on the computer running Breviarium.
On macOS, the archive lives in the extracted folder's `data/` directory.
On Windows, it lives in `%LOCALAPPDATA%\breviarium\data`. Notes are exported
to the Obsidian vault you select on that computer.

An internet connection is needed to install components and retrieve TikTok or
Instagram media. After setup, local video files can be analyzed offline.
Telegram is optional and uses the bot you configure to receive links and
send updates. Session cookies, videos, analyses and vaults stay outside the
repository.

## Choose your system

| System | Install | Launch |
| --- | --- | --- |
| **macOS · Apple silicon** | [macOS guide](docs/INSTALLATION.md) · `Install components.command` | `breviarium.app` |
| **Windows 11 · x64** | [Windows guide](docs/WINDOWS.md) · `Install components Windows.cmd` | `Launch Breviarium Windows.cmd` |

Choose **Code → Download ZIP** on the repository page, extract the ZIP and follow
your system's guide. Windows offers Quick analysis on the CPU. macOS also offers
Deep analysis and built-in TikTok and Instagram sign-in windows.

## Getting started

1. Paste one or more links or choose video files.
2. Select **Quick** or **Deep** on macOS and add the videos to the queue.
   Windows uses Quick analysis.
3. Open a note in **Archive**. You can edit its title, creator or description.
4. Choose an Obsidian vault and select **Export to Obsidian**, or enable
   automatic export.

The **Analysis queue** shows the current phase, estimated progress and how many
frames, scenes or other work units have been reached when a count is available.
The estimate uses recent local timings from the same analysis mode when available.
It can advance slowly between engine updates, then waits for the next confirmed
step. Analysis reaches 100% after the result is saved.

Add videos from **New analysis** or directly from **Queue**. Waiting videos show
their position in Queue, Archive and the analysis detail. Choose **Move to top**
to run a video next, or **Remove** to move a waiting video to Trash. Choose
**Undo** or **Restore** to put it back at the end of the queue.

**Archive** displays text cards. Open a note to see its captured frames and
source references.

Use **Pause** in Archive or Queue to pause a running analysis. Its paused state
survives a restart. **Resume** queues a new attempt using available downloaded
media. Open the note to select **Reanalyze**. The previous result remains
available until the replacement is saved. If the note has a source URL, select
**Open original video** to open the original post.

Notes are generated in Italian. The interface uses English. When you open a
note, the app shows the date and time of the last successful analysis, including
seconds. **Ready** means the result has no warnings. **Completed** means the
note is available and its warnings can be reviewed. On launch, Breviarium
updates the timestamp and status of linked Obsidian notes while preserving their
body.

For TikTok or Instagram posts that require an account, sign in through the
dedicated macOS window or import a session file on Windows. The session stays
on your computer. You can also upload a local file. If retrieval fails, check
whether the post opens with the same session and use **Use a file for this
video** if you have a copy. For failures after download, **Retry** can reuse
the saved media. The note shows the phase where the analysis stopped.

### Instagram and TikTok carousels

Paste reels and posts in **TikTok or Instagram links** alongside TikTok links.
Photos, carousels and mixed posts are analyzed in their original order and
produce one note. References use image numbers for photos and clip-local
timestamps for videos. Breviarium reads the post description separately and
filters exact photo duplicates before running the models. Short TikTok links
can also lead to photo carousels.

On macOS, choose **Settings → Sign in to Instagram**, then **Use this session**.
On Windows, choose **Import session file**. TikTok and Instagram sessions are
kept separately and can be removed independently. Breviarium reads individual
posts. Feeds, profiles, stories and saved items are outside this workflow. If
an account restriction, platform check or rate limit prevents access, the app
shows an error and keeps any previous analysis.

### Title, images and analysis modes

Breviarium chooses a short title from the checked note, using natural Italian
capitalization while preserving names and acronyms such as GitHub and API.
It keeps up to eight useful images showing different points in the note.
On-screen text can still be used as evidence when its frame is left out of the
gallery.

- **Quick** uses one speech recognizer, reads on-screen text and examines
  representative scenes. It works well for clear speech and readable slides.
- **Deep** compares two speech passes, reduces music where the passes disagree,
  aligns words to the video and examines text, tables and frames in more detail.
  It can recover difficult passages and discard evidence that remains uncertain.

Both modes compare speech with on-screen text and scenes to identify background
lyrics and unrelated speech. They check the summary, points and lists against
the supplied evidence. Runtime depends on audio quality, scene count, information
density and video length. The limit is 512 MB and 15 minutes per video. Instagram
posts are limited to 20 items, 512 MB total and 15 minutes of combined video.
For a local file without a source link, paste a description if you want it
included.

## Send links from your phone with Telegram

1. Create a dedicated bot by sending `/newbot` to [@BotFather](https://t.me/BotFather).
2. Open **Settings → Telegram** in Breviarium. Paste the token and choose
   **Connect bot**.
3. Select **Open Telegram** and press **Start**. The private pairing link
   expires after 15 minutes. Breviarium shows when pairing is complete.
4. Send the bot a TikTok or Instagram link. It replies to the original
   message when the video is queued and when the analysis completes, fails or
   is interrupted. Duplicate submissions return the existing status.

Telegram can hold incoming messages for up to 24 hours while your computer is
offline. On macOS, **b. → Launch at login** starts Breviarium after you sign
in. The app picks up waiting messages and acknowledges them in Telegram. It
must be open on an awake, connected computer to analyze videos or send
updates. To retry a failed download, send the same link again.

The bot uses the existing queue and analysis mode. Breviarium connects to
Telegram outbound and sends acknowledgments and results including title and
elapsed time. Videos, images and notes are processed locally. **Disconnect bot**
removes the bot configuration and pending notifications from this computer.

## Obsidian

Choose the root folder of the vault. The default destination and its
existing folder names are:

```text
breviarium/
├── Video/
│   └── Nebula.md
└── Immagini/
    └── …
```

One note can contain all three levels. For example, **Knowledge management →
Obsidian, Note graphs → Nebula, BRAT**. An unsupported level is omitted. Videos
and carousels use the same classification, and collection titles and tags
cover the relevant entries.

During export, the local model compares passages from the analysis with
existing notes and records a reason for each link. Sharing a creator or
category alone is insufficient. Vault text is used for finding related notes.
The summary is based on the source video and post description.

Notes managed by Breviarium can receive reciprocal links. Obsidian still
shows backlinks for personal and manually edited notes, which Breviarium leaves
intact. Re-exporting keeps existing curated links.

## Development

The interface uses HTML, CSS and JavaScript. The application uses Python,
SQLite and Swift. See the [architecture](docs/ARCHITECTURE.md) for the module
layout. Installers rebuild or download the necessary components locally.

```sh
python3 -m unittest discover -s tests -v
python3 resources/build_app.py
```

Native OCR and image tests require the installed components. GitHub Actions
runs portable and security tests without downloading model weights. See
[security](SECURITY.md), [contributing](CONTRIBUTING.md) and
[third-party components](THIRD_PARTY_NOTICES.md).

The [license](LICENSE) reserves rights to the application code. Dependencies
and models retain their respective licenses.
