# Windows Vision Instructions & Guardrails

The `windows-vision` MCP server provides **strictly read-only**, **on-demand** inspection of the user's Windows desktop.

## When to Use Automatically

- Whenever the user asks to see, check, read, or inspect their screen, desktop, an open application window (such as Chrome, an editor, or a terminal), visible or selected content on screen, or open File Explorer folders/files, **invoke the `windows-vision` MCP tools directly**—do not wait for the user to name "windows-vision" or "MCP".
- Stay **on-demand**: never inspect the user's desktop, windows, or File Explorer speculatively when the user has not asked about live desktop state.

## Tool Routing

1. **Specific application or window** (visual layout, selected text, or UI state):
   - Call `list_windows` (with `query` when an app or title is named) to locate `hwnd` and check `is_minimized`.
   - Call `capture_window` with `hwnd` (or `title_query`) to inspect visual content; if an image is saved/offloaded, view it before answering.
   - Call `read_window_ui` when exact UI Automation control labels or non-password values are needed.
2. **File Explorer folders or selected files**:
   - Call `inspect_file_explorer` first; only call `capture_window` if the visual layout itself matters.
3. **Full desktop / multiple windows**:
   - Call `capture_screen` (optionally with `monitor_index`).
4. **Minimized windows & safety**:
   - If a target window is minimized, ask the user to restore it rather than changing window state.
   - Never synthesize mouse/keyboard input or force focus (`SetForegroundWindow`).
