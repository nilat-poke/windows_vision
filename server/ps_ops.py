"""Read-only native COM helpers for File Explorer (IShellWindows) and UI Automation (IUIAutomation)."""

from __future__ import annotations

import atexit
from collections import deque
import ctypes
from ctypes import wintypes
import queue
import threading
from typing import Any
import urllib.parse
import urllib.request
import uuid

ole32 = ctypes.windll.ole32
oleaut32 = ctypes.windll.oleaut32

COINIT_MULTITHREADED = 0x0
COINIT_APARTMENTTHREADED = 0x2
CLSCTX_INPROC_SERVER = 0x1
CLSCTX_LOCAL_SERVER = 0x4
CLSCTX_ALL = CLSCTX_INPROC_SERVER | CLSCTX_LOCAL_SERVER
RPC_E_CHANGED_MODE = 0x80010106
E_ACCESSDENIED = 0x80070005
VT_I4 = 3

# IUIAutomation constants
UIA_BoundingRectanglePropertyId = 30001
UIA_ControlTypePropertyId = 30003
UIA_NamePropertyId = 30005
UIA_IsPasswordPropertyId = 30019
UIA_IsOffscreenPropertyId = 30022
UIA_ValueValuePropertyId = 30045
UIA_ValuePatternId = 10002
TreeScope_Element = 1
TreeScope_Children = 2

CONTROL_TYPES: dict[int, str] = {
    50000: "Button",
    50001: "Calendar",
    50002: "CheckBox",
    50003: "ComboBox",
    50004: "Edit",
    50005: "Hyperlink",
    50006: "Image",
    50007: "ListItem",
    50008: "List",
    50009: "Menu",
    50010: "MenuBar",
    50011: "MenuItem",
    50012: "ProgressBar",
    50013: "RadioButton",
    50014: "ScrollBar",
    50015: "Slider",
    50016: "Spinner",
    50017: "StatusBar",
    50018: "Tab",
    50019: "TabItem",
    50020: "Text",
    50021: "ToolBar",
    50022: "ToolTip",
    50023: "Tree",
    50024: "TreeItem",
    50025: "Custom",
    50026: "Group",
    50027: "Thumb",
    50028: "DataGrid",
    50029: "DataItem",
    50030: "Document",
    50031: "SplitButton",
    50032: "Window",
    50033: "Pane",
    50034: "Header",
    50035: "HeaderItem",
    50036: "Table",
    50037: "TitleBar",
    50038: "Separator",
    50039: "SemanticZoom",
    50040: "AppBar",
}


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_str(cls, s: str) -> "GUID":
        return cls.from_buffer_copy(uuid.UUID(s).bytes_le)


class VARIANT(ctypes.Structure):
    _fields_ = [
        ("vt", wintypes.WORD),
        ("wReserved1", wintypes.WORD),
        ("wReserved2", wintypes.WORD),
        ("wReserved3", wintypes.WORD),
        ("llVal", ctypes.c_longlong),
        ("pad", ctypes.c_longlong),
    ]


CLSID_CUIAutomation = GUID.from_str("{FF48DBA4-60EF-4201-AA87-54103EEF594E}")
IID_IUIAutomation = GUID.from_str("{30CBE57D-D9D0-452A-AB13-7AC5AC4825EE}")
IID_IUIAutomationValuePattern = GUID.from_str("{A94CD8B1-0844-4CD6-9D2D-640537AB39E9}")

CLSID_ShellWindows = GUID.from_str("{9BA05972-F6A8-11CF-A442-00A0C90A8F39}")
IID_IShellWindows = GUID.from_str("{85CB6900-4D95-11CF-960C-0080C7F4EE85}")
IID_IWebBrowser2 = GUID.from_str("{D30C1661-CDAF-11D0-8A3E-00C04FC9E26E}")
IID_IShellFolderViewDual = GUID.from_str("{E7A1AF80-4D96-11CF-960C-0080C7F4EE85}")
IID_FolderItems = GUID.from_str("{744129E0-CBE5-11CE-8350-444553540000}")
IID_FolderItem = GUID.from_str("{FAC32C80-CBE4-11CE-8350-444553540000}")


def _vtbl_fn(
    ptr: ctypes.c_void_p,
    index: int,
    restype: Any,
    *argtypes: Any,
    cache: dict[tuple[int, int], Any] | None = None,
) -> Any:
    vtbl_ptr = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p)).contents.value or 0
    if cache is not None:
        key = (vtbl_ptr, index)
        fn = cache.get(key)
        if fn is not None:
            return fn
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])
    if cache is not None:
        cache[(vtbl_ptr, index)] = fn
    return fn


def _qi(ptr: ctypes.c_void_p, iid: GUID) -> ctypes.c_void_p | None:
    out = ctypes.c_void_p()
    fn = _vtbl_fn(ptr, 0, ctypes.c_long, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))
    if fn(ptr, ctypes.byref(iid), ctypes.byref(out)) == 0 and out.value:
        return out
    return None


def _release(ptr: ctypes.c_void_p | None) -> None:
    if ptr and ptr.value:
        _vtbl_fn(ptr, 2, ctypes.c_ulong)(ptr)


def _read_bstr(bstr_ptr: ctypes.c_void_p) -> str:
    if not bstr_ptr.value:
        return ""
    try:
        return ctypes.wstring_at(bstr_ptr.value)
    finally:
        oleaut32.SysFreeString(bstr_ptr)


def _file_url_to_local_path(url: str) -> str:
    if not url or not url.lower().startswith("file:"):
        return ""
    parsed = urllib.parse.urlsplit(url)
    if parsed.netloc:
        return urllib.request.url2pathname(f"//{parsed.netloc}{parsed.path}")
    return urllib.request.url2pathname(parsed.path)


class _UiaContext:
    """Reusable IUIAutomation + CacheRequest handles bound to one MTA COM thread."""

    def __init__(self) -> None:
        self.uia = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(
            ctypes.byref(CLSID_CUIAutomation),
            None,
            CLSCTX_INPROC_SERVER,
            ctypes.byref(IID_IUIAutomation),
            ctypes.byref(self.uia),
        )
        if hr != 0 or not self.uia.value:
            raise RuntimeError(f"Failed to initialize IUIAutomation (hr={hr & 0xFFFFFFFF:#x})")

        self.elem_from_hwnd_cache = _vtbl_fn(
            self.uia, 10, ctypes.c_long, wintypes.HWND, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
        )
        get_ctrl_cond = _vtbl_fn(self.uia, 18, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
        create_cr = _vtbl_fn(self.uia, 20, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))

        self.cond = ctypes.c_void_p()
        self.cr = ctypes.c_void_p()
        if get_ctrl_cond(self.uia, ctypes.byref(self.cond)) != 0 or not self.cond.value:
            self.close()
            raise RuntimeError("Failed to get ControlViewCondition")
        if create_cr(self.uia, ctypes.byref(self.cr)) != 0 or not self.cr.value:
            self.close()
            raise RuntimeError("Failed to create IUIAutomationCacheRequest")

        add_prop = _vtbl_fn(self.cr, 3, ctypes.c_long, ctypes.c_int)
        add_pat = _vtbl_fn(self.cr, 4, ctypes.c_long, ctypes.c_int)
        put_scope = _vtbl_fn(self.cr, 7, ctypes.c_long, ctypes.c_int)
        put_filter = _vtbl_fn(self.cr, 9, ctypes.c_long, ctypes.c_void_p)

        for pid in (
            UIA_BoundingRectanglePropertyId,
            UIA_ControlTypePropertyId,
            UIA_NamePropertyId,
            UIA_IsPasswordPropertyId,
            UIA_IsOffscreenPropertyId,
            UIA_ValueValuePropertyId,
        ):
            add_prop(self.cr, pid)
        add_pat(self.cr, UIA_ValuePatternId)
        put_scope(self.cr, TreeScope_Element | TreeScope_Children)
        put_filter(self.cr, self.cond)

        self._vtbl_cache: dict[tuple[int, int], Any] = {}

    def read_window_ui(self, hwnd: int, max_depth: int, max_nodes: int) -> list[dict[str, Any]]:
        if hwnd == 0:
            return []
        root = ctypes.c_void_p()
        hr = self.elem_from_hwnd_cache(self.uia, wintypes.HWND(hwnd), self.cr, ctypes.byref(root))
        if hr != 0 or not root.value:
            return []

        cache = self._vtbl_cache
        out: list[dict[str, Any]] = []
        q: deque[tuple[ctypes.c_void_p, int, bool]] = deque([(root, 0, True)])

        off = wintypes.BOOL()
        pwd = wintypes.BOOL()
        ctrl_id = ctypes.c_int()
        bstr = ctypes.c_void_p()
        rect = wintypes.RECT()
        vp_ptr = ctypes.c_void_p()

        try:
            while q and len(out) < max_nodes:
                el, depth, children_cached = q.popleft()
                try:
                    get_off = _vtbl_fn(el, 70, ctypes.c_long, ctypes.POINTER(wintypes.BOOL), cache=cache)
                    if get_off(el, ctypes.byref(off)) == 0 and not off.value:
                        val = ""
                        get_pwd = _vtbl_fn(el, 67, ctypes.c_long, ctypes.POINTER(wintypes.BOOL), cache=cache)
                        if get_pwd(el, ctypes.byref(pwd)) == 0 and not pwd.value:
                            vp_ptr.value = None
                            get_pat_as = _vtbl_fn(
                                el, 15, ctypes.c_long, ctypes.c_int, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p),
                                cache=cache,
                            )
                            if (
                                get_pat_as(
                                    el,
                                    UIA_ValuePatternId,
                                    ctypes.byref(IID_IUIAutomationValuePattern),
                                    ctypes.byref(vp_ptr),
                                )
                                == 0
                                and vp_ptr.value
                            ):
                                vp_val = _vtbl_fn(vp_ptr, 6, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p), cache=cache)
                                bstr.value = None
                                if vp_val(vp_ptr, ctypes.byref(bstr)) == 0:
                                    val = _read_bstr(bstr)
                                _release(vp_ptr)

                        ctrl_name = ""
                        get_ctrl = _vtbl_fn(el, 53, ctypes.c_long, ctypes.POINTER(ctypes.c_int), cache=cache)
                        if get_ctrl(el, ctypes.byref(ctrl_id)) == 0:
                            ctrl_name = CONTROL_TYPES.get(ctrl_id.value, str(ctrl_id.value))

                        name = ""
                        bstr.value = None
                        get_name = _vtbl_fn(el, 55, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p), cache=cache)
                        if get_name(el, ctypes.byref(bstr)) == 0:
                            name = _read_bstr(bstr)

                        get_rect = _vtbl_fn(el, 75, ctypes.c_long, ctypes.POINTER(wintypes.RECT), cache=cache)
                        if get_rect(el, ctypes.byref(rect)) == 0:
                            bounds = {
                                "left": int(rect.left),
                                "top": int(rect.top),
                                "width": int(rect.right - rect.left),
                                "height": int(rect.bottom - rect.top),
                            }
                        else:
                            bounds = {"left": 0, "top": 0, "width": 0, "height": 0}

                        out.append(
                            {
                                "depth": depth,
                                "control_type": ctrl_name,
                                "name": name,
                                "value": val,
                                "bounds": bounds,
                            }
                        )

                    if depth < max_depth and (len(out) + len(q)) < (max_nodes * 2):
                        arr = ctypes.c_void_p()
                        next_cached = False
                        if children_cached:
                            get_ch = _vtbl_fn(el, 19, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p), cache=cache)
                            if get_ch(el, ctypes.byref(arr)) != 0:
                                arr.value = None
                                find_all = _vtbl_fn(
                                    el, 8, ctypes.c_long, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                                    ctypes.POINTER(ctypes.c_void_p), cache=cache,
                                )
                                find_all(el, TreeScope_Children, self.cond, self.cr, ctypes.byref(arr))
                                next_cached = True
                        else:
                            find_all = _vtbl_fn(
                                el, 8, ctypes.c_long, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                                ctypes.POINTER(ctypes.c_void_p), cache=cache,
                            )
                            find_all(el, TreeScope_Children, self.cond, self.cr, ctypes.byref(arr))
                            next_cached = True

                        if arr.value:
                            arr_len = _vtbl_fn(arr, 3, ctypes.c_long, ctypes.POINTER(ctypes.c_int), cache=cache)
                            arr_get = _vtbl_fn(
                                arr, 4, ctypes.c_long, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p), cache=cache
                            )
                            cnt = ctypes.c_int(0)
                            if arr_len(arr, ctypes.byref(cnt)) == 0:
                                limit = (max_nodes * 2) - (len(out) + len(q))
                                for i in range(min(cnt.value, limit)):
                                    child = ctypes.c_void_p()
                                    if arr_get(arr, i, ctypes.byref(child)) == 0 and child.value:
                                        q.append((child, depth + 1, next_cached))
                            _release(arr)
                finally:
                    _release(el)
        finally:
            while q:
                el, _, _ = q.popleft()
                _release(el)
        return out

    def close(self) -> None:
        _release(getattr(self, "cr", None))
        _release(getattr(self, "cond", None))
        _release(getattr(self, "uia", None))
        self.cr = ctypes.c_void_p()
        self.cond = ctypes.c_void_p()
        self.uia = ctypes.c_void_p()


def _inspect_file_explorer_native() -> list[dict[str, Any]]:
    sw = ctypes.c_void_p()
    hr = ole32.CoCreateInstance(
        ctypes.byref(CLSID_ShellWindows),
        None,
        CLSCTX_ALL,
        ctypes.byref(IID_IShellWindows),
        ctypes.byref(sw),
    )
    if hr != 0 or not sw.value:
        code = hr & 0xFFFFFFFF
        if code == E_ACCESSDENIED:
            raise RuntimeError("ShellWindows COM failed (0x80070005): Access is denied.")
        raise RuntimeError(f"ShellWindows COM failed (hr={code:#x})")

    items: list[dict[str, Any]] = []
    cache: dict[tuple[int, int], Any] = {}
    try:
        get_count = _vtbl_fn(sw, 7, ctypes.c_long, ctypes.POINTER(ctypes.c_long), cache=cache)
        get_item = _vtbl_fn(sw, 8, ctypes.c_long, VARIANT, ctypes.POINTER(ctypes.c_void_p), cache=cache)

        cnt = ctypes.c_long(0)
        hr_cnt = get_count(sw, ctypes.byref(cnt))
        if hr_cnt != 0:
            code = hr_cnt & 0xFFFFFFFF
            if code == E_ACCESSDENIED:
                raise RuntimeError("ShellWindows.Count failed (0x80070005): Access is denied.")
            raise RuntimeError(f"ShellWindows.Count failed (hr={code:#x})")

        for idx in range(cnt.value):
            var_idx = VARIANT(vt=VT_I4, llVal=idx)
            disp = ctypes.c_void_p()
            if get_item(sw, var_idx, ctypes.byref(disp)) != 0 or not disp.value:
                continue
            wb = None
            try:
                wb = _qi(disp, IID_IWebBrowser2)
                if wb is None:
                    continue
                wb_hwnd_fn = _vtbl_fn(wb, 37, ctypes.c_long, ctypes.POINTER(ctypes.c_ssize_t), cache=cache)
                wb_name_fn = _vtbl_fn(wb, 29, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p), cache=cache)
                wb_url_fn = _vtbl_fn(wb, 30, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p), cache=cache)
                wb_doc_fn = _vtbl_fn(wb, 18, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p), cache=cache)

                hwnd_val = ctypes.c_ssize_t(0)
                if wb_hwnd_fn(wb, ctypes.byref(hwnd_val)) != 0:
                    continue

                bstr_name = ctypes.c_void_p()
                title = _read_bstr(bstr_name) if wb_name_fn(wb, ctypes.byref(bstr_name)) == 0 else ""

                bstr_url = ctypes.c_void_p()
                url = _read_bstr(bstr_url) if wb_url_fn(wb, ctypes.byref(bstr_url)) == 0 else ""
                local_path = _file_url_to_local_path(url)

                selected: list[str] = []
                doc_disp = ctypes.c_void_p()
                if wb_doc_fn(wb, ctypes.byref(doc_disp)) == 0 and doc_disp.value:
                    sfv = None
                    folder_items = ctypes.c_void_p()
                    try:
                        sfv = _qi(doc_disp, IID_IShellFolderViewDual)
                        if sfv is not None:
                            sfv_sel_fn = _vtbl_fn(
                                sfv, 10, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p), cache=cache
                            )
                            if sfv_sel_fn(sfv, ctypes.byref(folder_items)) == 0 and folder_items.value:
                                fi_count_fn = _vtbl_fn(
                                    folder_items, 7, ctypes.c_long, ctypes.POINTER(ctypes.c_long), cache=cache
                                )
                                fi_item_fn = _vtbl_fn(
                                    folder_items, 10, ctypes.c_long, VARIANT, ctypes.POINTER(ctypes.c_void_p),
                                    cache=cache,
                                )
                                sel_cnt = ctypes.c_long(0)
                                if fi_count_fn(folder_items, ctypes.byref(sel_cnt)) == 0:
                                    for s_idx in range(min(sel_cnt.value, 50)):
                                        f_disp = ctypes.c_void_p()
                                        if fi_item_fn(folder_items, VARIANT(vt=VT_I4, llVal=s_idx), ctypes.byref(f_disp)) != 0 or not f_disp.value:
                                            continue
                                        f_item = None
                                        try:
                                            f_item = _qi(f_disp, IID_FolderItem)
                                            if f_item is None:
                                                continue
                                            fitem_path_fn = _vtbl_fn(
                                                f_item, 11, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p), cache=cache
                                            )
                                            bstr_path = ctypes.c_void_p()
                                            if fitem_path_fn(f_item, ctypes.byref(bstr_path)) == 0:
                                                selected.append(_read_bstr(bstr_path))
                                        finally:
                                            _release(f_item)
                                            _release(f_disp)
                    finally:
                        _release(folder_items)
                        _release(sfv)
                        _release(doc_disp)

                items.append(
                    {
                        "hwnd": int(hwnd_val.value),
                        "title": title,
                        "path": local_path,
                        "location_url": url,
                        "selected_items": selected,
                    }
                )
            except Exception:
                continue
            finally:
                _release(wb)
                _release(disp)
    finally:
        _release(sw)
    return items


class _COMThread:
    """Dedicated COM apartment worker thread (MTA for UIA, STA for Shell)."""

    def __init__(self, coinit_flags: int, name: str) -> None:
        self._coinit_flags = coinit_flags
        self._name = name
        self._lock = threading.Lock()
        self._req_q: queue.Queue[tuple[str, tuple[Any, ...], queue.Queue[tuple[bool, Any]]] | None] = queue.Queue()
        self._thread: threading.Thread | None = None

    def _ensure_thread_locked(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._req_q = queue.Queue()
        self._thread = threading.Thread(target=self._run, name=self._name, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        hr = ole32.CoInitializeEx(None, self._coinit_flags)
        did_init = hr in (0, 1)
        uia_ctx: _UiaContext | None = None
        try:
            while True:
                item = self._req_q.get()
                if item is None:
                    break
                op, args, reply_q = item
                try:
                    if op == "uia":
                        if uia_ctx is None:
                            uia_ctx = _UiaContext()
                        reply_q.put((True, uia_ctx.read_window_ui(*args)))
                    elif op == "explorer":
                        reply_q.put((True, _inspect_file_explorer_native()))
                    else:
                        reply_q.put((False, RuntimeError(f"Unknown COM op: {op}")))
                except Exception as exc:
                    reply_q.put((False, exc))
        finally:
            if uia_ctx is not None:
                uia_ctx.close()
            if did_init:
                ole32.CoUninitialize()

    def call(self, op: str, *args: Any) -> Any:
        reply_q: queue.Queue[tuple[bool, Any]] = queue.Queue(maxsize=1)
        with self._lock:
            self._ensure_thread_locked()
            self._req_q.put((op, args, reply_q))
        ok, payload = reply_q.get()
        if not ok:
            raise payload
        return payload

    def close(self) -> None:
        with self._lock:
            thread = self._thread
            if thread is None:
                return
            self._req_q.put(None)
            self._thread = None
        thread.join(timeout=1.5)


_MTA_WORKER = _COMThread(COINIT_MULTITHREADED, "wv-uia-mta")
_STA_WORKER = _COMThread(COINIT_APARTMENTTHREADED, "wv-shell-sta")


def cleanup_worker() -> None:
    """Shut down the COM worker threads cleanly if running."""
    _MTA_WORKER.close()
    _STA_WORKER.close()


atexit.register(cleanup_worker)


def inspect_file_explorer() -> list[dict[str, Any]]:
    """Read open File Explorer windows, current folder paths, and selected items via COM."""
    return list(_STA_WORKER.call("explorer"))


def read_window_ui(hwnd: int, max_depth: int = 4, max_nodes: int = 120) -> list[dict[str, Any]]:
    """Walk visible UI Automation elements for a window handle up to max_depth/max_nodes."""
    bounded_depth = max(1, min(int(max_depth), 10))
    bounded_nodes = max(1, min(int(max_nodes), 400))
    return list(_MTA_WORKER.call("uia", int(hwnd), bounded_depth, bounded_nodes))
