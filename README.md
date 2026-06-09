# VaultLens AI

VaultLens AI is a Python-backed web app that accepts a folder upload, analyzes the files on the backend, and returns an AI-style digital health report.

## Run

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn backend.main:app --reload --port 4173
```

Open `http://localhost:4173`.

## Optional OpenAI mode

Set an API key before starting the backend:

```sh
export OPENAI_API_KEY="your_key_here"
```

Without a key, VaultLens still works using the local metadata classifier.

## Features

- Python backend folder processing
- File hashing for exact duplicate detection
- AI name/version grouping for near-duplicates
- Important document discovery
- Zombie and archive candidate detection
- Storage leak analysis
- Folder chaos score
- Digital health and hoarding scores
- Lost memory recovery

## Browser note

Browsers expose file names, paths, sizes, content, and modified dates during folder upload. They do not expose true last-opened timestamps, so Zombie Files are estimated from stale modified dates unless you later add a native desktop scanner.
