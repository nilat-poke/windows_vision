"""Read-only Win32 window enumeration and DPI-aware screen/window capture."""

from __future__ import annotations

import atexit
import base64
from collections import deque
import ctypes
from ctypes import wintypes
import io
import os
from pathlib import Path
import threading
import time
from typing import Any

from PIL import Image, ImageGrab, JpegImagePlugin  # noqa: F401

# Enable Per-Monitor V2 DPI awareness so rects and captures align with physical pixels.
try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32
dwmapi = ctypes.windll.dwmapi

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
DWMWA_CLOAKED = 14
PW_RENDERFULLCONTENT = 2
DIB_RGB_COLORS = 0
BI_RGB = 0
SRCCOPY = 0x00CC0020
HALFTONE = 4
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
SM_CXSCREEN = 0
SM_CYSCREEN = 1
SM_CMONITORS = 80
CURSOR_SHOWING = 0x00000001
DI_NORMAL = 0x0003
MAX_SAVED_CAPTURES = 10

# Declare pointer-sized handle argtypes so 64-bit HBITMAP/HCURSOR/HDC never overflow c_int.
gdi32.GetObjectW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
gdi32.GetObjectW.restype = ctypes.c_int
gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
gdi32.DeleteObject.restype = wintypes.BOOL
user32.GetIconInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
user32.GetIconInfo.restype = wintypes.BOOL
user32.DrawIconEx.argtypes = [
    ctypes.c_void_p,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_void_p,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
    ctypes.c_void_p,
    wintypes.UINT,
]
user32.DrawIconEx.restype = wintypes.BOOL

CAPTURE_DIR = Path(os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))) / "Temp" / "windows-vision"
SESSION_CAPTURE_DIR = CAPTURE_DIR / f"session_{os.getpid()}"
_SESSION_FILES: deque[Path] = deque()
_SESSION_DIR_CREATED = False
_CAPTURE_SEQ = 0


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", BITMAPINFOHEADER),
        ("bmiColors", wintypes.DWORD * 3),
    ]


class CURSORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hCursor", ctypes.c_void_p),
        ("ptScreenPos", wintypes.POINT),
    ]


class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


class BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", wintypes.LONG),
        ("bmWidth", wintypes.LONG),
        ("bmHeight", wintypes.LONG),
        ("bmWidthBytes", wintypes.LONG),
        ("bmPlanes", wintypes.WORD),
        ("bmBitsPixel", wintypes.WORD),
        ("bmBits", ctypes.c_void_p),
    ]


WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
MONITORENUMPROC = ctypes.WINFUNCTYPE(
    wintypes.BOOL,
    wintypes.HMONITOR,
    wintypes.HDC,
    ctypes.POINTER(wintypes.RECT),
    wintypes.LPARAM,
)


def _get_process_name(pid: int, pid_cache: dict[int, str] | None = None) -> str:
    """Return executable basename for a process ID, or empty string if inaccessible."""
    if pid_cache is not None and pid in pid_cache:
        return pid_cache[pid]
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        if pid_cache is not None:
            pid_cache[pid] = ""
        return ""
    try:
        buf_len = wintypes.DWORD(512)
        buf = ctypes.create_unicode_buffer(512)
        name = os.path.basename(buf.value) if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len)) else ""
        if pid_cache is not None:
            pid_cache[pid] = name
        return name
    finally:
        kernel32.CloseHandle(handle)


def _is_window_cloaked(hwnd: int) -> bool:
    """Check whether DWM cloaks the window (e.g., hidden UWP/background frames)."""
    cloaked = wintypes.DWORD(0)
    res = dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd),
        DWMWA_CLOAKED,
        ctypes.byref(cloaked),
        ctypes.sizeof(cloaked),
    )
    return res == 0 and cloaked.value != 0


def _get_window_rect(hwnd: int, rect: wintypes.RECT | None = None) -> dict[str, int]:
    """Return bounding coordinates and size for a window handle."""
    target = rect if rect is not None else wintypes.RECT()
    if not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(target)):
        raise OSError(f"GetWindowRect failed for hwnd={hwnd}")
    return {
        "left": int(target.left),
        "top": int(target.top),
        "right": int(target.right),
        "bottom": int(target.bottom),
        "width": int(target.right - target.left),
        "height": int(target.bottom - target.top),
    }


def _describe_window(hwnd: int, foreground_hwnd: int, pid_cache: dict[int, str] | None = None) -> dict[str, Any]:
    """Build window metadata dictionary for a valid window handle."""
    hwnd_obj = wintypes.HWND(hwnd)
    length = user32.GetWindowTextLengthW(hwnd_obj)
    title_buf = ctypes.create_unicode_buffer(length + 1)
    if length > 0:
        user32.GetWindowTextW(hwnd_obj, title_buf, length + 1)
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd_obj, ctypes.byref(pid))
    bounds = _get_window_rect(hwnd)
    return {
        "hwnd": int(hwnd),
        "pid": int(pid.value),
        "process_name": _get_process_name(int(pid.value), pid_cache),
        "title": title_buf.value,
        "bounds": bounds,
        "is_minimized": bool(user32.IsIconic(hwnd_obj)),
        "is_foreground": int(hwnd) == int(foreground_hwnd),
    }


def list_windows(query: str | None = None, include_minimized: bool = True) -> list[dict[str, Any]]:
    """List visible top-level non-cloaked Windows applications."""
    foreground_hwnd = int(user32.GetForegroundWindow())
    results: list[dict[str, Any]] = []
    q = (query or "").strip().lower()
    pid_cache: dict[int, str] = {}
    cloaked = wintypes.DWORD(0)
    rect = wintypes.RECT()
    pid_val = wintypes.DWORD(0)

    def _callback(hwnd: int, _lparam: int) -> bool:
        hwnd_obj = wintypes.HWND(hwnd)
        if not user32.IsWindowVisible(hwnd_obj):
            return True
        if (
            dwmapi.DwmGetWindowAttribute(hwnd_obj, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0
            and cloaked.value != 0
        ):
            return True
        length = user32.GetWindowTextLengthW(hwnd_obj)
        if length <= 0:
            return True
        is_min = bool(user32.IsIconic(hwnd_obj))
        if is_min and not include_minimized:
            return True

        try:
            bounds = _get_window_rect(hwnd, rect)
        except OSError:
            return True
        if not is_min and (bounds["width"] <= 0 or bounds["height"] <= 0):
            return True

        title_buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd_obj, title_buf, length + 1)
        title = title_buf.value

        user32.GetWindowThreadProcessId(hwnd_obj, ctypes.byref(pid_val))
        pid = int(pid_val.value)

        if q and q not in title.lower():
            proc_name = _get_process_name(pid, pid_cache)
            if q not in proc_name.lower():
                return True
        else:
            proc_name = _get_process_name(pid, pid_cache)

        results.append(
            {
                "hwnd": int(hwnd),
                "pid": pid,
                "process_name": proc_name,
                "title": title,
                "bounds": bounds,
                "is_minimized": is_min,
                "is_foreground": int(hwnd) == foreground_hwnd,
            }
        )
        return True

    user32.EnumWindows(WNDENUMPROC(_callback), 0)
    results.sort(key=lambda w: (not w["is_foreground"], w["is_minimized"], w["title"].lower()))
    return results


def resolve_window(hwnd: int | None = None, title_query: str | None = None) -> dict[str, Any]:
    """Resolve a single visible window by HWND or substring match on title/process."""
    if hwnd is not None:
        if not user32.IsWindow(wintypes.HWND(hwnd)):
            raise ValueError(f"Window handle {hwnd} is not valid.")
        return _describe_window(int(hwnd), user32.GetForegroundWindow())

    if not title_query or not title_query.strip():
        raise ValueError("Provide either 'hwnd' or 'title_query'.")

    matches = list_windows(query=title_query, include_minimized=True)
    if not matches:
        raise ValueError(f"No visible window matched '{title_query}'.")
    return matches[0]


class _DIBSurface:
    """Reusable GDI memory DC + top-down 32-bit DIBSection for zero-copy pixel readback."""

    def __init__(self) -> None:
        self.hdc_mem: int = 0
        self.hbmp: int = 0
        self.old_obj: int = 0
        self.width: int = 0
        self.height: int = 0
        self.buf: Any = None

    def ensure(self, hdc_ref: int, width: int, height: int) -> tuple[int, Any] | None:
        if not self.hdc_mem:
            self.hdc_mem = gdi32.CreateCompatibleDC(hdc_ref)
            if not self.hdc_mem:
                return None
        if self.width == width and self.height == height and self.hbmp:
            return self.hdc_mem, self.buf

        if self.hbmp:
            gdi32.SelectObject(self.hdc_mem, self.old_obj)
            gdi32.DeleteObject(self.hbmp)
            self.hbmp = 0
            self.buf = None
            self.width = 0
            self.height = 0

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height  # Top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        bits = ctypes.c_void_p()
        hbmp = gdi32.CreateDIBSection(hdc_ref, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
        if not hbmp or not bits.value:
            if hbmp:
                gdi32.DeleteObject(hbmp)
            return None

        self.old_obj = gdi32.SelectObject(self.hdc_mem, hbmp)
        self.hbmp = hbmp
        self.width = width
        self.height = height
        self.buf = (ctypes.c_ubyte * (width * height * 4)).from_address(bits.value)
        return self.hdc_mem, self.buf

    def close(self) -> None:
        if self.hdc_mem:
            if self.hbmp:
                gdi32.SelectObject(self.hdc_mem, self.old_obj)
                gdi32.DeleteObject(self.hbmp)
                self.hbmp = 0
            gdi32.DeleteDC(self.hdc_mem)
            self.hdc_mem = 0
        self.buf = None
        self.width = 0
        self.height = 0


_GDI_LOCK = threading.Lock()
_SRC_DIB = _DIBSurface()
_DST_DIB = _DIBSurface()
_SCREEN_HDC: int = 0


def _get_screen_hdc() -> int:
    global _SCREEN_HDC
    if not _SCREEN_HDC:
        _SCREEN_HDC = user32.GetDC(None)
    return _SCREEN_HDC


def _close_gdi_surfaces() -> None:
    global _SCREEN_HDC
    with _GDI_LOCK:
        _SRC_DIB.close()
        _DST_DIB.close()
        if _SCREEN_HDC:
            user32.ReleaseDC(None, _SCREEN_HDC)
            _SCREEN_HDC = 0


def _has_nonzero_sample(buf: Any) -> bool:
    """Quick O(1) sample check for non-black RGB pixels in a BGRX buffer."""
    mv = memoryview(buf).cast("B")
    step = max(4, (len(mv) // 512) & ~3)
    return bool(any(mv[0::step]) or any(mv[1::step]) or any(mv[2::step]))


def _scaled_size(width: int, height: int, max_width: int) -> tuple[int, int]:
    if max_width > 0 and width > max_width:
        ratio = max_width / float(width)
        return max_width, max(1, int(height * ratio))
    return width, height


def _draw_cursor_on_dc(
    hdc: int,
    origin_left: int,
    origin_top: int,
    src_width: int,
    src_height: int,
    dst_width: int | None = None,
    dst_height: int | None = None,
) -> None:
    """Composite the visible mouse cursor onto a captured DC (strictly read-only)."""
    ci = CURSORINFO()
    ci.cbSize = ctypes.sizeof(CURSORINFO)
    if not user32.GetCursorInfo(ctypes.byref(ci)):
        return
    if not (ci.flags & CURSOR_SHOWING) or not ci.hCursor:
        return

    ii = ICONINFO()
    if not user32.GetIconInfo(ctypes.c_void_p(ci.hCursor), ctypes.byref(ii)):
        return
    try:
        rel_x = int(ci.ptScreenPos.x) - origin_left - int(ii.xHotspot)
        rel_y = int(ci.ptScreenPos.y) - origin_top - int(ii.yHotspot)
        if rel_x >= src_width or rel_y >= src_height or rel_x < -128 or rel_y < -128:
            return

        dw = dst_width if dst_width is not None else src_width
        dh = dst_height if dst_height is not None else src_height
        if dw != src_width or dh != src_height:
            sx = dw / float(src_width)
            sy = dh / float(src_height)
            draw_x = int(round(rel_x * sx))
            draw_y = int(round(rel_y * sy))
            bm = BITMAP()
            hbm = ii.hbmColor if ii.hbmColor else ii.hbmMask
            if hbm and gdi32.GetObjectW(hbm, ctypes.sizeof(BITMAP), ctypes.byref(bm)):
                icon_w = int(bm.bmWidth)
                icon_h = int(bm.bmHeight) if ii.hbmColor else max(1, int(bm.bmHeight) // 2)
                draw_w = max(1, int(round(icon_w * sx)))
                draw_h = max(1, int(round(icon_h * sy)))
            else:
                draw_w = 0
                draw_h = 0
        else:
            draw_x, draw_y = rel_x, rel_y
            draw_w, draw_h = 0, 0

        user32.DrawIconEx(hdc, draw_x, draw_y, ctypes.c_void_p(ci.hCursor), draw_w, draw_h, 0, None, DI_NORMAL)
    finally:
        if ii.hbmMask:
            gdi32.DeleteObject(ii.hbmMask)
        if ii.hbmColor:
            gdi32.DeleteObject(ii.hbmColor)


def _grab_region(left: int, top: int, width: int, height: int, max_width: int = 0) -> Image.Image:
    """Capture a screen rectangle using reusable DIBSection + StretchBlt when scaling."""
    dst_w, dst_h = _scaled_size(width, height, max_width)
    with _GDI_LOCK:
        hdc_screen = _get_screen_hdc()
        if hdc_screen:
            surf = _DST_DIB.ensure(hdc_screen, dst_w, dst_h)
            if surf is not None:
                hdc_mem, buf = surf
                if dst_w != width or dst_h != height:
                    gdi32.SetStretchBltMode(hdc_mem, HALFTONE)
                    gdi32.SetBrushOrgEx(hdc_mem, 0, 0, None)
                    ok = gdi32.StretchBlt(
                        hdc_mem, 0, 0, dst_w, dst_h, hdc_screen, left, top, width, height, SRCCOPY
                    )
                else:
                    ok = gdi32.BitBlt(hdc_mem, 0, 0, width, height, hdc_screen, left, top, SRCCOPY)
                if ok:
                    _draw_cursor_on_dc(hdc_mem, left, top, width, height, dst_w, dst_h)
                    return Image.frombuffer("RGB", (dst_w, dst_h), buf, "raw", "BGRX", 0, 1)

    return ImageGrab.grab(bbox=(left, top, left + width, top + height), all_screens=True)


def _capture_with_print_window(
    hwnd: int,
    width: int,
    height: int,
    max_width: int = 0,
    origin_left: int | None = None,
    origin_top: int | None = None,
) -> Image.Image | None:
    """Capture a window off-screen via PrintWindow into reusable DIBSection without changing focus."""
    hwnd_obj = wintypes.HWND(hwnd)
    dst_w, dst_h = _scaled_size(width, height, max_width)
    with _GDI_LOCK:
        hdc_ref = _get_screen_hdc()
        if not hdc_ref:
            hdc_ref = user32.GetWindowDC(hwnd_obj)
            release_ref = True
        else:
            release_ref = False
        if not hdc_ref:
            return None
        try:
            src_surf = _SRC_DIB.ensure(hdc_ref, width, height)
            if src_surf is None:
                return None
            hdc_src, src_buf = src_surf

            ok = user32.PrintWindow(hwnd_obj, hdc_src, PW_RENDERFULLCONTENT)
            if not ok:
                ok = user32.PrintWindow(hwnd_obj, hdc_src, 0)
            if not ok:
                return None

            sampled_nonblack = _has_nonzero_sample(src_buf)
            if not sampled_nonblack:
                full_img = Image.frombuffer("RGB", (width, height), src_buf, "raw", "BGRX", 0, 1)
                if full_img.getbbox() is None:
                    return None
                if origin_left is not None and origin_top is not None:
                    _draw_cursor_on_dc(hdc_src, origin_left, origin_top, width, height)
                    full_img = Image.frombuffer("RGB", (width, height), src_buf, "raw", "BGRX", 0, 1)
                if dst_w != width or dst_h != height:
                    return full_img.resize((dst_w, dst_h), Image.Resampling.BILINEAR)
                return full_img

            if origin_left is not None and origin_top is not None:
                _draw_cursor_on_dc(hdc_src, origin_left, origin_top, width, height)

            if dst_w != width or dst_h != height:
                dst_surf = _DST_DIB.ensure(hdc_ref, dst_w, dst_h)
                if dst_surf is not None:
                    hdc_dst, dst_buf = dst_surf
                    gdi32.SetStretchBltMode(hdc_dst, HALFTONE)
                    gdi32.SetBrushOrgEx(hdc_dst, 0, 0, None)
                    if gdi32.StretchBlt(hdc_dst, 0, 0, dst_w, dst_h, hdc_src, 0, 0, width, height, SRCCOPY):
                        return Image.frombuffer("RGB", (dst_w, dst_h), dst_buf, "raw", "BGRX", 0, 1)

            return Image.frombuffer("RGB", (width, height), src_buf, "raw", "BGRX", 0, 1)
        finally:
            if release_ref:
                user32.ReleaseDC(hwnd_obj, hdc_ref)


def _prune_old_captures() -> None:
    """Keep disk usage bounded during a session by retaining only MAX_SAVED_CAPTURES files."""
    while len(_SESSION_FILES) > MAX_SAVED_CAPTURES:
        stale = _SESSION_FILES.popleft()
        try:
            stale.unlink(missing_ok=True)
        except OSError:
            pass


def cleanup_session_captures() -> int:
    """Delete all temporary screenshots created during this session and release cached GDI surfaces."""
    global _SESSION_DIR_CREATED
    _close_gdi_surfaces()
    deleted = 0
    targets = set(_SESSION_FILES)
    if SESSION_CAPTURE_DIR.exists():
        targets.update(SESSION_CAPTURE_DIR.glob("*.jpg"))
    for path in targets:
        try:
            if path.exists():
                path.unlink()
                deleted += 1
        except OSError:
            pass
    _SESSION_FILES.clear()
    _SESSION_DIR_CREATED = False
    try:
        if SESSION_CAPTURE_DIR.exists():
            SESSION_CAPTURE_DIR.rmdir()
    except OSError:
        pass
    return deleted


atexit.register(cleanup_session_captures)


def _encode_and_save(img: Image.Image, prefix: str, max_width: int, quality: int = 85) -> dict[str, Any]:
    """Resize if wider than max_width, save session-scoped JPEG, and return base64 + metadata."""
    global _SESSION_DIR_CREATED, _CAPTURE_SEQ
    rgb = img if img.mode == "RGB" else img.convert("RGB")
    if max_width > 0 and rgb.width > max_width:
        ratio = max_width / float(rgb.width)
        rgb = rgb.resize((max_width, max(1, int(rgb.height * ratio))), Image.Resampling.BILINEAR)

    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=quality)
    raw = buf.getvalue()

    if not _SESSION_DIR_CREATED:
        SESSION_CAPTURE_DIR.mkdir(parents=True, exist_ok=True)
        _SESSION_DIR_CREATED = True
    _CAPTURE_SEQ += 1
    out_path = SESSION_CAPTURE_DIR / f"{prefix}_{int(time.time() * 1000)}_{_CAPTURE_SEQ}.jpg"
    out_path.write_bytes(raw)
    _SESSION_FILES.append(out_path)
    _prune_old_captures()

    return {
        "base64_jpeg": base64.b64encode(raw).decode("ascii"),
        "image_path": str(out_path),
        "width": rgb.width,
        "height": rgb.height,
    }


def capture_window(
    hwnd: int | None = None,
    title_query: str | None = None,
    max_width: int = 1600,
) -> dict[str, Any]:
    """Capture a visible non-minimized window without changing foreground focus."""
    win = resolve_window(hwnd=hwnd, title_query=title_query)
    if win["is_minimized"]:
        raise ValueError(
            f"Window '{win['title']}' (hwnd={win['hwnd']}) is minimized; restore it manually to capture."
        )

    bounds = win["bounds"]
    if bounds["width"] <= 0 or bounds["height"] <= 0:
        raise ValueError(f"Window '{win['title']}' has empty bounds: {bounds}.")

    method = "PrintWindow"
    img = _capture_with_print_window(
        win["hwnd"],
        bounds["width"],
        bounds["height"],
        max_width=max_width,
        origin_left=bounds["left"],
        origin_top=bounds["top"],
    )
    if img is None:
        method = "BitBlt"
        img = _grab_region(bounds["left"], bounds["top"], bounds["width"], bounds["height"], max_width=max_width)

    encoded = _encode_and_save(img, prefix="window", max_width=max_width)
    return {
        "window": win,
        "capture_method": method,
        **encoded,
    }


def list_monitors() -> list[dict[str, int]]:
    """Return physical bounding boxes for all connected display monitors."""
    monitors: list[dict[str, int]] = []

    def _callback(_hmon: int, _hdc: int, lprc: Any, _lparam: int) -> bool:
        r = lprc.contents
        monitors.append(
            {
                "index": len(monitors),
                "left": int(r.left),
                "top": int(r.top),
                "right": int(r.right),
                "bottom": int(r.bottom),
                "width": int(r.right - r.left),
                "height": int(r.bottom - r.top),
            }
        )
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(_callback), 0)
    return monitors


def capture_screen(monitor_index: int | None = None, max_width: int = 1920) -> dict[str, Any]:
    """Capture all screens or a specific monitor index without changing window state."""
    if monitor_index is None:
        monitor_count = int(user32.GetSystemMetrics(SM_CMONITORS)) or 1
        left = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
        top = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
        width = int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
        height = int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
        if width <= 0 or height <= 0:
            left, top = 0, 0
            width = int(user32.GetSystemMetrics(SM_CXSCREEN))
            height = int(user32.GetSystemMetrics(SM_CYSCREEN))
        img = _grab_region(left, top, width, height, max_width=max_width)
        target: Any = "all"
    else:
        monitors = list_monitors()
        monitor_count = len(monitors)
        if monitor_index < 0 or monitor_index >= monitor_count:
            raise ValueError(f"monitor_index={monitor_index} out of range (0..{max(0, monitor_count - 1)}).")
        m = monitors[monitor_index]
        img = _grab_region(m["left"], m["top"], m["width"], m["height"], max_width=max_width)
        target = m

    encoded = _encode_and_save(img, prefix="screen", max_width=max_width)
    return {
        "monitor": target,
        "monitor_count": monitor_count,
        **encoded,
    }


# Pre-warm Pillow's JPEG encoder so the first capture call pays zero codec-init penalty.
Image.new("RGB", (1, 1)).save(io.BytesIO(), format="JPEG", quality=85)
