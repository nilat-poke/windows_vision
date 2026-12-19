<div align="center">

# Windows Vision
**Gives AI assistants a safe, read-only way to inspect your Windows screen, open windows, File Explorer folders, and UI controls—only when you ask.**

![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D6?style=flat-square)
![Access](https://img.shields.io/badge/access-100%25%20read--only-2E7D32?style=flat-square)
![MCP](https://img.shields.io/badge/MCP-stdio%20JSON--RPC-0F766E?style=flat-square)
![Dependency](https://img.shields.io/badge/dependency-Pillow%20only-555555?style=flat-square)

</div>

Windows Vision lets your AI assistant look at your open apps, full screen, or File Explorer **only when you ask**. It never clicks, types, steals window focus, or runs in the background.

![Example AI chat using Windows Vision](docs/images/how-to-use-chat.jpg)

---

## Quick Start

![Quick Start in 3 Easy Steps](docs/images/quick-start.jpg)

1. **Install Pillow** (requires **Windows 10/11** and **Python 3** on `PATH`):
   ```powershell
   python -m pip install pillow
   ```
2. **Register the MCP server** using [`mcp_config.json`](mcp_config.json) (update the path if you move this folder):
   <details>
   <summary>View <code>mcp_config.json</code></summary>

   ```json
   {
     "mcpServers": {
       "windows-vision": {
         "command": "python",
         "args": ["-u", "C:\\Users\\nilatpal\\code_pj\\windows_vision\\server\\server.py"],
         "env": { "PYTHONIOENCODING": "utf-8" }
       }
     }
   }
   ```

   </details>
3. **Try it in chat** — type `/see screen`, `/see explorer`, or ask *"What is on my screen?"*

---

## How to Use

![3 Easy Ways to Use Windows Vision](docs/images/usage-modes.jpg)

| Command | What it does |
| --- | --- |
| `/see` | Lists all open windows |
| `/see screen` | Captures your full desktop (all monitors) |
| `/see explorer` | Reads open File Explorer folders and selected files |
| `/see <app>` | Captures one matching window without switching focus |

> **Tip:** Plain English works too, and `/windows-vision` works the same as `/see`. Minimized windows are never restored automatically—restore them yourself first.

---

## Architecture & Tools

![How Windows Vision Works Inside](docs/images/architecture.jpg)

| Tool | Purpose |
| --- | --- |
| `list_windows` | Lists visible, non-cloaked windows (`query`, `include_minimized`) |
| `capture_window` | Captures a non-minimized window via `PrintWindow` / `BitBlt` (`hwnd` or `title_query`, `max_width`) |
| `capture_screen` | Captures all monitors or a specific `monitor_index` (`max_width`) |
| `inspect_file_explorer` | Reads open File Explorer paths and selected items via COM |
| `read_window_ui` | Reads visible UI Automation controls (`hwnd` or `title_query`, `max_depth`, `max_nodes`) |

**Project Layout:**
- [`server/server.py`](server/server.py) — Zero-dependency JSON-RPC 2.0 `stdio` MCP server.
- [`server/win32_ops.py`](server/win32_ops.py) — DPI-aware Win32/GDI capture and session temp cleanup (max 10 JPEGs, auto-deleted on exit).
- [`server/ps_ops.py`](server/ps_ops.py) — Native Windows COM readers on dedicated STA/MTA threads (no PowerShell spawned).
- [`rules/AGENTS.md`](rules/AGENTS.md) & `skills/` — On-demand, read-only guardrails and `/see` shortcuts.
- [`tests/test_server.py`](tests/test_server.py) — Automated unit, integration, and static safety tests.

---

## Safety & Tests

- **Strictly read-only:** Blocks `SendInput`, `mouse_event`, `keybd_event`, `SetForegroundWindow`, and `ShowWindow`, skips password fields, and deletes all temporary screenshots when the session closes.

```powershell
python -m unittest discover -s tests -v
```
