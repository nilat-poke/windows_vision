---
name: see
description: >-
  Shortcut slash command (/see [target]) to inspect an open Windows application,
  File Explorer, or screen via the read-only windows-vision MCP tools, activating
  windows-vision for the rest of the conversation.
disable-slash-command: false
---

# `/see` Shortcut for Windows Vision

Follow the `windows-vision` skill rules (strictly read-only; stays off until `/see` or `/windows-vision` is invoked, then remains active for the rest of the conversation; never steal focus or synthesize input):

- `/see` (no argument): Call `list_windows` to list open windows (or capture the target if named in the surrounding prompt).
- `/see screen`: Call `capture_screen` and describe what is visible.
- `/see explorer`: Call `inspect_file_explorer` to report open folders and selected files.
- `/see <target>`: Call `list_windows` with `query="<target>"`, then `capture_window` (and `read_window_ui` if UI text/controls are needed) and describe what is on screen.
