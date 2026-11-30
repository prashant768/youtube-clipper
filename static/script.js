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
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: document.getElementById("youtube-url").value })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Could not load this URL.");

    player.src = data.embed_url;
    playerWrap.classList.remove("hidden");
    youtubeMessage.textContent = "Video loaded. Use the player to preview it.";
  } catch (error) {
    youtubeMessage.textContent = error.message;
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

  if (!file) {
    message.textContent = "Choose a source video first.";
    return;
  }
  if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end <= start || end - start > 180) {
    message.textContent = "Choose a valid clip range of up to 180 seconds.";
    return;
  }

  const formData = new FormData(clipForm);
  button.disabled = true;
  button.textContent = "Processing…";
  message.textContent = "Generating your vertical video. Keep this page open.";

  try {
    const response = await fetch("/api/create-clip", { method: "POST", body: formData });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Clip generation failed.");

    const resultPanel = document.getElementById("result-panel");
    const preview = document.getElementById("clip-preview");
    const download = document.getElementById("download-link");

    preview.src = data.preview_url;
    download.href = data.download_url;
    resultPanel.classList.remove("hidden");
    message.textContent = "Your clip is ready.";
    resultPanel.scrollIntoView({ behavior: "smooth" });
  } catch (error) {
    message.textContent = error.message;
  } finally {
    button.disabled = false;
    button.textContent = "Generate vertical MP4";
  }
});
