#!/usr/bin/env python3
"""Compare reviewed captures and check the fixed-camera reading pause in H.264 output."""

import argparse
import json
from math import sqrt
from pathlib import Path
from statistics import mean
import subprocess

import audit
import trials
from project import require

W, H = 480, 360


def decode(path):
    # Fixed analysis grid. No source or deliverable is re-encoded.
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-xerror",
        "-i",
        str(path),
        "-an",
        "-vf",
        f"scale={W}:{H}:flags=area",
        "-pix_fmt",
        "gray",
        "-f",
        "rawvideo",
        "pipe:1",
    ]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        while buf := proc.stdout.read(W * H):
            require(len(buf) == W * H, "short frame")
            yield buf
        require(proc.wait() == 0, "media decoding failed")


def picture(frame):
    require(len(frame) == W * H, "wrong analysis grid")
    n = len(frame)
    diffs = sum((frame[i] - frame[i - 1]) ** 2 for i in range(1, n) if i % W)
    diffs += sum((a - b) ** 2 for a, b in zip(frame, frame[W:]))
    return dict(
        gray=round(sum(frame) / n, 3),
        contrast=round(sqrt(max(0, sum(x * x for x in frame) / n - (sum(frame) / n) ** 2)), 3),
        gradient=round(sqrt(diffs / (2 * n - W - H)), 3),
        dark=round(frame.count(0) / n, 5),
        white=round(frame.count(255) / n, 5),
    )


def compare(current, baseline):
    changes = {}
    for key, limit in [("gray", 0.18), ("contrast", 0.35), ("gradient", 0.35)]:
        relative = current[key] / max(1, baseline[key]) - 1
        if abs(relative) > limit:
            changes[key] = round(relative, 4)
    return changes


def delta(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def motion(frames, count, *, orbit=False):
    # Keep the original hold window for pre-2.5 builds. For orbit, exclude label fades.
    start, end = (13.6 / 18, 15.6 / 18) if orbit else (0.58, 0.76)
    require(count >= 2, "short video")
    hold = []
    first = previous = None
    levels = []
    changes = []
    for i, frame in enumerate(frames):
        if first is None:
            first = frame
        levels.append(sum(frame) / len(frame))
        if previous is not None:
            if start <= (i - 1) / (count - 1) and i / (count - 1) <= end:
                hold.append(delta(previous, frame))
            changes.append(abs(levels[-1] - levels[-2]))
        previous = frame
    require(len(levels) == count, "unexpected number of frames")
    result = dict(
        frames=count,
        holdPairs=len(hold),
        loopMAE=round(delta(first, previous), 4),
        maxBrightnessStep=round(max(changes), 4),
    )
    if hold:
        result.update(holdMeanMAE=round(mean(hold), 4), holdMaxMAE=round(max(hold), 4))
    return result


def evaluate(root, baseline=None):
    data = audit.verify(root)
    report = {"pictures": {}, "review": []}
    if baseline:
        before = audit.verify(baseline)
        if "studio" in before and "studio" in data:
            for shot in ["hero", "exploded", "macro"]:
                a = before["studio"]["shots"].get(shot)
                b = data["studio"]["shots"].get(shot)
                if a and b:
                    require(
                        all(a["image"][k] == b["image"][k] for k in ("width", "height")),
                        "different capture dimensions",
                    )
    for stem in ("hero", "exploded", "macro", "web-hero", "web-exploded"):
        name = stem + ".png"
        if name not in data["outputs"]:
            continue
        (frame,) = decode(root / name)
        actual = picture(frame)
        report["pictures"][stem] = actual
        if min(actual["gray"], 255 - actual["gray"]) < 5 or actual["gradient"] < 0.5:
            report["review"].append({stem: "possible blank or clipped image"})
        if baseline and name in before["outputs"]:
            (old,) = decode(baseline / name)
            difference = compare(actual, picture(old))
            if difference:
                report["review"].append({stem: difference})
    if "video" in data:
        video = motion(
            decode(root / "demo.mp4"),
            int(data["video"]["nb_read_frames"]),
            orbit=data.get("motion", {}).get("preset") == "orbit360",
        )
        report["video"] = video
        if (
            video["holdPairs"] == 0
            or video.get("holdMaxMAE", 0) > 1
            or video["loopMAE"] > 2
            or video["maxBrightnessStep"] > 12
        ):
            report["review"].append("inspect pause, first/last frame and exposure changes")
    require(report["pictures"] or "video" in report, "no media to compare")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--baseline", type=Path)
    opts = parser.parse_args()
    try:
        with trials.reading(opts.build, opts.baseline):
            summary = evaluate(opts.build, opts.baseline)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    print(json.dumps(summary, indent=2))
    if summary["review"]:
        raise SystemExit(1)
