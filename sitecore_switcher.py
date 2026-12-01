"""Sitecore Switcher — a dark-themed desktop app to switch between local Sitecore instances.

Each "site" profile groups the IIS sites (CM/CD, xConnect, Identity Server) and Windows
services (Solr, xConnect jobs) that make up one Sitecore instance. Switching stops every
other profile's components and starts the chosen one in dependency order.
"""
from __future__ import annotations

import ctypes
import os
import queue
import sys
import threading
import time
import webbrowser
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, ttk

import core
from core import EMPTY, MISSING, PARTIAL, PENDING, RUNNING, STOPPED, UNKNOWN, Profile

try:
    import pystray
    from PIL import Image, ImageDraw, ImageTk
    HAS_TRAY = True
except ImportError:          # the app still works, just without a tray icon
    HAS_TRAY = False

# ----------------------------------------------------------------------------- theme
BG = "#0e1016"
SURFACE = "#141720"
CARD = "#1a1e29"
CARD_HOVER = "#202534"
CARD_SEL = "#22274a"
BORDER = "#272c3d"
INPUT = "#0f121a"
TEXT = "#e8eaf1"
MUTED = "#8c92a8"
FAINT = "#575d74"
ACCENT = "#6366f1"
ACCENT_HI = "#7c7ff7"
EMERALD = "#10b981"
ROSE = "#f43f5e"
AMBER = "#f59e0b"
SLATE = "#64748b"
CYAN = "#06b6d4"
ORANGE = "#f97316"

STATE_STYLE = {
    RUNNING: ("Running", EMERALD), STOPPED: ("Stopped", ROSE), PENDING: ("Pending", AMBER),
    PARTIAL: ("Partial", AMBER), UNKNOWN: ("Unknown", SLATE), MISSING: ("Not found", SLATE),
    EMPTY: ("No components", SLATE),
}

MIN_LOADER_SECONDS = 0.6     # a status refresh takes ~0.2s; keep the loader visible a bit longer

SCALE = 1.0
FONTS: dict[str, tkfont.Font] = {}


def px(n):
    return int(round(n * SCALE))


def init_fonts(root):
    global SCALE
    SCALE = max(1.0, root.winfo_fpixels("1i") / 96.0)
    base = "Segoe UI"
    semi = "Segoe UI Semibold"
    spec = {
        "h1": (semi, 17), "title": (semi, 14), "h2": (semi, 11), "body": (base, 10),
        "body_b": (semi, 10), "small": (base, 9), "tiny": (semi, 8), "pill": (semi, 8),
        "btn": (semi, 10), "btn_sm": (semi, 9), "mono": ("Cascadia Mono", 9), "avatar": (semi, 11),
        "avatar_lg": (semi, 15), "logo": ("Segoe UI Symbol", 15, "bold"),
    }
    for k, (fam, size, *rest) in spec.items():
        FONTS[k] = tkfont.Font(root=root, family=fam, size=size, weight=rest[0] if rest else "normal")
    if "Cascadia Mono" not in tkfont.families(root):
        FONTS["mono"].configure(family="Consolas")


def blend(fg, bg, a):
    f = [int(fg[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(bg[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x * a + y * (1 - a)) for x, y in zip(f, b))


def round_rect(c, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
           x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, **kw)


def dark_titlebar(win):
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        on = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), ctypes.sizeof(on))
    except Exception:
        pass


def initials(name):
    parts = [p for p in name.replace("-", " ").replace(".", " ").replace("_", " ").split() if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    return name[:2].upper() if name else "?"


def host_of(url):
    return url.split("://", 1)[-1].rstrip("/") if url else "No URL set"


def make_icon_image(size=64):
    """Indigo rounded tile with two switch arrows — used for tray, window and .ico."""
    s = size * 4
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, s - 1, s - 1), radius=s // 4, fill=(99, 102, 241, 255))
    w = s // 16
    y1, y2 = int(s * .37), int(s * .63)
    l, r = int(s * .24), int(s * .76)
    head = int(s * .13)
    white = (255, 255, 255, 255)
    d.line((l, y1, r - head // 2, y1), fill=white, width=w)
    d.polygon([(r, y1), (r - head, y1 - head), (r - head, y1 + head)], fill=white)
    d.line((l + head // 2, y2, r, y2), fill=white, width=w)
    d.polygon([(l, y2), (l + head, y2 - head), (l + head, y2 + head)], fill=white)
    return img.resize((size, size), Image.LANCZOS)


# ----------------------------------------------------------------------------- widgets
class Pill(tk.Canvas):
    """Status capsule with a tinted background, coloured dot and label."""

    def __init__(self, parent, bg, state=UNKNOWN, large=False):
        self.h = px(26 if large else 22)
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0, height=self.h, width=px(80))
        self.bg, self.state, self.large = bg, None, large
        self.set(state)

    def set(self, state, bg=None):
        if bg and bg != self.bg:
            self.bg = bg
            self.configure(bg=bg)
        elif state == self.state:
            return
        self.state = state
        label, color = STATE_STYLE.get(state, STATE_STYLE[UNKNOWN])
        f = FONTS["btn_sm" if self.large else "pill"]
        w = f.measure(label) + px(32)
        h = self.h
        self.delete("all")
        self.configure(width=w)
        round_rect(self, 1, 1, w - 1, h - 1, h // 2, fill=blend(color, self.bg, .15),
                   outline=blend(color, self.bg, .40))
        d = px(6)
        self.create_oval(px(11), h / 2 - d / 2, px(11) + d, h / 2 + d / 2, fill=color, outline="")
        self.create_text(px(21), h / 2, text=label, anchor="w", fill=color, font=f)


class Badge(tk.Canvas):
    def __init__(self, parent, text, color, bg):
        f = FONTS["tiny"]
        w, h = max(f.measure(text) + px(14), px(58)), px(18)
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0, width=w, height=h)
        round_rect(self, 0, 0, w - 1, h - 1, px(5), fill=blend(color, bg, .16), outline="")
        self.create_text(w / 2, h / 2, text=text, fill=color, font=f)


class Button(tk.Canvas):
    """Rounded flat button: primary / secondary / ghost / danger."""
    STYLES = {
        "primary": (ACCENT, ACCENT_HI, "#ffffff", None),
        "secondary": (CARD, CARD_HOVER, TEXT, BORDER),
        "ghost": (None, CARD_HOVER, MUTED, None),
        "danger": (None, blend(ROSE, SURFACE, .14), ROSE, None),
    }

    def __init__(self, parent, text, command, kind="secondary", small=False, bg=None, width=None):
        self.pbg = bg or parent["bg"]
        self.font = FONTS["btn_sm" if small else "btn"]
        self.h = px(28 if small else 36)
        self.padx = px(11 if small else 16)
        self.text, self.command, self.kind, self.fixed_w = text, command, kind, width
        self.enabled, self.hover = True, False
        super().__init__(parent, bg=self.pbg, highlightthickness=0, bd=0, height=self.h,
                         width=self._width(), cursor="hand2")
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._click)
        self.draw()

    def _width(self):
        return self.fixed_w or self.font.measure(self.text) + self.padx * 2

    def _set_hover(self, v):
        self.hover = v
        self.draw()

    def _click(self, e):
        if self.enabled and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            self.command()

    def set_enabled(self, v):
        if v != self.enabled:
            self.enabled = v
            self.configure(cursor="hand2" if v else "arrow")
            self.draw()

    def draw(self):
        fill, hover_fill, fg, outline = self.STYLES[self.kind]
        cur = hover_fill if (self.hover and self.enabled) else fill
        if not self.enabled:
            fg = FAINT
            cur = blend(fill, self.pbg, .35) if fill else None
        w, h = self._width(), self.h
        self.delete("all")
        if cur or outline:
            round_rect(self, 1, 1, w - 1, h - 1, px(8), fill=cur or self.pbg, outline=outline or cur)
        self.create_text(w / 2, h / 2, text=self.text, fill=fg, font=self.font)


class Spinner(tk.Canvas):
    def __init__(self, parent, bg, size=18, color=ACCENT):
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0, width=px(size), height=px(size))
        self.size, self.color, self.angle, self.job = px(size), color, 0, None

    def start(self):
        if not self.job:
            self._tick()

    def stop(self):
        if self.job:
            self.after_cancel(self.job)
            self.job = None
        self.delete("all")

    def _tick(self):
        self.delete("all")
        p, s = px(2), self.size
        self.create_oval(p, p, s - p, s - p, outline=blend(self.color, self["bg"], .2), width=px(2))
        self.create_arc(p, p, s - p, s - p, start=self.angle, extent=100, style="arc",
                        outline=self.color, width=px(2))
        self.angle = (self.angle - 12) % 360
        self.job = self.after(30, self._tick)


class SearchEntry(tk.Frame):
    """Entry with placeholder text and a focus-aware accent border."""

    def __init__(self, parent, placeholder, on_change=None, bg=INPUT):
        super().__init__(parent, bg=bg, highlightthickness=1, highlightbackground=BORDER,
                         highlightcolor=ACCENT)
        self.var = tk.StringVar()
        self.entry = tk.Entry(self, textvariable=self.var, bg=bg, fg=TEXT, insertbackground=TEXT,
                              relief="flat", bd=0, font=FONTS["body"])
        self.entry.pack(fill="x", padx=px(10), pady=px(7))
        self.hint = tk.Label(self, text=placeholder, bg=bg, fg=FAINT, font=FONTS["body"], anchor="w")
        self.hint.place(x=px(10), rely=.5, anchor="w")
        self.hint.bind("<Button-1>", lambda e: self.entry.focus_set())
        self.entry.bind("<FocusIn>", lambda e: self.configure(highlightbackground=ACCENT))
        self.entry.bind("<FocusOut>", lambda e: self.configure(highlightbackground=BORDER))
        self.var.trace_add("write", lambda *a: self._changed(on_change))

    def _changed(self, cb):
        if self.var.get():
            self.hint.place_forget()
        else:
            self.hint.place(x=px(10), rely=.5, anchor="w")
        if cb:
            cb(self.var.get())

    def get(self):
        return self.var.get()


class ScrollFrame(tk.Frame):
    """Vertical scroll container; the slim scrollbar only shows when content overflows."""

    def __init__(self, parent, bg):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview,
                                style="Dark.Vertical.TScrollbar")
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.win = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self._on_scroll)
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.win, width=e.width))
        self.canvas.pack(side="left", fill="both", expand=True)

    def _on_scroll(self, first, last):
        self.sb.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            self.sb.pack_forget()
        elif not self.sb.winfo_ismapped():
            self.sb.pack(side="right", fill="y")

    def wheel(self, delta):
        if self.canvas.yview() != (0.0, 1.0):
            self.canvas.yview_scroll(int(-delta / 120) * 3, "units")


def dark_entry(parent, var):
    return tk.Entry(parent, textvariable=var, bg=INPUT, fg=TEXT, insertbackground=TEXT, relief="flat",
                    bd=0, font=FONTS["body"], highlightthickness=1, highlightbackground=BORDER,
                    highlightcolor=ACCENT)


def dark_check(parent, text, var, command=None, bg=SURFACE):
    return tk.Checkbutton(parent, text=text, variable=var, command=command, bg=bg, fg=MUTED,
                          activebackground=bg, activeforeground=TEXT, selectcolor=INPUT,
                          font=FONTS["small"], bd=0, highlightthickness=0, cursor="hand2")


# ----------------------------------------------------------------------------- site card
class SiteCard(tk.Frame):
    def __init__(self, parent, app, profile: Profile):
        super().__init__(parent, bg=CARD, highlightthickness=1, highlightbackground=BORDER, cursor="hand2")
        self.app, self.pid, self.selected, self.hovered = app, profile.id, False, False
        av = tk.Canvas(self, width=px(38), height=px(38), bg=CARD, highlightthickness=0, bd=0)
        round_rect(av, 0, 0, px(38), px(38), px(10), fill=blend(profile.color, CARD, .22), outline="")
        av.create_text(px(19), px(19), text=initials(profile.name), fill=profile.color, font=FONTS["avatar"])
        av.grid(row=0, column=0, rowspan=2, padx=(px(12), px(10)), pady=px(11))
        self.name = tk.Label(self, text=profile.name, bg=CARD, fg=TEXT, font=FONTS["body_b"], anchor="w")
        self.name.grid(row=0, column=1, sticky="sw", pady=(px(10), 0))
        self.sub = tk.Label(self, text=host_of(profile.url), bg=CARD, fg=MUTED, font=FONTS["small"], anchor="w")
        self.sub.grid(row=1, column=1, sticky="nw", pady=(0, px(10)))
        self.pill = Pill(self, CARD)
        self.pill.grid(row=0, column=2, rowspan=2, padx=px(12))
        self.columnconfigure(1, weight=1)
        self.parts = [self, av, self.name, self.sub, self.pill]
        for w in self.parts:
            w.bind("<Button-1>", lambda e: app.select(self.pid))
            w.bind("<Double-Button-1>", lambda e: app.switch_to(self.pid))
            w.bind("<Enter>", lambda e: self._hover(True))
            w.bind("<Leave>", lambda e: self._hover(False))

    def _hover(self, v):
        self.hovered = v
        self._paint()

    def set_selected(self, v):
        self.selected = v
        self._paint()

    def _paint(self):
        bg = CARD_SEL if self.selected else CARD_HOVER if self.hovered else CARD
        self.configure(bg=bg, highlightbackground=ACCENT if self.selected else BORDER)
        for w in self.parts[1:4]:
            w.configure(bg=bg)
        self.pill.set(self.pill.state, bg=bg)

    def set_state(self, state):
        self.pill.set(state)


# ----------------------------------------------------------------------------- dialogs
class Dialog(tk.Toplevel):
    def __init__(self, app, title, w, h):
        super().__init__(app.root, bg=SURFACE)
        self.app = app
        self.title(title)
        self.transient(app.root)
        self.geometry(f"{px(w)}x{px(h)}+{app.root.winfo_rootx() + px(80)}+{app.root.winfo_rooty() + px(50)}")
        self.minsize(px(w * .8), px(h * .8))
        if app.icon_photo:
            self.iconphoto(False, app.icon_photo)
        dark_titlebar(self)
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(50, self.grab_set)

    def footer(self, buttons):
        bar = tk.Frame(self, bg=SURFACE)
        bar.pack(side="bottom", fill="x", padx=px(24), pady=px(18))
        tk.Frame(self, bg=BORDER, height=1).pack(side="bottom", fill="x")
        for text, cmd, kind in reversed(buttons):
            Button(bar, text, cmd, kind=kind, bg=SURFACE).pack(side="right", padx=(px(8), 0))
        return bar


class PickList(tk.Frame):
    """Filterable multi-select list that keeps selection across filtering."""

    def __init__(self, parent, title, items, selected, color):
        super().__init__(parent, bg=SURFACE)
        self.items = sorted(set(items) | set(selected), key=lambda s: (s not in selected, s.lower()))
        self.selected = set(selected)
        self.visible = []
        head = tk.Frame(self, bg=SURFACE)
        head.pack(fill="x")
        tk.Label(head, text=title, bg=SURFACE, fg=TEXT, font=FONTS["h2"]).pack(side="left")
        self.count = tk.Label(head, bg=SURFACE, fg=color, font=FONTS["small"])
        self.count.pack(side="right")
        self.only = tk.BooleanVar(value=False)
        self.search = SearchEntry(self, "Filter…", lambda v: self.render())
        self.search.pack(fill="x", pady=(px(8), px(6)))
        dark_check(self, "Show selected only", self.only, self.render).pack(anchor="w", pady=(0, px(6)))
        box = tk.Frame(self, bg=INPUT, highlightthickness=1, highlightbackground=BORDER)
        box.pack(fill="both", expand=True)
        self.lb = tk.Listbox(box, selectmode="multiple", exportselection=False, activestyle="none",
                             bg=INPUT, fg=TEXT, selectbackground=blend(color, INPUT, .35),
                             selectforeground="#ffffff", relief="flat", bd=0, highlightthickness=0,
                             font=FONTS["body"])
        sb = ttk.Scrollbar(box, orient="vertical", command=self.lb.yview, style="Dark.Vertical.TScrollbar")
        self.lb.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.lb.pack(side="left", fill="both", expand=True, padx=px(4), pady=px(4))
        self.lb.bind("<<ListboxSelect>>", self._on_select)
        self.render()

    def render(self):
        q = self.search.get().lower()
        self.visible = [i for i in self.items if q in i.lower()
                        and (not self.only.get() or i in self.selected)]
        self.lb.delete(0, "end")
        for idx, item in enumerate(self.visible):
            self.lb.insert("end", "  " + item)
            if item in self.selected:
                self.lb.selection_set(idx)
        self._count()

    def _on_select(self, _):
        chosen = {self.visible[i] for i in self.lb.curselection()}
        for item in self.visible:
            (self.selected.add if item in chosen else self.selected.discard)(item)
        self._count()

    def _count(self):
        self.count.configure(text=f"{len(self.selected)} selected")

    def value(self):
        return [i for i in self.items if i in self.selected]


class ProfileDialog(Dialog):
    def __init__(self, app, profile: Profile | None):
        super().__init__(app, "Edit site" if profile else "Add site", 920, 680)
        self.profile = profile
        self.color = profile.color if profile else app.store.next_color()
        snap = app.snap
        site_items = [s.name for s in snap.sites.values()] if snap and snap.iis_ok else []
        if not site_items and os.path.isdir(core.WWWROOT):
            site_items = [d for d in os.listdir(core.WWWROOT)
                          if os.path.exists(os.path.join(core.WWWROOT, d, "web.config"))]
        svc_items = sorted(snap.service_names.values(), key=str.lower) if snap else []

        self.footer([("Cancel", self.destroy, "secondary"), ("Save site", self.save, "primary")])
        body = tk.Frame(self, bg=SURFACE)
        body.pack(fill="both", expand=True, padx=px(24), pady=(px(20), 0))
        tk.Label(body, text="Edit site" if profile else "Add a Sitecore site", bg=SURFACE, fg=TEXT,
                 font=FONTS["h1"]).pack(anchor="w")
        tk.Label(body, text="Pick the IIS sites and Windows services that make up this instance. "
                            "Switching starts these and stops everything that belongs to other sites.",
                 bg=SURFACE, fg=MUTED, font=FONTS["small"], wraplength=px(840), justify="left"
                 ).pack(anchor="w", pady=(px(4), px(16)))

        form = tk.Frame(body, bg=SURFACE)
        form.pack(fill="x")
        form.columnconfigure(0, weight=1)
        form.columnconfigure(1, weight=2)
        self.name = tk.StringVar(value=profile.name if profile else "")
        self.url = tk.StringVar(value=profile.url if profile else "https://")
        for col, (label, var) in enumerate((("Name", self.name), ("Site URL", self.url))):
            pad = (0 if col == 0 else px(12), 0)
            tk.Label(form, text=label, bg=SURFACE, fg=MUTED, font=FONTS["small"]).grid(
                row=0, column=col, sticky="w", padx=pad)
            e = dark_entry(form, var)
            e.grid(row=1, column=col, sticky="ew", ipady=px(6), padx=pad, pady=(px(4), 0))
            if col == 0:
                e.focus_set()

        sw = tk.Frame(body, bg=SURFACE)
        sw.pack(fill="x", pady=(px(14), px(12)))
        tk.Label(sw, text="Colour", bg=SURFACE, fg=MUTED, font=FONTS["small"]).pack(side="left", padx=(0, px(10)))
        self.swatches = []
        for c in core.PALETTE:
            cv = tk.Canvas(sw, width=px(24), height=px(24), bg=SURFACE, highlightthickness=0, cursor="hand2")
            cv.pack(side="left", padx=px(3))
            cv.bind("<Button-1>", lambda e, c=c: self._pick_color(c))
            self.swatches.append((cv, c))
        self._pick_color(self.color)

        lists = tk.Frame(body, bg=SURFACE)
        lists.pack(fill="both", expand=True)
        lists.columnconfigure(0, weight=1, uniform="l")
        lists.columnconfigure(1, weight=1, uniform="l")
        lists.rowconfigure(0, weight=1)
        self.sites = PickList(lists, "IIS sites", site_items, profile.sites if profile else [], ACCENT)
        self.sites.grid(row=0, column=0, sticky="nsew", padx=(0, px(10)))
        self.services = PickList(lists, "Windows services", svc_items,
                                 profile.services if profile else [], CYAN)
        self.services.grid(row=0, column=1, sticky="nsew", padx=(px(10), 0))
        if snap and not snap.iis_ok:
            tk.Label(body, text="IIS can't be read without administrator rights — the site list "
                                "comes from C:\\inetpub\\wwwroot folder names.", bg=SURFACE, fg=AMBER,
                     font=FONTS["small"]).pack(anchor="w", pady=(px(8), 0))
        self.bind("<Control-Return>", lambda e: self.save())

    def _pick_color(self, color):
        self.color = color
        for cv, c in self.swatches:
            cv.delete("all")
            if c == color:
                cv.create_oval(1, 1, px(23), px(23), outline=c, width=px(2))
            cv.create_oval(px(5), px(5), px(19), px(19), fill=c, outline="")

    def save(self):
        name = self.name.get().strip()
        if not name:
            messagebox.showwarning("Name required", "Give this site a name.", parent=self)
            return
        url = self.url.get().strip()
        if url in ("https://", "http://"):
            url = ""
        p = self.profile or Profile(name=name)
        p.name, p.url, p.color = name, url, self.color
        p.sites, p.services = self.sites.value(), self.services.value()
        self.app.store.upsert(p)
        self.app.on_profiles_changed(select=p.id)
        self.destroy()


class DiscoverDialog(Dialog):
    def __init__(self, app):
        super().__init__(app, "Discover Sitecore sites", 760, 600)
        self.results, self.vars = [], []
        self.footer([("Cancel", self.destroy, "secondary"), ("Import selected", self.do_import, "primary")])
        head = tk.Frame(self, bg=SURFACE)
        head.pack(fill="x", padx=px(24), pady=(px(20), px(8)))
        tk.Label(head, text="Discover Sitecore sites", bg=SURFACE, fg=TEXT, font=FONTS["h1"]).pack(anchor="w")
        self.sub = tk.Label(head, text="Scanning IIS, Windows services and Sitecore configs…", bg=SURFACE,
                            fg=MUTED, font=FONTS["small"], wraplength=px(700), justify="left")
        self.sub.pack(anchor="w", pady=(px(4), 0))
        self.center = tk.Frame(self, bg=SURFACE)
        self.center.pack(fill="both", expand=True)
        self.spin = Spinner(self.center, SURFACE, size=34)
        self.spin.place(relx=.5, rely=.4, anchor="center")
        self.spin.start()
        snap = app.snap

        def work():
            try:
                res = core.discover(snap)
            except Exception as e:  # noqa: BLE001
                res = ([], [f"Discovery failed: {e}"])
            app.post(lambda: self.show(*res) if self.winfo_exists() else None)
        threading.Thread(target=work, daemon=True).start()

    def show(self, profiles, notes):
        self.spin.stop()
        self.spin.destroy()
        existing = {p.name.lower(): p for p in self.app.store.profiles}
        msg = (f"Found {len(profiles)} Sitecore instance{'s' if len(profiles) != 1 else ''}. "
               "Each one is linked to its xConnect, Identity Server, Solr (matched by port) and job "
               "services using the CM's ConnectionStrings.config. You can fine-tune any of them with Edit.")
        if notes:
            msg += "\n⚠ " + " ".join(notes)
        self.sub.configure(text=msg)
        sf = ScrollFrame(self.center, SURFACE)
        sf.pack(fill="both", expand=True, padx=px(24), pady=px(8))
        if not profiles:
            tk.Label(sf.inner, text="No Sitecore web roots were found.", bg=SURFACE, fg=MUTED,
                     font=FONTS["body"]).pack(pady=px(40))
        for p in profiles:
            old = existing.get(p.name.lower())
            var = tk.BooleanVar(value=True)
            self.results.append((p, old))
            self.vars.append(var)
            row = tk.Frame(sf.inner, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
            row.pack(fill="x", pady=px(4), padx=(0, px(6)))
            tk.Checkbutton(row, variable=var, bg=CARD, fg=TEXT, activebackground=CARD, selectcolor=INPUT,
                           bd=0, highlightthickness=0, cursor="hand2").pack(side="left", padx=(px(10), 0))
            info = tk.Frame(row, bg=CARD)
            info.pack(side="left", fill="x", expand=True, padx=px(8), pady=px(10))
            top = tk.Frame(info, bg=CARD)
            top.pack(fill="x")
            tk.Label(top, text=p.name, bg=CARD, fg=TEXT, font=FONTS["body_b"]).pack(side="left")
            Badge(top, "UPDATE" if old else "NEW", AMBER if old else EMERALD, CARD).pack(side="left", padx=px(8))
            solr = [s for s in p.services if core.is_solr(s)]
            summary = (f"{host_of(p.url)}   ·   {len(p.sites)} IIS sites   ·   "
                       f"{len(p.services) - len(solr)} services   ·   Solr: {', '.join(solr) or '—'}")
            tk.Label(info, text=summary, bg=CARD, fg=MUTED, font=FONTS["small"], anchor="w").pack(fill="x")
            tk.Label(info, text=", ".join(p.sites), bg=CARD, fg=FAINT, font=FONTS["small"], anchor="w",
                     wraplength=px(620), justify="left").pack(fill="x")

    def do_import(self):
        chosen = None
        for (p, old), var in zip(self.results, self.vars):
            if not var.get():
                continue
            if old:
                old.url, old.sites, old.services = p.url, p.sites, p.services
                self.app.store.upsert(old)
                chosen = chosen or old.id
            else:
                p.color = self.app.store.next_color()
                self.app.store.upsert(p)
                chosen = chosen or p.id
        if chosen:
            self.app.log(f"Imported {sum(v.get() for v in self.vars)} site(s) from discovery", "ok")
        self.app.on_profiles_changed(select=chosen)
        self.destroy()


# ----------------------------------------------------------------------------- app
class App:
    def __init__(self, root: tk.Tk, start_hidden=False):
        self.root = root
        self.store = core.Store()
        self.admin = core.is_admin()
        self.snap: core.Snapshot | None = None
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.refreshing = False
        self.manual_refreshing = False
        self.manual_started = 0.0
        self.cards: dict[str, SiteCard] = {}
        self.comp_pills = {}
        self.action_buttons = []
        self.detail_pill = None
        self.tray = None
        self.icon_photo = None
        ids = [p.id for p in self.store.profiles]
        sel = self.store.settings.get("selected")
        self.selected_id = sel if sel in ids else (ids[0] if ids else None)

        root.title(core.APP_NAME)
        root.configure(bg=BG)
        root.geometry(f"{px(1200)}x{px(800)}")
        root.minsize(px(1000), px(640))
        if HAS_TRAY:
            self.icon_photo = ImageTk.PhotoImage(make_icon_image(64))
            root.iconphoto(True, self.icon_photo)
        self._style()
        self._build()
        dark_titlebar(root)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.bind_all("<MouseWheel>", self._wheel)
        root.bind("<F5>", lambda e: self.manual_refresh())
        root.bind("<Control-n>", lambda e: self.add_profile())
        root.bind("<Control-f>", lambda e: self.search.entry.focus_set())
        if HAS_TRAY:
            self._start_tray()
        if start_hidden and HAS_TRAY:
            root.withdraw()
        self.log(f"{core.APP_NAME} started in {'administrator' if self.admin else 'read-only'} mode", "head")
        self.render_list()
        self.render_detail()
        self._poll()
        self._auto_refresh()

    # ----------------------------------------------------------------- layout
    def _style(self):
        st = ttk.Style(self.root)
        st.theme_use("clam")
        st.layout("Dark.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})], "sticky": "ns"})])
        st.configure("Dark.Vertical.TScrollbar", background=BORDER, troughcolor=SURFACE,
                     bordercolor=SURFACE, lightcolor=BORDER, darkcolor=BORDER, gripcount=0,
                     arrowsize=px(7), width=px(7))
        st.map("Dark.Vertical.TScrollbar", background=[("active", FAINT), ("pressed", MUTED)])

    def _build(self):
        r = self.root
        # header
        hdr = tk.Frame(r, bg=BG)
        hdr.pack(fill="x", padx=px(24), pady=(px(18), px(12)))
        logo = tk.Canvas(hdr, width=px(42), height=px(42), bg=BG, highlightthickness=0)
        round_rect(logo, 0, 0, px(42), px(42), px(12), fill=ACCENT, outline="")
        logo.create_text(px(21), px(21), text="⇄", fill="white", font=FONTS["logo"])
        logo.pack(side="left")
        tbox = tk.Frame(hdr, bg=BG)
        tbox.pack(side="left", padx=px(12))
        tk.Label(tbox, text="Sitecore Switcher", bg=BG, fg=TEXT, font=FONTS["title"]).pack(anchor="w")
        tk.Label(tbox, text="Switch between local Sitecore instances in one click", bg=BG, fg=MUTED,
                 font=FONTS["small"]).pack(anchor="w")
        right = tk.Frame(hdr, bg=BG)
        right.pack(side="right")
        busy_box = tk.Frame(right, bg=BG)
        busy_box.pack(side="left", padx=(0, px(16)))
        self.spinner = Spinner(busy_box, BG)
        self.spinner.pack(side="left")
        self.busy_label = tk.Label(busy_box, text="", bg=BG, fg=TEXT, font=FONTS["small"])
        self.busy_label.pack(side="left", padx=(px(8), 0))
        mode_color = EMERALD if self.admin else AMBER
        label = "Administrator" if self.admin else "Read-only"
        w = FONTS["pill"].measure("🛡 " + label) + px(28)
        mode = tk.Canvas(right, bg=BG, highlightthickness=0, height=px(26), width=w)
        round_rect(mode, 1, 1, w - 1, px(25), px(12), fill=blend(mode_color, BG, .14),
                   outline=blend(mode_color, BG, .4))
        mode.create_text(w / 2, px(13), text="🛡 " + label, fill=mode_color, font=FONTS["pill"])
        mode.pack(side="left", padx=(0, px(12)))
        self.refresh_btn = Button(right, "⟳  Refresh", self.manual_refresh, "ghost", bg=BG)
        self.refresh_btn.pack(side="left", padx=px(3))
        Button(right, "✦  Discover", self.discover, "secondary", bg=BG).pack(side="left", padx=px(3))
        Button(right, "+  Add site", self.add_profile, "primary", bg=BG).pack(side="left", padx=(px(3), 0))

        if not self.admin:
            ban_bg = blend(AMBER, BG, .10)
            ban = tk.Frame(r, bg=ban_bg, highlightthickness=1, highlightbackground=blend(AMBER, BG, .30))
            ban.pack(fill="x", padx=px(24), pady=(0, px(12)))
            tk.Label(ban, text="⚠  Running without administrator rights — IIS can't be read and sites or "
                               "services can't be started or stopped.", bg=ban_bg, fg=AMBER,
                     font=FONTS["small"]).pack(side="left", padx=px(14), pady=px(8))
            Button(ban, "Restart as administrator", self.restart_admin, "secondary", small=True,
                   bg=ban_bg).pack(side="right", padx=px(10), pady=px(6))

        # footer status bar
        foot = tk.Frame(r, bg=BG)
        foot.pack(side="bottom", fill="x", padx=px(24), pady=(px(6), px(10)))
        self.status_left = tk.Label(foot, text="Reading services…", bg=BG, fg=MUTED, font=FONTS["small"])
        self.status_left.pack(side="left")
        self.status_right = tk.Label(foot, text="", bg=BG, fg=FAINT, font=FONTS["small"])
        self.status_right.pack(side="right")

        # activity log
        act = tk.Frame(r, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER)
        act.pack(side="bottom", fill="x", padx=px(24), pady=(px(12), 0))
        ah = tk.Frame(act, bg=SURFACE)
        ah.pack(fill="x", padx=px(14), pady=(px(8), 0))
        tk.Label(ah, text="ACTIVITY", bg=SURFACE, fg=FAINT, font=FONTS["tiny"]).pack(side="left")
        Button(ah, "Clear", self.clear_log, "ghost", small=True, bg=SURFACE).pack(side="right")
        self.logbox = tk.Text(act, height=5, bg=SURFACE, fg=MUTED, relief="flat", bd=0,
                              font=FONTS["mono"], wrap="word", highlightthickness=0,
                              insertbackground=SURFACE, padx=px(14), pady=px(4))
        self.logbox.pack(fill="x", pady=(0, px(8)))
        for tag, color in (("time", FAINT), ("info", MUTED), ("ok", EMERALD), ("err", ROSE),
                           ("warn", AMBER), ("head", TEXT)):
            self.logbox.tag_configure(tag, foreground=color)
        self.logbox.configure(state="disabled")

        # body: sidebar + detail
        body = tk.Frame(r, bg=BG)
        body.pack(fill="both", expand=True, padx=px(24))
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        side = tk.Frame(body, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER, width=px(340))
        side.grid(row=0, column=0, sticky="ns")
        side.pack_propagate(False)
        sh = tk.Frame(side, bg=SURFACE)
        sh.pack(fill="x", padx=px(14), pady=(px(14), px(8)))
        tk.Label(sh, text="SITES", bg=SURFACE, fg=FAINT, font=FONTS["tiny"]).pack(side="left")
        self.count_label = tk.Label(sh, text="", bg=SURFACE, fg=FAINT, font=FONTS["tiny"])
        self.count_label.pack(side="right")
        self.search = SearchEntry(side, "Search sites…   Ctrl+F", lambda v: self.render_list())
        self.search.pack(fill="x", padx=px(14), pady=(0, px(10)))
        self.list_sf = ScrollFrame(side, SURFACE)
        self.list_sf.pack(fill="both", expand=True, padx=(px(14), px(6)), pady=(0, px(12)))

        self.detail = tk.Frame(body, bg=SURFACE, highlightthickness=1, highlightbackground=BORDER)
        self.detail.grid(row=0, column=1, sticky="nsew", padx=(px(14), 0))

    # ----------------------------------------------------------------- rendering
    def render_list(self):
        for w in self.list_sf.inner.winfo_children():
            w.destroy()
        self.cards.clear()
        q = self.search.get().lower().strip()
        shown = [p for p in self.store.profiles
                 if not q or q in p.name.lower() or q in p.url.lower()
                 or any(q in s.lower() for s in p.sites)]
        for p in shown:
            card = SiteCard(self.list_sf.inner, self, p)
            card.pack(fill="x", pady=(0, px(8)), padx=(0, px(6)))
            card.set_selected(p.id == self.selected_id)
            if self.snap:
                card.set_state(self.snap.profile_state(p))
            self.cards[p.id] = card
        if not self.store.profiles:
            tk.Label(self.list_sf.inner, text="No sites yet.\nUse Discover to find them.", bg=SURFACE,
                     fg=FAINT, font=FONTS["small"], justify="center").pack(pady=px(30))
        elif not shown:
            tk.Label(self.list_sf.inner, text="No matches", bg=SURFACE, fg=FAINT,
                     font=FONTS["small"]).pack(pady=px(30))
        self.count_label.configure(text=str(len(self.store.profiles)))

    def render_detail(self):
        for w in self.detail.winfo_children():
            w.destroy()
        self.comp_pills.clear()
        self.action_buttons = []
        self.detail_pill = None
        p = self.store.get(self.selected_id)
        if not p:
            return self._render_empty()
        d = tk.Frame(self.detail, bg=SURFACE)
        d.pack(fill="both", expand=True, padx=px(26), pady=px(22))

        top = tk.Frame(d, bg=SURFACE)
        top.pack(fill="x")
        av = tk.Canvas(top, width=px(54), height=px(54), bg=SURFACE, highlightthickness=0)
        round_rect(av, 0, 0, px(54), px(54), px(14), fill=blend(p.color, SURFACE, .22), outline="")
        av.create_text(px(27), px(27), text=initials(p.name), fill=p.color, font=FONTS["avatar_lg"])
        av.pack(side="left")
        tb = tk.Frame(top, bg=SURFACE)
        tb.pack(side="left", padx=px(14), fill="x", expand=True)
        tk.Label(tb, text=p.name, bg=SURFACE, fg=TEXT, font=FONTS["h1"], anchor="w").pack(fill="x")
        link = tk.Label(tb, text=(p.url + "  ↗") if p.url else "No URL set", bg=SURFACE,
                        fg=ACCENT_HI if p.url else FAINT, font=FONTS["body"], anchor="w",
                        cursor="hand2" if p.url else "arrow")
        link.pack(fill="x")
        if p.url:
            link.bind("<Button-1>", lambda e: webbrowser.open(p.url))
        self.detail_pill = Pill(top, SURFACE, self.snap.profile_state(p) if self.snap else UNKNOWN, large=True)
        self.detail_pill.pack(side="right", anchor="n")

        bar = tk.Frame(d, bg=SURFACE)
        bar.pack(fill="x", pady=(px(20), px(8)))
        b_switch = Button(bar, "⇄  Switch to this site", lambda: self.switch_to(p.id), "primary", bg=SURFACE)
        b_switch.pack(side="left")
        b_start = Button(bar, "▶  Start", lambda: self.start_profile(p.id), "secondary", bg=SURFACE)
        b_start.pack(side="left", padx=(px(8), 0))
        b_stop = Button(bar, "■  Stop", lambda: self.stop_profile(p.id), "secondary", bg=SURFACE)
        b_stop.pack(side="left", padx=(px(8), 0))
        self.action_buttons += [b_switch, b_start, b_stop]
        Button(bar, "🗑", lambda: self.delete_profile(p.id), "danger", bg=SURFACE).pack(side="right")
        Button(bar, "✎  Edit", lambda: self.edit_profile(p.id), "ghost", bg=SURFACE).pack(side="right", padx=px(4))
        if p.url:
            Button(bar, "Sitecore login", lambda: webbrowser.open(p.url.rstrip("/") + "/sitecore"),
                   "ghost", bg=SURFACE).pack(side="right", padx=px(4))
            Button(bar, "Open site", lambda: webbrowser.open(p.url), "ghost", bg=SURFACE).pack(side="right")

        opts = tk.Frame(d, bg=SURFACE)
        opts.pack(fill="x", pady=(0, px(14)))
        self.v_stop_others = tk.BooleanVar(value=self.store.settings["stop_others"])
        self.v_warmup = tk.BooleanVar(value=self.store.settings["warmup"])
        dark_check(opts, "Stop other sites when switching", self.v_stop_others, self._save_opts).pack(side="left")
        dark_check(opts, "Warm up site after switching", self.v_warmup, self._save_opts).pack(side="left", padx=px(18))

        tk.Frame(d, bg=BORDER, height=1).pack(fill="x", pady=(0, px(14)))
        ch = tk.Frame(d, bg=SURFACE)
        ch.pack(fill="x", pady=(0, px(8)))
        tk.Label(ch, text="COMPONENTS", bg=SURFACE, fg=FAINT, font=FONTS["tiny"]).pack(side="left")
        solr = sum(core.is_solr(s) for s in p.services)
        tk.Label(ch, text=f"{len(p.sites)} IIS sites  ·  {solr} Solr  ·  {len(p.services) - solr} services",
                 bg=SURFACE, fg=FAINT, font=FONTS["small"]).pack(side="right")

        sf = ScrollFrame(d, SURFACE)
        sf.pack(fill="both", expand=True)
        comps = ([("site", s) for s in p.sites] +
                 [("service", s) for s in sorted(p.services, key=lambda n: (not core.is_solr(n), n.lower()))])
        if not comps:
            tk.Label(sf.inner, text="No components yet — click Edit to choose IIS sites and services.",
                     bg=SURFACE, fg=FAINT, font=FONTS["body"]).pack(pady=px(30))
        for kind, name in comps:
            self._component_row(sf.inner, kind, name)
        for b in self.action_buttons:
            b.set_enabled(not self.busy)

    def _component_row(self, parent, kind, name):
        row = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        row.pack(fill="x", pady=(0, px(6)), padx=(0, px(6)))
        if kind == "site":
            badge, color = "IIS SITE", ACCENT
            site = self.snap.sites.get(name.lower()) if self.snap else None
            sub = ", ".join(site.hosts) if site and site.hosts else "IIS website"
            if site and site.pools:
                sub += f"   ·   app pool: {', '.join(site.pools)}"
        elif core.is_solr(name):
            badge, color, sub = "SOLR", ORANGE, "Search service"
        else:
            badge, color, sub = "SERVICE", CYAN, "Windows service"
        Badge(row, badge, color, CARD).pack(side="left", padx=(px(12), px(12)), pady=px(12))
        info = tk.Frame(row, bg=CARD)
        info.pack(side="left", fill="x", expand=True, pady=px(6))
        tk.Label(info, text=name, bg=CARD, fg=TEXT, font=FONTS["body"], anchor="w").pack(fill="x")
        tk.Label(info, text=sub, bg=CARD, fg=FAINT, font=FONTS["small"], anchor="w").pack(fill="x")
        b_stop = Button(row, "■", lambda: self.component_action(kind, name, False), "ghost", small=True,
                        bg=CARD, width=px(30))
        b_stop.pack(side="right", padx=(px(2), px(10)))
        b_start = Button(row, "▶", lambda: self.component_action(kind, name, True), "ghost", small=True,
                         bg=CARD, width=px(30))
        b_start.pack(side="right")
        self.action_buttons += [b_start, b_stop]
        state = UNKNOWN
        if self.snap:
            state = self.snap.site_state(name) if kind == "site" else self.snap.service_state(name)
        pill = Pill(row, CARD, state)
        pill.pack(side="right", padx=px(10))
        self.comp_pills[(kind, name)] = pill

    def _render_empty(self):
        box = tk.Frame(self.detail, bg=SURFACE)
        box.place(relx=.5, rely=.45, anchor="center")
        cv = tk.Canvas(box, width=px(64), height=px(64), bg=SURFACE, highlightthickness=0)
        round_rect(cv, 0, 0, px(64), px(64), px(18), fill=blend(ACCENT, SURFACE, .18), outline="")
        cv.create_text(px(32), px(32), text="⇄", fill=ACCENT_HI, font=FONTS["avatar_lg"])
        cv.pack()
        tk.Label(box, text="Add your Sitecore sites", bg=SURFACE, fg=TEXT, font=FONTS["h1"]).pack(pady=(px(14), px(4)))
        tk.Label(box, text="Discover scans IIS, Solr and xConnect services and groups them per instance.\n"
                           "After that, switching is one click — everything else is stopped for you.",
                 bg=SURFACE, fg=MUTED, font=FONTS["body"], justify="center").pack()
        bb = tk.Frame(box, bg=SURFACE)
        bb.pack(pady=px(18))
        Button(bb, "✦  Discover sites", self.discover, "primary", bg=SURFACE).pack(side="left", padx=px(4))
        Button(bb, "+  Add manually", self.add_profile, "secondary", bg=SURFACE).pack(side="left", padx=px(4))

    def apply_snapshot(self):
        s = self.snap
        if not s:
            return
        for p in self.store.profiles:
            card = self.cards.get(p.id)
            if card:
                card.set_state(s.profile_state(p))
        p = self.store.get(self.selected_id)
        if p and self.detail_pill is not None and self.detail_pill.winfo_exists():
            self.detail_pill.set(s.profile_state(p))
        for (kind, name), pill in self.comp_pills.items():
            if pill.winfo_exists():
                pill.set(s.site_state(name) if kind == "site" else s.service_state(name))
        active = [p.name for p in self.store.profiles if s.profile_state(p) == RUNNING]
        partial = sum(s.profile_state(p) == PARTIAL for p in self.store.profiles)
        parts = [("●  Active: " + ", ".join(active)) if active else "○  No site fully running"]
        if partial:
            parts.append(f"{partial} partially running")
        parts.append("IIS: " + ("readable" if s.iis_ok else "needs admin"))
        self.status_left.configure(text="     ".join(parts), fg=EMERALD if active else MUTED)
        self.status_right.configure(text="Updated " + time.strftime("%H:%M:%S", time.localtime(s.taken_at)))
        if self.tray:
            self.tray.update_menu()

    # ----------------------------------------------------------------- events
    def select(self, pid):
        if pid == self.selected_id:
            return
        self.selected_id = pid
        self.store.settings["selected"] = pid
        self.store.save()
        for cid, card in self.cards.items():
            card.set_selected(cid == pid)
        self.render_detail()

    def on_profiles_changed(self, select=None):
        if select:
            self.selected_id = select
            self.store.settings["selected"] = select
            self.store.save()
        elif not self.store.get(self.selected_id):
            self.selected_id = self.store.profiles[0].id if self.store.profiles else None
        self.render_list()
        self.render_detail()
        if self.tray:
            self.tray.update_menu()

    def add_profile(self):
        ProfileDialog(self, None)

    def edit_profile(self, pid):
        p = self.store.get(pid)
        if p:
            ProfileDialog(self, p)

    def delete_profile(self, pid):
        p = self.store.get(pid)
        if p and messagebox.askyesno("Remove site", f"Remove “{p.name}” from the switcher?\n\n"
                                     "Only the profile is removed — IIS sites and services are untouched.",
                                     parent=self.root):
            self.store.delete(pid)
            self.log(f"Removed profile {p.name}", "info")
            self.on_profiles_changed()

    def discover(self):
        DiscoverDialog(self)

    def _save_opts(self):
        self.store.settings["stop_others"] = self.v_stop_others.get()
        self.store.settings["warmup"] = self.v_warmup.get()
        self.store.save()

    def _wheel(self, e):
        try:
            w = self.root.winfo_containing(e.x_root, e.y_root)
        except (KeyError, tk.TclError):
            return
        while w is not None:
            if isinstance(w, ScrollFrame):
                return w.wheel(e.delta)
            if isinstance(w, tk.Listbox):
                return None
            w = w.master

    # ----------------------------------------------------------------- operations
    def _guard(self):
        if self.busy:
            return False
        if not self.admin:
            if messagebox.askyesno("Administrator rights needed",
                                   "Starting and stopping IIS sites and Windows services requires "
                                   "administrator rights.\n\nRestart Sitecore Switcher as administrator?",
                                   parent=self.root):
                self.restart_admin()
            return False
        return True

    def _run(self, title, fn, on_done=None):
        if not self._guard():
            return
        self.set_busy(True, title)

        def worker():
            result = None
            try:
                result = fn()
            except Exception as e:  # noqa: BLE001
                self.tlog(f"Unexpected error: {e}", "err")
            finally:
                self.post(lambda: self._finish(on_done, result))
        threading.Thread(target=worker, daemon=True).start()

    def _finish(self, on_done, result):
        self.set_busy(False)
        self.refresh()
        if on_done:
            on_done(result)

    def switch_to(self, pid):
        p = self.store.get(pid)
        if not p:
            return
        others = [o for o in self.store.profiles if o.id != pid] if self.store.settings["stop_others"] else []

        def fn():
            t = time.time()
            self.tlog(f"Switching to {p.name}", "head")
            errs = core.Executor(self.tlog).apply(
                core.take_snapshot(), start_sites=p.sites, start_services=p.services,
                stop_sites=[s for o in others for s in o.sites],
                stop_services=[s for o in others for s in o.services])
            return errs, time.time() - t

        def done(res):
            if not res:
                return
            errs, secs = res
            if errs:
                self.log(f"Switched to {p.name} with {errs} error(s) in {secs:.1f}s", "warn")
                self.notify(f"{p.name}: switched with {errs} error(s)")
            else:
                self.log(f"{p.name} is up — switched in {secs:.1f}s", "ok")
                self.notify(f"{p.name} is now running")
                if self.store.settings["warmup"] and p.url:
                    self.warm(p)
        self._run(f"Switching to {p.name}…", fn, done)

    def start_profile(self, pid):
        p = self.store.get(pid)
        if p:
            self._run(f"Starting {p.name}…", lambda: self._apply_logged(
                f"Starting {p.name}", start_sites=p.sites, start_services=p.services))

    def stop_profile(self, pid):
        p = self.store.get(pid)
        if not p:
            return

        def fn():
            snap = core.take_snapshot()
            live = [o for o in self.store.profiles if o.id != pid
                    and snap.profile_state(o) in (RUNNING, PARTIAL, PENDING)]
            shared_sites = {s.lower() for o in live for s in o.sites}
            shared_svcs = {s.lower() for o in live for s in o.services}
            sites = [s for s in p.sites if s.lower() not in shared_sites]
            svcs = [s for s in p.services if s.lower() not in shared_svcs]
            kept = len(p.sites) + len(p.services) - len(sites) - len(svcs)
            self.tlog(f"Stopping {p.name}" + (f" (keeping {kept} component(s) shared with running sites)"
                                              if kept else ""), "head")
            return core.Executor(self.tlog).apply(snap, stop_sites=sites, stop_services=svcs)
        self._run(f"Stopping {p.name}…", fn)

    def stop_all(self):
        def fn():
            self.tlog("Stopping all sites", "head")
            return core.Executor(self.tlog).apply(
                core.take_snapshot(),
                stop_sites=[s for p in self.store.profiles for s in p.sites],
                stop_services=[s for p in self.store.profiles for s in p.services])
        self._run("Stopping all sites…", fn, lambda r: self.notify("All Sitecore sites stopped"))

    def component_action(self, kind, name, start):
        verb = "Starting" if start else "Stopping"
        key = ("start_" if start else "stop_") + ("sites" if kind == "site" else "services")
        self._run(f"{verb} {name}…", lambda: self._apply_logged(f"{verb} {name}", **{key: [name]}))

    def _apply_logged(self, title, **kw):
        self.tlog(title, "head")
        errs = core.Executor(self.tlog).apply(core.take_snapshot(), **kw)
        self.tlog("Done" if not errs else f"Finished with {errs} error(s)", "ok" if not errs else "warn")
        return errs

    def warm(self, p):
        self.log(f"Warming up {p.url} (Sitecore's first request can take a minute)…", "info")

        def work():
            ok, status, secs = core.warm_up(p.url)
            self.tlog(f"{p.name} responded {status} after {secs:.0f}s" if ok
                      else f"Warm-up of {p.name} failed: {status} ({secs:.0f}s)", "ok" if ok else "warn")
            if ok:
                self.post(lambda: self.notify(f"{p.name} is warmed up and ready"))
        threading.Thread(target=work, daemon=True).start()

    def set_busy(self, busy, title=""):
        self.busy = busy
        if busy:
            self.spinner.start()
            self.busy_label.configure(text=title)
        elif self.manual_refreshing:
            self.busy_label.configure(text="Refreshing status…")
        else:
            self.spinner.stop()
            self.busy_label.configure(text="")
        for b in self.action_buttons:
            if b.winfo_exists():
                b.set_enabled(not busy)

    # ----------------------------------------------------------------- refresh / threading
    def post(self, fn):
        """Run fn on the Tk thread (safe to call from any thread)."""
        self.q.put(fn)

    def _poll(self):
        try:
            while True:
                self.q.get_nowait()()
        except queue.Empty:
            pass
        self.root.after(80, self._poll)

    def manual_refresh(self):
        """Refresh button / F5: show the loader until the status snapshot has been applied."""
        if self.manual_refreshing:
            return
        self.manual_refreshing = True
        self.manual_started = time.time()
        self.refresh_btn.set_enabled(False)
        if not self.busy:
            self.spinner.start()
            self.busy_label.configure(text="Refreshing status…")
        self.refresh()

    def _end_manual_refresh(self, ok, took=None):
        elapsed = time.time() - self.manual_started
        took = elapsed if took is None else took
        if elapsed < MIN_LOADER_SECONDS:       # keep the loader visible long enough to notice
            self.root.after(int((MIN_LOADER_SECONDS - elapsed) * 1000) + 10,
                            lambda: self._end_manual_refresh(ok, took))
            return
        self.manual_refreshing = False
        self.refresh_btn.set_enabled(True)
        if not self.busy:
            self.spinner.stop()
            self.busy_label.configure(text="")
        if ok:
            self.log(f"Status refreshed in {took:.1f}s", "info")
        else:
            self.log("Status refresh failed", "err")

    def refresh(self):
        if self.refreshing:
            return                          # a running refresh will also end a manual one
        self.refreshing = True

        def work():
            try:
                snap = core.take_snapshot()
            except Exception:  # noqa: BLE001
                snap = None

            def apply():
                self.refreshing = False
                if snap:
                    first = self.snap is None
                    self.snap = snap
                    if first:
                        self.render_detail()     # component subtitles need IIS data
                    self.apply_snapshot()
                if self.manual_refreshing:
                    self._end_manual_refresh(snap is not None)
            self.post(apply)
        threading.Thread(target=work, daemon=True).start()

    def _auto_refresh(self):
        visible = self.root.state() != "withdrawn"
        self.refresh()
        self.root.after(2500 if self.busy else 5000 if visible else 15000, self._auto_refresh)

    # ----------------------------------------------------------------- log
    def tlog(self, msg, level="info"):
        self.post(lambda: self.log(msg, level))

    def log(self, msg, level="info"):
        self.logbox.configure(state="normal")
        self.logbox.insert("end", time.strftime("%H:%M:%S  "), "time")
        self.logbox.insert("end", msg + "\n", level)
        lines = int(self.logbox.index("end-1c").split(".")[0])
        if lines > 500:
            self.logbox.delete("1.0", f"{lines - 500}.0")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    def clear_log(self):
        self.logbox.configure(state="normal")
        self.logbox.delete("1.0", "end")
        self.logbox.configure(state="disabled")

    # ----------------------------------------------------------------- tray / window
    def _start_tray(self):
        def switch_item(p):
            return pystray.MenuItem(p.name, lambda: self.post(lambda: self.switch_to(p.id)),
                                    checked=lambda item: self._is_running(p.id), radio=True)

        def menu():
            items = [pystray.MenuItem("Open Sitecore Switcher", lambda: self.post(self.show), default=True),
                     pystray.Menu.SEPARATOR]
            items += [switch_item(p) for p in self.store.profiles]
            if self.store.profiles:
                items.append(pystray.Menu.SEPARATOR)
            items += [pystray.MenuItem("Stop all sites", lambda: self.post(self.stop_all)),
                      pystray.MenuItem("Quit", lambda: self.post(self.quit))]
            return items
        self.tray = pystray.Icon("SitecoreSwitcher", make_icon_image(64), core.APP_NAME,
                                 menu=pystray.Menu(menu))
        threading.Thread(target=self.tray.run, daemon=True).start()

    def _is_running(self, pid):
        p = self.store.get(pid)
        return bool(p and self.snap and self.snap.profile_state(p) == RUNNING)

    def notify(self, msg):
        if self.tray and self.root.state() == "withdrawn":
            try:
                self.tray.notify(msg, core.APP_NAME)
            except Exception:
                pass

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.refresh()

    def on_close(self):
        if self.tray and self.store.settings.get("minimize_to_tray", True):
            self.root.withdraw()
            if not self.store.settings.get("tray_hint_shown"):
                self.store.settings["tray_hint_shown"] = True
                self.store.save()
                self.tray.notify("Still running in the system tray. Right-click the icon to switch "
                                 "sites or quit.", core.APP_NAME)
        else:
            self.quit()

    def restart_admin(self):
        try:
            if core.relaunch_as_admin():
                self.quit()
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Elevation failed", str(e), parent=self.root)

    def quit(self):
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
        self.root.destroy()


# ----------------------------------------------------------------------------- entry
def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    if "--no-elevate" not in sys.argv and not core.is_admin():
        try:
            if core.relaunch_as_admin():
                return
        except Exception:
            pass                                   # UAC declined -> continue read-only
    kernel32 = ctypes.windll.kernel32
    mutex = kernel32.CreateMutexW(None, False, "Local\\SitecoreSwitcherSingleton")
    if kernel32.GetLastError() == 183:             # ERROR_ALREADY_EXISTS
        hwnd = ctypes.windll.user32.FindWindowW(None, core.APP_NAME)
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 9)
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        return
    root = tk.Tk()
    init_fonts(root)
    App(root, start_hidden="--minimized" in sys.argv)
    root.mainloop()
    kernel32.CloseHandle(mutex)


if __name__ == "__main__":
    main()
