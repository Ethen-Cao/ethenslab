#!/usr/bin/env python3
"""Check captures, H.264 loop closure, exposure, reading pauses and planned camera motion."""

import argparse
import json
from math import ceil, dist, hypot, radians, sqrt, tan
from pathlib import Path
import shutil
from statistics import mean, median
import subprocess
from tempfile import TemporaryDirectory

import audit
import trials
from movie import PRESET_SECONDS
from project import digest, read, require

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


def _verified_story(root, data):
    """Only use the matching WebGL recipe or the exact Cycles storyboard."""
    spec = data.get("motion", {})
    if (
        spec.get("preset") not in ("cinematic", "assembly")
        or not shutil.which("node")
        or not {"width", "height", "fps", "seconds"} <= spec.keys()
    ):
        return {}
    viewer = Path(__file__).resolve().parents[1] / "viewer"
    source = data.get("viewerRecipe", {})
    if not data.get("planSha256") and any(
        source.get(k) != digest(viewer / k) for k in ("story.mjs", "motion.mjs")
    ):
        return {}
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "shots.json"
        command = ["node", viewer / "story.mjs", "--input", root / "scene.json", "--out", path]
        for key in ("preset", "width", "height", "fps", "seconds"):
            command.extend(["--" + key, str(spec[key])])
        subprocess.run(command, check=True)
        if data.get("planSha256") and digest(path) != data["planSha256"]:
            return {}
        story = read(path)
    require(len(story["frames"]) == int(data["video"]["nb_read_frames"]), "shot count differs")
    return story


def editorial_cuts(root, data, *, story=None):
    """Annotate verified shot boundaries, including glides and dissolves, for diagnostics."""
    if story is None:
        story = _verified_story(root, data)
    frames = story.get("frames", [])
    # 'hero' and 'assembly' are two phases of a continuous wide shot.
    return {
        i: [a["shot"], b["shot"]]
        for i, (a, b) in enumerate(zip(frames, frames[1:]), 1)
        if a["shot"] != b["shot"] and (a["detail"] or b["detail"])
    }


def _projector(view, aspect):
    """Project a point in assembly coordinates (+Z up) in units of frame width."""
    ex, ey, ez = view["eye"]
    tx, ty, tz = view["target"]
    radius = dist(view["eye"], view["target"])
    nx, ny, nz = (ex - tx) / radius, (ey - ty) / radius, (ez - tz) / radius
    horizontal = hypot(nx, ny)
    rx, ry = (-ny / horizontal, nx / horizontal) if horizontal else (1, 0)
    height = view.get("orthoHeight", 2 * radius * tan(radians(view["fov"]) / 2))
    weight = view.get("perspectiveWeight", 0 if "orthoHeight" in view else 1)

    def project(point):
        x, y, z = point[0] - tx, point[1] - ty, point[2] - tz
        dz = nx * x + ny * y + nz * z
        if dz >= radius:
            return None
        span = height * (1 - weight * dz / radius)
        u = rx * x + ry * y
        v = nz * (rx * y - ry * x) + horizontal * z
        if abs(u) <= span * aspect / 2 and abs(v) <= span / 2:
            return u / (span * aspect), v / (span * aspect)
        return None

    return project


def _rates(a, b, c, fps):
    # Differentiate the two-dimensional track before taking magnitudes.
    return dist(b, a) * fps, hypot(a[0] - 2 * b[0] + c[0], a[1] - 2 * b[1] + c[1]) * fps**2


def _tracks(story, parts):
    """Sample the same part centres in three consecutive non-blended frames."""
    fps = story["fps"]
    aspect = story["width"] / story["height"]
    centres = []
    for part in parts:
        lo, hi = part["bounds"]
        centres.append((part["group"], tuple((a + b) / 2 for a, b in zip(lo, hi))))
    frames = story["frames"]
    # At very low sample counts a complete dissolve can fall between frames.
    sparse = fps * story["seconds"] < 2 * PRESET_SECONDS[story["preset"]]
    for i in range(1, len(frames) - 1):
        views = frames[i - 1 : i + 2]
        if any("dissolve" in view for view in views):
            continue
        if sparse and any(view["shot"] != views[1]["shot"] for view in views):
            continue
        before, current, after = (_projector(view, aspect) for view in views)
        left, middle, right = (view["shifts"] for view in views)
        samples = []
        for group, (x, y, z) in centres:
            dx, dy, dz = middle[group]
            point = x + dx, y + dy, z + dz
            # Freeze the part in world space to isolate camera-induced motion.
            a, b, c = before(point), current(point), after(point)
            if None in (a, b, c):
                continue
            camera = _rates(a, b, c, fps)
            if left[group] != middle[group]:
                dx, dy, dz = left[group]
                a = before((x + dx, y + dy, z + dz))
            if right[group] != middle[group]:
                dx, dy, dz = right[group]
                c = after((x + dx, y + dy, z + dz))
            if a is not None and c is not None:
                samples.append((*camera, *_rates(a, b, c, fps)))
        if samples:
            rank = ceil(0.9 * len(samples)) - 1
            yield i, [sorted(column)[rank] for column in zip(*samples)]


def screen_motion(story, parts):
    """Per-frame P90 over in-frame centres. Bounds alone cannot establish occlusion."""
    scale = max(1, PRESET_SECONDS[story["preset"]] / story["seconds"])
    # Express both axes in frame widths. Apply review thresholds per long edge.
    edge = max(1, story["height"] / story["width"])
    speed, acceleration = 0.6 * edge * scale, 3 * edge * scale**2
    metrics = ("cameraSpeed", "cameraAcceleration", "screenSpeed", "screenAcceleration")
    peaks, alerts = {}, []
    count = 0
    for i, rates in _tracks(story, parts):
        count += 1
        shot = story["frames"][i]["shot"]
        for key, value in zip(metrics, rates):
            if key not in peaks or value > peaks[key]["value"]:
                peaks[key] = dict(value=value, frame=i, shot=shot)
        # A tracking camera can move rapidly while the subject stays still.
        # Conversely a moving assembly can cross a stationary frame quickly.
        camera_v, camera_a, screen_v, screen_a = rates
        if (camera_v > speed and screen_v > speed / 2) or (
            camera_a > acceleration and screen_a > acceleration / 2
        ):
            values = {key: round(value, 5) for key, value in zip(metrics, rates)}
            alerts.append(dict(frame=i, shot=shot, **values))
    for peak in peaks.values():
        peak["value"] = round(peak["value"], 5)
    return dict(
        sampledFrames=count,
        fps=story["fps"],
        units=dict(speed="frame widths/s", acceleration="frame widths/s^2"),
        percentile=90,
        peaks=peaks,
        limits=dict(speed=round(speed, 5), acceleration=round(acceleration, 5)),
        alerts=alerts,
    )


def _jumps(steps, scale):
    # High absolute MAE can be normal while panning over fins. Look for a
    # spike relative to the two steps on either side, including across edits.
    jumps = []
    for i, value in enumerate(steps):
        if value <= 8 * scale:
            continue
        neighbors = steps[max(0, i - 2) : i] + steps[i + 1 : i + 3]
        if neighbors and value > 4 * median(neighbors):
            jumps.append(dict(frame=i + 1, sampledMAE=round(value, 4)))
    return jumps


def motion(frames, count, *, orbit=False, continuous=False, cuts=None, step_scale=1):
    # Keep the original hold window for pre-2.5 builds. For orbit, exclude label fades.
    start, end = (13.6 / 18, 15.6 / 18) if orbit else (0.58, 0.76)
    require(count >= 2, "short video")
    hold = []
    first = previous = None
    levels = []
    changes = []
    steps = []
    for i, frame in enumerate(frames):
        if first is None:
            first = frame
        levels.append(sum(frame) / len(frame))
        if previous is not None:
            if not continuous and start <= (i - 1) / (count - 1) and i / (count - 1) <= end:
                hold.append(delta(previous, frame))
            changes.append(abs(levels[-1] - levels[-2]))
            if continuous:
                # 17 and the grid width are coprime, so sample a different
                # phase on each row. Keep the same positions in every frame.
                stride = 17 if len(frame) == W * H else 1
                steps.append(delta(previous[::stride], frame[::stride]))
        previous = frame
    require(len(levels) == count, "unexpected number of frames")
    result = dict(
        frames=count,
        holdPairs=len(hold),
        loopMAE=round(delta(first, previous), 4),
        maxBrightnessStep=round(max(changes), 4),
    )
    if continuous:
        peak = max(steps)
        result.update(
            maxSampledMAE=round(peak, 4),
            maxSampledMAEFrame=steps.index(peak) + 1,
            jumps=_jumps(steps, step_scale),
        )
    if cuts:
        result["cuts"] = [
            {"frame": i, "shots": shots, "brightnessStep": round(changes[i - 1], 4)}
            for i, shots in cuts.items()
        ]
        if continuous:
            for cut in result["cuts"]:
                cut["sampledMAE"] = round(steps[cut["frame"] - 1], 4)
        result["maxWithinShotStep"] = round(
            max((d for i, d in enumerate(changes, 1) if i not in cuts), default=0), 4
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
        spec = data.get("motion", {})
        preset = spec.get("preset")
        continuous = preset in ("assembly", "cinematic")
        count = int(data["video"]["nb_read_frames"])
        # The camera timeline scales with duration. Allow proportionally
        # larger frame steps when it is sampled below 12 nominal fps.
        scale = 1
        if continuous and "fps" in spec:
            scale = max(1, min(4, 12 * PRESET_SECONDS[preset] / max(1, count)))
        story = _verified_story(root, data)
        video = motion(
            decode(root / "demo.mp4"),
            count,
            orbit=preset == "orbit360",
            continuous=continuous,
            cuts=editorial_cuts(root, data, story=story),
            step_scale=scale,
        )
        report["video"] = video
        if not continuous and (video["holdPairs"] == 0 or video.get("holdMaxMAE", 0) > 1):
            report["review"].append("inspect reading pause")
        if video["loopMAE"] > 2:
            report["review"].append("inspect first/last frame")
        if video["maxBrightnessStep"] > 12 * scale:
            report["review"].append("inspect exposure changes")
        elif video.get("jumps"):
            report["review"].append("inspect abrupt frame changes")
        if story and not data.get("articulationSha256"):
            video["screenMotion"] = screen_motion(story, read(root / "scene.json")["parts"])
            if video["screenMotion"]["alerts"]:
                report["review"].append("inspect camera motion")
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
