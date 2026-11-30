import os
import re
import secrets
import subprocess
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse, parse_qs, urlencode

from flask import Flask, jsonify, render_template, request, send_file, url_for
from werkzeug.utils import secure_filename
import requests

from ai_clipper import process_video_url

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
OUTPUT_DIR = BASE_DIR / "output"
UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".m4v"}
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
JOBS = {}
JOBS_LOCK = threading.Lock()
EXECUTOR = ThreadPoolExecutor(max_workers=1)


def extract_youtube_id(value):
    try:
        parsed = urlparse(value.strip())
        host = (parsed.hostname or "").lower()
        video_id = None
        if host in {"youtu.be", "www.youtu.be"}:
            video_id = parsed.path.strip("/").split("/")[0]
        elif host in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
            if parsed.path == "/watch":
                video_id = parse_qs(parsed.query).get("v", [None])[0]
            elif parsed.path.startswith(("/embed/", "/shorts/")):
                parts = parsed.path.strip("/").split("/")
                if len(parts) >= 2:
                    video_id = parts[1]
        return video_id if video_id and VIDEO_ID_RE.fullmatch(video_id) else None
    except (ValueError, AttributeError, IndexError):
        return None


def _set_job(job_id, **values):
    with JOBS_LOCK:
        if job_id in JOBS:
            JOBS[job_id].update(values)


def _run_ai_job(job_id, source_url):
    job_dir = OUTPUT_DIR / job_id
    def progress(stage, percent, message):
        _set_job(job_id, stage=stage, progress=percent, message=message)
    try:
        clips = process_video_url(source_url, job_dir, progress)
        for clip in clips:
            clip["download_url"] = f"/ai-clip/{job_id}/{clip['filename']}"
            clip["preview_url"] = f"/ai-preview/{job_id}/{clip['filename']}"
        _set_job(job_id, status="completed", stage="completed", progress=100,
                 message=f"Created {len(clips)} captioned clips.", clips=clips,
                 zip_url=f"/ai-download/{job_id}")
    except Exception as exc:
        app.logger.exception("AI clipping job failed: %s", job_id)
        _set_job(job_id, status="failed", stage="failed", message=str(exc))


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/youtube/validate")
def validate_youtube():
    data = request.get_json(silent=True) or {}
    raw_url = data.get("url", "")
    if not isinstance(raw_url, str):
        return jsonify(error="Enter a valid YouTube URL."), 400
    video_id = extract_youtube_id(raw_url)
    if not video_id:
        return jsonify(error="That YouTube URL is not valid or supported."), 400
    return jsonify(success=True, video_id=video_id,
                   embed_url=f"https://www.youtube.com/embed/{video_id}")


@app.post("/api/youtube/analyze")
def analyze_youtube():
    """Return public YouTube metadata and an official embedded preview only."""
    data = request.get_json(silent=True) or {}
    raw_url = data.get("url", "")
    if not isinstance(raw_url, str):
        return jsonify(error="Enter a valid YouTube URL."), 400
    video_id = extract_youtube_id(raw_url)
    if not video_id:
        return jsonify(error="That YouTube URL is not valid or supported."), 400

    canonical_url = f"https://www.youtube.com/watch?v={video_id}"
    endpoint = "https://www.youtube.com/oembed?" + urlencode({
        "url": canonical_url, "format": "json"
    })
    try:
        response = requests.get(endpoint, timeout=(5, 12))
        response.raise_for_status()
        metadata = response.json()
    except (requests.RequestException, ValueError):
        return jsonify(error="YouTube metadata is unavailable. The video may be private, removed, or not embeddable."), 422

    return jsonify(
        success=True,
        video_id=video_id,
        title=metadata.get("title", "YouTube video"),
        channel=metadata.get("author_name", ""),
        thumbnail=metadata.get("thumbnail_url", ""),
        embed_url=f"https://www.youtube.com/embed/{video_id}",
        watch_url=canonical_url,
        analysis_status="metadata_only",
        message="Preview and public metadata loaded. Automatic highlight extraction and captioned MP4 export are not available from a YouTube link alone."
    )


@app.post("/api/ai-clips")
def create_ai_clips():
    data = request.get_json(silent=True) or {}
    source_url = data.get("source_url", "")
    if not isinstance(source_url, str) or not source_url.startswith("https://"):
        return jsonify(error="Enter a direct HTTPS video URL for a source you are authorized to process."), 400
    if extract_youtube_id(source_url):
        return jsonify(error="A YouTube watch/share link cannot be rendered as an MP4 by the official API. Supply the authorized original video file URL instead."), 400
    if not os.environ.get("OPENAI_API_KEY"):
        return jsonify(error="AI is not configured yet. Add OPENAI_API_KEY in Render Environment Variables."), 503
    job_id = uuid.uuid4().hex
    with JOBS_LOCK:
        JOBS[job_id] = {"status": "queued", "stage": "queued", "progress": 0,
                        "message": "Your video is queued for analysis."}
    EXECUTOR.submit(_run_ai_job, job_id, source_url)
    return jsonify(success=True, job_id=job_id, status_url=url_for("ai_job_status", job_id=job_id)), 202


@app.get("/api/ai-clips/<job_id>")
def ai_job_status(job_id):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if not job:
        return jsonify(error="Job not found. Jobs are temporary and may be lost after a server restart."), 404
    return jsonify(job)


@app.get("/ai-preview/<job_id>/<filename>")
def preview_ai_clip(job_id, filename):
    if not re.fullmatch(r"[a-f0-9]{32}", job_id):
        return "Clip not found.", 404
    if not re.fullmatch(r"clip-\d{2}\.mp4", filename):
        return "Clip not found.", 404
    path = OUTPUT_DIR / job_id / filename
    if not path.is_file():
        return "Clip not found.", 404
    return send_file(path, mimetype="video/mp4", as_attachment=False)


@app.get("/ai-clip/<job_id>/<filename>")
def download_ai_clip(job_id, filename):
    if not re.fullmatch(r"[a-f0-9]{32}", job_id):
        return "Clip not found.", 404
    if not re.fullmatch(r"clip-\d{2}\.mp4", filename):
        return "Clip not found.", 404
    path = OUTPUT_DIR / job_id / filename
    if not path.is_file():
        return "Clip not found.", 404
    return send_file(path, mimetype="video/mp4", as_attachment=True,
                     download_name=filename)


@app.get("/ai-download/<job_id>")
def download_ai_zip(job_id):
    path = OUTPUT_DIR / job_id / "all-clips.zip"
    if not path.is_file():
        return "Clip package not found.", 404
    return send_file(path, mimetype="application/zip", as_attachment=True,
                     download_name="youtube-ai-highlights.zip")


@app.post("/api/create-clip")
def create_clip():
    source = request.files.get("video")
    if not source or not source.filename:
        return jsonify(error="Choose a source video file first."), 400
    extension = Path(secure_filename(source.filename)).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        return jsonify(error="Supported formats: MP4, MOV and M4V."), 400
    try:
        start = float(request.form.get("start", "0"))
        end = float(request.form.get("end", "0"))
    except ValueError:
        return jsonify(error="Start and end must be valid numbers."), 400
    if start < 0 or end <= start or end - start > 180:
        return jsonify(error="Choose a valid range of up to 180 seconds."), 400
    source_path = UPLOAD_DIR / f"{uuid.uuid4().hex}{extension}"
    output_name = f"{uuid.uuid4().hex}.mp4"
    output_path = OUTPUT_DIR / output_name
    try:
        source.save(source_path)
        command = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-ss", str(start), "-i", str(source_path), "-t", str(end - start),
            "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart", str(output_path)
        ]
        subprocess.run(command, check=True, capture_output=True, timeout=600)
        return jsonify(success=True, filename=output_name,
                       preview_url=url_for("preview_clip", filename=output_name),
                       download_url=url_for("download_clip", filename=output_name))
    except FileNotFoundError:
        app.logger.exception("FFmpeg is not installed")
        return jsonify(error="Video processor is unavailable on this server."), 500
    except subprocess.TimeoutExpired:
        output_path.unlink(missing_ok=True)
        return jsonify(error="Processing timed out. Try a shorter or smaller video."), 408
    except subprocess.CalledProcessError:
        output_path.unlink(missing_ok=True)
        app.logger.exception("FFmpeg failed")
        return jsonify(error="Could not process this video. Check the file and timestamps."), 400
    finally:
        source_path.unlink(missing_ok=True)


def safe_output_path(filename):
    if not filename or Path(filename).name != filename or not filename.endswith(".mp4"):
        return None
    path = OUTPUT_DIR / filename
    return path if path.is_file() else None


@app.get("/preview/<filename>")
def preview_clip(filename):
    path = safe_output_path(filename)
    if not path:
        return "Clip not found.", 404
    return send_file(path, mimetype="video/mp4", as_attachment=False)


@app.get("/download/<filename>")
def download_clip(filename):
    path = safe_output_path(filename)
    if not path:
        return "Clip not found.", 404
    return send_file(path, mimetype="video/mp4", as_attachment=True,
                     download_name="youtube-short.mp4")


@app.get("/health")
def health():
    return jsonify(status="ok")


@app.errorhandler(413)
def too_large(_error):
    return jsonify(error="File is too large. Maximum upload size is 200 MB."), 413


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
