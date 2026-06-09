const ui = {
  folderInput: document.getElementById("folderInput"),
  demoButton: document.getElementById("demoButton"),
  status: document.getElementById("status"),
  aiMode: document.getElementById("aiMode"),
  folderName: document.getElementById("folderName"),
  scanHint: document.getElementById("scanHint"),
  healthScore: document.getElementById("healthScore"),
  healthMeter: document.getElementById("healthMeter"),
  storageWaste: document.getElementById("storageWaste"),
  storageWastePercent: document.getElementById("storageWastePercent"),
  duplicateFiles: document.getElementById("duplicateFiles"),
  duplicateWaste: document.getElementById("duplicateWaste"),
  importantDocs: document.getElementById("importantDocs"),
  importantFolders: document.getElementById("importantFolders"),
  archiveFiles: document.getElementById("archiveFiles"),
  archiveSize: document.getElementById("archiveSize"),
  hoardingScore: document.getElementById("hoardingScore"),
  chaosScore: document.getElementById("chaosScore"),
  leakPercent: document.getElementById("leakPercent"),
  insights: document.getElementById("insights"),
  leakBars: document.getElementById("leakBars"),
  duplicateRows: document.getElementById("duplicateRows"),
  duplicateSummary: document.getElementById("duplicateSummary"),
  importantSummary: document.getElementById("importantSummary"),
  importantList: document.getElementById("importantList"),
  memorySummary: document.getElementById("memorySummary"),
  memoryList: document.getElementById("memoryList"),
  zombieSummary: document.getElementById("zombieSummary"),
  archiveList: document.getElementById("archiveList"),
  chaosList: document.getElementById("chaosList")
};

const leakColors = ["#356aa0", "#bd4b45", "#c48a2c", "#687386", "#23715f"];

ui.folderInput.addEventListener("change", () => uploadFolder(Array.from(ui.folderInput.files || [])));
ui.demoButton.addEventListener("click", renderDemo);

checkBackend();
renderEmpty();

async function checkBackend() {
  try {
    const response = await fetch("/api/health");
    const data = await response.json();
    ui.status.textContent = data.ok ? "Ready" : "Unavailable";
    ui.aiMode.textContent = data.ai === "openai" ? "OpenAI classifier enabled" : "Local AI-style classifier enabled";
  } catch {
    ui.status.textContent = "Backend offline";
    ui.aiMode.textContent = "Start the Python app to scan folders";
  }
}

async function uploadFolder(files) {
  if (!files.length) return;

  const manifest = files.map(file => ({
    path: file.webkitRelativePath || file.name,
    lastModified: file.lastModified,
    size: file.size,
    type: file.type
  }));
  const folder = (manifest[0].path || "Selected folder").split("/")[0];
  const form = new FormData();
  files.forEach(file => form.append("files", file, file.webkitRelativePath || file.name));
  form.append("manifest", JSON.stringify(manifest));

  ui.folderName.textContent = folder;
  ui.status.textContent = "Uploading";
  ui.scanHint.textContent = `${files.length.toLocaleString()} files are being processed by Python.`;

  try {
    const response = await fetch("/api/scan", { method: "POST", body: form });
    if (!response.ok) throw new Error(await response.text());
    ui.status.textContent = "Complete";
    renderReport(await response.json());
  } catch (error) {
    ui.status.textContent = "Scan failed";
    ui.scanHint.textContent = "The backend could not complete this scan.";
    console.error(error);
  }
}

function renderReport(report) {
  const summary = report.summary;
  ui.scanHint.textContent = `${summary.file_count.toLocaleString()} files scanned by ${summary.ai_mode}.`;
  ui.aiMode.textContent = summary.ai_mode;
  ui.healthScore.textContent = `${summary.digital_health_score}/100`;
  ui.healthMeter.style.width = `${summary.digital_health_score}%`;
  ui.storageWaste.textContent = formatBytes(summary.storage_waste);
  ui.storageWastePercent.textContent = `${summary.storage_waste_percent}% of storage`;
  ui.duplicateFiles.textContent = summary.duplicate_files.toLocaleString();
  ui.duplicateWaste.textContent = `${formatBytes(summary.duplicate_waste)} recoverable`;
  ui.importantDocs.textContent = summary.forgotten_important_documents.toLocaleString();
  ui.importantFolders.textContent = `${summary.important_document_folders} folders`;
  ui.archiveFiles.textContent = summary.files_safe_to_archive.toLocaleString();
  ui.archiveSize.textContent = formatBytes(summary.archive_size);
  ui.hoardingScore.textContent = `${summary.digital_hoarding_score}/100`;
  ui.chaosScore.textContent = `${summary.folder_chaos_score}/100`;
  ui.leakPercent.textContent = `${report.storage_leaks.waste_percent}%`;
  ui.duplicateSummary.textContent = `${report.duplicates.length} clusters`;
  ui.importantSummary.textContent = `${summary.forgotten_important_documents} found`;
  ui.memorySummary.textContent = `${summary.lost_memory_files} found`;
  ui.zombieSummary.textContent = `${summary.zombie_files} stale`;

  ui.insights.innerHTML = report.insights.map(item => `<li>${escapeHtml(item)}</li>`).join("");
  renderLeaks(report.storage_leaks.rows);
  renderDuplicates(report.duplicates);
  renderFileList(ui.importantList, report.important_files, item => `${item.ai_label}: ${item.ai_reason}`);
  renderFileList(ui.memoryList, report.memory_files, item => `${ageText(item.age_days)} old - ${item.folder}`);
  renderFileList(ui.archiveList, report.archive_candidates, item => `${ageText(item.age_days)} old - ${formatBytes(item.size)}`);
  renderChaos(report.folder_chaos);
}

function renderLeaks(rows) {
  const max = Math.max(1, ...rows.map(row => row.size));
  ui.leakBars.innerHTML = rows.map((row, index) => `
    <div class="bar-row">
      <span>${escapeHtml(row.label)}</span>
      <div class="bar"><i style="width:${Math.max(2, row.size / max * 100)}%;background:${leakColors[index % leakColors.length]}"></i></div>
      <strong>${formatBytes(row.size)}</strong>
    </div>
  `).join("");
}

function renderDuplicates(groups) {
  ui.duplicateRows.innerHTML = groups.length ? groups.map(group => `
    <tr>
      <td><strong>${escapeHtml(group.name)}</strong></td>
      <td>${group.versions}</td>
      <td>${formatBytes(group.storage)}</td>
      <td>${escapeHtml(group.confidence)}</td>
      <td>${group.files.slice(0, 3).map(file => escapeHtml(file.path)).join("<br>")}</td>
    </tr>
  `).join("") : emptyRow("No duplicate or version clusters found.", 5);
}

function renderFileList(target, files, detail) {
  target.innerHTML = files.length ? files.slice(0, 10).map(file => `
    <li>
      <strong>${escapeHtml(file.name)}</strong>
      <span>${escapeHtml(detail(file))}</span>
      <span>${escapeHtml(file.path)}</span>
    </li>
  `).join("") : `<li><span>No matches found.</span></li>`;
}

function renderChaos(folders) {
  ui.chaosList.innerHTML = folders.length ? folders.map(folder => `
    <li>
      <strong>${escapeHtml(folder.folder)} - ${folder.score}/100</strong>
      <span>${folder.files} files</span>
    </li>
  `).join("") : `<li><span>No folder chaos detected.</span></li>`;
}

function renderDemo() {
  ui.folderName.textContent = "Sample Drive";
  ui.status.textContent = "Demo loaded";
  renderReport({
    summary: {
      file_count: 1934,
      total_size: 38400000000,
      digital_health_score: 82,
      digital_hoarding_score: 41,
      storage_waste: 11300000000,
      storage_waste_percent: 29,
      duplicate_files: 782,
      duplicate_waste: 92000000,
      forgotten_important_documents: 17,
      important_document_folders: 9,
      files_safe_to_archive: 314,
      archive_size: 6200000000,
      zombie_files: 428,
      folder_chaos_score: 22,
      lost_memory_files: 243,
      ai_mode: "Demo AI classifier"
    },
    insights: [
      "You have 14 versions of the same resume consuming 92 MB.",
      "428 files have not changed in over 2 years.",
      "37% of your storage is consumed by temporary, archive, screenshot, and download-heavy files.",
      "We found 17 important documents hidden across 9 folders.",
      "We found 243 old files that may have sentimental or professional value."
    ],
    storage_leaks: {
      waste_percent: 37,
      rows: [
        { label: "Videos", size: 15000000000, count: 81, percent: 39 },
        { label: "ZIP archives", size: 11000000000, count: 140, percent: 29 },
        { label: "Screenshots", size: 8000000000, count: 522, percent: 21 },
        { label: "Temporary files", size: 3200000000, count: 191, percent: 8 },
        { label: "Downloads", size: 1700000000, count: 210, percent: 4 }
      ]
    },
    duplicates: [
      { name: "Resume", versions: 14, storage: 92000000, confidence: "AI name match", files: [{ path: "Downloads/Resume.pdf" }, { path: "Downloads/Resume_Final.pdf" }, { path: "Downloads/Resume_Latest.pdf" }] }
    ],
    important_files: [
      { name: "passport.pdf", path: "Documents/Personal/ID/passport.pdf", ai_label: "Identity document", ai_reason: "High-value personal document hidden deep in folders." },
      { name: "internship_certificate.pdf", path: "College/Certificates/internship_certificate.pdf", ai_label: "Career proof", ai_reason: "Professional certificate likely worth preserving." }
    ],
    memory_files: [
      { name: "college_farewell_001.jpg", path: "Photos/College/college_farewell_001.jpg", folder: "Photos/College", age_days: 1642, size: 6400000 }
    ],
    archive_candidates: [
      { name: "Project_Final.zip", path: "Desktop/Project_Final.zip", folder: "Desktop", age_days: 1100, size: 920000000 }
    ],
    folder_chaos: [
      { folder: "Desktop", files: 88, score: 22 },
      { folder: "Downloads", files: 420, score: 35 }
    ]
  });
}

function renderEmpty() {
  ui.duplicateRows.innerHTML = emptyRow("Upload a folder to begin.", 5);
  ui.insights.innerHTML = `<li>Waiting for a Python backend scan.</li>`;
  ui.leakBars.innerHTML = "";
  ui.importantList.innerHTML = `<li><span>No report yet.</span></li>`;
  ui.memoryList.innerHTML = `<li><span>No report yet.</span></li>`;
  ui.archiveList.innerHTML = `<li><span>No report yet.</span></li>`;
  ui.chaosList.innerHTML = `<li><span>No report yet.</span></li>`;
}

function formatBytes(bytes) {
  if (!bytes) return "0 MB";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  return `${value >= 10 || index < 2 ? value.toFixed(0) : value.toFixed(1)} ${units[index]}`;
}

function ageText(days) {
  if (days < 365) return `${days} days`;
  const years = days / 365;
  return `${years.toFixed(years >= 10 ? 0 : 1)} years`;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function emptyRow(message, colspan) {
  return `<tr><td colspan="${colspan}">${escapeHtml(message)}</td></tr>`;
}
