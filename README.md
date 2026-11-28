# SHADOWBAN Local AI Manager

**Local AI. Simplified.**

Local AI Manager is a Windows desktop application that makes it easier to manage AI models running locally through [Ollama](https://ollama.com).

Developed by **SHADOWBAN**, an independent software brand focused on practical, useful software.

![Dashboard](assets/dashboard.png)

## Features

- Ollama connection status
- Installed model list with size, date and running status
- Download models (asks you to confirm first)
- Unload a model from memory
- Streaming chat with a local model, with a **New chat** button
- Ollama server address setting
- Settings saved between sessions
- Local error log

![Models page](assets/models.png)

*Screenshots are of the real app, taken in the automated test environment with a simulated Ollama server.*

## Privacy

Local AI Manager is designed around local-first operation.

- AI inference runs through **your own** Ollama installation. With the default address (`http://localhost:11434`), your chats never leave your computer.
- The app only connects to the Ollama address set in Settings. It has no analytics, telemetry or accounts.
- The error log records errors and model names only. Chat messages are never logged, and an automated test checks this.

Files the app creates:

| File | Contents |
|---|---|
| `%APPDATA%\Shadowban\LocalAIManager\settings.json` | Ollama address, last used model |
| `%APPDATA%\Shadowban\LocalAIManager\app.log` | Errors and events (no chat text) |

## Current status

**Version 0.1.2** — beta preparation.

- 45 automated tests pass against a simulated Ollama server.
- Version 0.1.1 was tested on real Windows with real Ollama (downloads, failed downloads, page switching, model dates, chat).
- **Version 0.1.2 and the packaged Windows app are still being tested on real Windows.**

### Known limitations

- No check for free disk space before downloading. Models can be several GB.
- No handling for models too large for your RAM/VRAM yet.
- Downloads cannot be cancelled.
- Chat history is not saved when you close the app. Switching model starts a new chat.

## Requirements

- Windows 10 or 11
- Python 3.10+ (to run from source; tick **Add Python to PATH** when installing)
- Ollama installed and running

No extra Python packages are needed. The app uses only the standard library and Tkinter.

## Download (Windows)

When a release is available:

1. Go to the **Releases** page of this repository and download `SHADOWBAN_Local_AI_Manager_v…_Windows.zip`.
2. Unzip it anywhere.
3. Open the folder and run `SHADOWBAN Local AI Manager.exe`.

The app is not code-signed yet, so Windows SmartScreen may say *"Windows protected your PC"*. Click **More info → Run anyway** if you trust the download. You can check the zip against the SHA-256 checksum in the release notes, or run from source instead.

## Run from source

1. Install Python and Ollama, and start Ollama.
2. Download or clone this repository.
3. Double-click `run_local_ai_manager.bat`, or run:

```powershell
python app.py
```

## Running the tests

```powershell
python -m unittest discover -s tests -v
```

The tests use a fake Ollama server (`tests/fake_ollama.py`), so real Ollama is not needed. They never touch your real settings.

## Build the Windows app yourself

Double-click `build_exe.bat`. It runs the tests first, installs PyInstaller (a build tool only), builds the app, and creates a zip in `dist\`.

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

## Roadmap

- **0.2 — Better model management:** model details, search and filters, download cancellation, disk-space check.
- **0.3 — Productivity:** saved chat history, saved system prompts, model presets, export conversations.
- **0.4 — Polish:** first-run setup, diagnostics, accessibility, better empty and error states.
- **1.0 — Release:** Windows installer, privacy documentation, help pages, tested update process.

Plans can change based on tester feedback.

## Licence

Source-available, all rights reserved. You're welcome to read the code and run the app for personal use and testing, but not to copy, redistribute or reuse it. See [LICENSE](LICENSE).

---

**SHADOWBAN** — SOFTWARE WITHOUT LIMITS.
