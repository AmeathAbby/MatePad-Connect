"""Send one Windows display over an HDC USB reverse tunnel."""
import argparse
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit
import webbrowser

BUNDLE = "com.matepadusb.lancontrol"
VIEW = Path(__file__).with_name("receiver.html").read_bytes()
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True)
class Display:
    name: str
    x: int
    y: int
    width: int
    height: int
    primary: bool


def displays():
    class MonitorInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                    ("work", wintypes.RECT), ("flags", wintypes.DWORD),
                    ("name", wintypes.WCHAR * 32)]

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HANDLE, wintypes.HDC,
        ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                          callback_type, wintypes.LPARAM]
    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
    user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    found = []

    @callback_type
    def add(handle, _dc, _rect, _data):
        info = MonitorInfo()
        info.size = ctypes.sizeof(info)
        if not user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            return False
        area = info.monitor
        found.append(Display(info.name, area.left, area.top, area.right - area.left,
                             area.bottom - area.top, bool(info.flags & 1)))
        return True

    if not user32.EnumDisplayMonitors(None, None, add, 0):
        raise OSError("Could not enumerate the Windows displays.")
    return sorted(found, key=lambda display: display.name)


class Usb:
    def __init__(self, executable):
        self.executable = executable
        targets = []
        for row in self.run("list", "targets", "-v").splitlines():
            columns = row.split()
            if len(columns) >= 3 and columns[1].upper() == "USB":
                targets.append(columns)
        if len(targets) != 1 or targets[0][2].lower() != "connected":
            states = ", ".join(columns[2] for columns in targets) or "none"
            raise RuntimeError(f"Connect and authorize one USB device. USB state: {states}.")
        self.target = targets[0][0]

    def run(self, *command):
        outcome = subprocess.run([self.executable, *command], capture_output=True,
                                 timeout=12, creationflags=CREATE_NO_WINDOW)
        if outcome.returncode:
            raise RuntimeError(f"HDC command failed (exit status {outcome.returncode}).")
        return outcome.stdout.decode("utf-8", errors="replace").strip()

    def device(self, *command):
        return self.run("-t", self.target, *command)

    @contextmanager
    def reverse(self, device_port, local_port):
        left, right = f"tcp:{device_port}", f"tcp:{local_port}"
        result = self.device("rport", left, right)
        if "OK" not in result:
            raise RuntimeError(f"Could not open the USB reverse tunnel: {result}")
        try:
            yield
        finally:
            try:
                self.device("fport", "rm", left, right)
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                print("USB tunnel cleanup could not reach the device.", file=sys.stderr)


class Video:
    def __init__(self, options, target):
        self.condition = threading.Condition()
        self.frame = None
        self.sequence = 0
        self.closed = False
        self.error = None
        self.exiting = False
        self.target = target
        self.options = options

    def __enter__(self):
        args = [self.options.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin"]
        if self.target is None:
            args += ["-re", "-f", "lavfi", "-i",
                     f"testsrc2=size=1440x944:rate={self.options.fps}"]
        else:
            d = self.target
            args += ["-f", "gdigrab", "-framerate", str(self.options.fps), "-draw_mouse", "1",
                     "-offset_x", str(d.x), "-offset_y", str(d.y),
                     "-video_size", f"{d.width}x{d.height}", "-i", "desktop",
                     "-vf", f"scale=w='min(iw,{self.options.max_width})':h=-2"]
        args += ["-an", "-c:v", "mjpeg", "-q:v", str(self.options.quality), "-f", "mpjpeg",
                 "-boundary_tag", "frame", "pipe:1"]
        self.process = subprocess.Popen(args, stdout=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
        self.reader = threading.Thread(target=self.read_frames, daemon=True)
        self.reader.start()
        return self

    def __exit__(self, *_):
        self.exiting = True
        if self.process.poll() is None:
            self.process.terminate()
        self.process.wait(timeout=5)
        self.reader.join(timeout=5)
        self.process.stdout.close()

    def read_frames(self):
        pipe = self.process.stdout
        check_layout_at = 0.0
        try:
            while line := pipe.readline():
                if line.strip() != b"--frame":
                    continue
                size = None
                while (line := pipe.readline()) and line.strip():
                    if line.lower().startswith(b"content-length:"):
                        size = int(line.split(b":", 1)[1])
                if not line:
                    break
                if size is None or not 0 < size <= 12 * 1024 * 1024:
                    raise ValueError("FFmpeg returned an invalid JPEG size.")
                frame = pipe.read(size)
                if len(frame) != size:
                    break
                now = time.monotonic()
                if self.target and now >= check_layout_at:
                    if self.target not in displays():
                        raise RuntimeError("Display layout changed. Restart the sender to select the display again.")
                    check_layout_at = now + 0.5
                with self.condition:
                    self.frame = frame
                    self.sequence += 1
                    self.condition.notify_all()
        except (OSError, ValueError, RuntimeError) as error:
            self.error = str(error)
        finally:
            with self.condition:
                self.closed = True
                self.frame = None
                self.condition.notify_all()
            if self.error:
                print(self.error, file=sys.stderr, flush=True)
            elif not self.exiting:
                print("FFmpeg stopped producing frames.", file=sys.stderr, flush=True)

    def next_frame(self, previous):
        with self.condition:
            self.condition.wait_for(lambda: self.closed or self.sequence > previous, timeout=5)
            if self.closed or self.sequence <= previous:
                return None, previous
            return self.frame, self.sequence


class ReceiverServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, video, token):
        super().__init__(("127.0.0.1", 0), ReceiverRequest)
        self.video = video
        self.route = "/" + token + "/"
        self.got_picture = threading.Event()
        self.streamed_frames = 0
        self.frame_counter_lock = threading.Lock()


class ReceiverRequest(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(8)
        super().setup()

    def log_message(self, *_):
        pass

    def begin_response(self, content_type, length=None):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; img-src 'self'; connect-src 'self'; "
                         "script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'")
        self.end_headers()

    def do_GET(self):
        path = urlsplit(self.path).path
        root = self.server.route
        try:
            if path == root:
                self.begin_response("text/html; charset=utf-8", len(VIEW))
                self.wfile.write(VIEW)
            elif path == root + "ready":
                self.begin_response("text/plain; charset=utf-8", 0)
                self.server.got_picture.set()
                print("Receiver confirmed the picture loaded.", flush=True)
            elif path == root + "video":
                self.stream()
            else:
                self.send_error(404)
        except (ConnectionError, TimeoutError, OSError):
            pass

    def stream(self):
        video = self.server.video
        frame, sequence = video.next_frame(0)
        if frame is None:
            self.send_error(503, "Video unavailable")
            return
        self.begin_response("multipart/x-mixed-replace; boundary=frame")
        while frame is not None:
            header = (f"--frame\r\nContent-Type: image/jpeg\r\n"
                      f"Content-Length: {len(frame)}\r\n\r\n").encode("ascii")
            self.wfile.write(header)
            self.wfile.write(frame)
            self.wfile.write(b"\r\n")
            with self.server.frame_counter_lock:
                self.server.streamed_frames += 1
            frame, sequence = video.next_frame(sequence)


def pick_display(options):
    if options.test_pattern:
        return None
    candidates = displays()
    if options.display is None:
        raise RuntimeError("Use --list-displays and pass the Windows extended display name with --display.")
    matches = [display for display in candidates
               if display.name.casefold() == options.display.casefold() and not display.primary]
    if len(matches) != 1:
        raise RuntimeError("Select a currently active non-primary display in Windows Extend mode.")
    return matches[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--list-displays", action="store_true")
    source.add_argument("--display", help=r"Extended display name, e.g. \\.\DISPLAY2")
    source.add_argument("--test-pattern", action="store_true")
    parser.add_argument("--hdc", default="hdc")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--fps", type=int, choices=(15, 24, 30), default=24)
    parser.add_argument("--max-width", type=int, choices=(1280, 1440, 1920), default=1440)
    parser.add_argument("--quality", type=int, choices=range(3, 13), default=6, metavar="3..12")
    parser.add_argument("--device-port", type=int, default=33681)
    parser.add_argument("--browser", action="store_true", help="Serve a tablet browser preview without installing the HAP.")
    parser.add_argument("--open-browser", action="store_true", help="Open a new tablet browser tab for this preview.")
    parser.add_argument("--local-test", action="store_true", help="Open a local test pattern without HDC.")
    parser.add_argument("--verify-seconds", type=int, default=0,
                        help="Exit after the receiver reports loading a frame, or after this timeout.")
    options = parser.parse_args()
    if options.list_displays:
        for d in displays():
            role = "primary" if d.primary else "extended"
            print(f"{d.name:15}  {d.width}x{d.height}  ({d.x}, {d.y})  {role}")
        return 0
    if options.open_browser and (not options.browser or options.local_test):
        parser.error("--open-browser requires --browser over USB.")
    if options.local_test and not options.test_pattern:
        parser.error("--local-test requires --test-pattern.")
    if not 1024 <= options.device_port <= 65535:
        parser.error("--device-port must be between 1024 and 65535.")
    if options.verify_seconds < 0:
        parser.error("--verify-seconds must be nonnegative.")

    target = pick_display(options)
    token = secrets.token_urlsafe(24)
    usb = None if options.local_test else Usb(options.hdc)
    if usb and not options.browser:
        if BUNDLE not in usb.device("shell", f"bm dump -n {BUNDLE}"):
            raise RuntimeError("Install the signed HarmonyOS receiver HAP before starting display capture.")

    with Video(options, target) as video, ReceiverServer(video, token) as server:
        port = server.server_port
        local_url = f"http://127.0.0.1:{port}{server.route}"
        if options.local_test:
            print(f"Local test page: {local_url}", flush=True)
            webbrowser.open(local_url)
            return serve(server, video, options.verify_seconds)
        with usb.reverse(options.device_port, port):
            url = f"http://127.0.0.1:{options.device_port}{server.route}"
            if options.browser:
                print(f"Open this URL in the current tablet browser tab: {url}", flush=True)
                if options.open_browser:
                    launched = usb.device("shell", f"aa start -A ohos.want.action.viewData -U {url}")
                    print(launched, flush=True)
            else:
                launched = usb.device("shell", f"aa start -a EntryAbility -b {BUNDLE} "
                                      f"--ps usbToken {token} --pi usbPort {options.device_port}")
                if "success" not in launched.lower():
                    raise RuntimeError(f"Could not launch the tablet receiver: {launched}")
                print("Receiver launched. Ctrl+C stops the stream.", flush=True)
            return serve(server, video, options.verify_seconds)


def serve(server, video, verify_seconds):
    server.timeout = 0.5
    deadline = time.monotonic() + verify_seconds
    while not video.closed:
        server.handle_request()
        if verify_seconds:
            with server.frame_counter_lock:
                streamed_frames = server.streamed_frames
            if server.got_picture.is_set() and streamed_frames >= 24:
                print(f"Video check passed. Sent {streamed_frames} frames.", flush=True)
                return 0
            if time.monotonic() >= deadline:
                print("No receiver frame acknowledgement before the timeout.", file=sys.stderr)
                return 1
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        sys.exit(str(error))





