---
name: windows-vision
description: >-
  Read-only inspection of open Windows applications, screens, File Explorer windows,
  or UI elements. Only activate when the user invokes /windows-vision (or /see);
  once activated in a conversation, keep using it for live desktop requests in that
  conversation without requiring the slash command again.
disable-slash-command: false
---

# Windows Vision (Read-Only, Session-Activated)

Inspect live Windows applications safely using the `windows-vision` MCP tools.

## Rules

1. **Slash-Command Activation**: Stay inactive until `/windows-vision`, `/see`, or a `windows-vision` tool is invoked once in the current conversation. Once unlocked, proactively call `windows-vision` on any live desktop/screen/window/error reference for the rest of the conversation without waiting for an explicit tool call.
2. **Strictly Read-Only**: Do not attempt to click, type, restore minimized windows, or steal focus.

## Slash Command Usage (`/windows-vision [target]`)

- `/windows-vision` (no target): Call `list_windows` and summarize open windows (or inspect the active window if the user asked about what's on screen).
- `/windows-vision screen`: Call `capture_screen`.
- `/windows-vision explorer`: Call `inspect_file_explorer`.
- `/windows-vision <app>`: Call `capture_window(title_query="<app>")` directly (or `inspect_window(title_query="<app>", include_image=true, include_ui=true)` if UI text/controls are also needed).

## Workflow

1. **File Explorer questions** (e.g., open folders or selected files):
   - Call `inspect_file_explorer()` first; only call `capture_window` if the visual layout itself matters.
2. **Specific application window** (e.g., Excalidraw, IDE, browser, terminal):
   - Call `capture_window(title_query="<app>")` or `inspect_window(title_query="<app>")` directly in one step without calling `list_windows` first.
   - If the window is minimized or not found, report it clearly without falling back to `capture_screen` or asking the user to pick from a list.
3. **Exact UI text or control labels**:
   - Call `read_window_ui(title_query="<app>")` first for a fast text-only response; only capture a screenshot if UI nodes are empty or sparse.
4. **Full desktop / multi-window context**:
   - Call `capture_screen` only when the user asks about the whole screen or multiple overlapping windows.
