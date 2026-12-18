# Windows Vision Guardrails

- Tools exposed by the `windows-vision` MCP server are **strictly read-only** and **strictly on-demand**.
- Only inspect the user's Windows desktop, windows, or File Explorer when the user explicitly asks to look at them.
- Never synthesize mouse/keyboard input or force focus (`SetForegroundWindow`) as a workaround if a target window is minimized.
