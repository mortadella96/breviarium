"""Build the macOS launcher and icon from source; no personal data in the bundle."""

import plistlib
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build(root=ROOT):
    runtime = root / "runtime"
    runtime.mkdir(exist_ok=True)
    bundle = root / "breviarium.app"
    contents = bundle / "Contents"
    binary = contents / "MacOS/breviarium"
    binary.parent.mkdir(parents=True, exist_ok=True)
    assets = contents / "Resources"
    assets.mkdir(exist_ok=True)
    info = {
        "CFBundleName": "breviarium",
        "CFBundleDisplayName": "breviarium",
        "CFBundleIdentifier": "local.breviarium.desktop",
        "CFBundleExecutable": "breviarium",
        "CFBundleIconFile": "breviarium",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "0.10.2",
        "CFBundleVersion": "24",
        "LSMinimumSystemVersion": "14.0",
        "NSHighResolutionCapable": True,
        "LSUIElement": True,
    }
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))

    def run(args):
        subprocess.run([str(v) for v in args], check=True)

    audio_helper = runtime / "audio-events"
    audio_build = audio_helper.with_suffix(".build")
    run(
        [
            "/usr/bin/swiftc",
            "-O",
            "-module-cache-path",
            runtime / "swift-cache",
            root / "resources/audio_events.swift",
            "-o",
            audio_build,
        ]
    )
    audio_build.replace(audio_helper)
    run(
        [
            "/usr/bin/swiftc",
            "-O",
            "-module-cache-path",
            runtime / "swift-cache",
            root / "resources/launcher.swift",
            "-o",
            binary,
        ]
    )
    iconset = runtime / "breviarium.iconset"
    run(
        [
            "/usr/bin/swift",
            "-module-cache-path",
            runtime / "swift-cache",
            root / "resources/make_icon.swift",
            iconset,
        ]
    )
    run(["/usr/bin/iconutil", "-c", "icns", iconset, "-o", assets / "breviarium.icns"])
    run(["/usr/bin/codesign", "--force", "--sign", "-", bundle])
    return bundle


if __name__ == "__main__":
    print(build())
