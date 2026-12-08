# Curățător — AI File Organizer & Cleaner

A local desktop tool that helps you **find, organize and clean up files** on a Windows PC, with an optional AI assistant for natural-language file search.

> Runs 100% locally. No cloud, no telemetry. Only Python 3.9+ is required (no external packages).

## Features
- **Smart cleanup suggestions** — duplicates (verified by content fingerprint), old installers, temp files, already-extracted archives, large untouched files, leftover `node_modules` / `venv` folders.
- **Safe by design** — nothing is deleted without confirmation; deletions go to the Recycle Bin.
- **Organize folders** by type, year or month, with a **before → after preview**.
- **History & Undo** for every move.
- **System cleanup tab** — clears only well-known safe locations (temp, browser caches, crash dumps, update leftovers).
- **AI search** — ask in plain language ("the PDF from my thesis last spring") using a local LLM via [Ollama](https://ollama.com).

## Tech stack
Python (standard library) · local web UI (HTML/JS) · SQLite index · Ollama (optional)

## Getting started
```bash
python app.py          # or double-click Porneste.bat
```
Then open http://127.0.0.1:8765.  
For AI search: `ollama pull qwen2.5:7b` and keep Ollama running.

Detailed guide (Romanian): [README.ro.md](README.ro.md)
