"""Ordered post media. Photos retain slide references rather than artificial video times."""

import json
import shutil
from pathlib import Path
from .media import ProcessingError, Cancelled, command, frames, inspect_video, timestamp, vision_reader
from .store import fingerprint

MAX_ASSETS = 20


def persist_media(metadata, temp, media, item_id):
    assets = metadata.get("assets")
    if assets is None:
        assets = [{"path": metadata.get("path", ""), "kind": "video", "index": 1}]
    if not isinstance(assets, list) or not 1 <= len(assets) <= MAX_ASSETS:
        raise ProcessingError("The post does not contain a readable collection.")
    checked = []
    for index, asset in enumerate(assets, 1):
        path = Path(asset.get("path", ""))
        if (
            not path.is_file()
            or path.is_symlink()
            or not path.resolve().is_relative_to(Path(temp).resolve())
            or asset.get("kind") not in ("video", "image")
            or asset.get("index") != index
        ):
            raise ProcessingError(
                "A post file is invalid. The analysis did not start."
            )
        checked.append((path, asset["kind"]))
    media = Path(media)
    media.mkdir(exist_ok=True)
    if len(checked) == 1 and checked[0][1] == "video":
        target = media / (item_id + checked[0][0].suffix)
        shutil.move(checked[0][0], target)
        return target
    folder = media / item_id
    folder.mkdir(exist_ok=True)
    records = []
    for index, (path, kind) in enumerate(checked, 1):
        target = folder / (f"source-{index:03d}" + path.suffix)
        shutil.move(path, target)
        records.append(
            {"file": target.name, "kind": kind, "index": index, "sha256": fingerprint(target)}
        )
    manifest = folder / "collection.json"
    manifest.write_text(
        json.dumps({"format": "breviarium-post-v1", "assets": records}, sort_keys=True)
    )
    return manifest


def read_manifest(source):
    source = Path(source)
    try:
        data = json.loads(source.read_text())
        records = data["assets"]
        if (
            data.get("format") != "breviarium-post-v1"
            or not isinstance(records, list)
            or not 1 <= len(records) <= MAX_ASSETS
        ):
            raise ValueError()
        assets = []
        for index, record in enumerate(records, 1):
            name = record["file"]
            path = source.parent / name
            if (
                not isinstance(name, str)
                or Path(name).name != name
                or name in (".", "..")
                or path.is_symlink()
                or not path.is_file()
                or not path.resolve().is_relative_to(source.parent.resolve())
                or record["kind"] not in ("image", "video")
                or record["index"] != index
                or fingerprint(path) != record["sha256"]
            ):
                raise ValueError()
            assets.append(dict(record, path=path))
        return assets
    except (ValueError, KeyError, TypeError, OSError):
        raise ProcessingError(
            "A file in the post is missing or changed. Add the link again to retrieve the entire post."
        ) from None


def source_label(record):
    if record.get("media_kind") == "image":
        return f"Immagine {record['media_index']}"
    if record.get("media_index") is not None:
        return f"Video {record['media_index']} · {timestamp(record.get('local_seconds', 0))}"
    return timestamp(record.get("seconds", 0))


def public_source(record):
    result = {
        k: v
        for k, v in record.items()
        if k
        in ("id", "kind", "seconds", "end_seconds", "media_kind", "media_index", "local_seconds")
    }
    if record.get("media_kind") == "image":
        result.pop("seconds", None)
        result.pop("end_seconds", None)
    elif record.get("media_index") is not None:
        result["seconds"] = record["local_seconds"]
        if "local_end_seconds" in record:
            result["end_seconds"] = record["local_end_seconds"]
    return result


def read_collection(model, source, temp, root, cancel, progress, fast):
    paths = model.paths
    assets = read_manifest(source)
    selected, audio, warnings = [], [], []
    offset, duration = 0.0, 0.0
    photo_hashes = set()
    advanced = "quality_python" in paths
    for position, asset in enumerate(assets):
        if cancel.is_set():
            raise Cancelled()
        index = asset["index"]
        folder = Path(temp) / f"asset-{index:03d}"
        folder.mkdir()

        def asset_progress(stage, percent, message):
            work = 39 * position + min(39, max(0, percent - 15))
            progress(stage, 15 + work // len(assets), message)

        asset_progress("read", 15, f"Reading item {index} of {len(assets)}…")
        if asset["kind"] == "image":
            target = folder / "photo.jpg"
            if advanced:
                command(
                    [
                        paths["quality_python"],
                        Path(root) / "resources/prepare_image.py",
                        asset["path"],
                        target,
                    ],
                    cancel=cancel,
                    timeout=60,
                )
            else:
                command(
                    [
                        paths["ffmpeg"],
                        "-v",
                        "error",
                        "-y",
                        "-i",
                        asset["path"],
                        "-frames:v",
                        "1",
                        "-vf",
                        "scale='min(1920,iw)':-2",
                        target,
                    ],
                    cancel=cancel,
                    timeout=60,
                )
            digest = fingerprint(target)
            if digest in photo_hashes:
                offset += 1
                continue
            photo_hashes.add(digest)
            output, _, _ = command(
                [*vision_reader(paths, Path(root)), target], cancel=cancel, timeout=120
            )
            records = json.loads(output)
            if len(records) != 1:
                raise ProcessingError("Unable to read a photo.")
            record = records[0]
            record.update(
                file=str(target),
                seconds=offset,
                scene=f"photo-{index}",
                media_kind="image",
                media_index=index,
            )
            selected.append(record)
            offset += 1
            continue
        length, has_audio = inspect_video(paths["ffmpeg"], asset["path"], cancel)
        duration += length
        if duration > 900:
            raise ProcessingError("This post contains more than 15 minutes of video.")
        if has_audio:
            from .quality import read_video_audio

            asset_progress("audio", 16, f"Reading audio from video {index}…")
            try:
                found, notes = read_video_audio(
                    model, asset["path"], folder, root, cancel, asset_progress, fast
                )
            except ProcessingError:
                found, notes = [], [
                    "La lettura dell’audio si è interrotta. L’appunto usa le scritte e le immagini."
                ]
            warnings.extend(f"Video {index}: {note}" for note in notes)
            for record in found:
                local = record["seconds"]
                end = record.get("end_seconds", local)
                record.update(
                    id=f"a{len(audio)}",
                    seconds=offset + local,
                    end_seconds=offset + end,
                    local_seconds=local,
                    local_end_seconds=end,
                    media_kind="video",
                    media_index=index,
                )
                audio.append(record)
        asset_progress("frames", 40, f"Reading frames from video {index}…")
        found, notes = frames(paths, asset["path"], folder, root, cancel, asset_progress)
        warnings.extend(f"Video {index}: {note}" for note in notes)
        for record in found:
            local = record["seconds"]
            record.update(
                seconds=offset + local,
                local_seconds=local,
                scene=f"video-{index}-" + str(record.get("scene", 0)),
                media_kind="video",
                media_index=index,
            )
            selected.append(record)
        offset += length + 1
    photos = [f for f in selected if f.get("media_kind") == "image"]
    if advanced and photos:
        metadata = Path(temp) / "photo-layouts.json"
        metadata.write_text(json.dumps(photos))
        command(
            [paths["quality_python"], Path(root) / "resources/classify_frames.py", metadata],
            cancel=cancel,
            timeout=300,
        )
        classified = {f["file"]: f for f in json.loads(metadata.read_text())}
        selected = [classified.get(f["file"], f) for f in selected]
    if not selected:
        raise ProcessingError("Unable to read the images in this post.")
    return audio, selected, duration, warnings
