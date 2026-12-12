"""Capture the default Windows playback device using WASAPI loopback."""
from concurrent.futures import Future
from queue import Empty, Full, Queue, SimpleQueue
import threading

import comtypes
import pyaudiowpatch as pa
from pycaw.pycaw import AudioUtilities


class Audio:
    def __init__(self):
        self.jobs = SimpleQueue()
        self.capture = None
        self.muted = False
        self.endpoint = None
        self.original_mute = False
        self.device = None
        self.stream = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def set(self, play, mute):
        pending = Future()
        self.jobs.put((pending, play, mute))
        return pending.result(timeout=5)

    def close(self):
        self.jobs.put(None)
        self.thread.join(6)

    def run(self):
        comtypes.CoInitialize()
        try:
            while (job := self.jobs.get()) is not None:
                result, play, mute = job
                if result.set_running_or_notify_cancel():
                    try:
                        self.change(play, mute)
                    except Exception as error:
                        result.set_exception(error)
                    else:
                        result.set_result(None)
        finally:
            try:
                self.change(False, False)
            finally:
                comtypes.CoUninitialize()

    def change(self, play, mute):
        old_play = self.capture is not None
        if play and not old_play:
            self.start_capture()
        try:
            if mute and not self.muted:
                self.endpoint = AudioUtilities.GetSpeakers().EndpointVolume
                self.original_mute = bool(self.endpoint.GetMute())
                self.endpoint.SetMute(True, None)
                self.muted = True
            elif not mute and self.muted:
                self.endpoint.SetMute(self.original_mute, None)
                self.endpoint = None
                self.muted = False
        except Exception:
            if play and not old_play:
                self.stop_capture()
            raise
        if not play:
            self.stop_capture()

    def start_capture(self):
        device = pa.PyAudio()
        chunks = Queue(maxsize=10)

        def callback(data, *_):
            try:
                chunks.put_nowait(data)
            except Full:
                try:
                    chunks.get_nowait()
                    chunks.put_nowait(data)
                except (Empty, Full):
                    pass
            return None, pa.paContinue

        try:
            info = device.get_default_wasapi_loopback()
            rate, channels = int(info["defaultSampleRate"]), int(info["maxInputChannels"])
            stream = device.open(format=pa.paInt16, channels=channels, rate=rate, input=True,
                                 input_device_index=info["index"], frames_per_buffer=rate // 50,
                                 stream_callback=callback)
        except Exception:
            device.terminate()
            raise
        self.device, self.stream = device, stream
        self.capture = (rate, channels, chunks)

    def stop_capture(self):
        self.capture = None
        if self.stream is not None:
            try:
                self.stream.close()
            finally:
                self.device.terminate()
                self.stream = self.device = None
