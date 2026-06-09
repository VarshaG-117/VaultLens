from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
import urllib.request
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles


BASE_DIR = Path(__file__).resolve().parents[1]
FRONTEND_DIR = BASE_DIR / "frontend"
DAY_MS = 24 * 60 * 60 * 1000
TWO_YEARS = 730
FOUR_YEARS = 1460

IMPORTANT_WORDS = {
    "passport",
    "visa",
    "aadhaar",
    "aadhar",
    "pan",
    "license",
    "licence",
    "marksheet",
    "transcript",
    "certificate",
    "degree",
    "resume",
    "cv",
    "offer",
    "internship",
    "tax",
    "itr",
    "insurance",
    "medical",
    "birth",
    "bank",
    "statement",
    "contract",
}

MEMORY_WORDS = {
    "college",
    "school",
    "trip",
    "vacation",
    "family",
    "birthday",
    "farewell",
    "presentation",
    "project",
    "portfolio",
    "photo",
    "photos",
    "memories",
    "wedding",
    "album",
    "convocation",
    "graduation",
}

DOCUMENT_EXTS = {"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt"}
MEDIA_EXTS = {"jpg", "jpeg", "png", "heic", "webp", "mp4", "mov", "avi", "mkv", "webm"}
VIDEO_EXTS = {"mp4", "mov", "avi", "mkv", "webm"}
ARCHIVE_EXTS = {"zip", "rar", "7z", "tar", "gz"}


@dataclass
class FileSignal:
    name: str
    path: str
    folder: str
    extension: str
    size: int
    modified_at: int
    age_days: int
    depth: int
    sha256: str
    normalized_name: str
    important_score: int
    memory_score: int
    archive_score: int
    category: str
    ai_label: str
    ai_reason: str


app = FastAPI(title="VaultLens AI Backend", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "ok": True,
        "ai": "openai" if os.getenv("OPENAI_API_KEY") else "local",
        "message": "VaultLens backend is running",
    }


@app.post("/api/scan")
async def scan_folder(
    files: list[UploadFile] = File(...),
    manifest: str = Form(...),
) -> dict[str, Any]:
    try:
        metadata = json.loads(manifest)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Invalid folder manifest") from exc

    if len(files) != len(metadata):
        raise HTTPException(status_code=400, detail="Uploaded files and metadata do not match")

    now_ms = int(time.time() * 1000)
    raw_signals: list[FileSignal] = []

    for upload, meta in zip(files, metadata):
        content = await upload.read()
        relative_path = clean_path(meta.get("path") or upload.filename or "unknown")
        name = Path(relative_path).name
        modified_at = int(meta.get("lastModified") or now_ms)
        size = len(content)
        extension = extension_of(name)
        sha256 = hashlib.sha256(content).hexdigest()
        raw_signals.append(
            build_file_signal(
                name=name,
                path=relative_path,
                size=size,
                modified_at=modified_at,
                extension=extension,
                sha256=sha256,
                now_ms=now_ms,
            )
        )

    ai_labels = classify_with_ai(raw_signals)
    signals = apply_ai_labels(raw_signals, ai_labels)
    return build_report(signals)


def build_file_signal(
    name: str,
    path: str,
    size: int,
    modified_at: int,
    extension: str,
    sha256: str,
    now_ms: int,
) -> FileSignal:
    lower = f"{name} {path}".lower()
    depth = max(0, len(path.split("/")) - 1)
    folder = str(Path(path).parent)
    if folder == ".":
        folder = "Root"

    important_hits = sum(1 for word in IMPORTANT_WORDS if word in lower)
    memory_hits = sum(1 for word in MEMORY_WORDS if word in lower)
    age_days = max(0, int((now_ms - modified_at) / DAY_MS))
    is_document = extension in DOCUMENT_EXTS
    is_media = extension in MEDIA_EXTS
    is_archive = extension in ARCHIVE_EXTS
    temporary = bool(re.search(r"(^|[_\-\s.])(tmp|temp|cache|backup|bak|old|copy)([_\-\s.]|$)", name.lower()))
    versioned = bool(re.search(r"(final|latest|v\d+|copy|\(\d+\)|_\d+|draft|new)", name, re.I))

    important_score = clamp_int(important_hits * 34 + (18 if is_document else 0) + (12 if depth >= 3 else 0) + (8 if age_days > 365 else 0))
    memory_score = clamp_int(memory_hits * 28 + (22 if is_media else 0) + (24 if age_days >= FOUR_YEARS else 12 if age_days >= TWO_YEARS else 0))
    archive_score = clamp_int(
        (42 if age_days >= TWO_YEARS else 0)
        + (22 if is_archive else 0)
        + (18 if temporary else 0)
        + (10 if versioned else 0)
        + (8 if size > 100 * 1024 * 1024 else 0)
        - (35 if important_score > 70 else 0)
    )

    return FileSignal(
        name=name,
        path=path,
        folder=folder,
        extension=extension,
        size=size,
        modified_at=modified_at,
        age_days=age_days,
        depth=depth,
        sha256=sha256,
        normalized_name=normalize_name(name),
        important_score=important_score,
        memory_score=memory_score,
        archive_score=archive_score,
        category=local_category(name, path, extension),
        ai_label="Local classifier",
        ai_reason="Classified from filename, extension, age, folder depth, and file size.",
    )


def classify_with_ai(files: list[FileSignal]) -> dict[str, dict[str, str]]:
    api_key = os.getenv("OPENAI_API_KEY")
    candidates = sorted(
        files,
        key=lambda item: max(item.important_score, item.memory_score, item.archive_score),
        reverse=True,
    )[:60]

    if not api_key or not candidates:
        return {}

    prompt_items = [
        {
            "path": item.path,
            "extension": item.extension,
            "size_mb": round(item.size / 1024 / 1024, 2),
            "age_days": item.age_days,
            "local_category": item.category,
        }
        for item in candidates
    ]
    body = {
        "model": os.getenv("VAULTLENS_AI_MODEL", "gpt-4.1-mini"),
        "input": [
            {
                "role": "system",
                "content": (
                    "You classify user files for a privacy-first storage cleanup app. "
                    "Use only metadata. Return compact JSON with keys: files. "
                    "Each file must include path, label, reason, and value where value is one of "
                    "important, memory, duplicate_candidate, archive_candidate, storage_leak, normal."
                ),
            },
            {"role": "user", "content": json.dumps(prompt_items)},
        ],
        "text": {"format": {"type": "json_object"}},
    }

    request = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
        text = extract_response_text(payload)
        parsed = json.loads(text)
    except Exception:
        return {}

    labels: dict[str, dict[str, str]] = {}
    for item in parsed.get("files", []):
        path = item.get("path")
        if path:
            labels[path] = {
                "label": str(item.get("label") or "AI classified"),
                "reason": str(item.get("reason") or "AI reviewed this file metadata."),
                "value": str(item.get("value") or "normal"),
            }
    return labels


def extract_response_text(payload: dict[str, Any]) -> str:
    texts: list[str] = []
    for item in payload.get("output", []):
        for content in item.get("content", []):
            if content.get("type") in {"output_text", "text"} and content.get("text"):
                texts.append(content["text"])
    return "\n".join(texts)


def apply_ai_labels(files: list[FileSignal], labels: dict[str, dict[str, str]]) -> list[FileSignal]:
    for item in files:
        label = labels.get(item.path)
        if not label:
            continue
        item.ai_label = label["label"]
        item.ai_reason = label["reason"]
        value = label["value"]
        if value == "important":
            item.important_score = max(item.important_score, 88)
        elif value == "memory":
            item.memory_score = max(item.memory_score, 84)
        elif value in {"archive_candidate", "storage_leak"}:
            item.archive_score = max(item.archive_score, 76)
    return files


def build_report(files: list[FileSignal]) -> dict[str, Any]:
    total_size = sum(item.size for item in files)
    duplicate_groups = find_duplicate_groups(files)
    duplicate_file_count = sum(len(group["files"]) for group in duplicate_groups)
    duplicate_waste = sum(max(0, sum(file["size"] for file in group["files"]) - max(file["size"] for file in group["files"])) for group in duplicate_groups)
    important_files = sorted([item for item in files if item.important_score >= 45], key=lambda item: item.important_score, reverse=True)
    memory_files = sorted([item for item in files if item.memory_score >= 45 and item.age_days >= TWO_YEARS], key=lambda item: (item.memory_score, item.age_days), reverse=True)
    stale_files = [item for item in files if item.age_days >= TWO_YEARS]
    archive_files = sorted([item for item in files if item.archive_score >= 55], key=lambda item: (item.archive_score, item.size), reverse=True)
    leaks = storage_leaks(files, total_size)
    folder_chaos = folder_chaos_scores(files)
    archive_size = sum(item.size for item in archive_files)
    waste_size = min(total_size, duplicate_waste + archive_size + leaks["waste_size"])
    waste_ratio = min(1, waste_size / total_size) if total_size else 0
    duplicate_ratio = duplicate_file_count / len(files) if files else 0
    old_ratio = len(stale_files) / len(files) if files else 0
    depth_penalty = min(1, average([item.depth for item in files]) / 12) if files else 0
    hoarding_score = round(min(1, duplicate_ratio * 0.32 + old_ratio * 0.38 + waste_ratio * 0.22 + depth_penalty * 0.08) * 100)
    health_score = max(0, min(100, round(100 - hoarding_score + min(8, len(important_files)))))
    chaos_score = round(average([folder["score"] for folder in folder_chaos])) if folder_chaos else 0

    return {
        "summary": {
            "file_count": len(files),
            "total_size": total_size,
            "digital_health_score": health_score,
            "digital_hoarding_score": hoarding_score,
            "storage_waste": waste_size,
            "storage_waste_percent": round(waste_ratio * 100),
            "duplicate_files": duplicate_file_count,
            "duplicate_waste": duplicate_waste,
            "forgotten_important_documents": len(important_files),
            "important_document_folders": len({item.folder for item in important_files}),
            "files_safe_to_archive": len(archive_files),
            "archive_size": archive_size,
            "zombie_files": len(stale_files),
            "folder_chaos_score": chaos_score,
            "lost_memory_files": len(memory_files),
            "ai_mode": "OpenAI metadata classifier" if os.getenv("OPENAI_API_KEY") else "Local AI-style classifier",
        },
        "insights": [
            f"{duplicate_file_count} duplicate or versioned files are consuming {format_bytes(duplicate_waste)}.",
            f"{len(stale_files)} files have not changed in over 2 years.",
            f"{leaks['waste_percent']}% of storage is concentrated in leak-prone categories.",
            f"{len(important_files)} important documents are hidden across {len({item.folder for item in important_files})} folders.",
            f"{len(memory_files)} old files may have sentimental or professional value.",
        ],
        "duplicates": duplicate_groups[:25],
        "storage_leaks": leaks,
        "important_files": [public_file(item) for item in important_files[:30]],
        "memory_files": [public_file(item) for item in memory_files[:30]],
        "archive_candidates": [public_file(item) for item in archive_files[:40]],
        "folder_chaos": folder_chaos,
    }


def find_duplicate_groups(files: list[FileSignal]) -> list[dict[str, Any]]:
    exact: dict[str, list[FileSignal]] = defaultdict(list)
    fuzzy: dict[str, list[FileSignal]] = defaultdict(list)
    for item in files:
        exact[item.sha256].append(item)
        fuzzy[f"{item.normalized_name}.{item.extension}"].append(item)

    groups: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for grouped in list(exact.values()) + list(fuzzy.values()):
        unique = {item.path: item for item in grouped}
        if len(unique) < 2:
            continue
        paths = set(unique)
        if paths.issubset(seen_paths):
            continue
        seen_paths.update(paths)
        items = sorted(unique.values(), key=lambda item: item.size, reverse=True)
        groups.append(
            {
                "name": title_case(items[0].normalized_name or Path(items[0].name).stem),
                "versions": len(items),
                "storage": sum(item.size for item in items),
                "waste": max(0, sum(item.size for item in items) - max(item.size for item in items)),
                "confidence": "Exact hash" if len({item.sha256 for item in items}) == 1 else "AI name match",
                "files": [public_file(item) for item in items[:8]],
            }
        )

    return sorted(groups, key=lambda item: item["storage"], reverse=True)


def storage_leaks(files: list[FileSignal], total_size: int) -> dict[str, Any]:
    buckets = {
        "Screenshots": [item for item in files if re.search(r"screenshot|screen shot|img_\d{4}|image\s?\d+", item.name, re.I)],
        "Videos": [item for item in files if item.extension in VIDEO_EXTS],
        "ZIP archives": [item for item in files if item.extension in ARCHIVE_EXTS],
        "Temporary files": [item for item in files if re.search(r"tmp|temp|cache|backup|bak|old|copy", item.name, re.I) or item.extension in {"tmp", "log", "cache"}],
        "Downloads": [item for item in files if "download" in item.path.lower()],
    }
    rows = []
    for label, items in buckets.items():
        size = sum(item.size for item in items)
        rows.append(
            {
                "label": label,
                "count": len(items),
                "size": size,
                "percent": round(size / total_size * 100) if total_size else 0,
            }
        )
    rows.sort(key=lambda item: item["size"], reverse=True)
    waste_size = sum(item["size"] for item in rows if item["label"] in {"Screenshots", "ZIP archives", "Temporary files", "Downloads"})
    return {
        "rows": rows,
        "waste_size": waste_size,
        "waste_percent": round(sum(item["size"] for item in rows) / total_size * 100) if total_size else 0,
    }


def folder_chaos_scores(files: list[FileSignal]) -> list[dict[str, Any]]:
    folders: dict[str, list[FileSignal]] = defaultdict(list)
    for item in files:
        folders[item.folder].append(item)

    scores = []
    for folder, items in folders.items():
        normalized_names = {item.normalized_name for item in items}
        duplicate_pressure = 1 - (len(normalized_names) / len(items)) if items else 0
        random_names = sum(1 for item in items if re.search(r"^(img|image|scan|document|untitled|new|final|copy)[_\-\s]?\d*", item.name, re.I)) / len(items)
        mixed_types = len({item.extension for item in items}) / max(1, len(items))
        score = round(min(1, duplicate_pressure * 0.45 + random_names * 0.35 + mixed_types * 0.20) * 100)
        scores.append({"folder": folder, "files": len(items), "score": score})
    return sorted(scores, key=lambda item: (item["score"], item["files"]), reverse=True)[:12]


def public_file(item: FileSignal) -> dict[str, Any]:
    data = asdict(item)
    data.pop("sha256", None)
    return data


def local_category(name: str, path: str, extension: str) -> str:
    lower = f"{name} {path}".lower()
    if any(word in lower for word in IMPORTANT_WORDS):
        return "Important document"
    if any(word in lower for word in MEMORY_WORDS):
        return "Memory or career artifact"
    if extension in VIDEO_EXTS:
        return "Video"
    if extension in ARCHIVE_EXTS:
        return "Archive"
    if extension in MEDIA_EXTS:
        return "Media"
    if extension in DOCUMENT_EXTS:
        return "Document"
    return "General file"


def normalize_name(name: str) -> str:
    stem = re.sub(r"\.[^.]+$", "", name.lower())
    stem = re.sub(r"[_\-\s]+", " ", stem)
    stem = re.sub(r"\b(final|latest|new|old|draft|copy|version|ver)\b", "", stem)
    stem = re.sub(r"\bv?\d+(\.\d+)?\b", "", stem)
    stem = re.sub(r"\(\d+\)", "", stem)
    stem = re.sub(r"\s+", " ", stem)
    return stem.strip()


def extension_of(name: str) -> str:
    suffix = Path(name).suffix.lower().lstrip(".")
    return suffix or "none"


def clean_path(path: str) -> str:
    safe = path.replace("\\", "/").strip("/")
    return safe or "unknown"


def clamp_int(value: float, low: int = 0, high: int = 100) -> int:
    return max(low, min(high, round(value)))


def average(values: list[int | float]) -> float:
    return sum(values) / len(values) if values else 0


def title_case(value: str) -> str:
    return " ".join(part.capitalize() for part in value.split())


def format_bytes(size: int) -> str:
    if not size:
        return "0 MB"
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(size)
    unit = 0
    while value >= 1024 and unit < len(units) - 1:
        value /= 1024
        unit += 1
    decimals = 0 if value >= 10 or unit < 2 else 1
    return f"{value:.{decimals}f} {units[unit]}"


app.mount("/assets", StaticFiles(directory=FRONTEND_DIR), name="assets")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")
