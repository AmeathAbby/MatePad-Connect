"""Rounded Windows presentation for the shared desktop application."""
import ctypes as ct
from ctypes import wintypes as wt
from math import exp
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageDraw, ImageFilter, ImageTk


SURFACE = "#f7f8ff"
INK = "#141b38"
MUTED = "#53617d"
ACCENT = "#384ac1"
FONT = "Microsoft YaHei UI"


def rounded(master, size, radius, top, bottom, edge, highlight=None):
    scale = 3
    width, height = (value * scale for value in size)
    shape = (0, 0, width - 1, height - 1)
    mask = Image.new("L", (width, height))
    ImageDraw.Draw(mask).rounded_rectangle(shape, radius * scale, fill=255)
    rgb = Image.new("RGB", (width, height))
    paint = ImageDraw.Draw(rgb)
    for y in range(height):
        weight = y / (height - 1)
        color = tuple(round(a + (b - a) * weight) for a, b in zip(top, bottom))
        paint.line((0, y, width, y), fill=color)
    rgb.putalpha(mask)
    draw = ImageDraw.Draw(rgb)
    draw.rounded_rectangle(shape, radius * scale, outline=edge, width=scale)
    if highlight:
        draw.rounded_rectangle((scale, scale, width-scale-1, height-scale-1),
                               (radius-1)*scale, outline=highlight, width=scale)
    rendered = rgb.resize(size, Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(rendered, master=master)


def theme(root):
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TFrame", background=SURFACE)
    style.configure("TLabel", background=SURFACE, foreground=INK, font=(FONT, 10))
    style.configure("Heading.TLabel", font=(FONT, 21, "bold"))
    style.configure("Hint.TLabel", foreground=MUTED)
    style.configure("Field.TLabel", font=(FONT, 10, "bold"))
    root.option_add("*TCombobox*Listbox.background", "#f3f5ff")
    root.option_add("*TCombobox*Listbox.foreground", INK)
    root.option_add("*TCombobox*Listbox.selectBackground", "#485bce")
    root.option_add("*TCombobox*Listbox.font", (FONT, 10))
    icons = []

    def texture(size, radius, colors):
        photo = rounded(root, size, radius, *colors)
        icons.append(photo)
        return photo

    variants = {
        "Primary": [
            ((91, 108, 240), (57, 71, 201), "#4859cd", "#8091fc"),
            ((106, 127, 255), (66, 82, 218), "#4c60da", "#a1aeff"),
            ((66, 82, 209), (50, 64, 184), "#3545bc", "#6879ea"),
            ((224, 228, 248), (212, 219, 241), "#ced6ec", "#f5f7ff"),
        ],
        "Secondary": [
            ((255, 255, 255), (230, 236, 255), "#d4ddf4", "#ffffff"),
            ((255, 255, 255), (214, 225, 255), "#b4c5ee", "#ffffff"),
            ((231, 238, 255), (215, 225, 254), "#a8b9ec", "#f2f6ff"),
            ((246, 247, 253), (231, 235, 246), "#e1e7f5", "#fafbff"),
        ],
    }
    for family, gradients in variants.items():
        normal, hover, pressed, disabled = [texture((36, 32), 14, colors) for colors in gradients]
        element = "Glass." + family
        style.element_create(element, "image", normal, ("disabled", disabled),
                             ("pressed", pressed), ("active", hover), border=(15, 15), padding=0)
        name = family + ".TButton"
        style.layout(name, [(element, {"sticky": "nswe", "children": [
            ("Button.padding", {"sticky": "nswe", "children": [
                ("Button.focus", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})
            ]})
        ]})])
        foreground = "#ffffff" if family == "Primary" else "#293762"
        for button_name, base in ((name, SURFACE), ("Tab" + name, "#e1e9fd")):
            style.layout(button_name, style.layout(name))
            style.configure(button_name, anchor="center", padding=(17, 6), font=(FONT, 10, "bold"),
                            background=base, foreground=foreground)
            style.map(button_name, background=[("active", base), ("disabled", base)],
                      foreground=[("disabled", "#7180a2")])

    field = texture((32, 30), 11, ((252, 253, 255), (239, 243, 255), "#d2dcef", "#ffffff"))
    focus = texture((32, 30), 11, ((255, 255, 255), (242, 246, 255), "#687de7", "#ffffff"))
    inactive = texture((32, 30), 11, ((240, 243, 251), (230, 236, 249), "#dce3f5", "#f7faff"))
    style.element_create("Glass.Field", "image", field, ("disabled", inactive), ("focus", focus),
                         border=(12, 12), padding=(9, 4), sticky="nswe")
    caret = Image.new("RGBA", (48, 48))
    ImageDraw.Draw(caret).line([(10, 18), (24, 31), (38, 18)], fill=ACCENT, width=4, joint="curve")
    arrow = ImageTk.PhotoImage(caret.resize((16, 16), Image.Resampling.LANCZOS), master=root)
    icons.append(arrow)
    style.element_create("GlassCombobox.downarrow", "image", arrow, sticky="")
    for widget in ("Entry", "Combobox"):
        name = "Glass.T" + widget
        content = [(widget + ".padding", {"sticky": "nswe", "children": [
            (widget + ".textarea", {"sticky": "nswe"})]})]
        if widget == "Combobox":
            content.insert(0, ("GlassCombobox.downarrow", {"side": "right"}))
        style.layout(name, [("Glass.Field", {"sticky": "nswe", "children": content})])
        style.configure(name, padding=(3, 5), fieldbackground="#f3f6ff", foreground=INK,
                        background=SURFACE, insertcolor=INK)
        style.map(name, foreground=[("disabled", "#7786a0")],
                  background=[("disabled", SURFACE), ("readonly", SURFACE), ("active", SURFACE)],
                  fieldbackground=[("disabled", "#edf1fb"), ("readonly", "#f3f6ff")])
    badge = texture((32, 28), 12, ((238, 243, 255), (225, 234, 255), "#dbe5ff", "#f8faff"))
    style.element_create("Glass.Status", "image", badge, border=(13, 12), padding=0)
    style.layout("Status.TLabel", [("Glass.Status", {"sticky": "nswe", "children": [
        ("Label.padding", {"sticky": "nswe", "children": [("Label.label", {"sticky": "nswe"})]})
    ]})])
    style.configure("Status.TLabel", background=SURFACE, foreground="#2c418f",
                    padding=(13, 7), font=(FONT, 10))

    def switch_image(on):
        size = (42, 24)
        image = Image.new("RGBA", (126, 72))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((0, 0, 125, 71), 35, fill="#4c5fe0" if on else "#dce5f7",
                               outline="#5265dc" if on else "#cbd7ef", width=3)
        left = 62 if on else 6
        draw.ellipse((left, 6, left+58, 64), fill="#ffffff")
        photo = ImageTk.PhotoImage(image.resize(size, Image.Resampling.LANCZOS), master=root)
        icons.append(photo)
        return photo

    style.element_create("Glass.Switch", "image", switch_image(False), ("selected", switch_image(True)))
    style.layout("Glass.TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
        ("Glass.Switch", {"side": "left"}),
        ("Checkbutton.focus", {"side": "left", "children": [("Checkbutton.label", {"sticky": "nswe"})]})
    ]})])
    style.configure("Glass.TCheckbutton", background=SURFACE, foreground=INK, padding=(0, 4),
                    font=(FONT, 11, "bold"))
    style.map("Glass.TCheckbutton", background=[("active", SURFACE)])
    root.glass_images = icons


def backdrop(size):
    width, height = size
    image = Image.new("RGB", (width, height), "#e6edff")
    data = image.load()
    for y in range(height):
        for x in range(width):
            u, v = x / width, y / height
            violet = exp(-((u-.91)**2*9 + (v-.07)**2*16))
            aqua = exp(-((u-.12)**2*6 + (v-.60)**2*8))
            data[x, y] = (round(232-39*violet-32*aqua),
                          round(239-53*violet-11*aqua), round(255-3*aqua))
    return image


class Stage:
    def __init__(self, root):
        self.root = root
        theme(root)
        self.canvas = tk.Canvas(root, background="#e6edff", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.background = self.canvas.create_image(0, 0, anchor="nw")
        self.card = self.canvas.create_image(0, 0, anchor="nw")
        self.heading = self.canvas.create_text(39, 28, text="MatePad Connect", anchor="nw",
                                               fill=INK, font=(FONT, 28, "bold"))
        self.subtitle = self.canvas.create_text(42, 76, text="把 MatePad 用作扩展屏，或从平板控制电脑",
                                                anchor="nw", fill="#445479", font=(FONT, 11))
        self.panel_window = self.canvas.create_window(0, 0, anchor="nw")
        self.panels = {key: ttk.Frame(self.canvas) for key in ("usb", "lan")}
        self.tabs = {}
        for label, key in (("USB 有线扩展屏", "usb"), ("局域网远程控制", "lan")):
            button = ttk.Button(self.canvas, text=label, command=lambda key=key: self.select(key))
            self.tabs[key] = (button, self.canvas.create_window(0, 0, window=button, anchor="nw"))
        self.select("usb")
        self.canvas.bind("<Configure>", self.schedule)
        self.pending = None

    def schedule(self, _event):
        if self.pending is not None:
            self.root.after_cancel(self.pending)
        self.pending = self.root.after(22, self.paint)

    def select(self, mode):
        self.canvas.itemconfigure(self.panel_window, window=self.panels[mode])
        for key, (button, _) in self.tabs.items():
            button.configure(style="TabPrimary.TButton" if key == mode else "TabSecondary.TButton")

    def paint(self):
        self.pending = None
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        if w < 240 or h < 240:
            return
        small = backdrop((145, 100)).resize((w, h), Image.Resampling.BICUBIC)
        glow = Image.new("RGBA", (w, h))
        marks = ImageDraw.Draw(glow)
        marks.ellipse((w-241, -87, w-8, 161), fill=(220, 220, 255, 120))
        marks.ellipse((w-166, -18, w+38, 171), fill=(190, 203, 255, 153))
        small = Image.alpha_composite(small.convert("RGBA"), glow.filter(ImageFilter.GaussianBlur(34)))
        overlay = Image.new("RGBA", (w, h))
        rings = ImageDraw.Draw(overlay)
        rings.arc((w-240, -80, w-28, 133), 0, 360, fill=(255, 255, 255, 180), width=2)
        rings.arc((w-199, -52, w+13, 154), 0, 360, fill=(249, 252, 255, 135), width=2)
        small = Image.alpha_composite(small, overlay)
        self.back_image = ImageTk.PhotoImage(small, master=self.root)
        self.canvas.itemconfigure(self.background, image=self.back_image)
        self.card_image = rounded(self.root, (w-60, h-174), 28, (250, 251, 255), (232, 239, 255),
                                  "#ffffff", "#fcfdff")
        self.canvas.coords(self.card, 30, 151)
        self.canvas.itemconfigure(self.card, image=self.card_image)
        self.canvas.coords(self.panel_window, 48, 170)
        self.canvas.itemconfigure(self.panel_window, width=w-96, height=h-211)
        for x, (_, tab) in zip((41, 224), self.tabs.values()):
            self.canvas.coords(tab, x, 105)
            self.canvas.itemconfigure(tab, width=170)


def round_window(root):
    if not hasattr(ct.windll, "dwmapi"):
        return
    root.update_idletasks()
    parent = ct.windll.user32.GetParent
    parent.argtypes = (wt.HWND,)
    parent.restype = wt.HWND
    apply = ct.windll.dwmapi.DwmSetWindowAttribute
    apply.argtypes = (wt.HWND, wt.DWORD, ct.c_void_p, wt.DWORD)
    window = parent(root.winfo_id())
    for attribute, value in ((33, 2), (35, 0x00FFECE8), (36, 0x00381B14)):
        setting = ct.c_int(value)
        apply(window, attribute, ct.byref(setting), ct.sizeof(setting))
