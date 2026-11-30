const youtubeForm = document.getElementById("youtube-form");
const youtubeButton = document.getElementById("youtube-button");
const youtubeMessage = document.getElementById("youtube-message");
const playerWrap = document.getElementById("youtube-player-wrap");
const player = document.getElementById("youtube-player");
const details = document.getElementById("youtube-details");

youtubeForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const url = document.getElementById("youtube-url").value.trim();
  youtubeButton.disabled = true;
  youtubeButton.textContent = "Checking video…";
  youtubeMessage.textContent = "Loading public YouTube details…";
  playerWrap.classList.add("hidden");
  details.classList.add("hidden");
  try {
    const response = await fetch("/api/youtube/analyze", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Could not analyze this link.");
    document.getElementById("youtube-title").textContent = data.title;
    document.getElementById("youtube-channel").textContent = data.channel ? "By " + data.channel : "";
    document.getElementById("youtube-thumbnail").src = data.thumbnail;
    document.getElementById("youtube-watch").href = data.watch_url;
    player.src = data.embed_url;
    details.classList.remove("hidden");
    playerWrap.classList.remove("hidden");
    youtubeMessage.textContent = data.message;
  } catch (error) {
    youtubeMessage.textContent = error.message;
  } finally {
    youtubeButton.disabled = false;
    youtubeButton.textContent = "Analyze video";
  }
});

const aiForm = document.getElementById("ai-form");
const aiButton = document.getElementById("ai-button");
const progressWrap = document.getElementById("ai-progress");
const stageLabel = document.getElementById("ai-stage");
const percentLabel = document.getElementById("ai-percent");
const progressBar = document.getElementById("ai-progress-bar");
const aiMessage = document.getElementById("ai-message");
let activePoll = null;

aiForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (activePoll) clearTimeout(activePoll);
  const sourceUrl = document.getElementById("source-url").value.trim();
  aiButton.disabled = true;
  aiButton.textContent = "Starting AI analysis…";
  progressWrap.classList.remove("hidden");
  document.getElementById("ai-results").classList.add("hidden");
  aiMessage.textContent = "Connecting to the authorized video source…";
  try {
    const response = await fetch("/api/ai-clips", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source_url: sourceUrl })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Could not start AI analysis.");
    pollJob(data.status_url);
  } catch (error) {
    aiMessage.textContent = error.message;
    aiButton.disabled = false;
    aiButton.textContent = "Find highlights & create captioned clips";
  }
});

async function pollJob(statusUrl) {
  try {
    const response = await fetch(statusUrl);
    const job = await response.json();
    if (!response.ok) throw new Error(job.error || "Could not read job status.");
    stageLabel.textContent = (job.stage || "working").replaceAll("_", " ");
    percentLabel.textContent = (job.progress || 0) + "%";
    progressBar.style.width = (job.progress || 0) + "%";
    aiMessage.textContent = job.message || "Processing…";
    if (job.status === "completed") {
      renderAiResults(job);
      aiButton.disabled = false;
      aiButton.textContent = "Find highlights & create captioned clips";
      return;
    }
    if (job.status === "failed") {
      aiButton.disabled = false;
      aiButton.textContent = "Try again";
      return;
    }
    activePoll = setTimeout(() => pollJob(statusUrl), 3000);
  } catch (error) {
    aiMessage.textContent = error.message;
    aiButton.disabled = false;
    aiButton.textContent = "Try again";
  }
}

function renderAiResults(job) {
  const results = document.getElementById("ai-results");
  const list = document.getElementById("ai-clip-list");
  list.replaceChildren();
  document.getElementById("ai-results-title").textContent = `Created ${job.clips.length} captioned highlights`;
  job.clips.forEach((clip, index) => {
    const card = document.createElement("article");
    card.className = "clip-card";
    const heading = document.createElement("strong");
    heading.textContent = `${index + 1}. ${clip.title}`;
    const timing = document.createElement("span");
    timing.textContent = `${formatTime(clip.start)} – ${formatTime(clip.end)} · ${Math.round(clip.end - clip.start)} sec`;
    const reason = document.createElement("p");
    reason.textContent = clip.reason || "AI-selected highlight";
    const preview = document.createElement("video");
    preview.src = clip.preview_url;
    preview.controls = true;
    preview.playsInline = true;
    preview.className = "ai-clip-preview";
    const download = document.createElement("a");
    download.href = clip.download_url;
    download.className = "button";
    download.textContent = "Download captioned MP4";
    card.append(heading, timing, reason, preview, download);
    list.append(card);
  });
  document.getElementById("ai-zip-link").href = job.zip_url;
  results.classList.remove("hidden");
  results.scrollIntoView({ behavior: "smooth" });
}

function formatTime(seconds) {
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

const fileInput = document.getElementById("video-file");
fileInput.addEventListener("change", () => {
  const file = fileInput.files[0];
  document.getElementById("file-label").textContent = file ? file.name : "Choose a video file";
});

const clipForm = document.getElementById("clip-form");
clipForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = fileInput.files[0];
  const start = Number(document.getElementById("start-time").value);
  const end = Number(document.getElementById("end-time").value);
  const message = document.getElementById("clip-message");
  const button = document.getElementById("create-button");
  if (!file) { message.textContent = "Choose a source video first."; return; }
  if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end <= start || end - start > 180) {
    message.textContent = "Choose a valid clip range of up to 180 seconds."; return;
  }
  const formData = new FormData(clipForm);
  button.disabled = true;
  button.textContent = "Processing…";
  message.textContent = "Generating your vertical video. Keep this page open.";
  try {
    const response = await fetch("/api/create-clip", { method: "POST", body: formData });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Clip generation failed.");
    document.getElementById("clip-preview").src = data.preview_url;
    document.getElementById("download-link").href = data.download_url;
    document.getElementById("result-panel").classList.remove("hidden");
    message.textContent = "Your clip is ready.";
  } catch (error) {
    message.textContent = error.message;
  } finally {
    button.disabled = false;
    button.textContent = "Generate one vertical MP4";
  }
});
