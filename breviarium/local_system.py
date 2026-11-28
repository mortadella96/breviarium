"""Platform-specific primitives for the local server."""

import os
from pathlib import Path

WINDOWS = os.name == "nt"
if WINDOWS:
    import msvcrt
else:
    import fcntl


def archive_path(root):
    if not WINDOWS:
        return root / "data"
    return Path(os.environ["LOCALAPPDATA"]) / "breviarium" / "data"


def lock_archive(data):
    stream = (data / "instance.lock").open("a+b")
    try:
        if WINDOWS:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        stream.close()
        raise
    return stream
