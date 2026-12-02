import ipaddress
import json
import os
import re
import socket
import subprocess
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlparse, parse_qs, urlencode

import requests
from openai import OpenAI

MAX_SOURCE_BYTES = 2 * 1024 * 1024 * 1024
AUDIO_CHUNK_SECONDS = 480
DRIVE_FILE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,200}$")


def _google_drive_download_url(value):
    """Convert a public Google Drive file share URL to the Drive API media endpoint."""
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if host not in {"drive.google.com", "www.drive.google.com", "docs.google.com"}:
        return value
    file_id = None
    parts = parsed.path.strip("/").split("/")
    if len(parts) >= 3 and parts[0] == "file" and parts[1] == "d":
        file_id = parts[2]
    if not file_id:
        file_id = parse_qs(parsed.query).get("id", [None])[0]
    if not file_id or not DRIVE_FILE_ID_RE.fullmatch(file_id):
        raise ValueError("Use a Google Drive file-sharing URL, not a folder link. Set the video file to Anyone with the link – Viewer.")
    api_key = os.environ.get("GOOGLE_DRIVE_API_KEY")
    if not api_key:
        raise ValueError("Google Drive links need GOOGLE_DRIVE_API_KEY configured in Render. The file must be shared as Anyone with the link – Viewer.")
    return "https://www.googleapis.com/drive/v3/files/" + file_id + "?" + urlencode({"alt": "media", "key": api_key})


def _validate_public_https_url(value):
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    if host in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "www.youtu.be"}:
        raise ValueError(
            "A YouTube watch/share link is preview-only. This processor needs a direct HTTPS MP4/MOV/M4V file URL from storage you control or are authorized to access."
        )
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Use a direct HTTPS video URL from a source you are authorized to process.")
    host = parsed.hostname
    if host.lower() in {"localhost", "metadata.google.internal"}:
        raise ValueError("That host is not allowed.")
    try:
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        for item in addresses:
            ip = ipaddress.ip_address(item[4][0])
            if not ip.is_global:
                raise ValueError("The video URL must point to a public HTTPS host.")
    except socket.gaierror as exc:
        raise ValueError("Could not resolve the video URL host.") from exc


def _download_source(url, destination):
    # Follow a small number of HTTPS redirects manually. Validate every hop
    # to prevent redirects from reaching localhost or private cloud metadata.
    current_url = _google_drive_download_url(url)
    response = None
    for _ in range(6):
        _validate_public_https_url(current_url)
        response = requests.get(
            current_url, stream=True, timeout=(15, 120),
            allow_redirects=False
        )
        if response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get("Location")
            response.close()
            if not location:
                raise ValueError("The video source returned an invalid redirect.")
            from urllib.parse import urljoin
            current_url = urljoin(current_url, location)
            continue
        break
    else:
        raise ValueError("The video source redirected too many times.")

    if response is None:
        raise ValueError("Could not open the video source.")
    with response:
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "").lower()
        if not (content_type.startswith("video/") or "octet-stream" in content_type):
            raise ValueError("The URL did not return a video file. Use a direct MP4/MOV/M4V source URL.")
        total = 0
        with open(destination, "wb") as output:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_SOURCE_BYTES:
                    raise ValueError("The source video exceeds the 2 GB processing limit.")
                output.write(chunk)
    if total == 0:
        raise ValueError("The video source was empty.")


def _probe_duration(path):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        check=True, capture_output=True, text=True, timeout=60
    )
    return float(result.stdout.strip())


def _transcribe_video_audio(video_path, work_dir, client, duration, progress):
    transcript_segments = []
    chunk_count = max(1, int((duration + AUDIO_CHUNK_SECONDS - 1) // AUDIO_CHUNK_SECONDS))
    for index in range(chunk_count):
        offset = index * AUDIO_CHUNK_SECONDS
        chunk_path = Path(work_dir) / f"audio-{index:03d}.mp3"
        length = min(AUDIO_CHUNK_SECONDS, duration - offset)
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-ss", str(offset), "-i", str(video_path), "-t", str(length),
             "-vn", "-ac", "1", "-ar", "16000", "-b:a", "64k", str(chunk_path)],
            check=True, capture_output=True, timeout=240
        )
        with open(chunk_path, "rb") as audio_file:
            result = client.audio.transcriptions.create(
                model="whisper-large-v3-turbo",
                file=audio_file,
                response_format="verbose_json",
                timestamp_granularities=["segment"]
            )
        for segment in (getattr(result, "segments", None) or []):
            text = getattr(segment, "text", "") or ""
            if text.strip():
                transcript_segments.append({
                    "start": round(offset + float(getattr(segment, "start", 0)), 2),
                    "end": round(offset + float(getattr(segment, "end", 0)), 2),
                    "text": text.strip()
                })
        chunk_path.unlink(missing_ok=True)
        progress("transcribing", min(45, int((index + 1) / chunk_count * 45)),
                 f"Transcribed audio section {index + 1} of {chunk_count}.")
    if not transcript_segments:
        raise ValueError("No speech was detected. This first version needs spoken audio to find highlights.")
    return transcript_segments


def _find_highlights(segments, duration, client, progress):
    groups = []
    current = []
    group_start = 0
    for segment in segments:
        if current and segment["start"] - group_start >= 600:
            groups.append(current)
            current = []
            group_start = segment["start"]
        current.append(segment)
    if current:
        groups.append(current)

    candidates = []
    for index, group in enumerate(groups):
        transcript_text = json.dumps(group, ensure_ascii=False)
        response = client.chat.completions.create(
            model="openai/gpt-oss-120b",
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content":
                 "You are an editor selecting genuinely compelling short-form highlights from a transcript. "
                 "Return JSON only in the shape {\"clips\":[{\"start\":number,\"end\":number,"
                 "\"title\":string,\"reason\":string}]}. Pick up to 3 moments from this transcript section. "
                 "Each clip must be 30 to 50 seconds, use the supplied absolute timestamps, and include enough "
                 "context to make sense. Prefer funny, surprising, emotional, useful, energetic, or memorable "
                 "moments. Do not invent events or timestamps. Avoid routine filler and overlapping moments."},
                {"role": "user", "content":
                 f"Full video duration: {duration:.1f} seconds. Transcript segment data with absolute seconds:\n{transcript_text}"}
            ],
            temperature=0.2
        )
        try:
            payload = json.loads(response.choices[0].message.content or "{}")
            for clip in payload.get("clips", []):
                start, end = float(clip["start"]), float(clip["end"])
                if 0 <= start < end <= duration and 30 <= end - start <= 50:
                    candidates.append({
                        "start": round(start, 2), "end": round(end, 2),
                        "title": str(clip.get("title", "Highlight"))[:90],
                        "reason": str(clip.get("reason", ""))[:240]
                    })
        except (ValueError, TypeError, KeyError, json.JSONDecodeError):
            continue
        progress("finding_highlights", 45 + int((index + 1) / len(groups) * 20),
                 f"AI reviewed section {index + 1} of {len(groups)}.")
    candidates.sort(key=lambda item: item["start"])
    selected = []
    for item in candidates:
        if all(item["end"] <= existing["start"] or item["start"] >= existing["end"] for existing in selected):
            selected.append(item)
    return selected[:30]


def _srt_timestamp(seconds):
    milliseconds = max(0, int(round(float(seconds) * 1000)))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d},{millis:03d}"


def _write_clip_srt(segments, clip, destination):
    clip_start = float(clip["start"])
    clip_end = float(clip["end"])
    entries = []
    for segment in segments:
        start = max(float(segment["start"]), clip_start)
        end = min(float(segment["end"]), clip_end)
        text_value = str(segment.get("text", "")).replace("-->", "→").strip()
        if end <= start or not text_value:
            continue
        entries.append((start - clip_start, end - clip_start, text_value))
    with open(destination, "w", encoding="utf-8") as subtitle_file:
        for index, (start, end, text_value) in enumerate(entries, start=1):
            subtitle_file.write(
                f"{index}\n{_srt_timestamp(start)} --> {_srt_timestamp(end)}\n{text_value}\n\n"
            )
    return bool(entries)


def process_video_url(url, job_dir, progress):
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        raise ValueError("GROQ_API_KEY is missing. Add it in Render Environment Variables to enable AI analysis.")
    work_dir = Path(job_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    source_path = work_dir / "source-video"
    _download_source(url, source_path)
    duration = _probe_duration(source_path)
    if duration < 30:
        raise ValueError("The source video must be at least 30 seconds long.")
    client = OpenAI(api_key=api_key, base_url="https://api.groq.com/openai/v1")
    progress("transcribing", 5, "Preparing audio for AI analysis.")
    segments = _transcribe_video_audio(source_path, work_dir, client, duration, progress)
    progress("finding_highlights", 47, "Finding the strongest moments.")
    clips = _find_highlights(segments, duration, client, progress)
    if not clips:
        raise ValueError("AI could not find enough clear 30–50 second spoken highlights in this video.")
    rendered = []
    for index, clip in enumerate(clips, start=1):
        filename = f"clip-{index:02d}.mp4"
        subtitle_name = f"clip-{index:02d}.srt"
        output_path = work_dir / filename
        subtitle_path = work_dir / subtitle_name
        has_captions = _write_clip_srt(segments, clip, subtitle_path)
        video_filter = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"
        if has_captions:
            subtitle_filter_path = str(subtitle_path).replace("\\", "\\\\").replace(":", "\\:")
            video_filter += (
                f",subtitles='{subtitle_filter_path}':"
                "force_style='FontName=Arial,FontSize=18,PrimaryColour=&H00FFFFFF,"
                "OutlineColour=&H80000000,BorderStyle=1,Outline=2,Shadow=1,"
                "Alignment=2,MarginV=120'"
            )
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-ss", str(clip["start"]), "-i", str(source_path),
             "-t", str(clip["end"] - clip["start"]),
             "-vf", video_filter,
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
             "-movflags", "+faststart", str(output_path)],
            check=True, capture_output=True, timeout=600
        )
        rendered.append({**clip, "filename": filename, "subtitle": subtitle_name if has_captions else None})
        progress("rendering", 65 + int(index / len(clips) * 30),
                 f"Rendered clip {index} of {len(clips)}.")
    zip_path = work_dir / "all-clips.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for item in rendered:
            archive.write(work_dir / item["filename"], arcname=item["filename"])
            if item.get("subtitle"):
                archive.write(work_dir / item["subtitle"], arcname=item["subtitle"])
        archive.writestr("clips.json", json.dumps(rendered, ensure_ascii=False, indent=2))
    source_path.unlink(missing_ok=True)
    progress("completed", 100, f"Ready: {len(rendered)} clips.")
    return rendered
