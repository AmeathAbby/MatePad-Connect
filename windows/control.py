"""Windows input injection and local text-focus detection."""
import ctypes as c
from ctypes import wintypes as w
import threading

user = c.WinDLL("user32", use_last_error=True)
UPTR = c.c_size_t


class PointerInfo(c.Structure):
    _fields_ = [
        ("kind", w.UINT), ("id", w.UINT), ("frame", w.UINT), ("flags", w.DWORD),
        ("device", w.HANDLE), ("window", w.HWND), ("pixel", w.POINT), ("himetric", w.POINT),
        ("pixel_raw", w.POINT), ("himetric_raw", w.POINT), ("time", w.DWORD), ("history", w.UINT),
        ("input", c.c_int), ("keys", w.DWORD), ("performance", c.c_ulonglong), ("button", c.c_int),
    ]


class TouchInfo(c.Structure):
    _fields_ = [("pointer", PointerInfo), ("flags", w.UINT), ("mask", w.UINT),
                ("contact", w.RECT), ("contact_raw", w.RECT), ("orientation", w.UINT), ("pressure", w.UINT)]


class MouseInput(c.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD), ("flags", w.DWORD),
                ("time", w.DWORD), ("extra", UPTR)]


class KeyboardInput(c.Structure):
    _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra", UPTR)]


class InputUnion(c.Union):
    _fields_ = [("mouse", MouseInput), ("keyboard", KeyboardInput)]


class Input(c.Structure):
    _anonymous_ = ("value",)
    _fields_ = [("kind", w.DWORD), ("value", InputUnion)]


user.InitializeTouchInjection.argtypes = (w.UINT, w.DWORD)
user.InjectTouchInput.argtypes = (w.UINT, c.POINTER(TouchInfo))
user.SendInput.argtypes = (w.UINT, c.POINTER(Input), c.c_int)


class Touch:
    def __init__(self):
        self.contacts = {}
        if not user.InitializeTouchInjection(10, 1):
            raise c.WinError(c.get_last_error())

    def inject(self, pointer, phase, x=0, y=0):
        draft = dict(self.contacts)
        if phase == "down" and pointer not in draft and len(draft) < 10:
            slot = next(n for n in range(1, 11) if all(p[0] != n for p in draft.values()))
            draft[pointer] = (slot, x, y)
            flags = 0x10000 | 2 | 4
        elif pointer in draft:
            slot, prev_x, prev_y = draft[pointer]
            if phase in ("up", "cancel"):
                x, y = prev_x, prev_y
                flags = 0x40000 | (0x8000 if phase == "cancel" else 0)
            elif phase == "move":
                flags = 0x20000 | 2 | 4
            else:
                return
            draft[pointer] = (slot, x, y)
        else:
            return
        frames = []
        for current, (number, left, top) in draft.items():
            item = TouchInfo()
            item.pointer.kind = 2
            item.pointer.id = number
            item.pointer.flags = flags if current == pointer else 0x20000 | 2 | 4
            item.pointer.pixel = w.POINT(left, top)
            item.mask = 1
            item.contact = w.RECT(left - 2, top - 2, left + 2, top + 2)
            frames.append(item)
        batch = (TouchInfo * len(frames))(*frames)
        if not user.InjectTouchInput(len(batch), batch):
            raise c.WinError(c.get_last_error())
        if phase in ("up", "cancel"):
            draft.pop(pointer)
        self.contacts = draft

    def cancel(self):
        for pointer in list(self.contacts):
            try:
                self.inject(pointer, "cancel")
            except OSError:
                self.contacts.pop(pointer, None)


def keyboard(text):
    data = text.encode("utf-16-le")
    events = []
    for i in range(0, len(data), 2):
        unit = int.from_bytes(data[i:i+2], "little")
        for flags in (4, 6):
            item = Input()
            item.kind = 1
            item.keyboard = KeyboardInput(0, unit, flags, 0, 0)
            events.append(item)
    if events:
        batch = (Input * len(events))(*events)
        if user.SendInput(len(batch), batch, c.sizeof(Input)) != len(batch):
            raise OSError("Windows refused keyboard input")


KEYS = {"enter": 13, "backspace": 8, "tab": 9, "escape": 27,
        "left": 37, "up": 38, "right": 39, "down": 40, "delete": 46}


def key(name):
    batch = (Input * 2)()
    for i in range(2):
        batch[i].kind = 1
        batch[i].keyboard = KeyboardInput(KEYS[name], 0, i * 2, 0, 0)
    if user.SendInput(2, batch, c.sizeof(Input)) != 2:
        raise OSError("Windows refused keyboard input")


class Focus:
    def __init__(self, stop):
        self.value = ""
        self.available = False
        self.thread = threading.Thread(target=self.poll, args=(stop,), daemon=True)
        self.thread.start()

    def poll(self, stop):
        import comtypes
        from comtypes.client import CreateObject, GetModule
        comtypes.CoInitialize()
        try:
            api = GetModule("UIAutomationCore.dll")
            automation = CreateObject(api.CUIAutomation, interface=api.IUIAutomation)
            self.available = True
            serial = 0
            previous = None
            while not stop.wait(0.22):
                try:
                    element = automation.GetFocusedElement()
                    supported = element.CurrentIsEnabled and element.CurrentIsKeyboardFocusable
                    if element.CurrentControlType == 50004 and supported:
                        # A read-only ValuePattern identifies edit fields that cannot accept input.
                        identity = None if element.GetCurrentPropertyValue(30046) is True else tuple(element.GetRuntimeId())
                    else:
                        identity = None
                    if identity != previous:
                        serial += 1
                        self.value = str(serial) if identity else ""
                        previous = identity
                except (OSError, comtypes.COMError):
                    self.value = ""
                    previous = None
        finally:
            self.available = False
            comtypes.CoUninitialize()
