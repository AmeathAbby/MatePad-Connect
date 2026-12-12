"""A click-through primary-screen cover excluded from desktop capture."""
import ctypes as ct
from ctypes import wintypes as wt
from concurrent.futures import Future
from queue import Empty, SimpleQueue
import tkinter as tk

from PIL import Image, ImageOps, ImageTk

user = ct.WinDLL("user32", use_last_error=True)
user.GetParent.argtypes = (wt.HWND,)
user.GetParent.restype = wt.HWND
user.GetWindowLongW.argtypes = (wt.HWND, ct.c_int)
user.SetWindowLongW.argtypes = (wt.HWND, ct.c_int, wt.LONG)
user.SetWindowDisplayAffinity.argtypes = (wt.HWND, wt.DWORD)
user.SetWindowPos.argtypes = (wt.HWND, wt.HWND, ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.UINT)
user.SetLayeredWindowAttributes.argtypes = (wt.HWND, wt.DWORD, wt.BYTE, wt.DWORD)
user.GetForegroundWindow.restype = wt.HWND
user.SetForegroundWindow.argtypes = (wt.HWND,)
user.GetAsyncKeyState.argtypes = (ct.c_int,)
user.GetAsyncKeyState.restype = ct.c_short


class Privacy:
    def __init__(self, root):
        user.SetThreadDpiAwarenessContext.argtypes = (ct.c_void_p,)
        user.SetThreadDpiAwarenessContext.restype = ct.c_void_p
        self.root = root
        self.window = None
        self.image = None
        self.enabled = False
        self.requests = SimpleQueue()

    def request(self, enabled, display=None, path=None):
        job = Future()
        self.requests.put((job, enabled, display, path))
        return job

    def poll(self):
        while True:
            try:
                job, enabled, display, path = self.requests.get_nowait()
            except Empty:
                break
            if job.set_running_or_notify_cancel():
                try:
                    self.show(display, path) if enabled else self.hide()
                except Exception as error:
                    job.set_exception(error)
                else:
                    job.set_result(None)
        if self.enabled and all(user.GetAsyncKeyState(key) < 0 for key in (0x11, 0x12, 0x7B)):
            self.hide()

    def show(self, display, path):
        if self.enabled:
            return
        if not display:
            raise OSError("目前找不到 Windows 主屏。")
        width, height = display.width, display.height
        foreground = user.GetForegroundWindow()
        previous_dpi = user.SetThreadDpiAwarenessContext(ct.c_void_p(-4))
        try:
            cover = tk.Toplevel(self.root, bg="black")
            self.window = cover
            cover.withdraw()
            cover.overrideredirect(True)
            cover.geometry(f"{width}x{height}+0+0")
            cover.update_idletasks()
            hwnd = user.GetParent(cover.winfo_id())
            cover.attributes("-topmost", True)
            if path:
                with Image.open(path) as original:
                    fitted = ImageOps.fit(ImageOps.exif_transpose(original).convert("RGB"),
                                          (width, height), Image.Resampling.LANCZOS)
                self.image = ImageTk.PhotoImage(fitted, master=cover)
                tk.Label(cover, image=self.image, bd=0, highlightthickness=0).pack(fill="both", expand=True)
            if not user.SetWindowDisplayAffinity(hwnd, 0x11):
                raise OSError("Windows 无法把隐私屏保排除在远程采集之外。")
            cover.deiconify()
            cover.update_idletasks()
            # Tk applies its own extended style while mapping the wrapper.
            # Set click-through and no-activate after that mapping.
            flags = 0x080800A0
            user.SetWindowLongW(hwnd, -20, user.GetWindowLongW(hwnd, -20) | flags)
            if ((user.GetWindowLongW(hwnd, -20) & flags) != flags or
                    not user.SetLayeredWindowAttributes(hwnd, 0, 255, 2)):
                raise OSError("Windows 无法创建可穿透输入的隐私屏保。")
            if not user.SetWindowPos(hwnd, wt.HWND(-1), display.x, display.y, width, height, 0x50):
                raise OSError("Windows 无法显示隐私屏保。")
            if foreground and user.GetForegroundWindow() == hwnd:
                user.SetForegroundWindow(foreground)
            self.enabled = True
        except Exception:
            self.hide()
            raise
        finally:
            if previous_dpi:
                user.SetThreadDpiAwarenessContext(previous_dpi)

    def hide(self):
        if self.window:
            self.window.destroy()
            self.window = None
        self.image = None
        self.enabled = False
