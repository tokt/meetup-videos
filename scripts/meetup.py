#!/usr/bin/env python3
"""Inventory local meetup media, make contact sheets, and render a reviewed timeline."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

VIDEO = {".mp4", ".lrf", ".mov", ".mkv", ".webm", ".m4v", ".mts", ".avi"}
OTHER = {".pdf", ".pptx", ".ppt", ".key", ".odp", ".html", ".htm", ".png", ".jpeg",
         ".jpg", ".webp", ".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus",
         ".srt", ".vtt"}
FPS = 24


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                    *map(str, args)], check=True)


def probe(path):
    entries = ("format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate,"
               "duration,nb_frames,channels,sample_rate:stream_disposition=attached_pic:"
               "stream_side_data=rotation")
    return json.loads(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", entries, "-of", "json", str(path)], text=True))


def inspect(args):
    folder = args.folder.resolve(strict=True)
    if not folder.is_dir():
        raise ValueError(f"Expected a media folder: {folder}")
    paths = [p for p in folder.rglob("*") if p.is_file() and not any(
        part.startswith(".") or part == "delivery" for part in p.relative_to(folder).parts)]
    if args.nearby:
        paths.extend(p for p in folder.parent.iterdir() if p.is_file() and
                     p.suffix.lower() in VIDEO and not p.name.startswith("."))
    result = []
    for path in sorted(set(paths)):
        ext = path.suffix.lower()
        if ext not in VIDEO | OTHER:
            continue
        entry = {"path": str(path), "bytes": path.stat().st_size}
        if ext in VIDEO:
            try:
                entry["media"] = probe(path)
            except subprocess.CalledProcessError:
                entry["probe_error"] = True
        result.append(entry)
    print(json.dumps(result, indent=2))


def seconds(value):
    try:
        parts = str(value).split(":")
        if not 1 <= len(parts) <= 3:
            raise ValueError
        amount = Decimal(0)
        for index, part in enumerate(parts):
            number = Decimal(part)
            if not number.is_finite() or number < 0:
                raise ValueError
            if len(parts) > 1 and (index and number >= 60
                                   or index < len(parts)-1 and number % 1):
                raise ValueError
            amount = amount * 60 + number
        return amount
    except (ValueError, InvalidOperation) as exc:
        raise ValueError(f"Invalid timestamp: {value!r}") from exc


def frame(value):
    return int((seconds(value) * FPS).to_integral_value(rounding=ROUND_HALF_UP))


def timecode(value):
    hours, remainder = divmod(value, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def contact(args):
    start, step = seconds(args.start), seconds(args.step)
    if not 1 <= args.count <= 48 or step <= 0:
        raise ValueError("Contact sheets need 1–48 frames and a positive sampling step.")
    source = args.source.resolve(strict=True)
    if args.output.resolve() == source or args.output.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
        raise ValueError("Choose a separate JPG or PNG for the contact sheet.")
    if args.output.exists() and not args.replace:
        raise ValueError("The contact sheet exists. Choose another path or pass --replace.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as directory:
        directory = Path(directory)
        for index in range(args.count):
            t = start + step * index
            label = timecode(int(t)).replace(":", r"\:")
            filters = ("scale=320:180:force_original_aspect_ratio=decrease,"
                       "pad=320:180:(ow-iw)/2:(oh-ih)/2,setsar=1,"
                       f"drawtext=text='{label}':x=8:y=8:fontsize=18:fontcolor=white:"
                       "box=1:boxcolor=black@0.8:boxborderw=4")
            still = directory / f"{index:03}.png"
            ffmpeg("-threads", 2, "-ss", t, "-i", source, "-map", "0:V:0",
                   "-frames:v", 1, "-vf", filters, "-threads", 1, still)
            if not still.exists():
                raise ValueError(f"No frame at {t}s. Reduce the contact sheet range.")
        rows = (args.count + 3) // 4
        ffmpeg("-framerate", 1, "-i", directory / "%03d.png", "-vf",
               f"tile=4x{rows}:padding=2:margin=2:nb_frames={args.count}",
               "-frames:v", 1, "-threads", 1, args.output)


def media_path(base, value):
    path = (base / value).resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"Expected a file: {path}")
    return path


def validate_crop(crop, video):
    if crop is None:
        return None
    if not isinstance(crop, list) or len(crop) != 4 or any(type(x) is not int for x in crop):
        raise ValueError("Crop must be [x, y, width, height] in source pixels.")
    x, y, width, height = crop
    video_width, video_height = video["width"], video["height"]
    rotation = next((m["rotation"] for m in video.get("side_data_list", []) if "rotation" in m), 0)
    if abs(rotation) % 180 == 90:
        video_width, video_height = video_height, video_width
    if (min(x, y) < 0 or min(width, height) < 2 or x + width > video_width
            or y + height > video_height or any(n % 2 for n in crop)):
        raise ValueError("Crop must fit the source frame and use even coordinates and dimensions.")
    return crop


def actual_duration(info, stream=None):
    for value in ((stream or {}).get("duration"), info.get("format", {}).get("duration")):
        if value and value != "N/A":
            return seconds(value)
    return None


def parse_project(path, preview):
    data = json.loads(path.read_text())
    base = path.resolve().parent
    source = media_path(base, data["video"])
    audio = media_path(base, data.get("audio", data["video"]))
    if preview is not None and frame(preview) <= 0:
        raise ValueError("Preview duration must be at least one frame.")
    source_info = probe(source)
    track = next((s for s in source_info.get("streams", []) if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    sound_info = source_info if source == audio else probe(audio)
    sound = next((s for s in sound_info.get("streams", []) if s["codec_type"] == "audio"), None)
    if not track or not sound:
        raise ValueError("The project needs a video track and an audio track.")
    video_end = actual_duration(source_info, track)
    audio_end = actual_duration(sound_info, sound)
    offset = Decimal(str(data.get("audio_offset_seconds", 0)))
    if not offset.is_finite():
        raise ValueError("Audio offset must be finite.")
    takes = []
    old_end = -1
    for item in data["talks"]:
        begin, end = frame(item["start"]), frame(item["end"])
        if begin < old_end or end <= begin:
            raise ValueError("Talks must use positive, non-overlapping ranges in source order.")
        old_end = end
        if video_end is not None and Decimal(end) / FPS > video_end + Decimal("0.001"):
            raise ValueError(f"Talk ends beyond source video: {item['title']}")
        if Decimal(begin)/FPS + offset < 0 or (audio_end is not None and
                Decimal(end)/FPS + offset > audio_end + Decimal("0.01")):
            raise ValueError(f"Audio does not cover the talk: {item['title']}")
        changes = {begin: None}
        previous = begin - 1
        for slide in item.get("slides", []):
            position = frame(slide["at"])
            if not previous < position < end or position < begin:
                raise ValueError("Slide changes must be unique, ordered, and within the talk.")
            previous = position
            changes[position] = media_path(base, slide["image"]) if slide["image"] else None
        hides = [(frame(a), frame(b)) for a, b in item.get("hide_camera", [])]
        if any(not begin <= a < b <= end for a, b in hides):
            raise ValueError("Camera hide ranges must be within the talk.")
        chapters = [(begin, item["title"])] + [(frame(c["at"]), c["title"])
                                               for c in item.get("chapters", [])]
        if any(not begin < a < end for a, _ in chapters[1:]) or any(
                a >= b for (a, _), (b, _) in zip(chapters, chapters[1:])):
            raise ValueError("Topic chapters must be unique, ordered, and within the talk.")
        out_end = end if preview is None else min(end, begin + frame(preview))
        takes.append((begin, out_end, item.get("speaker", ""), validate_crop(item.get("crop"), track),
                      changes, hides, [(a, name) for a, name in chapters if a < out_end]))
    if not takes:
        raise ValueError("Add at least one talk to the timeline.")
    return data, source, audio, offset, takes


def intervals(begin, end, changes, hides):
    boundaries = {begin, end, *changes}
    for a, b in hides:
        boundaries.update((a, b))
    boundaries.update(range(begin + 120*FPS, end, 120*FPS))
    ordered = sorted(t for t in boundaries if begin <= t <= end)
    for a, b in zip(ordered, ordered[1:]):
        image = changes[max(t for t in changes if t <= a)]
        hidden = any(lo <= a < hi for lo, hi in hides)
        if image is None and hidden:
            raise ValueError("A hidden camera interval needs a slide image to show.")
        yield a, b, image, hidden


def time_arg(frames):
    return f"{Decimal(frames) / FPS:.9f}"


def signature(source, image, *settings):
    files = [source] if image is None else [source, image]
    inputs = [(str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in files]
    version = Path(__file__).read_bytes()
    return hashlib.sha256(version + repr((inputs, settings)).encode()).hexdigest()[:24]


def render_video(target, source, a, b, image, hidden, crop, labels):
    if target.exists():
        return
    args = ["-threads", 2, "-ss", time_arg(a), "-i", source]
    if image is None:
        graph = ("[0:V:0]fps=24,setpts=PTS-STARTPTS,scale=1920:1080:force_original_aspect_ratio=decrease,"
                 "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1[scene]")
    else:
        args += ["-framerate", FPS, "-threads", 1, "-i", image]
        graph = ("[1:v:0]scale=1472:828:force_original_aspect_ratio=decrease:"
                 "out_color_matrix=bt709:out_range=tv,"
                 "pad=1920:1080:32+(1472-iw)/2:112+(828-ih)/2:color=0x111a28,"
                 "setsar=1,format=yuv420p,tpad=stop=-1:stop_mode=clone[base];")
        if hidden:
            graph += "[base]null[scene]"
        else:
            trim = f"crop={crop[2]}:{crop[3]}:{crop[0]}:{crop[1]}," if crop else ""
            graph += (f"[0:V:0]fps=24,setpts=PTS-STARTPTS,{trim}scale=360:240:force_original_aspect_ratio=decrease,"
                      "pad=360:240:(ow-iw)/2:(oh-ih)/2:color=0x182639,setsar=1[cam];"
                      "[base][cam]overlay=1528:700[scene]")
    with TemporaryDirectory(dir=target.parent) as temp:
        temp = Path(temp)
        if image is not None:
            # Feed text through files so names and punctuation are never filter syntax.
            current = "scene"
            for index, (text, x, y, size) in enumerate(labels):
                if not text:
                    continue
                (temp / f"label{index}").write_text(text)
                dest = f"label{index}"
                graph += (f";[{current}]drawtext=textfile=label{index}:expansion=none:"
                          f"fontcolor=white:fontsize={size}:x={x}:y={y}[{dest}]")
                current = dest
        else:
            current = "scene"
        pending = temp / "part.mp4"
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                   "-filter_complex_threads", "2", *map(str, args), "-filter_complex", graph,
                   "-map", f"[{current}]", "-an", "-frames:v", str(b-a), "-c:v", "libx264",
                   "-preset", "veryfast", "-crf", "18", "-threads", "3", "-bf", "0",
                   "-pix_fmt", "yuv420p", "-color_range", "tv", "-colorspace", "bt709",
                   "-color_primaries", "bt709", "-color_trc", "bt709", "-map_metadata", "-1",
                   "-map_chapters", "-1", "-write_tmcd", "0", str(pending)]
        subprocess.run(command, cwd=temp, check=True)
        video = probe(pending)["streams"][0]
        if int(video.get("nb_frames", 0)) != b - a:
            raise ValueError(f"Rendered a different frame count than requested: {pending}")
        pending.replace(target)


def concat_file(path, files):
    lines = ["ffconcat version 1.0"]
    for file in files:
        value = str(file.resolve())
        if any(c in value for c in "\r\n"):
            raise ValueError("Media paths must occupy one line.")
        lines.append("file '" + value.replace("'", "'\\''") + "'")
    path.write_text("\n".join(lines) + "\n")


def escape_metadata(value):
    return "".join(("\\" + c if c in "\\#;=" else c) for c in str(value).replace("\n", " "))


def output_text(data, chapters, total):
    title = data.get("title", "Meetup")
    description = data.get("description", "")
    markers = []
    end_second = total // FPS
    for position, name in chapters:
        t = position // FPS
        if (not markers or t - markers[-1][0] >= 10) and end_second - t >= 10:
            markers.append((t, name))
    blocks = [title, description]
    if len(markers) >= 3:
        blocks.append("\n".join(f"{timecode(t)} {name}" for t, name in markers))
    if data.get("event_url"):
        blocks.append(f"Event details\n{data['event_url']}")
    blocks.extend(f"{link['label']}\n{link['url']}" for link in data.get("links", []))
    return "\n\n".join(value for value in blocks if value) + "\n"


def render(args):
    data, source, audio, offset, takes = parse_project(args.project, args.preview_seconds)
    name = "preview" if args.preview_seconds is not None else "meetup"
    dest = args.output.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    video_path = dest / f"{name}.mp4"
    description = dest / "youtube.txt"
    if video_path.resolve() in {source, audio} or description.resolve() == args.project.resolve():
        raise ValueError("Choose an output folder that keeps the timeline and source media intact.")
    if not args.replace and (video_path.exists() or name == "meetup" and description.exists()):
        raise ValueError("The output already exists. Choose another folder or pass --replace.")
    cache = dest / ".meetup-cache"
    cache.mkdir(exist_ok=True)
    render_list = []
    audio_list = []
    chapters = []
    total = 0
    for begin, end, speaker, crop, changes, hides, markers in takes:
        chapters.extend((total + t - begin, title) for t, title in markers)
        audio_list.append((begin, end))
        total += end - begin
        labels = ((data.get("group", ""), 32, 39, 24), (data.get("date", ""), 1540, 39, 22),
                  (markers[0][1], 32, 968, 26), (speaker, 1528, 962, 24))
        for a, b, image, hidden in intervals(begin, end, changes, hides):
            render_list.append((a, b, image, hidden, crop, labels))

    def export_scene(scene):
        a, b, image, hidden, crop, labels = scene
        target = cache / (signature(source, image, a, b, hidden, crop, labels) + ".mp4")
        render_video(target, source, a, b, image, hidden, crop, labels)
        print(f"Prepared source {time_arg(a)}–{time_arg(b)}", flush=True)
        return target

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        pieces = list(pool.map(export_scene, render_list))
    with TemporaryDirectory(dir=dest) as temp:
        temp = Path(temp)
        concat_file(temp / "video.txt", pieces)
        soundtrack = []
        for index, (a, b) in enumerate(audio_list):
            part = temp / f"audio-{index}.wav"
            duration = time_arg(b-a)
            fade = min(Decimal("0.10"), Decimal(duration) / 4)
            filters = (f"highpass=f=65,afade=t=in:d={fade},"
                       f"afade=t=out:st={Decimal(duration)-fade}:d={fade}")
            ffmpeg("-ss", Decimal(a) / FPS + offset, "-i", audio, "-t", duration,
                   "-map", "0:a:0", "-vn", "-af", filters, "-ar", 48000, "-ac", 2,
                   "-c:a", "pcm_s16le", "-map_metadata", "-1", part)
            soundtrack.append(part)
        concat_file(temp / "audio.txt", soundtrack)
        meta = [";FFMETADATA1", f"title={escape_metadata(data.get('title', 'Meetup'))}"]
        for (a, title), (b, _) in zip(chapters, chapters[1:] + [(total, "")]):
            meta.extend(("[CHAPTER]", "TIMEBASE=1/24", f"START={a}", f"END={b}",
                         f"title={escape_metadata(title)}"))
        (temp / "chapters.txt").write_text("\n".join(meta) + "\n")
        pending = temp / "final.mp4"
        ffmpeg("-f", "concat", "-safe", 0, "-i", temp / "video.txt",
               "-f", "concat", "-safe", 0, "-i", temp / "audio.txt",
               "-f", "ffmetadata", "-i", temp / "chapters.txt", "-map", "0:v:0",
               "-map", "1:a:0", "-map_metadata", 2, "-map_chapters", 2,
               "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", pending)
        checks = probe(pending)
        video, sound = checks["streams"][:2]
        if (int(video.get("nb_frames", 0)) != total or
                abs(actual_duration(checks, sound) - Decimal(total) / FPS) > Decimal("0.05")):
            raise ValueError("Export verification failed: video or audio length differs from the timeline.")
        if name == "meetup":
            (temp / "youtube.txt").write_text(output_text(data, chapters, total))
        pending.replace(video_path)
        if name == "meetup":
            (temp / "youtube.txt").replace(description)
    print(video_path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("inspect", help="Inventory folders and probe video streams.")
    command.add_argument("folder", type=Path)
    command.add_argument("--nearby", action="store_true", help="Include video files immediately in the parent folder.")
    command.set_defaults(run=inspect)
    command = commands.add_parser("contact", help="Make a contact sheet labeled with source times.")
    command.add_argument("source", type=Path)
    command.add_argument("output", type=Path)
    command.add_argument("--start", default="0")
    command.add_argument("--step", default="30")
    command.add_argument("--count", type=int, default=12)
    command.add_argument("--replace", action="store_true")
    command.set_defaults(run=contact)
    command = commands.add_parser("render", help="Render a reviewed JSON timeline into a delivery folder.")
    command.add_argument("project", type=Path)
    command.add_argument("output", type=Path)
    command.add_argument("--preview-seconds", help="Keep only the opening of each talk in preview.mp4.")
    command.add_argument("--jobs", type=int, choices=range(1, 5), default=1)
    command.add_argument("--replace", action="store_true")
    command.set_defaults(run=render)
    args = parser.parse_args()
    try:
        args.run(args)
    except (KeyError, TypeError, OSError, ValueError, InvalidOperation, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"meetup: {exc}\n")


if __name__ == "__main__":
    main()
