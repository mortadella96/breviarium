# Install on macOS

## Requirements

- A Mac with Apple silicon and macOS 14 or later. The local stack has been
  tested with 8 GB of memory.
- Python 3.11 or later to run the installer. The MLX environment uses Python
  3.13, installed locally by uv. Keep the system's Python interpreters intact.
- Xcode Command Line Tools to build the Swift components and whisper.cpp.
- Internet access during installation and several gigabytes of free space
  for models.

## First installation

1. Choose **Code → Download ZIP** on the repository page, extract the ZIP and
   open the project folder.
2. Run `xcode-select --install` if Command Line Tools are missing.
3. Open **Install components.command**, or run:

   ```sh
   python3 install.py
   python3 install_quality.py
   python3 validate_quality.py --activate
   ```

4. Open **breviarium.app**. The **b.** menu opens the interface and lets you
   quit the app or launch it at login.
5. In **Settings**, select an Obsidian vault if you want to export notes.

The launcher is built from source and signed locally. Public distribution
notarization is not part of this build. The repository contains the
application code. Models and native components are created or downloaded
during installation. Personal data is created on your Mac.

## Updates

Quit Breviarium after the current analysis finishes. Update the project
files, then run `python3 resources/build_app.py` and
`python3 resources/build_login.py`. Keep `data/` and `runtime/` because
they contain your archive and installed components. Use one instance for
each archive.

To update only descriptions and topics for existing results:

```sh
python3 scripts/refresh_archive.py --apply --export
```

The command makes a backup and skips the trash. It uses existing results
without repeating speech recognition, reading frames or extracting images.
Entries with no description or source link are left without post
information. Manually edited notes are protected from overwrites.

## Upgrading from before 0.5

Run the component installer again to install gallery-dl and build
`runtime/breviarium-instagram.app`. If you have a Desktop shortcut, keep it
pointing to the main app bundle in this folder. TikTok and Instagram cookies
are kept separate. If a post requires sign-in, use the Instagram controls
in **Settings**. This upgrade preserves existing analyses.
