# SHADOWBAN Local AI Manager

**Local AI. Simplified.**

Local AI Manager is a Windows desktop application that makes it easier to manage AI models running locally through [Ollama](https://ollama.com).

Developed by **SHADOWBAN**, an independent software brand focused on practical, useful software.

![Dashboard](assets/dashboard.png)

## Features

- Ollama connection status
- Installed model list with size, date and running status
- Download models, with a progress bar (asks you to confirm first)
- Unload a model from memory
- Streaming chat with a local model, with a **New chat** button (Enter to send)
- Ollama server address setting
- Settings saved between sessions
- Local error log

![Models page](assets/models.png)

![Chat](assets/chat.png)

*Real screenshots on Windows with a local Ollama installation.*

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

**Version 0.1.3** — public beta ([Pre-release](https://github.com/shadowbansoftware20-dotcom/Local-AI-Manager/releases/tag/v0.1.3)). New in 0.1.3: a polished, rounded interface. See [CHANGELOG.md](CHANGELOG.md).

- 55 automated tests pass against a simulated Ollama server.
- Tested on the developer's Windows PC with real Ollama (downloads, failed downloads, switching pages mid-download, switching models, New chat, closing and reopening, and the 0.1.3 interface).
- It has not yet been tested on other people's PCs. That's what the beta is for, so please [report anything that goes wrong](https://github.com/shadowbansoftware20-dotcom/Local-AI-Manager/issues/new/choose).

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

1. Go to the [Releases page](https://github.com/shadowbansoftware20-dotcom/Local-AI-Manager/releases) and download `SHADOWBAN_Local_AI_Manager_v0.1.3_Windows.zip`.
2. Unzip it anywhere.
3. Open the folder and run `SHADOWBAN Local AI Manager.exe`. Keep the `_internal` folder next to it.
4. Make sure [Ollama](https://ollama.com) is installed and running.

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
