"""An explicitly started, paired TLS LAN desktop server."""
from dataclasses import dataclass
import ctypes
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from ipaddress import IPv4Address, ip_network
import json
from pathlib import Path
import queue
import secrets
import shutil
import socket
import ssl
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

import control
import send
from audio import Audio
from privacy import Privacy

PORT = 49381
PAGE = Path(__file__).with_name("remote.html").read_bytes()
PROGRAM = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
LAN_NETWORKS = tuple(map(ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16")))


@dataclass
class CaptureOptions:
    ffmpeg: str
    fps: int = 24
    max_width: int = 1440
    quality: int = 6


def certificate(ip, directory):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, ip)])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=2))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(IPv4Address(ip))]), critical=False)
            .sign(key, hashes.SHA256()))
    cert_file = Path(directory, "certificate.pem")
    key_file = Path(directory, "key.pem")
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                         serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert_file, key_file)
    return cert.fingerprint(hashes.SHA256()).hex(), context


class Server(send.ReceiverServer):
    allow_reuse_address = False

    def __init__(self, ip, port, video, stop, audio, privacy=None, picture=None):
        from http.server import ThreadingHTTPServer
        ThreadingHTTPServer.__init__(self, (ip, port), Request)
        self.video = video
        self.origin = f"https://{ip}:{self.server_port}"
        self.code = secrets.token_urlsafe(18)
        self.session = ""
        self.peer = None
        self.active_until = 0.0
        self.last_touch = 0.0
        self.lock = threading.Lock()
        self.frame_counter_lock = threading.Lock()
        self.streamed_frames = 0
        self.got_picture = threading.Event()
        self.touch = control.Touch()
        self.focus = control.Focus(stop)
        self.stop = stop
        self.audio = audio
        self.privacy = privacy
        self.picture = picture

    def attach_tls(self, context):
        self.context = context

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            super().server_bind()
        except OSError as error:
            if error.winerror in (10013, 10048):
                raise OSError("远控端口已占用，请先停止旧版远控服务。") from error
            raise

    def get_request(self):
        raw, address = self.socket.accept()
        raw.settimeout(3)
        return self.context.wrap_socket(raw, server_side=True, do_handshake_on_connect=False), address

    def verify_request(self, request, address):
        ip = IPv4Address(address[0])
        return any(ip in block for block in LAN_NETWORKS) or ip.is_loopback

    def handle_error(self, request, address):
        if not isinstance(sys.exc_info()[1], (ssl.SSLError, ConnectionError)):
            super().handle_error(request, address)

    def reap(self):
        with self.lock:
            now = time.monotonic()
            if self.touch.contacts and now - self.last_touch > 1.5:
                self.touch.cancel()
            if self.session and now >= self.active_until:
                self.end_session()

    def end_session(self):
        self.session = ""
        self.peer = None
        self.touch.cancel()
        if self.privacy is not None:
            self.privacy.request(False)
        try:
            self.audio.set(False, False)
        except (OSError, TimeoutError):
            pass


class Request(send.ReceiverRequest):
    def reply(self, status, data=None, cookie=None):
        payload = b"" if data is None else json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def authorized(self):
        raw = self.headers.get("Cookie", "")
        if not raw or not self.server.session:
            return False
        cookie = SimpleCookie()
        cookie.load(raw)
        token = cookie.get("matepad")
        return bool(token and token.value.isascii() and self.server.peer == self.client_address[0] and
                    time.monotonic() < self.server.active_until and
                    secrets.compare_digest(self.server.session, token.value))

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/":
            self.begin_response("text/html; charset=utf-8", len(PAGE))
            self.wfile.write(PAGE)
            return
        if not self.authorized():
            self.reply(401)
            return
        if path == "/video":
            self.request.settimeout(1)
            self.stream()
        elif path == "/audio":
            self.stream_audio()
        elif path == "/focus":
            with self.server.lock:
                self.server.active_until = time.monotonic() + 6
            self.reply(200, {"focus": self.server.focus.value, "automatic": self.server.focus.available,
                             "privacy": bool(self.server.privacy and self.server.privacy.enabled)})
        else:
            self.reply(404)

    def stream(self):
        video = self.server.video
        previous = 0
        self.begin_response("multipart/x-mixed-replace; boundary=frame")
        try:
            while not self.server.stop.is_set() and self.authorized():
                frame, previous = video.next_frame(previous)
                if frame is None:
                    break
                self.wfile.write(f"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {len(frame)}\r\n\r\n".encode() + frame + b"\r\n")
        except OSError:
            pass

    def stream_audio(self):
        capture = self.server.audio.capture
        if capture is None:
            self.reply(409, {"error": "平板声音尚未开启。"})
            return
        rate, channels, chunks = capture
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Audio-Rate", str(rate))
        self.send_header("X-Audio-Channels", str(channels))
        self.end_headers()
        self.request.settimeout(1)
        try:
            while self.server.audio.capture is capture and self.authorized():
                try:
                    data = chunks.get(timeout=.25)
                except queue.Empty:
                    continue
                self.wfile.write(data)
        except OSError:
            pass

    def do_POST(self):
        path = urlsplit(self.path).path
        if self.headers.get("Origin") != self.server.origin or self.headers.get_content_type() != "application/json":
            self.reply(403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                self.reply(413)
                return
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError
        except (ValueError, UnicodeError, OSError):
            self.reply(400)
            return
        with self.server.lock:
            if path == "/pair":
                self.pair(data)
            elif not self.authorized():
                self.reply(401)
            elif path == "/input":
                try:
                    self.apply_input(data)
                except (ValueError, TypeError, KeyError):
                    self.reply(400)
                except OSError:
                    self.reply(409, {"error": "Windows 未接受该操作。"})
                else:
                    self.reply(204)
            elif path == "/disconnect":
                self.server.end_session()
                self.reply(204)
            elif path == "/settings":
                self.settings(data)
            else:
                self.reply(404)

    def settings(self, data):
        play, mute, cover = (data.get(field) for field in ("play", "mute", "privacy"))
        if any(type(value) is not bool for value in (play, mute, cover)):
            self.reply(400)
            return
        privacy = self.server.privacy
        if cover and privacy is None:
            self.reply(409, {"error": "请通过 Windows 程序窗口启动服务以使用隐私屏保。"})
            return
        before = bool(privacy and privacy.enabled)
        try:
            if privacy and cover != before:
                operation = privacy.request(cover, self.server.video.target, self.server.picture)
                try:
                    operation.result(timeout=5)
                except TimeoutError:
                    operation.cancel()
                    raise
            self.server.audio.set(play, mute)
        except Exception as error:
            if privacy and privacy.enabled != before:
                privacy.request(before, self.server.video.target, self.server.picture)
            message = str(error) if isinstance(error, OSError) and str(error).startswith("Windows") else (
                "Windows 无法应用此次声音或隐私设置。请检查默认播放设备和屏保图片。")
            self.reply(409, {"error": message})
        else:
            self.reply(204)

    def pair(self, data):
        code = data.get("code")
        if not isinstance(code, str) or not code.isascii() or not secrets.compare_digest(self.server.code, code):
            self.reply(403)
            return
        if self.server.session and time.monotonic() < self.server.active_until:
            self.reply(409)
            return
        self.server.session = secrets.token_urlsafe(32)
        self.server.peer = self.client_address[0]
        self.server.active_until = time.monotonic() + 6
        self.reply(200, cookie=f"matepad={self.server.session}; Path=/; Secure; HttpOnly; SameSite=Strict")

    def apply_input(self, data):
        kind = data["kind"]
        if kind == "touch":
            pointer, phase = data["id"], data["phase"]
            x, y = data["x"], data["y"]
            if (type(pointer) is not int or not 0 <= pointer <= 2**31-1 or
                phase not in ("down", "move", "up", "cancel") or
                type(x) not in (int, float) or type(y) not in (int, float) or
                not (0 <= x <= 1 and 0 <= y <= 1)):
                raise ValueError
            d = self.server.video.target
            if d not in send.displays():
                raise OSError("Desktop configuration changed")
            self.server.touch.inject(pointer, phase, d.x + round(x * (d.width - 1)), d.y + round(y * (d.height - 1)))
            self.server.last_touch = time.monotonic()
        elif kind == "text":
            value = data["text"]
            expected = data["focus"]
            if not isinstance(value, str) or len(value) > 500 or not isinstance(expected, str):
                raise ValueError
            if expected and expected != self.server.focus.value:
                raise OSError("Focus changed")
            control.keyboard(value)
        elif kind == "key" and data["key"] in control.KEYS:
            control.key(data["key"])
        else:
            raise ValueError


def run(ip, port, stop, status, ffmpeg=None, privacy=None, picture=None):
    address = IPv4Address(ip)
    if not address.is_loopback and not any(address in net for net in LAN_NETWORKS):
        raise ValueError("请选择本机的局域网 IPv4 地址。")
    if not ffmpeg:
        adjacent = PROGRAM / "ffmpeg.exe"
        ffmpeg = str(adjacent) if adjacent.is_file() else shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("找不到 FFmpeg。请将 ffmpeg.exe 放在程序旁边或加入 PATH。")
    with tempfile.TemporaryDirectory() as directory:
        fingerprint, tls = certificate(ip, directory)
        target = next(d for d in send.displays() if d.primary)
        audio = Audio()
        try:
            with send.Video(CaptureOptions(ffmpeg), target) as video, Server(
                    ip, port, video, stop, audio, privacy, picture) as server:
                server.attach_tls(tls)
                server.timeout = 0.2
                status(f"{ip}:{server.server_port}#{fingerprint}#{server.code}")
                while not stop.is_set() and not video.closed:
                    server.handle_request()
                    server.reap()
                if video.closed:
                    raise RuntimeError(video.error or "Windows 桌面采集已退出。")
                with server.lock:
                    server.end_session()
        finally:
            stop.set()
            if privacy:
                privacy.request(False)
            audio.close()


def addresses():
    found = set(socket.gethostbyname_ex(socket.gethostname())[2])
    preferred = ""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
            # A UDP connect selects the Windows route and sends no packets.
            route.connect(("192.0.2.1", 9))
            preferred = route.getsockname()[0]
            found.add(preferred)
    except OSError:
        pass
    return sorted((ip for ip in found if any(IPv4Address(ip) in net for net in LAN_NETWORKS)),
                  key=lambda ip: (ip != preferred, ip))


def mount(root, panel, sessions):
    ttk.Label(panel, text="局域网远程控制", style="Heading.TLabel").pack(anchor="w", padx=12)
    ttk.Label(panel, text="在同一局域网内，用配对串把平板连到这台电脑。",
              style="Hint.TLabel").pack(anchor="w", padx=12, pady=(2, 9))
    connection = ttk.Frame(panel)
    connection.pack(fill="x", padx=12)
    choices = addresses()
    ip = tk.StringVar(value=choices[0] if choices else "")
    ttk.Label(connection, text="电脑 IPv4 地址", style="Field.TLabel").grid(row=0, column=0, sticky="w")
    ttk.Label(connection, text="配对串", style="Field.TLabel").grid(row=0, column=1, padx=10, sticky="w")
    ttk.Combobox(connection, textvariable=ip, values=choices, width=18,
                 style="Glass.TCombobox").grid(row=1, column=0, pady=(4, 0), sticky="ew")
    pairing = tk.StringVar()
    ttk.Entry(connection, textvariable=pairing, state="readonly", style="Glass.TEntry",
              width=22).grid(row=1, column=1, padx=10, pady=(4, 0), sticky="ew")
    connection.columnconfigure(1, weight=1)
    cover = Privacy(root)
    picture = None
    picture_name = tk.StringVar(value="隐私屏保：纯黑")
    picture_row = ttk.Frame(panel)
    picture_row.pack(fill="x", padx=12, pady=(13, 0))
    ttk.Label(picture_row, textvariable=picture_name, style="Hint.TLabel",
              wraplength=320).pack(side="left", fill="x", expand=True)

    def select_picture():
        nonlocal picture
        path = filedialog.askopenfilename(title="选择隐私屏保图片",
                                          filetypes=[("图片", "*.png *.jpg *.jpeg *.bmp *.webp")])
        if path:
            picture = path
            picture_name.set("隐私屏保：" + Path(path).name)

    def clear_picture():
        nonlocal picture
        picture = None
        picture_name.set("隐私屏保：纯黑")

    choose_button = ttk.Button(picture_row, text="选择图片", command=select_picture, style="Secondary.TButton")
    choose_button.pack(side="left")
    clear_button = ttk.Button(picture_row, text="使用纯黑", command=clear_picture, style="Secondary.TButton")
    clear_button.pack(side="left", padx=(6, 0))
    buttons = ttk.Frame(panel)
    buttons.pack(anchor="w", padx=12, pady=(12, 0))
    message = tk.StringVar(value="服务未启动")
    ttk.Label(panel, textvariable=message, style="Status.TLabel", wraplength=570).pack(
        fill="x", padx=12, pady=(10, 0))
    events = queue.Queue()
    stop = threading.Event()
    worker = None

    def serve(value, chosen_picture):
        try:
            run(value, PORT, stop, lambda text: events.put(("ready", text)),
                privacy=cover, picture=chosen_picture)
        except Exception as error:
            events.put(("error", str(error)))
        else:
            events.put(("done", ""))

    def start():
        nonlocal worker
        if ctypes.windll.shell32.IsUserAnAdmin():
            message.set("请关闭管理员窗口，正常双击 MatePad Connect 后再使用局域网远控。")
            return
        try:
            value = str(IPv4Address(ip.get()))
            if not any(IPv4Address(value) in net for net in LAN_NETWORKS):
                raise ValueError
        except ValueError:
            message.set("请选择或填写本机的局域网 IPv4 地址。")
            return
        if not sessions.acquire("lan"):
            message.set("请先停止有线扩展屏。")
            return
        stop.clear()
        start_button.configure(state="disabled")
        choose_button.configure(state="disabled")
        clear_button.configure(state="disabled")
        message.set("正在启动…")
        worker = threading.Thread(target=serve, args=(value, picture))
        worker.start()

    def copy():
        if pairing.get():
            root.clipboard_clear()
            root.clipboard_append(pairing.get())

    def poll():
        cover.poll()
        try:
            while True:
                state, details = events.get_nowait()
                if state == "ready":
                    pairing.set(details)
                    message.set("服务已启动 · 等待平板配对")
                else:
                    sessions.release("lan")
                    pairing.set("")
                    message.set(details or "服务已停止")
                    start_button.configure(state="normal")
                    choose_button.configure(state="normal")
                    clear_button.configure(state="normal")
        except queue.Empty:
            pass
        root.after(100, poll)

    start_button = ttk.Button(buttons, text="启动服务", command=start, style="Primary.TButton")
    start_button.pack(side="left")
    ttk.Button(connection, text="复制", command=copy, style="Secondary.TButton").grid(
        row=1, column=2, pady=(4, 0))
    ttk.Button(buttons, text="停止", command=stop.set, style="Secondary.TButton").pack(side="left", padx=(8, 0))
    root.after(100, poll)
    return stop.set
