const youtubeForm = document.getElementById("youtube-form");
const youtubeMessage = document.getElementById("youtube-message");
const playerWrap = document.getElementById("youtube-player-wrap");
const player = document.getElementById("youtube-player");

youtubeForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  youtubeMessage.textContent = "Checking link…";
  playerWrap.classList.add("hidden");
  try {
    const response = await fetch("/api/youtube/validate", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: document.getElementById("youtube-url").value })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Could not load this URL.");
    player.src = data.embed_url;
    playerWrap.classList.remove("hidden");
    youtubeMessage.textContent = "Preview loaded. For AI processing, provide the authorized direct source URL below.";
  } catch (error) { youtubeMessage.textContent = error.message; }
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
  aiMessage.textContent = "Submitting your authorized video source.";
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
    aiButton.textContent = "Find highlights and create clips";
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
      aiButton.textContent = "Find highlights and create clips";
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
  document.getElementById("ai-results-title").textContent = `Created ${job.clips.length} AI highlights`;
  job.clips.forEach((clip, index) => {
    const card = document.createElement("article");
    card.className = "clip-card";
    const heading = document.createElement("strong");
    heading.textContent = `${index + 1}. ${clip.title}`;
    const timing = document.createElement("span");
    timing.textContent = `${formatTime(clip.start)} – ${formatTime(clip.end)} · ${Math.round(clip.end - clip.start)} sec`;
    const reason = document.createElement("p");
    reason.textContent = clip.reason;
    const link = document.createElement("a");
    link.href = `/ai-download/${encodeURIComponent(new URL(job.zip_url, location.origin).pathname.split("/").pop())}`;
    link.textContent = "Download all clips in ZIP";
    link.className = "hint";
    card.append(heading, timing, reason);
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
  } catch (error) { message.textContent = error.message; }
  finally { button.disabled = false; button.textContent = "Generate one vertical MP4"; }
});
