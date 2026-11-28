# Changelog

All notable changes to SHADOWBAN Local AI Manager.

## 0.1.1 — 2026-11-28

### Fixed
- The app stopped updating if you left the Models page during a download.
- A failed download (for example a misspelled model name) was reported as "Download complete".
- Chat errors from Ollama (for example a missing model) now show Ollama's real message instead of an empty reply.
- Refreshing while on the Models page no longer resets your selection or the download status.
- The download status line was cut off at the bottom of the Models page.
- The "Last modified" column was always empty with real Ollama.
- A broken settings file is kept as `settings.corrupt.json` instead of being silently overwritten.

### Added
- Dashboard shows "+ N more" when you have more than 7 models.
- Error log (`app.log`). It records errors and model names only, never chat messages.
- 26 automated tests using a simulated Ollama server.

### Changed
- README no longer claims a disk-space check (one was never implemented).

## 0.1.0

First developer preview: dashboard, Ollama connection status, model list, download and unload, streaming chat, server URL setting, persistent settings.
