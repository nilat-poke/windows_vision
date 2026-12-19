"""Zero-dependency stdio MCP server for read-only Windows desktop inspection."""

from __future__ import annotations

import json
from pathlib import Path
import signal
import sys
from typing import Any

# Ensure sibling modules resolve cleanly regardless of caller CWD.
SERVER_DIR = Path(__file__).resolve().parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

import ps_ops
import win32_ops

SUPPORTED_PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "windows-vision", "version": "1.0.0"}
SERVER_INSTRUCTIONS = (
    "Read-only Windows desktop, window, UI Automation, and File Explorer inspection. "
    "Stay inactive until /windows-vision, /see, or a windows-vision tool is used once in the conversation; "
    "once unlocked, proactively invoke these tools on any explicit or implicit live desktop request "
    "without waiting for another explicit tool call. "
    "Workflow: (1) For a named app or window, call inspect_window or capture_window directly "
    "with title_query (or read_window_ui for text-only queries) instead of calling list_windows first. "
    "(2) For File Explorer paths or selected items, call inspect_file_explorer. "
    "(3) For the full desktop or multiple monitors, call capture_screen. "
    "(4) If a target window is minimized or not found, report it clearly without falling back "
    "to full-screen capture; never steal focus or synthesize input."
)

READ_ONLY_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_windows",
        "description": (
            "List visible top-level Windows applications with hwnd, pid, process_name, "
            "title, bounds, is_minimized, and is_foreground. Strictly read-only."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Optional case-insensitive filter matching window title or process name.",
                },
                "include_minimized": {
                    "type": "boolean",
                    "description": "Include minimized windows (default true).",
                },
            },
            "additionalProperties": False,
        },
        "annotations": READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "capture_window",
        "description": (
            "Capture a screenshot of a visible non-minimized window by hwnd or title_query "
            "without stealing focus. Returns JPEG image content and saved file metadata."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "hwnd": {
                    "type": "integer",
                    "description": "Target window handle from list_windows.",
                },
                "title_query": {
                    "type": "string",
                    "description": "Case-insensitive window title or process substring (used if hwnd is omitted).",
                },
                "max_width": {
                    "type": "integer",
                    "description": "Maximum image width in pixels (default 1280).",
                    "minimum": 200,
                    "maximum": 3840,
                },
            },
            "additionalProperties": False,
        },
        "annotations": READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "capture_screen",
        "description": (
            "Capture the full desktop across all monitors or a specific monitor index. "
            "Returns JPEG image content and saved file metadata. Strictly read-only."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "monitor_index": {
                    "type": "integer",
                    "description": "Optional 0-based monitor index. Omit to capture all screens.",
                    "minimum": 0,
                },
                "max_width": {
                    "type": "integer",
                    "description": "Maximum image width in pixels (default 1440).",
                    "minimum": 200,
                    "maximum": 3840,
                },
            },
            "additionalProperties": False,
        },
        "annotations": READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "inspect_file_explorer",
        "description": (
            "Read open Windows File Explorer windows/tabs, current folder paths, and "
            "currently selected files via Shell.Application COM. Strictly read-only."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "read_window_ui",
        "description": (
            "Inspect visible UI Automation controls (control_type, name, non-password value, bounds) "
            "for a window identified by hwnd or title_query. Strictly read-only."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "hwnd": {
                    "type": "integer",
                    "description": "Target window handle from list_windows.",
                },
                "title_query": {
                    "type": "string",
                    "description": "Case-insensitive window title or process substring (used if hwnd is omitted).",
                },
                "max_depth": {
                    "type": "integer",
                    "description": "Maximum UI tree depth (1-10, default 4).",
                    "minimum": 1,
                    "maximum": 10,
                },
                "max_nodes": {
                    "type": "integer",
                    "description": "Maximum UI elements returned (1-400, default 120).",
                    "minimum": 1,
                    "maximum": 400,
                },
            },
            "additionalProperties": False,
        },
        "annotations": READ_ONLY_ANNOTATIONS,
    },
    {
        "name": "inspect_window",
        "description": (
            "Inspect a visible non-minimized window by hwnd or title_query in a single call, "
            "returning a JPEG screenshot, UI Automation elements, or both. Strictly read-only."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "hwnd": {
                    "type": "integer",
                    "description": "Target window handle from list_windows.",
                },
                "title_query": {
                    "type": "string",
                    "description": "Case-insensitive window title or process substring (used if hwnd is omitted).",
                },
                "include_image": {
                    "type": "boolean",
                    "description": "Include JPEG screenshot (default true).",
                },
                "include_ui": {
                    "type": "boolean",
                    "description": "Include UI Automation elements (default false).",
                },
                "max_width": {
                    "type": "integer",
                    "description": "Maximum image width in pixels (default 1280).",
                    "minimum": 200,
                    "maximum": 3840,
                },
                "max_depth": {
                    "type": "integer",
                    "description": "Maximum UI tree depth when include_ui is true (1-10, default 4).",
                    "minimum": 1,
                    "maximum": 10,
                },
                "max_nodes": {
                    "type": "integer",
                    "description": "Maximum UI elements when include_ui is true (1-400, default 120).",
                    "minimum": 1,
                    "maximum": 400,
                },
            },
            "additionalProperties": False,
        },
        "annotations": READ_ONLY_ANNOTATIONS,
    },
]


def _text_result(payload: Any) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))}],
        "isError": False,
    }


def _image_and_meta_result(capture: dict[str, Any]) -> dict[str, Any]:
    b64 = capture.pop("base64_jpeg")
    return {
        "content": [
            {"type": "image", "data": b64, "mimeType": "image/jpeg"},
            {"type": "text", "text": json.dumps(capture, ensure_ascii=False, separators=(",", ":"))},
        ],
        "isError": False,
    }


def call_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Dispatch a single read-only MCP tool call."""
    if name == "list_windows":
        windows = win32_ops.list_windows(
            query=args.get("query"),
            include_minimized=bool(args.get("include_minimized", True)),
        )
        return _text_result({"count": len(windows), "windows": windows})

    if name == "capture_window":
        capture = win32_ops.capture_window(
            hwnd=args.get("hwnd"),
            title_query=args.get("title_query"),
            max_width=int(args.get("max_width", 1280)),
        )
        return _image_and_meta_result(capture)

    if name == "capture_screen":
        capture = win32_ops.capture_screen(
            monitor_index=args.get("monitor_index"),
            max_width=int(args.get("max_width", 1440)),
        )
        return _image_and_meta_result(capture)

    if name == "inspect_window":
        include_image = bool(args.get("include_image", True))
        include_ui = bool(args.get("include_ui", False))
        if not include_image and not include_ui:
            raise ValueError("At least one of include_image or include_ui must be true.")

        win = win32_ops.resolve_window(
            hwnd=args.get("hwnd"),
            title_query=args.get("title_query"),
        )
        payload: dict[str, Any] = {"window": win}
        content: list[dict[str, Any]] = []

        if include_image:
            capture = win32_ops.capture_window(
                hwnd=win["hwnd"],
                max_width=int(args.get("max_width", 1280)),
            )
            b64 = capture.pop("base64_jpeg")
            capture.pop("window", None)
            payload.update(capture)
            content.append({"type": "image", "data": b64, "mimeType": "image/jpeg"})

        if include_ui:
            nodes = ps_ops.read_window_ui(
                hwnd=win["hwnd"],
                max_depth=int(args.get("max_depth", 4)),
                max_nodes=int(args.get("max_nodes", 120)),
            )
            payload["node_count"] = len(nodes)
            payload["elements"] = nodes

        content.append({"type": "text", "text": json.dumps(payload, ensure_ascii=False, separators=(",", ":"))})
        return {"content": content, "isError": False}

    if name == "inspect_file_explorer":
        windows = ps_ops.inspect_file_explorer()
        return _text_result({"count": len(windows), "explorer_windows": windows})

    if name == "read_window_ui":
        win = win32_ops.resolve_window(
            hwnd=args.get("hwnd"),
            title_query=args.get("title_query"),
        )
        nodes = ps_ops.read_window_ui(
            hwnd=win["hwnd"],
            max_depth=int(args.get("max_depth", 4)),
            max_nodes=int(args.get("max_nodes", 120)),
        )
        return _text_result({"window": win, "node_count": len(nodes), "elements": nodes})

    raise ValueError(f"Unknown tool: {name}")


def handle_request(msg: dict[str, Any]) -> dict[str, Any] | None:
    """Handle one JSON-RPC 2.0 request or notification."""
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params") or {}

    if msg_id is None:
        return None

    try:
        if method == "initialize":
            client_ver = params.get("protocolVersion")
            ver = client_ver if client_ver in ("2024-11-05", "2025-03-26") else SUPPORTED_PROTOCOL_VERSION
            result = {
                "protocolVersion": ver,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
                "instructions": SERVER_INSTRUCTIONS,
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments") or {}
            try:
                result = call_tool(str(tool_name), dict(tool_args))
            except Exception as exc:
                result = {
                    "content": [{"type": "text", "text": f"Tool error: {exc}"}],
                    "isError": True,
                }
        else:
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }

        return {"jsonrpc": "2.0", "id": msg_id, "result": result}
    except Exception as exc:
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32603, "message": str(exc)},
        }


def _handle_shutdown(_signum: int, _frame: Any) -> None:
    """Exit cleanly on termination signals so finally/atexit cleanup runs."""
    raise SystemExit(0)


def main() -> None:
    """Run newline-delimited JSON-RPC 2.0 MCP loop over stdin/stdout."""
    signal.signal(signal.SIGINT, _handle_shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_shutdown)

    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    try:
        while True:
            raw_line = stdin.readline()
            if not raw_line:
                break
            line = raw_line.decode("utf-8").strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError as exc:
                err = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
                stdout.write((json.dumps(err) + "\n").encode("utf-8"))
                stdout.flush()
                continue

            resp = handle_request(msg)
            if resp is not None:
                stdout.write((json.dumps(resp, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"))
                stdout.flush()
    finally:
        ps_ops.cleanup_worker()
        win32_ops.cleanup_session_captures()


if __name__ == "__main__":
    main()
