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
      method: "POST",
      headers: { "Content-Type": "application/json" },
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
