"""Build the isolated TikTok login window as a normal, identifiable Mac app."""

import plistlib
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
runtime = root / "runtime"
for platform, name in (("tiktok", "TikTok"), ("instagram", "Instagram")):
    bundle = runtime / ("breviarium-" + platform + ".app")
    binary = bundle / ("Contents/MacOS/breviarium-" + platform)
    binary.parent.mkdir(parents=True, exist_ok=True)
    info = {
        "CFBundleName": "breviarium " + name,
        "CFBundleDisplayName": "breviarium " + name,
        "CFBundleIdentifier": "local.breviarium." + platform + "login",
        "CFBundleExecutable": "breviarium-" + platform,
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "0.10.7",
        "CFBundleVersion": "27",
        "LSMinimumSystemVersion": "14.0",
        "NSHighResolutionCapable": True,
    }
    (bundle / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
    subprocess.run(
        [
            "/usr/bin/swiftc",
            "-O",
            "-module-cache-path",
            str(runtime / "swift-cache"),
            str(root / "resources/tiktok_login.swift"),
            "-o",
            str(binary),
        ],
        check=True,
    )
    link = runtime / (platform + "-login")
    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to(binary.relative_to(runtime))
    subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", str(bundle)], check=True)
