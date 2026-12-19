# Windows Vision Instructions

The `windows-vision` MCP server (registered as `windows_vision_windows-vision` in plugin mode) provides **strictly read-only** inspection of the user's Windows desktop.

## Activation Rule (Session-Scoped)

- **Off by default in every conversation**: Never invoke `windows_vision_windows-vision` tools unless the user has invoked `/windows-vision` or `/see` at least once in the current conversation.
- **Active for the rest of the conversation once invoked**: As soon as `/windows-vision` or `/see` has been used in the current conversation, proactively invoke `windows_vision_windows-vision` tools whenever a subsequent request refers to or depends on live desktop state (e.g., *"what's this error?"*, *"what am I looking at?"*, *"check my browser/tab"*, *"what's open?"*, *"which folder/file do I have selected?"*) without requiring the user to repeat the slash command.
- **When unrelated to desktop state**: Even after activation, skip calling the tools when the request is purely about code/files on disk or general knowledge.

## Tool Routing

Use `call_mcp_tool` with `ServerName: "windows_vision_windows-vision"` (or `"windows-vision"` if configured directly; read `<appDataDir>\mcp\windows_vision_windows-vision\<ToolName>.json` first if needed):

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
