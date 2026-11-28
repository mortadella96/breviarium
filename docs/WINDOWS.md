# Install on Windows

Breviarium for **Windows 11 x64** analyzes videos and carousels on the PC.
It uses Whisper for audio, Tesseract for on-screen text and llama.cpp with
Qwen3-VL for images and summarization. Analysis runs on the CPU and can
take longer for large videos. We recommend 16 GB of RAM and at least
5 GB of free disk space.

## First installation

1. Install [Python 3.13 x64](https://www.python.org/downloads/windows/) with
   the `py` launcher and Tcl/Tk. Install
   [Tesseract OCR x64](https://github.com/UB-Mannheim/tesseract/wiki) with
   English language data and add Italian language data for Italian videos.
   The installer finds it at `C:\Program Files\Tesseract-OCR` or as
   `tesseract.exe` on your PATH.
2. Choose **Code → Download ZIP** on the repository page. Extract it into
   a folder you own, such as Documents.
3. Open **Install components Windows.cmd**. You need internet access and
   approximately 2.4 GB of model downloads, plus the tools. The downloaded
   files are saved in the project's `runtime` folder.
4. Open **Launch Breviarium Windows.cmd**. The browser opens
   [127.0.0.1:8765](http://127.0.0.1:8765). Leave the command window open while
   Breviarium is running. Press **Ctrl+C** to stop it.

If Whisper or llama.cpp reports missing Microsoft DLLs, install the
[Visual C++ Redistributable x64](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist).

## Use and updates

- Windows supports **Quick** analysis, local video uploads, TikTok and
  Instagram links, the local archive, Obsidian export and optional Telegram
  intake.
- If a post requires sign-in, import a Netscape `.txt` session file in
  **Settings** or upload the video. The integrated sign-in windows and Deep
  analysis are available on macOS.
- Your archive and settings are in `%LOCALAPPDATA%\breviarium\data`. To
  update, close the app after the current analysis finishes, update the
  project files, keep `runtime` and rerun **Install components Windows.cmd**.
  The archive location is independent of the project folder.
