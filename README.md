# ClipMaker

Flask + FFmpeg application that analyzes an authorized video source, finds spoken highlights with OpenAI, renders vertical captioned MP4 clips, and packages them into a ZIP.

## Supported video sources

- A direct HTTPS MP4/MOV/M4V URL.
- An individual Google Drive video file share URL. The file must be shared as **Anyone with the link – Viewer**.
- A YouTube URL is used only for the official embedded preview and public metadata. It is not a downloadable source for MP4 rendering.

Only process videos you own or have permission to edit.

## Render environment variables

Configure these in the Render service dashboard:

- `OPENAI_API_KEY`: OpenAI API key with API billing/credits enabled. A ChatGPT subscription is separate from API usage.
- `GOOGLE_DRIVE_API_KEY`: Google Cloud API key for a project where the Google Drive API is enabled. Restrict the key to the Google Drive API. Do not put the key in frontend code or commit it to GitHub.
- `FLASK_SECRET_KEY`: generated automatically by the Render blueprint.

## Google Drive setup

1. In Google Cloud Console, create or select a project.
2. Enable **Google Drive API** for that project.
3. Create an API key under APIs & Services → Credentials.
4. Restrict the key to the Google Drive API. Since requests originate from Render's server, do not use a browser referrer restriction.
5. Add the key in Render as `GOOGLE_DRIVE_API_KEY`.
6. In Google Drive, open the individual original video file → Share → General access → **Anyone with the link – Viewer**.
7. Paste that file's share link into ClipMaker. Folder links and private files are not supported.

The app uses the Drive API media endpoint to retrieve the publicly shared original file. The configured API key stays on the server.

## OpenAI setup

1. Create an API key in the OpenAI developer platform.
2. Add it to Render as `OPENAI_API_KEY`.
3. Ensure the API project has billing/credits enabled. ChatGPT plan access does not include API credits.

## Processing

- Audio transcription: `whisper-1`.
- Highlight selection: `gpt-4o-mini`.
- Video processing: FFmpeg.
- Clips: 30–50 seconds, vertical 1080×1920, with burned-in subtitles when speech is detected.
- Source download limit: 2 GB.

## Deployment

The Render blueprint uses Docker, installs FFmpeg, and exposes `/health` as its health check. Pushes to the connected GitHub branch trigger deployment when auto-deploy is enabled.

**Important:** The current in-memory job queue and local output directory are suitable only for a prototype. Render free instances have ephemeral storage and may restart; use persistent object storage and a durable job queue before production use.
