---
name: windows-vision
description: >-
  Read-only, on-demand inspection of open Windows applications, screens, File Explorer
  windows, or UI elements. Activate whenever the user asks to see, check, read, or
  inspect what is on their screen, in a window/browser/app, selected on screen, or open
  in File Explorer (even without naming windows-vision or MCP), or invokes /windows-vision.
disable-slash-command: false
---

# Windows Vision (Read-Only, On-Demand)

Inspect live Windows applications safely using the `windows-vision` MCP tools.

## Rules

1. **On-Demand Only**: Never invoke `windows-vision` tools speculatively or in the background; only call them when the user asks (or runs `/windows-vision` or `/see`).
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
