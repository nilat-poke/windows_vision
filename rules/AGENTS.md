# Windows Vision Instructions

The `windows-vision` MCP server (registered as `windows_vision_windows-vision` in plugin mode) provides **strictly read-only** inspection of the user's Windows desktop.

## Activation Rule (Session-Scoped)

- **Off by default in a new conversation**: Do not invoke `windows_vision_windows-vision` tools until `/windows-vision` or `/see` has been invoked (or the user explicitly asks to use `windows-vision`) at least once in the current conversation.
- **Unlocked for the rest of the conversation**: As soon as `/windows-vision`, `/see`, or any `windows_vision_windows-vision` tool has appeared or run in the current conversation, **Windows Vision is unlocked for all remaining turns**:
  - **Never wait for an explicit tool call or slash command again** in that conversation.
  - **Proactively call `windows_vision_windows-vision`** on any explicit or implicit reference to live desktop state—including *"what's this error?"*, *"what's wrong?"*, *"check this"*, *"look at it"*, *"what am I looking at?"*, *"check my browser/tab"*, *"what's open?"*, *"read that popup"*, or *"which folder/file do I have selected?"*.
  - Only skip when the request is clearly pure code/file work on disk or general knowledge unrelated to what is on screen.

## Tool Routing (Single-Step, Fast)

Use `call_mcp_tool` with `ServerName: "windows_vision_windows-vision"` (or `"windows-vision"` if configured directly). Call directly—do **not** read `.json` schema files first (example: `call_mcp_tool(ServerName="windows_vision_windows-vision", ToolName="capture_window", Arguments={"title_query": "chrome"})`):

- `inspect_window(hwnd?, title_query?, include_image=true, include_ui=false, max_width=1280, max_depth=4, max_nodes=120)`
- `capture_window(hwnd?, title_query?, max_width=1280)`
- `read_window_ui(hwnd?, title_query?, max_depth=4, max_nodes=120)`
- `capture_screen(monitor_index?, max_width=1440)`
- `inspect_file_explorer()`
- `list_windows(query?, include_minimized=true)`

1. **Named app or window** (visual layout, selected text, or UI state):
   - Skip `list_windows` and call `capture_window(title_query="<app>")` directly (or `inspect_window(title_query="<app>", include_image=true, include_ui=true)` when both screenshot and UI text are needed).
   - If an image is saved/offloaded, view it before answering.
   - If the target window is minimized or not found, report it clearly—never fall back to `capture_screen`, never ask the user to pick from a window list, and never restore/focus windows.
2. **Text, labels, or button values only**:
   - Call `read_window_ui(title_query="<app>")` first for a fast, lightweight response; only capture a screenshot if UI nodes are empty or sparse.
3. **File Explorer folders or selected files**:
   - Call `inspect_file_explorer()` first; only call `capture_window` if the visual layout itself matters.
4. **Full desktop / multiple windows**:
   - Call `capture_screen()` (or with `monitor_index`) only when asked about the whole screen or multiple overlapping windows.
5. **Safety**:
   - Never synthesize mouse/keyboard input or force focus (`SetForegroundWindow`).
