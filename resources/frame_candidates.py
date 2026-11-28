"""Scene-aware half-second sampling; actual frames, never generated pictures."""

import bisect
import json
import sys
from pathlib import Path


def main():
    import cv2
    from scenedetect import detect, AdaptiveDetector

    source, directory = sys.argv[1], Path(sys.argv[2])
    cap = cv2.VideoCapture(source)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    count = cap.get(cv2.CAP_PROP_FRAME_COUNT)
    duration = count / fps
    scenes = detect(
        source,
        AdaptiveDetector(adaptive_threshold=2.5, min_scene_len=3, min_content_val=8),
        show_progress=False,
    )
    cuts = sorted({0.0, *[a.get_seconds() for a, b in scenes]})
    times = {i / 2 for i in range(int(duration * 2) + 1) if i / 2 < duration}
    for a, b in scenes:
        times.update([a.get_seconds(), max(a.get_seconds(), b.get_seconds() - 1 / fps)])
    times.add(max(0, duration - 1 / fps))
    records = []
    for index, seconds in enumerate(sorted(times)):
        cap.set(cv2.CAP_PROP_POS_MSEC, seconds * 1000)
        success, frame = cap.read()
        if not success:
            continue
        height, width = frame.shape[:2]
        if max(height, width) > 1920:
            scale = 1920 / max(height, width)
            frame = cv2.resize(
                frame, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA
            )
        path = directory / f"frame-{index:05d}.jpg"
        cv2.imwrite(str(path), frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
        records.append(
            {
                "file": str(path),
                "seconds": seconds,
                "scene": max(0, bisect.bisect_right(cuts, seconds) - 1),
                "sharpness": float(
                    cv2.Laplacian(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var()
                ),
            }
        )
    cap.release()
    (directory / "candidates.json").write_text(json.dumps(records))


if __name__ == "__main__":
    main()
