import json
import os
import re
import secrets
import subprocess
import uuid
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from flask import Flask, jsonify, render_template, request, send_file, session, redirect, url_for
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "change-this-before-deploying")
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
OUTPUT_DIR = BASE_DIR / "output"
UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".m4v"}
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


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

    return jsonify(
        success=True,
        video_id=video_id,
        embed_url=f"https://www.youtube.com/embed/{video_id}"
    )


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
            "-ss", str(start), "-i", str(source_path),
            "-t", str(end - start),
            "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart", str(output_path)
        ]
        subprocess.run(command, check=True, capture_output=True, timeout=600)

        return jsonify(
            success=True,
            filename=output_name,
            preview_url=url_for("preview_clip", filename=output_name),
            download_url=url_for("download_clip", filename=output_name)
        )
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
    return send_file(path, mimetype="video/mp4", as_attachment=True, download_name="youtube-short.mp4")


@app.get("/health")
def health():
    return jsonify(status="ok")


@app.errorhandler(413)
def too_large(_error):
    return jsonify(error="File is too large. Maximum upload size is 200 MB."), 413


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
