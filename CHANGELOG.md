# Changelog

All notable changes to SHADOWBAN Local AI Manager.

## 0.1.3 — 2026-11-29 (UI polish)

Visual and layout polish before wider beta testing. No features removed; downloading, chat, models and settings work as before.

### Changed
- Rounded corners throughout: cards, buttons, menu items, text boxes, the chat area, the model table frame and badges (drawn with the standard library, no new packages).
- Page header: subtitle sits under the title; page actions (Refresh, model picker, New chat) moved to the top right.
- Sidebar: consistent menu items with a purple active marker and hover states (replaces mismatched icons); more readable small labels.
- One consistent button style (same height, hover feedback) and text boxes with a border that turns purple when focused.
- Dashboard: cleaner status cards, coloured status dot, "Connected · address" wording, model list with dividers and a RUNNING badge, privacy note.
- Models: removed the bright table border, striped rows, right-aligned sizes, running models shown in green.
- Chat: labelled model picker in the header, roomier message spacing, bordered message box, status line.
- Settings: grouped into Connection, Privacy & data, and About.

### Added (small usability touches)
- Enter sends a chat message (Shift+Enter for a new line).
- Download progress bar; download status is green when complete and red when it fails.
- "Selected: …" hint on the Models page.
- "Use default" button for the Ollama address (fills the box; Save still required).

### Fixed
- At small window sizes the chat message box and Send button could be pushed off screen.
- Text in status cards and Settings no longer gets cut off on narrow windows.

### Tests
- 10 new tests (55 in total).

## 0.1.2 — 2026-11-28

### Fixed
- **Hidden chat history.** After leaving the Chat page and coming back, the screen was empty but all old messages were still sent to the model, even after switching to a different model. The chat screen is now always drawn from the exact conversation that is sent, so what you see is what the model gets.
- Switching model now starts a new chat, so one model's conversation is never sent to another. A note on screen says so.
- A message that fails to send is no longer kept in the conversation and resent later. It goes back into the message box so you can retry.
- Extra blank line between "LOCAL MODEL" and the reply.
- The model drop-down in Chat was light grey with pale text and hard to read on Windows.
- The Dashboard showed a green "CHECK" while connecting, and even when Ollama was offline. It now shows CHECKING… (grey), ONLINE (green) or OFFLINE (red), with a hint when Ollama can't be reached.

### Added
- **New chat** button.
- The Send button is disabled while a reply is streaming, so replies can't get mixed up.
- Pressing New chat while a reply is streaming stops that reply and throws it away.
- Leaving the Chat page while a reply is streaming no longer loses the reply.
- The reply label shows which model is answering.
- SHADOWBAN "S" logo as the app icon (window, pop-ups, taskbar, .exe) and in the sidebar, replacing Tk's default feather.
- `build_exe.bat`: runs the tests, then builds a Windows app with PyInstaller and zips it for release.
- 19 new automated tests (45 in total), including checks of exactly which messages are sent to Ollama.

### Not changed
- Chat history is still **not saved** when you close the app.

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
