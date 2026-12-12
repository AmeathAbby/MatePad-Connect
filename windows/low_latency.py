"""Low-latency 1080p60 H.264 transport for the installed ArkWeb receiver."""
from collections import deque
from pathlib import Path
import socket
import struct
import subprocess
import threading
import time
from urllib.parse import parse_qs, urlsplit

import send

PAGE = Path(__file__).with_name("low_latency.html").read_bytes()
HEADER = struct.Struct(">BI")


def rtp_frames(sock, process):
    units = []
    fragment = None
    previous = None
    timestamp = None
    valid = True
    while process.poll() is None:
        try:
            packet = sock.recv(65536)
        except (TimeoutError, socket.timeout):
            continue
        if len(packet) < 13 or packet[0] != 0x80 or (packet[1] & 127) != 96:
            continue
        seq, pts = struct.unpack_from(">HI", packet, 2)
        if pts != timestamp:
            timestamp, units, fragment, valid = pts, [], None, True
        if previous is not None and seq != (previous + 1) & 0xffff:
            valid = False
        previous = seq
        payload = packet[12:]
        nal_type = payload[0] & 31
        if 1 <= nal_type <= 23:
            units.append(payload)
        elif nal_type == 24:
            data = memoryview(payload)[1:]
            while len(data) >= 2:
                size = int.from_bytes(data[:2], "big")
                data = data[2:]
                if not size or len(data) < size:
                    valid = False
                    break
                units.append(bytes(data[:size]))
                data = data[size:]
            valid = valid and not data
        elif nal_type == 28 and len(payload) >= 3:
            flag = payload[1]
            if flag & 0x80:
                fragment = bytearray([(payload[0] & 0xe0) | (flag & 31)])
            if fragment is None:
                valid = False
            else:
                fragment.extend(payload[2:])
                if flag & 0x40:
                    units.append(bytes(fragment))
                    fragment = None
        else:
            valid = False
        if packet[1] & 0x80:
            if valid and units and fragment is None:
                yield units
            timestamp = None


def make_config(sps, pps):
    return b"\x01" + sps[1:4] + b"\xff\xe1" + struct.pack(">H", len(sps)) + sps + b"\x01" + struct.pack(">H", len(pps)) + pps


class Video(send.Video):
    def capture_input(self):
        d = self.target
        if d is None:
            return ["-re", "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=60"]
        return ["-f", "gdigrab", "-framerate", "60", "-draw_mouse", "1",
                    "-offset_x", str(d.x), "-offset_y", str(d.y),
                    "-video_size", f"{d.width}x{d.height}", "-i", "desktop"]

    def frame_timing(self):
        return ["-fps_mode", "passthrough"]

    def validate_layout(self):
        if self.target not in send.displays():
            raise RuntimeError("Windows 显示布局改变，请重新开始扩展。")

    def __enter__(self):
        self.config = None
        self.frames = deque(maxlen=16)
        d = self.target
        cmd = [self.options.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin"]
        scale = ("scale=1920:1080:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                 "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1")
        cmd += self.capture_input()
        if d and (d.width, d.height) != (1920, 1080):
            cmd += ["-vf", scale]
        cmd += ["-an", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
                "-tune", "zerolatency", "-profile:v", "baseline", "-threads", "4",
                "-g", "15", "-bf", "0", "-b:v", "10M", "-maxrate", "14M", "-bufsize", "1M",
                *self.frame_timing(), "-flush_packets", "1", "-f", "rtp",
                "-payload_type", "96", "-rtpflags", "skip_rtcp"]
        self.rtp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.rtp.bind(("127.0.0.1", 0))
        self.rtp.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 * 1024)
        self.rtp.settimeout(0.2)
        port = self.rtp.getsockname()[1]
        try:
            self.process = subprocess.Popen(
                cmd + [f"rtp://127.0.0.1:{port}?pkt_size=1400"], stdout=subprocess.PIPE,
                creationflags=send.CREATE_NO_WINDOW)
        except BaseException:
            self.rtp.close()
            raise
        self.reader = threading.Thread(target=self.read_frames, daemon=True)
        self.reader.start()
        return self

    def __exit__(self, *args):
        try:
            super().__exit__(*args)
        finally:
            self.rtp.close()

    def read_frames(self):
        check_at = 0.0
        sps = pps = None
        try:
            for units in rtp_frames(self.rtp, self.process):
                kinds = [unit[0] & 31 for unit in units]
                for kind, unit in zip(kinds, units):
                    if kind == 7:
                        sps = unit
                    elif kind == 8:
                        pps = unit
                if not sps or not pps or not any(kind in (1, 5) for kind in kinds):
                    continue
                now = time.monotonic()
                if self.target and now >= check_at:
                    self.validate_layout()
                    check_at = now + 0.5
                with self.condition:
                    if self.config is None:
                        self.config = make_config(sps, pps)
                    sample = b"".join(struct.pack(">I", len(unit)) + unit for unit in units)
                    self.sequence += 1
                    self.frames.append((self.sequence, 5 in kinds, sample))
                    self.condition.notify_all()
        except (OSError, ValueError, RuntimeError) as error:
            self.error = str(error)
        finally:
            with self.condition:
                if not self.error and not self.exiting:
                    self.error = "H.264 编码器停止输出。请检查 FFmpeg 的 libx264 支持和 Windows 显示状态。"
                self.closed = True
                self.condition.notify_all()

    def next_sample(self, previous):
        with self.condition:
            self.condition.wait_for(lambda: self.closed or self.sequence > previous, timeout=2)
            if self.closed:
                return None
            if previous and self.sequence - previous <= 4:
                return next((f for f in self.frames if f[0] > previous), None)
            # Skip stale dependent frames and resume from a recent IDR.
            return next((f for f in reversed(self.frames) if f[1] and
                         f[0] > previous and self.sequence - f[0] <= 2), None)


class Server(send.ReceiverServer):
    def __init__(self, video, token):
        super().__init__(video, token)
        self.RequestHandlerClass = Request
        self.presented_fps = None
        self.receiver_error = None


class Request(send.ReceiverRequest):
    def do_GET(self):
        server = self.server
        request = urlsplit(self.path)
        path = request.path
        if path == server.route:
            self.begin_response("text/html; charset=utf-8", len(PAGE))
            self.wfile.write(PAGE)
        elif path == server.route + "h264":
            try:
                self.stream_avc()
            except (OSError, TimeoutError):
                pass
        elif path == server.route + "stats":
            fields = parse_qs(request.query)
            with server.frame_counter_lock:
                if "fps" in fields:
                    try:
                        server.presented_fps = float(fields["fps"][0])
                    except ValueError:
                        pass
                if "error" in fields:
                    server.receiver_error = fields["error"][0][:200]
            self.begin_response("text/plain; charset=utf-8", 0)
        else:
            super().do_GET()

    def stream_avc(self):
        video = self.server.video
        with video.condition:
            video.condition.wait_for(lambda: video.config or video.closed, timeout=4)
            config = video.config
        if not config:
            self.send_error(503)
            return
        self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.request.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 16 * 1024)
        self.request.settimeout(0.75)
        self.begin_response("application/octet-stream")
        self.wfile.write(HEADER.pack(2, len(config)) + config)
        previous = 0
        while not video.closed:
            sample = video.next_sample(previous)
            if sample is None:
                time.sleep(0.004)
                continue
            sequence, key, payload = sample
            discontinuity = previous and sequence != previous + 1
            self.wfile.write(HEADER.pack(3 if discontinuity else int(key), len(payload)) + payload)
            previous = sequence
            with self.server.frame_counter_lock:
                self.server.streamed_frames += 1
