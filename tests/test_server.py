"""Automated verification suite for the read-only windows-vision MCP server."""

from __future__ import annotations

import base64
import json
from pathlib import Path
import subprocess
import sys
import unittest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SERVER_DIR = PLUGIN_ROOT / "server"
SERVER_PY = SERVER_DIR / "server.py"

if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

import ps_ops  # noqa: E402
import server  # noqa: E402
import win32_ops  # noqa: E402


class WindowsVisionTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls) -> None:
        win32_ops.cleanup_session_captures()
    def test_plugin_files_exist(self) -> None:
        self.assertTrue((PLUGIN_ROOT / "plugin.json").is_file())
        self.assertTrue((PLUGIN_ROOT / "mcp_config.json").is_file())
        self.assertTrue((PLUGIN_ROOT / "skills" / "windows-vision" / "SKILL.md").is_file())
        self.assertTrue((PLUGIN_ROOT / "skills" / "see" / "SKILL.md").is_file())
        self.assertTrue((PLUGIN_ROOT / "rules" / "AGENTS.md").is_file())

    def test_read_only_audit(self) -> None:
        forbidden = (
            "SendInput",
            "mouse_event",
            "keybd_event",
            "SetForegroundWindow",
            "ShowWindow",
        )
        for path in (SERVER_DIR / "win32_ops.py", SERVER_DIR / "ps_ops.py", SERVER_PY):
            text = path.read_text(encoding="utf-8")
            for token in forbidden:
                self.assertNotIn(token, text, f"Forbidden input/focus API '{token}' found in {path.name}")

    def test_mcp_stdio_handshake_and_tools_list(self) -> None:
        requests = [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05"},
                }
            ),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        ]
        proc = subprocess.run(
            [sys.executable, "-u", str(SERVER_PY)],
            input="\n".join(requests) + "\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip()]
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0]["result"]["serverInfo"]["name"], "windows-vision")
        instructions = lines[0]["result"].get("instructions", "")
        self.assertIsInstance(instructions, str)
        self.assertTrue(instructions.strip())
        for expected in ("list_windows", "capture_window", "capture_screen", "inspect_file_explorer", "read_window_ui", "inspect_window"):
            self.assertIn(expected, instructions)
        tool_names = {t["name"] for t in lines[1]["result"]["tools"]}
        self.assertEqual(
            tool_names,
            {
                "list_windows",
                "capture_window",
                "capture_screen",
                "inspect_file_explorer",
                "read_window_ui",
                "inspect_window",
            },
        )
        for tool in lines[1]["result"]["tools"]:
            self.assertTrue(tool["annotations"]["readOnlyHint"])
            self.assertFalse(tool["annotations"]["destructiveHint"])

    def test_list_windows_and_capture_if_available(self) -> None:
        windows = win32_ops.list_windows()
        self.assertIsInstance(windows, list)
        non_minimized = [w for w in windows if not w["is_minimized"]]
        if non_minimized:
            target = non_minimized[0]
            cap = win32_ops.capture_window(hwnd=target["hwnd"], max_width=800)
            raw = base64.b64decode(cap["base64_jpeg"])
            self.assertTrue(raw.startswith(b"\xff\xd8\xff"))
            self.assertTrue(Path(cap["image_path"]).is_file())

            elements = ps_ops.read_window_ui(hwnd=target["hwnd"], max_depth=2, max_nodes=30)
            self.assertIsInstance(elements, list)
            self.assertLessEqual(len(elements), 30)

    def test_mcp_tools_call_list_windows(self) -> None:
        requests = [
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05"},
                }
            ),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "list_windows", "arguments": {}},
                }
            ),
        ]
        proc = subprocess.run(
            [sys.executable, "-u", str(SERVER_PY)],
            input="\n".join(requests) + "\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip()]
        self.assertEqual(len(lines), 2)
        tool_resp = lines[1]["result"]
        self.assertFalse(tool_resp["isError"])
        payload = json.loads(tool_resp["content"][0]["text"])
        self.assertIn("windows", payload)

    def test_capture_screen(self) -> None:
        cap = win32_ops.capture_screen(monitor_index=0, max_width=1024)
        raw = base64.b64decode(cap["base64_jpeg"])
        self.assertTrue(raw.startswith(b"\xff\xd8\xff"))
        self.assertTrue(Path(cap["image_path"]).is_file())

    def test_inspect_file_explorer(self) -> None:
        res = ps_ops.inspect_file_explorer()
        self.assertIsInstance(res, list)

    def test_read_window_ui_worker_reuse(self) -> None:
        try:
            self.assertEqual(ps_ops.read_window_ui(hwnd=0, max_depth=2, max_nodes=10), [])
            self.assertEqual(ps_ops.read_window_ui(hwnd=0, max_depth=2, max_nodes=10), [])
        finally:
            ps_ops.cleanup_worker()

    def test_live_window_capture_and_ui_elements(self) -> None:
        import time

        tk_code = (
            "import tkinter as tk\n"
            "r = tk.Tk()\n"
            "r.title('WindowsVisionTestWin')\n"
            "r.geometry('320x200+40+40')\n"
            "tk.Button(r, text='Ok').pack()\n"
            "r.mainloop()\n"
        )
        tk_proc = subprocess.Popen([sys.executable, "-c", tk_code])
        try:
            matches: list[dict] = []
            for _ in range(40):
                matches = win32_ops.list_windows(query="WindowsVisionTestWin")
                if matches:
                    break
                time.sleep(0.05)
            self.assertTrue(matches, "Test window did not appear")
            hwnd = matches[0]["hwnd"]

            cap = win32_ops.capture_window(hwnd=hwnd, max_width=240)
            raw = base64.b64decode(cap["base64_jpeg"])
            self.assertTrue(raw.startswith(b"\xff\xd8\xff"))
            self.assertLessEqual(cap["width"], 240)
            self.assertTrue(Path(cap["image_path"]).is_file())

            nodes = ps_ops.read_window_ui(hwnd=hwnd, max_depth=4, max_nodes=60)
            self.assertGreater(len(nodes), 0)
            self.assertEqual(nodes[0]["control_type"], "Window")
            self.assertEqual(nodes[0]["name"], "WindowsVisionTestWin")

            combined = server.call_tool(
                "inspect_window",
                {"title_query": "WindowsVisionTestWin", "include_image": True, "include_ui": True, "max_width": 240},
            )
            self.assertFalse(combined["isError"])
            self.assertEqual(combined["content"][0]["type"], "image")
            combined_meta = json.loads(combined["content"][1]["text"])
            self.assertEqual(combined_meta["window"]["hwnd"], hwnd)
            self.assertGreater(combined_meta["node_count"], 0)
            self.assertTrue(Path(combined_meta["image_path"]).is_file())
        finally:
            tk_proc.terminate()
            tk_proc.wait(timeout=5)
            ps_ops.cleanup_worker()

    def test_session_cleanup_deletes_temp_captures(self) -> None:
        proc = subprocess.Popen(
            [sys.executable, "-u", str(SERVER_PY)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        assert proc.stdin is not None and proc.stdout is not None
        try:
            proc.stdin.write(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {"protocolVersion": "2024-11-05"},
                    }
                )
                + "\n"
            )
            proc.stdin.write(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {"name": "capture_screen", "arguments": {"monitor_index": 0, "max_width": 640}},
                    }
                )
                + "\n"
            )
            proc.stdin.flush()

            init_line = json.loads(proc.stdout.readline())
            self.assertEqual(init_line["id"], 1)
            cap_line = json.loads(proc.stdout.readline())
            self.assertFalse(cap_line["result"]["isError"])
            meta = json.loads(cap_line["result"]["content"][1]["text"])
            saved_path = Path(meta["image_path"])
            self.assertTrue(saved_path.is_file(), "Screenshot should exist while session is active")
        finally:
            proc.stdin.close()
            proc.wait(timeout=10)

        self.assertEqual(proc.returncode, 0)
        self.assertFalse(saved_path.exists(), "Screenshot should be auto-deleted after session ends")
        self.assertFalse(saved_path.parent.exists(), "Session temp directory should be removed after session ends")

    def test_inspect_window_requires_output_and_defaults(self) -> None:
        with self.assertRaises(ValueError):
            server.call_tool("inspect_window", {"include_image": False, "include_ui": False})
        tools_by_name = {t["name"]: t for t in server.TOOLS}
        self.assertIn("1280", tools_by_name["capture_window"]["inputSchema"]["properties"]["max_width"]["description"])
        self.assertIn("1440", tools_by_name["capture_screen"]["inputSchema"]["properties"]["max_width"]["description"])
        self.assertIn("1280", tools_by_name["inspect_window"]["inputSchema"]["properties"]["max_width"]["description"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
