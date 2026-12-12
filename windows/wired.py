import ctypes
import os
from pathlib import Path
import queue
import secrets
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk
import winreg

import send
import low_latency

SYSTEM = Path(os.environ["WINDIR"]) / "System32"
PROGRAM = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
DEVICE_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$matches = @(Get-PnpDevice -Class Display | Where-Object {
  (Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName DEVPKEY_Device_HardwareIds -ErrorAction SilentlyContinue).Data -contains 'Root\MttVDD'
})
if ($matches.Count -ne 1) { throw 'Expected exactly one installed Virtual Display Driver (Root\MttVDD).' }
$dev = $matches[0].InstanceId
function Test-Disabled {
  $flags = (Get-PnpDeviceProperty -InstanceId $dev -KeyName DEVPKEY_Device_ConfigFlags -ErrorAction SilentlyContinue).Data
  $node = Get-PnpDevice -InstanceId $dev
  return [bool](($flags -band 1) -or $node.Problem -eq 'CM_PROB_DISABLED')
}
if ((Test-Disabled) -eq $Enable) {
  $action = if ($Enable) { '/enable-device' } else { '/disable-device' }
  & "$env:WINDIR\System32\pnputil.exe" $action $dev
  if ($LASTEXITCODE -ne 0) {
    if ($Enable) { Enable-PnpDevice -InstanceId $dev -Confirm:$false -ErrorAction Stop }
    else { Disable-PnpDevice -InstanceId $dev -Confirm:$false -ErrorAction Stop }
  }
}
if ((Test-Disabled) -eq $Enable) { throw 'Windows did not apply the requested virtual display state.' }
"""


def set_device(enabled):
    script = ("$Enable = $true\n" if enabled else "$Enable = $false\n") + DEVICE_SCRIPT
    shell = SYSTEM / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    result = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", script],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            errors="replace", timeout=25, creationflags=send.CREATE_NO_WINDOW)
    if result.returncode:
        raise RuntimeError(result.stdout.strip() or f"Windows 错误 {result.returncode}")


def find_tool(name, extra):
    for path in [PROGRAM / (name + ".exe"), *extra]:
        if path.is_file():
            return str(path)
    detected = shutil.which(name)
    if detected:
        return detected
    raise RuntimeError(f"找不到 {name}.exe。请把该工具放到 EXE 同目录，或添加到 PATH。")


def hdc_paths():
    base = Path("default/openharmony/toolchains/hdc.exe")
    if sdk := os.environ.get("DEVECO_SDK_HOME"):
        yield Path(sdk) / base
    uninstall = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, uninstall) as entries:
                for index in range(winreg.QueryInfoKey(entries)[0]):
                    try:
                        with winreg.OpenKey(entries, winreg.EnumKey(entries, index)) as item:
                            name = winreg.QueryValueEx(item, "DisplayName")[0]
                            if name.startswith("DevEco Studio"):
                                install = winreg.QueryValueEx(item, "InstallLocation")[0]
                                if install:
                                    yield Path(install) / "sdk" / base
                    except OSError:
                        continue
        except OSError:
            continue


def pick_virtual_display(original, stop):
    deadline = time.monotonic() + 18
    switch_at = time.monotonic() + 2
    candidate = None
    stable_since = 0.0
    while not stop.is_set() and time.monotonic() < deadline:
        candidates = [d for d in send.displays() if d.name not in original and not d.primary]
        if len(candidates) == 1:
            if candidates[0] != candidate:
                candidate = candidates[0]
                stable_since = time.monotonic()
            elif time.monotonic() - stable_since >= 1.5:
                return candidate
            stop.wait(0.25)
            continue
        candidate = None
        if len(candidates) > 1:
            raise RuntimeError("出现了多块新显示器，无法唯一识别虚拟屏。")
        if time.monotonic() >= switch_at:
            ctypes.windll.user32.SetDisplayConfig(0, None, 0, None, 0x84)
            switch_at = float("inf")
        stop.wait(0.25)
    if not stop.is_set():
        raise RuntimeError("Windows 未启用虚拟扩展屏。")
    return None


def run_session(stop, status, fps, width, quality, fast=False):
    options = type("Options", (), {})()
    options.hdc = find_tool("hdc", hdc_paths())
    winget = Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WinGet" / "Packages"
    ffmpeg_paths = sorted(winget.glob("Gyan.FFmpeg*/*/bin/ffmpeg.exe"), reverse=True)
    options.ffmpeg = find_tool("ffmpeg", ffmpeg_paths)
    options.fps, options.max_width, options.quality = fps, width, quality
    usb = send.Usb(options.hdc)
    if send.BUNDLE not in usb.device("shell", f"bm dump -n {send.BUNDLE}"):
        raise RuntimeError("请先在平板上安装 MatePad Connect 鸿蒙 App。")
    status("启用虚拟显示器…")
    set_device(False)
    try:
        original = {d.name for d in send.displays()}
        set_device(True)
        target = pick_virtual_display(original, stop)
        if target is None:
            return
        token = secrets.token_urlsafe(24)
        video_type, server_type = (low_latency.Video, low_latency.Server) if fast else (send.Video, send.ReceiverServer)
        with video_type(options, target) as video, server_type(video, token) as server:
            port = 33000 + secrets.randbelow(25000)
            with usb.reverse(port, server.server_port):
                launched = usb.device("shell", f"aa start -a EntryAbility -b {send.BUNDLE} --ps usbToken {token} --pi usbPort {port}")
                if "success" not in launched.lower():
                    raise RuntimeError(f"启动平板 App 失败。{launched}")
                status(f"等待平板确认画面 · {target.width} × {target.height}")
                server.timeout = 0.3
                confirmed = False
                shown_fps = None
                deadline = time.monotonic() + 25
                next_usb_check = time.monotonic() + 2
                while not stop.is_set() and not video.closed:
                    server.handle_request()
                    if not confirmed and server.got_picture.is_set():
                        confirmed = True
                        status("正在发送 · 1080p60 H.264" if fast else f"正在发送 · {target.width} × {target.height} · {fps} FPS 上限")
                    if fast and server.receiver_error and not confirmed:
                        raise RuntimeError(f"平板解码失败。{server.receiver_error}")
                    if fast and server.presented_fps is not None and server.presented_fps != shown_fps:
                        shown_fps = server.presented_fps
                        status(f"1080p H.264 · 平板绘制 {shown_fps:.1f} FPS")
                    now = time.monotonic()
                    if now >= next_usb_check:
                        rows = usb.run("list", "targets", "-v").splitlines()
                        if not any(row.split()[:3] == [usb.target, "USB", "Connected"] for row in rows):
                            raise RuntimeError("平板 USB 已断开。")
                        next_usb_check = now + 2
                    if not confirmed and now > deadline:
                        raise RuntimeError("平板没有确认收到画面。请解锁平板后重试。")
                if video.closed and not stop.is_set():
                    raise RuntimeError(video.error or "画面采集中断。")
    finally:
        status("关闭虚拟显示器…")
        set_device(False)


def mount(root, panel, sessions, request_admin, settings=None, pending=None):
    fps, width, quality, use_fast = settings or (24, 1440, 6, 1)
    ttk.Label(panel, text="USB 有线扩展屏", style="Heading.TLabel").grid(
        row=0, column=0, columnspan=3, sticky="w", padx=12)
    ttk.Label(panel, text="连接并解锁平板，把 Windows 窗口拖到新扩展屏。", style="Hint.TLabel").grid(
        row=1, column=0, columnspan=3, sticky="w", padx=12, pady=(2, 9))
    vars_ = [tk.StringVar(value=str(v)) for v in (width, fps, quality)]
    choices = [(1280,1440,1920), (15,24,30), tuple(range(3,13))]
    fast = tk.BooleanVar(value=bool(use_fast))
    enc_controls = []
    for column,(label,values,var) in enumerate(zip(("画面宽度上限", "帧率上限", "JPEG 质量（越小越清晰）"), choices,vars_)):
        panel.columnconfigure(column, weight=1)
        ttk.Label(panel, text=label, style="Field.TLabel").grid(
            row=3, column=column, padx=(12, 8), pady=(12, 3), sticky="w")
        control = ttk.Combobox(panel, values=values, textvariable=var, width=10, style="Glass.TCombobox")
        control.grid(row=4, column=column, padx=(12, 8), sticky="ew")
        enc_controls.append(control)

    def mode_changed():
        for control in enc_controls:
            control.configure(state="disabled" if fast.get() else "readonly")

    ttk.Checkbutton(panel, text="  1080p60 低延迟（H.264）", variable=fast, command=mode_changed,
                    style="Glass.TCheckbutton").grid(row=2, column=0, columnspan=3, padx=12, sticky="w")
    mode_changed()
    status = tk.StringVar(value="等待连接")
    ttk.Label(panel, textvariable=status, style="Status.TLabel", wraplength=570).grid(
        row=6, column=0, columnspan=3, padx=12, pady=(11, 0), sticky="ew")
    events = queue.Queue()
    stop = threading.Event()
    busy = False

    def work(disable, options):
        try:
            if disable:
                set_device(False)
            else:
                run_session(stop, lambda msg: events.put(("status",msg)), *options)
        except Exception as error:
            events.put(("done",f"操作失败 · {error}"))
        else:
            events.put(("done","已停止 · 虚拟显示器已关闭。"))

    def begin(disable=False):
        nonlocal busy
        if busy:
            if disable:
                stop.set()
                status.set("正在停止…")
            return
        if sessions.active is not None:
            status.set("请先停止局域网远控。")
            return
        args = (int(vars_[1].get()), int(vars_[0].get()), int(vars_[2].get()), int(fast.get()))
        if not ctypes.windll.shell32.IsUserAnAdmin():
            request_admin(status.set, disable, args)
            return
        if not sessions.acquire("usb"):
            return
        busy = True
        stop.clear()
        start_button.configure(state="disabled")
        status.set("正在检查…")
        threading.Thread(target=work,args=(disable,args)).start()

    def poll():
        nonlocal busy
        try:
            while True:
                kind,msg=events.get_nowait()
                status.set(msg)
                if kind == "done":
                    busy=False
                    sessions.release("usb", msg if msg.startswith("操作失败") else "")
                    start_button.configure(state="normal")
        except queue.Empty:
            pass
        root.after(100,poll)

    buttons = ttk.Frame(panel)
    buttons.grid(row=5, column=0, columnspan=3, padx=12, pady=(16, 0), sticky="w")
    start_button = ttk.Button(buttons, text="开始扩展", command=begin, style="Primary.TButton")
    start_button.pack(side="left")
    ttk.Button(buttons, text="停止 / 关闭虚拟屏", command=lambda: begin(True),
               style="Secondary.TButton").pack(side="left", padx=(8, 0))
    root.after(100,poll)
    if pending and ctypes.windll.shell32.IsUserAnAdmin():
        root.after(300, lambda: begin(pending == "stop"))
    return stop.set
