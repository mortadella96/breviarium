# Changelog

## 0.10.9 — 2026-12-02

- Restyled the workspace in monochrome with a light concrete texture (grain 10)
  and translucent glass surfaces (60% transparency).
- Added an illuminated indicator for the current queue phase, a shared form to
  add videos directly from the queue, and clearer feedback for failed analyses.
- Waiting videos can be moved to Trash and restored at the end of the queue.
- Reworked Archive into searchable text cards, grouped Notifications by outcome,
  and updated Trash, Settings, and the analysis detail view.
- Documented where each installation runs its models and stores the archive.

## 0.10.8 — 2026-11-28

- Show each waiting video's queue position and let it move to the top.
- Preserve manual queue order after restarting the app.

## 0.10.7 — 2026-11-28

- Queue progress uses timings from recent analyses in the same mode, with
  bounded estimates between reported steps and more checkpoints during synthesis.

## 0.10.6 — 2026-11-28

- Translated the interface, install and launch tools, and documentation into English.
- The analysis queue shows an outlined progress bar, the current phase and
  an estimated percentage based on the work reported by the engine.
- Frame text recognition reports completed batches. Carousel progress accounts
  for each asset, and a single attempt keeps its high-water progress value.

## 0.10.5 — 2026-11-28

- Archive shows Pause for running analyses and Resume for paused analyses.
- Notes with a source URL include an Open original video button.
- On Windows, saving briefly retries if the destination is temporarily in use.

## 0.10.4 — 2026-11-28

- Added pause, resume and reanalysis controls to Archive.

## 0.10.3 — 2026-11-28

- On Windows, renaming an Obsidian note keeps Markdown links relative to the vault.

## 0.10.2 — 2026-11-28

- Added timezone data required by Python on Windows.
- Made Obsidian exports consistent across macOS and Windows, including existing CRLF notes.

## 0.10.1 — 2026-11-28

- Connect to the local engine without a proxy.
- Fall back to CPU if the base engine cannot start with Metal.
- Check base engine downloads against pinned SHA-256 digests.

## 0.10.0 — 2026-11-28

- First Windows x64 build, with Quick analysis on the CPU and a local archive.
- Added separate macOS and Windows installation paths in the GitHub README.

## 0.9.11 — 2026-11-25

- Removed online archive viewing and analysis synchronization.

## 0.9.10 — 2026-11-25

- Send Telegram bot requests over direct HTTPS.
- Exclude additional local data and diagnostic files from Git.

## 0.9.9 — 2026-11-25

- Corrected Italian forearm terminology in titles and notes.
- Kept exercises, sets and reps when headings and captions explicitly associate
  them in a forearm routine.

## 0.9.8 — 2026-11-25

- Added a dedicated comparison of speech and on-screen topics after
  recognition. It can exclude confidently recognized unrelated voices,
  including when there is no audible music.

## 0.9.7 — 2026-11-25

- On-screen topics guide audio selection. Unrelated background speech can be
  excluded even without music or singing.
- On startup, linked Obsidian notes receive updated date and status properties
  while keeping their body and personal additions.

## 0.9.6 — 2026-11-25

- Both modes compare audio, on-screen text and scenes. Local acoustic and
  contextual checks exclude background lyrics. Image analysis keeps
  self-contained screens and checks for text even after an empty first pass.
- Archive and notes show the last successful analysis timestamp to the second.
  Results show Ready or Completed, with warnings available in the note.
- Failed videos show the phase of the problem. TikTok retrieval distinguishes
  sign-in, platform limits, missing formats and network issues. Audio and
  frame extraction can use fallback methods.

## 0.9.5 — 2026-11-23

- Titles cover the full video and discard unrelated suggestions, isolated
  minor details and truncated phrases.
- Select a title to edit it. The change survives reanalysis and updates
  filenames, headings and links in Obsidian.

## 0.9.4 — 2026-11-23

- Titles prioritize the creator's stated topic when the video supports it.
  A leg workout can be titled “Leg day” and mention equipment as a detail.

## 0.9.3 — 2026-11-23

- Titles represent the overall topic of a video or carousel. They draw on
  the summary, points and lists, using natural Italian and a neutral
  fallback when the topic is unclear.

## 0.9.2 — 2026-11-21

- Analyze Instagram carousels with background music when all photos and videos
  are available. A separate audio track does not count as a slide.

## 0.9.1 — 2026-11-20

- TikTok videos and carousels requiring sign-in wait and return to the queue
  after sign-in, with a Telegram acknowledgment.
- Downloaders preserve the saved TikTok session. Settings detects anonymous
  or expired cookie files.
- Telegram distinguishes post retrieval problems from analysis errors.

## 0.8.1 — 2026-11-20

- Pause a running analysis from the queue or its detail page. Resume it on
  the Mac after a restart if needed.

## 0.7.2 — 2026-11-19

- Videos and carousels use consistent broad topics and specific topics and
  subtopics derived from the checked summary. Carousel titles cover the
  whole post.
- Obsidian shows reasons for links based on passages from both notes.
  Curated links survive re-export.
- Managed notes receive reciprocal links. Obsidian provides backlinks for
  personal or manually edited notes.

## 0.7.1 — 2026-11-19

- TikTok carousel links, including short links, retrieve ordered photos
  with the creator and description.
- Resending a link on Telegram retries a stalled download in the same entry.
- Added macOS launch at login and queue acknowledgments for submissions
  picked up after shutdown or a lost connection.

## 0.7.0 — 2026-11-18

- Titles and topics come from the checked note, with natural capitalization
  for acronyms and proper names.
- The gallery keeps up to eight images that help explain the note. On-screen
  text and other evidence are read before image selection.
- OCR reads byte-identical images once. Passages that fail literal checks
  are removed before model review.
- Restored Deep mode after moving the project folder. The installer checks
  whisper.cpp and can rebuild it without dependencies on absolute paths.

## 0.6.0 — 2026-11-18

- Send TikTok and Instagram links from a phone through a dedicated Telegram bot.
- Pair one account using a one-use link. The token stays on the Mac.
- Telegram replies to the original message when queued, for duplicates and
  when the analysis finishes. Pending replies resume after restart.

## 0.5.0 — 2026-11-16

- One input for TikTok links, Instagram reels and posts, including a mixed queue.
- Process photos, videos and mixed carousels in order and produce one note.
- Read Instagram descriptions and usernames from post metadata.
- Added optional Instagram sign-in with a separate local session.
- Detect duplicates across reel and post URLs. Verify carousel files and
  retrieve the full collection again when the local copy is incomplete.
- Reference photos by image number and videos by clip-local timestamps.
  Remove exact duplicates before visual analysis. Export images and three
  topic levels to Obsidian.
- Restrict media retrieval to Instagram/Meta CDNs over HTTPS, capped at
  512 MB. Incomplete posts and posts with more than 20 items are rejected.

## 0.4.0 — 2026-11-16

- Adopted the Breviarium name in the interface, launcher, tools and Obsidian.
- Added a compact grayscale interface with analysis thumbnails.
- Update descriptions and topics without reanalyzing the video.
- Added safeguards for local requests, atomic writes and paths.
- Added reproducible macOS builds, documentation, CI and dependency checks.

## 0.3.0 — 2026-11-15

- Treat TikTok descriptions as a separate source and accept descriptions for files.
- Include a broad topic, topics and subtopics in the same note.
- Export readable Obsidian filenames and protect manual edits.
