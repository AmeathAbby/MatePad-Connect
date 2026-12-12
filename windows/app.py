"""Windows desktop entry point for both MatePad Connect modes."""
import argparse
import ctypes as ct
from ctypes import wintypes as wt
import os
from pathlib import Path
import subprocess
import sys
import time
import tkinter as tk
from tkinter import messagebox

from glass import Stage, round_window
import host
import wired

APP = "MatePad Connect"


class Sessions:
    active = None
    close_error = ""

    def acquire(self, mode):
        if self.active is not None:
            return False
        self.active = mode
        self.close_error = ""
        return True

    def release(self, mode, error=""):
        if self.active == mode:
            self.active = None
            self.close_error = error


def main():
    if sys.stdout is None or sys.stderr is None:
        sink = open(os.devnull, "w", encoding="utf-8")
        sys.stdout = sys.stdout or sink
        sys.stderr = sys.stderr or sink
    parser = argparse.ArgumentParser()
    parser.add_argument("--usb-action", choices=("start", "stop"))
    parser.add_argument("--usb-settings", nargs=4, type=int, metavar=("FPS", "WIDTH", "QUALITY", "FAST"))
    args = parser.parse_args()
    if args.usb_settings:
        fps, width, quality, fast = args.usb_settings
        if fps not in (15, 24, 30) or width not in (1280, 1440, 1920) or not 3 <= quality <= 12 or fast not in (0, 1):
            parser.error("Invalid USB settings")
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ct.c_void_p, wt.BOOL, wt.LPCWSTR)
    kernel.CreateMutexW.restype = wt.HANDLE
    kernel.CloseHandle.argtypes = (wt.HANDLE,)
    deadline = time.monotonic() + (8 if args.usb_action else 0)
    while True:
        handle = kernel.CreateMutexW(None, False, "Local\\MatePadConnectDesktop")
        already_open = ct.get_last_error() == 183
        if handle and not already_open:
            break
        if handle:
            kernel.CloseHandle(handle)
        if time.monotonic() >= deadline:
            ct.windll.user32.MessageBoxW(None, "MatePad Connect 已经打开。", APP, 0x30)
            return
        time.sleep(.12)

    try:
        root = tk.Tk()
        root.title(APP)
        root.iconbitmap(default=str(Path(__file__).with_name("assets") / "matepad-connect.ico"))
        root.geometry("830x565")
        root.minsize(750, 555)
        stage = Stage(root)
        round_window(root)
        sessions = Sessions()
        closing = False

        def request_admin(report, disable, settings):
            command = ["--usb-action", "stop" if disable else "start", "--usb-settings",
                       *(str(value) for value in settings)]
            if not getattr(sys, "frozen", False):
                command.insert(0, str(Path(__file__).resolve()))
            shell = ct.windll.shell32.ShellExecuteW
            shell.argtypes = (wt.HWND, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, ct.c_int)
            shell.restype = ct.c_void_p
            result = shell(None, "runas", sys.executable, subprocess.list2cmdline(command), None, 1)
            if result and result > 32:
                root.destroy()
            else:
                report("USB 模式需要管理员授权。")

        stop_usb = wired.mount(root, stage.panels["usb"], sessions, request_admin, args.usb_settings,
                              args.usb_action)
        stop_lan = host.mount(root, stage.panels["lan"], sessions)

        def close():
            nonlocal closing
            closing = True
            stop_usb()
            stop_lan()

        def poll_close():
            if closing and sessions.active is None:
                if sessions.close_error:
                    messagebox.showerror(APP, sessions.close_error)
                root.destroy()
            else:
                root.after(100, poll_close)

        root.protocol("WM_DELETE_WINDOW", close)
        root.after(100, poll_close)
        root.mainloop()
    finally:
        kernel.CloseHandle(handle)


if __name__ == "__main__":
    main()
