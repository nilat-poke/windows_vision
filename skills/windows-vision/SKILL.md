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

1. **Slash-Command Activation**: Stay inactive until the user invokes `/windows-vision` or `/see` in the current conversation. Once invoked, stay active for the rest of that conversation whenever the user refers to live desktop state.
2. **Strictly Read-Only**: Do not attempt to click, type, restore minimized windows, or steal focus.

## Slash Command Usage (`/windows-vision [target]`)

- `/windows-vision` (no target): Call `list_windows` and summarize open windows (or inspect the active window if the user asked about what's on screen).
- `/windows-vision screen`: Call `capture_screen`.
- `/windows-vision explorer`: Call `inspect_file_explorer`.
- `/windows-vision <app>`: Call `list_windows` with `query="<app>"`, then `capture_window` (and `read_window_ui` if text/controls are needed).

## Workflow

1. **File Explorer questions** (e.g., open folders or selected files):
   - Call `inspect_file_explorer` first to read open Explorer paths and selected items.
   - Only call `capture_window` if the visual layout itself matters.
2. **Specific application window** (e.g., Excalidraw, IDE, browser, terminal):
   - Call `list_windows` (with an optional `query`) to locate the matching `hwnd` and verify it is not minimized.
   - Call `capture_window` with that `hwnd` (or `title_query`) to inspect visual content.
   - If `capture_window` notes the window is minimized, ask the user to restore it rather than changing window state.
3. **Exact UI text or control labels**:
   - Call `read_window_ui` with the `hwnd` or `title_query` to inspect visible UI Automation elements.
4. **Full desktop / multi-window context**:
   - Call `capture_screen` only when the user asks about the whole screen or multiple overlapping windows.
