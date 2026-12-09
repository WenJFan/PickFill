"""The PickFill overview: every source window side by side, as it really looks, with the values in it marked.

Plain tkinter + Pillow, so it can be tried without Windows. The app moves it on screen without activating it, so the text
field the user came from keeps the keyboard focus; keys reach the overlay through the app's keyboard hook (key()).

Look: a dark backdrop, each window on a rounded card. When PickFill knows what the field wants, everything else in the
windows is dimmed so the candidates stand out ("spotlight"); the best three carry a number tab. The bar at the bottom
repeats those three at a readable size, so the answer can be read without hunting through the screenshots.
"""
import math
import tkinter as tk
import tkinter.font as tkfont

from PIL import Image, ImageDraw, ImageTk

from detect import TYPE_LABEL, fill_value, rank, words

PICK = (245, 178, 61)       # highlighter amber: the candidates
INFO = (138, 180, 255)      # other values that can be clicked
C = {"scrim": "#0E1217", "bar": "#141A21", "line": "#252E38", "card": "#1A2129", "card2": "#1E2630", "card3": "#27313C",
     "edge": "#2C3642", "fg": "#ECEFF3", "mu": "#8D99A5", "mu2": "#5F6B77", "pick": "#F5B23D", "pickfg": "#221805",
     "hover": "#2F7BFF", "cursor": "#5FD4FF", "warn": "#FF8A7A", "ai": "#B9A3FF", "key": "#26303A", "keyedge": "#3A4552",
     "tip": (12, 16, 20, 246), "off": "#3A4652"}

VK_TAB, VK_RETURN, VK_ESCAPE, VK_SPACE = 0x09, 0x0D, 0x1B, 0x20
VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN, VK_C, VK_BACK = 0x25, 0x26, 0x27, 0x28, 0x43, 0x08


# ---------------------------------------------------------------------- drawing helpers (shared with the app's toast)
def _rgba(c):
    if isinstance(c, str):
        return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) + (255,)
    return tuple(c) if len(c) == 4 else tuple(c) + (255,)


_SHAPES = {}


def rrect_image(w, h, r, fill, outline=None, width=1):
    """An anti-aliased rounded rectangle (Tk's own canvas shapes have jagged edges on Windows)."""
    key = (w, h, r, fill, outline, width)
    im = _SHAPES.get(key)
    if im is None:
        ss = 4
        big = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
        d = ImageDraw.Draw(big)
        r4 = max(0, min(r * ss, w * ss // 2, h * ss // 2))
        if outline:
            d.rounded_rectangle([0, 0, w * ss - 1, h * ss - 1], radius=r4, fill=_rgba(outline))
            k = width * ss
            if fill:
                d.rounded_rectangle([k, k, w * ss - 1 - k, h * ss - 1 - k], radius=max(0, r4 - k), fill=_rgba(fill))
            else:
                d.rounded_rectangle([k, k, w * ss - 1 - k, h * ss - 1 - k], radius=max(0, r4 - k), fill=(0, 0, 0, 0))
        else:
            d.rounded_rectangle([0, 0, w * ss - 1, h * ss - 1], radius=r4, fill=_rgba(fill))
        im = big.convert("RGBa").resize((w, h), Image.LANCZOS).convert("RGBA")
        if len(_SHAPES) > 600:
            _SHAPES.clear()
        _SHAPES[key] = im
    return im


class Fonts:
    """Segoe UI / Segoe UI Semibold on Windows; Inter or DejaVu where those are missing (the preview on Linux)."""

    def __init__(self, root):
        fams = set(tkfont.families(root))
        self.reg = next((f for f in ("Segoe UI", "Inter", "DejaVu Sans") if f in fams), "TkDefaultFont")
        self.semi = next((f for f in ("Segoe UI Semibold", "Inter SemiBold") if f in fams), None)
        self.root, self._m = root, {}

    def __call__(self, size, semi=False):
        if semi:
            return (self.semi, size) if self.semi else (self.reg, size, "bold")
        return (self.reg, size)

    def width(self, text, font):
        f = self._m.get(font)
        if f is None:
            f = self._m[font] = tkfont.Font(root=self.root, font=font)
        return f.measure(text)

    def fit(self, text, font, maxw):
        if self.width(text, font) <= maxw:
            return text
        while text and self.width(text + "…", font) > maxw:
            text = text[:-1]
        return text.rstrip() + "…"


# ---------------------------------------------------------------------- model
class Source:
    """One window PickFill can take values from."""

    def __init__(self, hwnd, app, title, img, rect, z=0.0):
        self.hwnd, self.app, self.title, self.img, self.rect, self.z = hwnd, app, title, img, rect, z
        self.lines, self.ents = [], []
        self.status = "reading"          # reading | done | error
        self.error = ""
        self._cache = {}                 # scale -> resized RGBA image


class Session:
    def __init__(self, target, field, sources, chain=True):
        self.target, self.field, self.sources, self.chain = target, field, sources, chain
        self.history = []                # what was filled so far in this run through the form: dict(title, text, key)
        self.minimized = 0               # windows left out because they are minimized

    @property
    def ents(self):
        return [e for s in self.sources for e in s.ents]


def _grid(sizes, W, H, gap, tb, most=1.0, px=0):
    """Choose the number of columns that shows the windows as large as possible. Returns (cols, cell_w, cell_h, scales).
    Each cell holds a window image plus px of card padding on each side and tb of title bar above it."""
    n, best = len(sizes), None
    for cols in range(1, n + 1):
        rows = math.ceil(n / cols)
        cw, ch = (W - gap * (cols - 1)) / cols, (H - gap * (rows - 1)) / rows - tb
        if cw - 2 * px < 60 or ch < 40:
            continue
        sc = [min(most, (cw - 2 * px) / w, ch / h) for w, h in sizes]
        area = sum(s * s * w * h for s, (w, h) in zip(sc, sizes))
        if best is None or area > best[0] * 1.02:
            best = (area, cols, cw, ch, sc)
    if best is None:
        return 1, W, H - tb, [min(most, (W - 2 * px) / w, (H - tb) / h) for w, h in sizes]
    return best[1:]


class Overlay:
    def __init__(self, root, on_pick, on_close, on_chain, on_show=None, on_hide=None):
        self.root, self.on_pick, self.on_close, self.on_chain = root, on_pick, on_close, on_chain
        self.on_show, self.on_hide = on_show, on_hide
        self.w = tk.Toplevel(root)
        self.w.overrideredirect(True)
        self.w.attributes("-topmost", True)
        self.w.configure(bg=C["scrim"])
        self.u = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.cv = tk.Canvas(self.w, bg=C["scrim"], highlightthickness=0, bd=0, cursor="arrow")
        self.cv.pack(fill="both", expand=True)
        self.F = Fonts(root)
        self._ph = {}                    # PhotoImages of the rounded shapes on the canvas
        self.w.geometry("10x10+-20000+-20000")
        self.w.update_idletasks()
        self.hwnd = None
        try:
            self.hwnd = int(self.w.wm_frame(), 16) or self.w.winfo_id()
        except Exception:
            pass
        self.visible = False
        self.ranker = rank              # (ents, field) -> top three; the app swaps in the learned model
        self.confident = None           # (top) -> bool; when it says no, Enter does not fill blindly
        self.best3, self.sure = [], True
        self.boost = None               # (field label, value) a local language model chose; it becomes number 1
        self.llm_pick = None
        self.on_ranked = None           # (best3, sure) -> None, after every ranking
        self.on_back = None             # () -> None: go back to the field filled last (Backspace)
        self.s = None
        self.mon = (0, 0, 1280, 800)
        self.tiles = []                  # visible tiles: dict(i, x, y, s, w, h)
        self.photos = {}
        self.cards = []                  # the three answer cards in the bottom bar: (x0, y0, x1, y1, ent)
        self.zoom = None                 # index of the zoomed source, or None
        self.cursor = -1                 # keyboard position in self.order
        self.order = []
        self.hover = None                # ("ent", ent) | ("word", i, k) | ("card", ent) | None
        self.drag = None                 # dict(t, h, x, y, moved, k0, k1)
        self.spot = False
        self._note, self._note_job = None, None
        self.head, self.top, self.foot = 64, 64, 88
        cv = self.cv
        cv.bind("<Motion>", self._motion)
        cv.bind("<ButtonPress-1>", self._press)
        cv.bind("<B1-Motion>", self._dragmove)
        cv.bind("<ButtonRelease-1>", self._release)
        cv.bind("<ButtonRelease-3>", self._right)
        cv.bind("<Leave>", lambda e: self._set_hover(None))

    # ------------------------------------------------------------------ small drawing helpers
    def _shape(self, x0, y0, x1, y1, r, fill, outline=None, width=1, tags=()):
        w, h = int(round(x1 - x0)), int(round(y1 - y0))
        if w < 2 or h < 2:
            return None
        key = (w, h, int(r), fill, outline, int(width))
        ph = self._ph.get(key)
        if ph is None:
            ph = self._ph[key] = ImageTk.PhotoImage(rrect_image(*key), master=self.w)
        return self.cv.create_image(int(round(x0)), int(round(y0)), image=ph, anchor="nw", tags=tags)

    def _keycap(self, x, cy, text, tags, anchor="w", font=None):
        """A small keyboard key with a label on it. Returns its right edge (anchor w) or left edge (anchor e)."""
        u = self.u
        font = font or self.F(9, True)
        w = self.F.width(text, font) + 12 * u
        h = 20 * u
        x0 = x if anchor == "w" else x - w
        self._shape(x0, cy - h / 2, x0 + w, cy + h / 2, 4 * u, C["key"], C["keyedge"], 1, tags)
        self.cv.create_text(x0 + w / 2, cy, text=text, fill=C["fg"], font=font, tags=tags)
        return x0 + w if anchor == "w" else x0

    def _tip(self, box, line1, line2, tags, warn=False):
        """A two-line tooltip just above (or below) a box on the canvas."""
        cv, u = self.cv, self.u
        f1, f2 = self.F(11, True), self.F(9)
        maxw = 440 * u
        line1 = self.F.fit(line1, f1, maxw)
        w = max(self.F.width(line1, f1), self.F.width(line2, f2)) + 24 * u
        h = 50 * u
        x0 = min(max(8 * u, (box[0] + box[2]) / 2 - w / 2), self.W - w - 8 * u)
        y0 = box[3] + 8 * u                 # below: the words above a value are usually its label
        if y0 + h > self.H - self.foot - 4 * u:
            y0 = box[1] - 8 * u - h
        self._shape(x0, y0, x0 + w, y0 + h, 8 * u, C["tip"], C["edge"], 1, tags)
        cv.create_text(x0 + 12 * u, y0 + 17 * u, text=line1, anchor="w", fill=C["fg"], font=f1, tags=tags)
        cv.create_text(x0 + 12 * u, y0 + 35 * u, text=line2, anchor="w", fill=C["warn"] if warn else C["mu"], font=f2, tags=tags)

    # ------------------------------------------------------------------ open / close
    def open(self, session, mon):
        self.s, self.mon = session, mon
        self.zoom, self.cursor, self.hover, self.drag = None, -1, None, None
        self._note = None
        for src in session.sources:
            src._cache.clear()
        l, t, r, b = mon
        self.W, self.H = r - l, b - t
        self.w.geometry("%dx%d+%d+%d" % (self.W, self.H, l, t))
        self.cv.config(width=self.W, height=self.H)
        self.rerank()
        self.w.update_idletasks()
        if self.on_show:
            self.on_show(self.hwnd)
        else:
            self.w.deiconify()
            self.w.lift()
        self.visible = True

    def hide(self):
        if not self.visible:
            return
        self.visible = False
        self.w.geometry("10x10+-20000+-20000")
        self.cv.delete("all")
        self.photos.clear()
        if self.s:
            for src in self.s.sources:
                src._cache.clear()
        if self.on_hide:
            self.on_hide(self.hwnd)

    # ------------------------------------------------------------------ data changes
    def rerank(self):
        """Score all values for the current field, number the best three, and redraw everything."""
        if not self.s:
            return
        ents = self.s.ents
        self.best3 = self.ranker(ents, self.s.field)
        self.sure = self.confident(self.best3) if (self.confident and self.s.field is not None) else True
        self.llm_pick = None
        if self.boost and self.s.field is not None and self.boost[0] == self.s.field.label:
            key = self.boost[1].lower()
            hit = next((e for e in sorted(ents, key=lambda e: -e.sc) if e.value.lower() == key), None)
            if hit is not None:
                rest = [e for e in self.best3 if e.value.lower() != key][:2]
                for e in ents:
                    e.num = 0
                self.best3 = [hit] + rest
                for i, e in enumerate(self.best3):
                    e.num = i + 1
                self.sure, self.llm_pick = True, hit
        num = sorted([e for e in ents if e.num], key=lambda e: e.num)
        rest_m = sorted([e for e in ents if e.match and not e.num], key=lambda e: -e.sc)
        rest = sorted([e for e in ents if not e.match and not e.num], key=lambda e: -e.sc)
        self.order = num + rest_m + rest
        if self.cursor >= len(self.order):
            self.cursor = -1
        self.layout()
        if self.on_ranked:
            self.on_ranked(self.best3, self.sure)

    def rerank_soon(self, ms=80):
        """Coalesce redraws while several windows finish reading at about the same time."""
        if getattr(self, "_pending", None):
            return
        def go():
            self._pending = None
            if self.visible:
                self.rerank()
        self._pending = self.root.after(ms, go)

    def set_field(self, target, field):
        self.s.target, self.s.field = target, field
        self.cursor = -1
        self.rerank()

    # ------------------------------------------------------------------ layout and drawing
    def layout(self):
        u, cv = self.u, self.cv
        cv.delete("all")
        self.photos.clear()
        if len(self._ph) > 300:
            self._ph.clear()
        self.tiles, self.cards = [], []
        self.head, self.foot = int(64 * u), int(88 * u)
        strip = int(40 * u) if (self.s.history and self.s.field is not None) else 0
        self.top = self.head + strip
        ents = self.s.ents
        self.spot = self.s.field is not None and any(e.num or e.match for e in ents)
        self._header()
        if strip:
            self._history()
        srcs = self.s.sources
        if not srcs:
            if self.s.minimized:
                head = "Your other windows are minimized"
                sub = "Windows doesn't draw minimized windows, so PickFill can't read them. Restore the one with the information, then press the hotkey again."
            else:
                head = "No other windows to read"
                sub = "Open the window that has the information, then press the hotkey again."
            cv.create_text(self.W / 2, self.H / 2 - 14 * u, text=head, fill=C["fg"], font=self.F(16, True))
            cv.create_text(self.W / 2, self.H / 2 + 16 * u, text=sub, fill=C["mu"], font=self.F(11))
            self._dock()
            return
        idx = [self.zoom] if self.zoom is not None else list(range(len(srcs)))
        m, gap, tb, px = int(32 * u), int(24 * u), int(34 * u), int(6 * u)
        W, H = self.W - 2 * m, self.H - self.top - self.foot - 2 * m + int(8 * u)
        sizes = [srcs[i].img.size for i in idx]
        cols, cw, ch, scales = _grid(sizes, W, H, gap, tb + px, 1.5 if self.zoom is not None else 1.0, px)
        rows = math.ceil(len(idx) / cols)
        used_h = rows * (ch + tb + px) + gap * (rows - 1)
        y0 = self.top + m - int(4 * u) + max(0, (H - used_h) / 2)
        for k, i in enumerate(idx):
            r, c = divmod(k, cols)
            in_row = min(cols, len(idx) - r * cols)
            x0 = m + (cols - in_row) * (cw + gap) / 2
            s = scales[k]
            w, h = sizes[k][0] * s, sizes[k][1] * s
            x = x0 + c * (cw + gap) + (cw - w) / 2
            y = y0 + r * (ch + tb + px + gap) + tb + (ch - max(sizes[j][1] * scales[j] for j in range(r * cols, r * cols + in_row))) / 2
            self.tiles.append({"i": i, "x": int(x), "y": int(y), "s": s, "w": int(w), "h": int(h)})
        for t in self.tiles:
            self._tile(t)
        self._dock()
        self._decorate()

    def _header(self):
        cv, u, s = self.cv, self.u, self.s
        cv.create_rectangle(0, 0, self.W, self.head, fill=C["bar"], outline="")
        cv.create_line(0, self.head, self.W, self.head, fill=C["line"])
        x, cy = int(32 * u), self.head / 2
        chip = None
        if s.field is None:
            pre, title = "Copy", "a value"
            sub = "No text field was focused, so your pick goes to the clipboard"
        else:
            f = s.field
            pre = "Fill"
            kind = {"given": "First name", "family": "Last name"}.get(f.sub) or TYPE_LABEL[f.type]
            title = f.label or kind
            title = title if len(title) <= 42 else title[:40] + "…"
            if f.label and f.type != "text" and not set(words(kind)) <= set(words(f.label)):
                chip = kind                   # what PickFill thinks the field wants, when the label doesn't say it
            sub = "in %s" % (s.target.get("app") or "the app") if s.target else ""
        i = cv.create_text(x, cy, text=pre, anchor="w", fill=C["mu"], font=self.F(16))
        x = cv.bbox(i)[2] + 9 * u
        i = cv.create_text(x, cy, text=title, anchor="w", fill=C["fg"], font=self.F(16, True))
        x = cv.bbox(i)[2] + 14 * u
        if chip:
            cf = self.F(9, True)
            cw = self.F.width(chip, cf) + 18 * u
            self._shape(x, cy - 11 * u, x + cw, cy + 11 * u, 11 * u, C["card2"], C["edge"], 1)
            cv.create_text(x + cw / 2, cy, text=chip, fill=C["pick"], font=cf)
            x += cw + 14 * u
        left_end = cv.create_text(x, cy + 1 * u, text=sub, anchor="w", fill=C["mu"], font=self.F(10))

        right = self.W - 32 * u
        if s.field is not None:              # the "then go to the next empty field" switch
            on = s.chain
            tw, th = 34 * u, 18 * u
            self._shape(right - tw, cy - th / 2, right, cy + th / 2, th / 2, C["pick"] if on else C["off"], tags=("chain",))
            kx = right - th / 2 if on else right - tw + th / 2
            self._shape(kx - 7 * u, cy - 7 * u, kx + 7 * u, cy + 7 * u, 7 * u, "#FFFFFF", tags=("chain",))
            i = cv.create_text(right - tw - 10 * u, cy, text="Next empty field", anchor="e", fill=C["fg"] if on else C["mu"],
                               font=self.F(10), tags=("chain",))
            cv.tag_bind("chain", "<Button-1>", lambda e: self.on_chain())
            cv.tag_bind("chain", "<Enter>", lambda e: cv.config(cursor="hand2"))
            cv.tag_bind("chain", "<Leave>", lambda e: cv.config(cursor="arrow"))
            right = cv.bbox(i)[0] - 18 * u
            cv.create_line(right, cy - 10 * u, right, cy + 10 * u, fill=C["edge"])
            right -= 18 * u
        n_read = sum(1 for src in s.sources if src.status == "reading")
        if n_read:
            status = "Reading windows  %d / %d" % (len(s.sources) - n_read, len(s.sources))
            i = cv.create_text(right, cy, text=status, anchor="e", fill=C["fg"], font=self.F(10))
            bx = cv.bbox(i)[0] - 10 * u
            self._shape(bx - 8 * u, cy - 4 * u, bx, cy + 4 * u, 4 * u, C["pick"])
        else:
            i = cv.create_text(right, cy, text="%d values  ·  %d windows" % (len(s.ents), len(s.sources)), anchor="e",
                               fill=C["mu"], font=self.F(10))
            right = cv.bbox(i)[0]
        if s.minimized:                      # say why a window the user expects is missing
            n = s.minimized
            i = cv.create_text(right - 16 * u, cy, text="%d minimized window%s not shown" % (n, "" if n == 1 else "s"),
                               anchor="e", fill=C["pick"], font=self.F(10))
            right = cv.bbox(i)[0]
        # a very long app name must not run under the right side
        bb = cv.bbox(left_end)
        if bb and bb[2] > right - 24 * u:
            cv.itemconfig(left_end, text=self.F.fit(sub, self.F(10), max(0, right - 24 * u - bb[0])))

    def _history(self):
        """The fields already filled in this run, so they can be checked without leaving; Backspace redoes the last one."""
        cv, u = self.cv, self.u
        y0, y1 = self.head, self.top
        cy = (y0 + y1) / 2
        cv.create_rectangle(0, y0 + 1, self.W, y1, fill="#11171D", outline="")
        cv.create_line(0, y1, self.W, y1, fill=C["line"])
        # right: the way back
        rx = self.W - 32 * u
        i = cv.create_text(rx, cy, text="fix the last one", anchor="e", fill=C["mu"], font=self.F(9), tags=("back",))
        kx = self._keycap(cv.bbox(i)[0] - 7 * u, cy, "Backspace", ("back",), anchor="e")
        cv.tag_bind("back", "<Button-1>", lambda e: self.on_back and self.on_back())
        cv.tag_bind("back", "<Enter>", lambda e: cv.config(cursor="hand2"))
        cv.tag_bind("back", "<Leave>", lambda e: cv.config(cursor="arrow"))
        x = 32 * u
        i = cv.create_text(x, cy, text="Filled", anchor="w", fill=C["mu"], font=self.F(9, True))
        x = cv.bbox(i)[2] + 16 * u
        room = kx - 24 * u
        ft, fv = self.F(9), self.F(10, True)

        def width(h):
            return self.F.width("✓", fv) + 6 * u + self.F.width(h["title"], ft) + 8 * u + self.F.width(self.F.fit(h["text"], fv, 220 * u), fv) + 30 * u

        items = list(self.s.history)
        hidden = 0
        more = lambda n: "+%d earlier" % n
        while items and x + sum(width(h) for h in items) + (self.F.width(more(hidden), ft) + 16 * u if hidden else 0) > room:
            items.pop(0)
            hidden += 1
        if hidden:
            i = cv.create_text(x, cy, text=more(hidden), anchor="w", fill=C["mu2"], font=ft)
            x = cv.bbox(i)[2] + 16 * u
        for k, h in enumerate(items):
            last = k == len(items) - 1
            w = width(h) - 18 * u
            if last:                         # the one Backspace would redo
                self._shape(x - 9 * u, cy - 13 * u, x + w, cy + 13 * u, 6 * u, C["card2"], C["edge"], 1)
            i = cv.create_text(x, cy, text="✓", anchor="w", fill=C["pick"], font=fv)
            i = cv.create_text(cv.bbox(i)[2] + 6 * u, cy, text=h["title"], anchor="w", fill=C["mu"], font=ft)
            i = cv.create_text(cv.bbox(i)[2] + 8 * u, cy, text=self.F.fit(h["text"], fv, 220 * u), anchor="w", fill=C["fg"], font=fv)
            x = cv.bbox(i)[2] + 30 * u

    def _tile(self, t):
        cv, u = self.cv, self.u
        src = self.s.sources[t["i"]]
        x, y, w, h, s = t["x"], t["y"], t["w"], t["h"], t["s"]
        tb, px = int(34 * u), int(6 * u)
        self._shape(x - px, y - tb, x + w + px, y + h + px, 10 * u, C["card"], C["edge"], 1)
        label = src.app if not src.title or src.title in src.app else "%s  —  %s" % (src.app, src.title)
        cy = y - tb / 2 - 1 * u
        note = {"reading": "Reading…", "error": "Couldn't read text"}.get(src.status)
        if note is None:
            n = len(src.ents)
            note = "%d value%s" % (n, "" if n == 1 else "s")
        nf = self.F(9)
        cv.create_text(x + w + px - 10 * u, cy, text=note, anchor="e", font=nf,
                       fill=C["warn"] if src.status == "error" else (C["pick"] if src.status == "reading" else C["mu2"]))
        room = w + 2 * px - 30 * u - self.F.width(note, nf)
        cv.create_text(x - px + 12 * u, cy, text=self.F.fit(label, self.F(10, True), room), anchor="w", fill=C["fg"],
                       font=self.F(10, True))
        img = self._compose(src, s, w, h)
        ph = ImageTk.PhotoImage(img, master=self.w)
        self.photos[t["i"]] = ph
        cv.create_image(x, y, image=ph, anchor="nw")

    _MASKS = {}

    def _mask(self, w, h):
        key = (w, h)
        if key not in self._MASKS:
            if len(self._MASKS) > 40:
                self._MASKS.clear()
            self._MASKS[key] = rrect_image(max(1, w), max(1, h), int(6 * self.u), "#FFFFFF").split()[3]
        return self._MASKS[key]

    def _compose(self, src, s, w, h):
        key = (w, h)
        if key not in src._cache:
            src._cache = {key: src.img.convert("RGB").resize((max(1, w), max(1, h)), Image.LANCZOS).convert("RGBA")}
        base = src._cache[key]
        out = base
        if src.ents:
            p = 2
            lw = max(1, round(2 * self.u))
            if self.spot:                    # dim everything but the candidates
                dim = Image.new("RGBA", base.size, (20, 26, 34, 46))
                dd = ImageDraw.Draw(dim)
                for e in src.ents:
                    if e.num or e.match:
                        bx, by, bw, bh = (v * s for v in e.box)
                        dd.rounded_rectangle([bx - p - 1, by - p - 1, bx + bw + p + 1, by + bh + p + 1], radius=4, fill=(0, 0, 0, 0))
                out = Image.alpha_composite(out, dim)
            layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
            d = ImageDraw.Draw(layer)
            for e in sorted(src.ents, key=lambda e: (e.match, -e.num if e.num else -9)):
                bx, by, bw, bh = (v * s for v in e.box)
                r = [bx - p, by - p, bx + bw + p, by + bh + p]
                if e.num == 1:
                    d.rounded_rectangle(r, radius=4, fill=PICK + (105,), outline=PICK + (255,), width=lw)
                elif e.num:
                    d.rounded_rectangle(r, radius=4, fill=PICK + (60,), outline=PICK + (235,), width=lw)
                elif e.match:
                    d.rounded_rectangle(r, radius=4, fill=PICK + (28,), outline=PICK + (150,), width=1)
                elif self.spot:              # dimmed, but still clickable: a quiet underline
                    d.line([r[0] + 1, r[3], r[2] - 1, r[3]], fill=INFO + (120,), width=1)
                else:
                    d.rounded_rectangle(r, radius=3, fill=INFO + (18,), outline=INFO + (115,), width=1)
            out = Image.alpha_composite(out, layer)
        out = out.copy()
        out.putalpha(self._mask(w, h))
        return out

    def _scaled(self, t, box, pad=2):
        x, y, w, h = box
        s = t["s"]
        return t["x"] + x * s - pad, t["y"] + y * s - pad, t["x"] + (x + w) * s + pad, t["y"] + (y + h) * s + pad

    def _tile_of(self, i):
        for t in self.tiles:
            if t["i"] == i:
                return t
        return None

    def _box_of(self, e, pad=3):
        t = self._tile_of(self.s.sources.index(e.win))
        return (t, self._scaled(t, e.box, pad)) if t else (None, None)

    def _decorate(self):
        """Number tabs on the best three, and 'old?' tags, drawn on top of the images."""
        cv, u = self.cv, self.u
        cv.delete("deco")
        marks = []
        for i, src in enumerate(self.s.sources):
            t = self._tile_of(i)
            if t:
                marks += [(t, e) for e in src.ents if e.num or (e.match and e.stale)]
        marks.sort(key=lambda m: -(m[1].num or 9))       # number 1 is drawn last, on top
        for t, e in marks:                               # tags go on the right: the words before a value are its context
            x0, y0, x1, y1 = self._scaled(t, e.box)
            cy = (y0 + y1) / 2
            x = x1 + 2
            if e.num:
                small = t["s"] < 0.8
                bw = (15 if small else 18) * u
                h = max((15 if small else 18) * u, y1 - y0 + 2)
                self._shape(x, cy - h / 2, x + bw, cy + h / 2, 4 * u, C["pick"], tags=("deco", "badge"))
                cv.create_text(x + bw / 2, cy, text=str(e.num), fill=C["pickfg"], font=self.F(9 if small else 10, True),
                               tags=("deco", "badge"))
                x += bw
            if e.stale:
                f = self.F(8, True)
                tw = self.F.width("old?", f) + 10 * u
                x += 4 * u
                self._shape(x, cy - 8 * u, x + tw, cy + 8 * u, 8 * u, C["warn"], tags="deco")
                cv.create_text(x + tw / 2, cy, text="old?", fill="#2A0D08", font=f, tags="deco")
        cv.tag_raise("badge")
        self._draw_cursor()

    # ------------------------------------------------------------------ the bottom bar: the answer, readable
    def _dock(self):
        cv, u = self.cv, self.u
        cv.delete("dock")
        self.cards = []
        y = self.H - self.foot
        T = ("dock",)
        cv.create_rectangle(0, y, self.W, self.H, fill=C["bar"], outline="", tags=T)
        cv.create_line(0, y, self.W, y, fill=C["line"], tags=T)
        cy = y + self.foot / 2
        x = 32 * u
        f = self.s.field
        best = sorted([e for e in self.order if e.num], key=lambda e: e.num)[:3]
        hl = None
        if self._note:
            head, sub, hc = self._note, "", C["pick"]
        elif best and not self.sure:
            head, sub, hc = "Not sure which one", "Press 1, 2 or 3, or click a value", C["pick"]
        elif best:
            head, sub, hc = "Best matches", "Enter fills number 1" if f is not None else "Enter copies number 1", C["fg"]
        elif f is not None and f.type != "text":
            head, sub, hc = "No %s found" % TYPE_LABEL[f.type].lower(), "Click any value, or drag across words", C["fg"]
        else:
            head, sub, hc = "Click any value", "or drag across words to pick any text", C["fg"]
        if self.hover and self.hover[0] == "card":
            hl = self.hover[1]
        sel = self.order[self.cursor] if 0 <= self.cursor < len(self.order) else None
        if sel is not None and not self._note:
            sub = "Enter fills the value in blue" if f is not None else "Enter copies the value in blue"

        # key hints on the right
        hx = self.W - 32 * u
        hints = [("Esc", "back" if self.zoom is not None else "close"), ("Space", "zoom"), ("Tab", "move")]
        for k, label in hints:
            i = cv.create_text(hx, cy, text=label, anchor="e", fill=C["mu"], font=self.F(9), tags=T)
            hx = self._keycap(cv.bbox(i)[0] - 7 * u, cy, k, T, anchor="e") - 18 * u
        hints_left = hx

        if not best:
            cv.create_text(x, cy - 10 * u, text=head, anchor="w", fill=hc, font=self.F(12, True), tags=T)
            cv.create_text(x, cy + 11 * u, text=sub, anchor="w", fill=C["mu"], font=self.F(9), tags=T)
            return
        lw = 190 * u
        hw = max(self.F.width(head, self.F(12, True)), self.F.width(sub, self.F(9)))
        if hw > lw - 12 * u:
            lw = hw + 16 * u
        cv.create_text(x, cy - 10 * u, text=head, anchor="w", fill=hc, font=self.F(12, True), tags=T)
        cv.create_text(x, cy + 11 * u, text=sub, anchor="w", fill=C["mu"], font=self.F(9), tags=T)

        cx0 = x + lw
        gap = 12 * u
        n = len(best)
        cwid = min(340 * u, (hints_left - cx0 - gap * (n - 1)) / n)
        if cwid < 150 * u:                   # very narrow screen: show only as many cards as fit
            n = max(1, int((hints_left - cx0 + gap) // (150 * u + gap)))
            best = best[:n]
            cwid = min(340 * u, (hints_left - cx0 - gap * (n - 1)) / n)
        ch = self.foot - 26 * u
        for k, e in enumerate(best):
            x0 = cx0 + k * (cwid + gap)
            y0 = cy - ch / 2
            first = (e is sel) if sel is not None else (k == 0 and self.sure)
            fill = C["card3"] if e is hl else C["card2"]
            ring = (C["cursor"] if sel is not None else C["pick"]) if first else C["edge"]
            self._shape(x0, y0, x0 + cwid, y0 + ch, 8 * u, fill, ring, 2 if first else 1, T)
            self.cards.append((x0, y0, x0 + cwid, y0 + ch, e))
            ks = 26 * u
            kx = x0 + 12 * u
            self._shape(kx, cy - ks / 2, kx + ks, cy + ks / 2, 6 * u, C["pick"], tags=T)
            cv.create_text(kx + ks / 2, cy, text=str(e.num), fill=C["pickfg"], font=self.F(11, True), tags=T)
            tx = kx + ks + 12 * u
            right = x0 + cwid - 12 * u
            if first:
                right = self._keycap(right, cy, "Enter", T, anchor="e") - 10 * u
            val = fill_value(f, e) if f is not None else e.value
            cv.create_text(tx, cy - 9 * u, text=self.F.fit(val, self.F(12, True), right - tx), anchor="w", fill=C["fg"],
                           font=self.F(12, True), tags=T)
            meta = [(TYPE_LABEL[e.type], C["mu"]), ("·", C["mu2"]), (e.win.app, C["mu"])]
            if e is self.llm_pick:
                meta += [("·", C["mu2"]), ("picked by local AI", C["ai"])]
            elif e.stale:
                meta += [("·", C["mu2"]), ("may be old", C["warn"])]
            mx = tx
            for text, col in meta:
                text = self.F.fit(text, self.F(9), right - mx)
                if not text or mx >= right - 8 * u:
                    break
                i = cv.create_text(mx, cy + 11 * u, text=text, anchor="w", fill=col, font=self.F(9), tags=T)
                mx = cv.bbox(i)[2] + 5 * u

    def _footer(self, text=None):            # kept for callers of the old name
        self._dock()

    def _flash(self, text, ms=2600):
        self._note = text
        self._dock()
        if self._note_job:
            self.root.after_cancel(self._note_job)

        def clear():
            self._note, self._note_job = None, None
            if self.visible:
                self._dock()
        self._note_job = self.root.after(ms, clear)

    def _card_at(self, x, y):
        for x0, y0, x1, y1, e in self.cards:
            if x0 <= x <= x1 and y0 <= y <= y1:
                return e
        return None

    # ------------------------------------------------------------------ hit testing
    def _hit(self, x, y):
        for t in self.tiles:
            if t["x"] <= x <= t["x"] + t["w"] and t["y"] <= y <= t["y"] + t["h"]:
                src = self.s.sources[t["i"]]
                for e in sorted(src.ents, key=lambda e: e.box[2] * e.box[3]):
                    x0, y0, x1, y1 = self._scaled(t, e.box, 3)
                    if x0 <= x <= x1 and y0 <= y <= y1:
                        return t, ("ent", e)
                k = self._word_at(t, x, y)
                if k is not None:
                    return t, ("word", t["i"], k)
                return t, None
        return None, None

    def _words(self, i):
        src = self.s.sources[i]
        if not hasattr(src, "_flat") or src._flat_n != len(src.lines):
            src._flat = [(li, wi, w) for li, L in enumerate(src.lines) for wi, w in enumerate(L.words)]
            src._flat_n = len(src.lines)
        return src._flat

    def _word_at(self, t, x, y, near=False):
        best, bd = None, 1e9
        for k, (li, wi, w) in enumerate(self._words(t["i"])):
            x0, y0, x1, y1 = self._scaled(t, w[1:5], 2)
            if x0 <= x <= x1 and y0 <= y <= y1:
                return k
            if near:
                dx = max(x0 - x, 0, x - x1)
                dy = max(y0 - y, 0, y - y1)
                d = dx + dy * 3
                if d < bd:
                    best, bd = k, d
        return best

    def _span_text(self, i, k0, k1):
        flat = self._words(i)
        k0, k1 = min(k0, k1), max(k0, k1)
        src = self.s.sources[i]
        parts, li_cur, start, end = [], None, None, None
        for k in range(k0, k1 + 1):
            li, wi, w = flat[k]
            if li != li_cur:
                if li_cur is not None:
                    parts.append(src.lines[li_cur].text[start:end])
                li_cur, start = li, w[5]
            end = w[6]
        parts.append(src.lines[li_cur].text[start:end])
        return " ".join(p.strip() for p in parts if p.strip())

    # ------------------------------------------------------------------ mouse
    def _set_hover(self, h, t=None):
        cv = self.cv
        was_card = bool(self.hover and self.hover[0] == "card")
        cv.delete("hover")
        self.hover = h
        is_card = bool(h and h[0] == "card")
        if was_card or is_card:
            self._dock()
        cv.config(cursor="hand2" if h and h[0] in ("ent", "card") else ("xterm" if h else "arrow"))
        if not h:
            return
        verb = "fill" if self.s.field is not None else "copy"
        if h[0] == "card":
            t, box = self._box_of(h[1], 5)
            if box:
                cv.create_rectangle(*box, outline=C["hover"], width=2, tags="hover")
        elif h[0] == "ent":
            e = h[1]
            t = t or self._tile_of(self.s.sources.index(e.win))
            box = self._scaled(t, e.box, 3)
            cv.create_rectangle(*box, outline=C["hover"], width=2, tags="hover")
            val = fill_value(self.s.field, e) if self.s.field is not None else e.value
            if e.stale:
                self._tip(box, val, "Click to %s  ·  looks out of date" % verb, "hover", warn=True)
            else:
                self._tip(box, val, "Click to %s  ·  %s from %s" % (verb, TYPE_LABEL[e.type], e.win.app), "hover")
        else:
            _, i, k = h
            w = self._words(i)[k][2]
            box = self._scaled(t, w[1:5], 2)
            cv.create_rectangle(*box, outline=C["hover"], width=1, dash=(3, 2), tags="hover")
            self._tip(box, "“%s”" % w[0], "Click to pick this word  ·  drag to select more", "hover")
        cv.tag_raise("hover")

    def _motion(self, ev):
        if ev.y >= self.H - self.foot:
            e = self._card_at(ev.x, ev.y)
            h, t = (("card", e) if e is not None else None), None
        else:
            t, h = self._hit(ev.x, ev.y)
        if h != self.hover:
            self._set_hover(h, t)

    def _press(self, ev):
        if ev.y >= self.H - self.foot:
            self.drag = {"card": self._card_at(ev.x, ev.y), "t": None, "k0": None}
            return
        t, h = self._hit(ev.x, ev.y)
        self.drag = {"t": t, "h": h, "x": ev.x, "y": ev.y, "moved": False, "k0": None, "k1": None}
        if t is not None:
            k = self._word_at(t, ev.x, ev.y, near=True)
            self.drag["k0"] = self.drag["k1"] = k

    def _dragmove(self, ev):
        d = self.drag
        if not d or d["t"] is None or d["k0"] is None:
            return
        if not d["moved"] and abs(ev.x - d["x"]) + abs(ev.y - d["y"]) < 6:
            return
        if not d["moved"]:
            self.cv.delete("hover")
        d["moved"] = True
        k = self._word_at(d["t"], ev.x, ev.y, near=True)
        if k is None:
            return
        d["k1"] = k
        self.cv.delete("sel")
        flat = self._words(d["t"]["i"])
        a, b = min(d["k0"], k), max(d["k0"], k)
        x0 = y0 = 1e9
        x1 = y1 = -1e9
        for kk in range(a, b + 1):
            bx0, by0, bx1, by1 = self._scaled(d["t"], flat[kk][2][1:5], 2)
            self._shape(bx0, by0, bx1, by1, 3, PICK + (120,), tags="sel")
            x0, y0, x1, y1 = min(x0, bx0), min(y0, by0), max(x1, bx1), max(y1, by1)
        self._tip((x0, y0, x1, y1), "“%s”" % self._span_text(d["t"]["i"], a, b), "Release to pick", "sel")

    def _release(self, ev):
        d, self.drag = self.drag, None
        if not d:
            return
        if "card" in d:
            if d["card"] is not None and d["card"] is self._card_at(ev.x, ev.y):
                e = d["card"]
                self.on_pick(fill_value(self.s.field, e) if self.s.field is not None else e.value, e)
            return
        self.cv.delete("sel")
        if d["moved"] and d["k0"] is not None and d["k1"] is not None:
            text = self._span_text(d["t"]["i"], d["k0"], d["k1"])
            if text:
                self.on_pick(text, None)
            return
        t, h = d["t"], d["h"]
        if h and h[0] == "ent":
            self.on_pick(fill_value(self.s.field, h[1]), h[1])
        elif h and h[0] == "word":
            self.on_pick(self._words(h[1])[h[2]][2][0], None)
        elif t is not None:
            self.toggle_zoom(t["i"])

    def _right(self, ev):
        t, _ = self._hit(ev.x, ev.y)
        if t is not None or self.zoom is not None:
            self.toggle_zoom(t["i"] if t else None)

    def toggle_zoom(self, i):
        self.zoom = None if (self.zoom is not None or i is None) else i
        self.hover = None
        self.layout()

    # ------------------------------------------------------------------ keyboard (from the app's hook)
    def _draw_cursor(self):
        self.cv.delete("cursor")
        if self.cards or self.cursor >= 0:
            self._dock()
        if 0 <= self.cursor < len(self.order):
            e = self.order[self.cursor]
            t, box = self._box_of(e, 5)
            if t is None:
                return
            self.cv.create_rectangle(*box, outline=C["cursor"], width=3, tags="cursor")

    def key(self, vk, shift=False):
        if vk == VK_ESCAPE:
            if self.zoom is not None:
                self.toggle_zoom(None)
            else:
                self.on_close()
        elif 0x31 <= vk <= 0x39 or 0x61 <= vk <= 0x69:
            n = (vk - 0x30) if vk < 0x60 else (vk - 0x60)
            e = next((e for e in self.order if e.num == n), None)
            if e is not None:
                self.on_pick(fill_value(self.s.field, e), e)
        elif vk == VK_RETURN:
            if not (0 <= self.cursor < len(self.order)) and not self.sure:
                self._flash("Not sure enough for Enter: press 1, 2 or 3")
                return
            e = self.order[self.cursor] if 0 <= self.cursor < len(self.order) else next((e for e in self.order if e.num == 1), None)
            if e is not None:
                self.on_pick(fill_value(self.s.field, e), e)
        elif vk in (VK_TAB, VK_RIGHT, VK_DOWN, VK_LEFT, VK_UP) and self.order:
            back = (vk == VK_TAB and shift) or vk in (VK_LEFT, VK_UP)
            n = len(self.order)
            self.cursor = (self.cursor - 1) % n if back else (self.cursor + 1) % n
            e = self.order[self.cursor]
            if self.zoom is not None and self.s.sources.index(e.win) != self.zoom:
                self.zoom = self.s.sources.index(e.win)
                self.layout()
            else:
                self._draw_cursor()
        elif vk == VK_SPACE:
            if self.zoom is not None:
                self.toggle_zoom(None)
            elif 0 <= self.cursor < len(self.order):
                self.toggle_zoom(self.s.sources.index(self.order[self.cursor].win))
            elif self.hover and self.hover[0] in ("ent", "card"):
                self.toggle_zoom(self.s.sources.index(self.hover[1].win))
            elif self.hover:
                self.toggle_zoom(self.hover[1])
            elif self.s.sources:
                self.toggle_zoom(0)
        elif vk == VK_C and self.s.field is not None:
            self.on_chain()
        elif vk == VK_BACK and self.s.history and self.s.field is not None and self.on_back:
            self.on_back()


class Toast:
    """The short note after a pick ("Filled …"): a rounded pill near the bottom of the screen that never takes focus."""
    KEY = "#010203"                      # painted transparent on Windows, so only the pill shows

    def __init__(self, root, noactivate=None, raise_fn=None):
        self.root, self.raise_fn = root, raise_fn
        self.w = tk.Toplevel(root)
        self.w.overrideredirect(True)
        self.w.attributes("-topmost", True)
        self.w.configure(bg=C["card"])
        self.u = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.F = Fonts(root)
        self.cv = tk.Canvas(self.w, bg=C["card"], highlightthickness=0, bd=0)
        self.cv.pack(fill="both", expand=True)
        self._ph = {}
        self.w.geometry("+-20000+-20000")
        self.w.update_idletasks()
        self.hwnd = None
        try:
            self.hwnd = int(self.w.wm_frame(), 16) or self.w.winfo_id()
        except Exception:
            pass
        if noactivate and self.hwnd:
            noactivate(self.hwnd)
        self.job = None

    def _img(self, w, h, r, fill, outline=None, width=1):
        key = (int(w), int(h), int(r), fill, outline, width)
        if key not in self._ph:
            self._ph[key] = ImageTk.PhotoImage(rrect_image(*key), master=self.w)
        return self._ph[key]

    def show(self, text, mon, ms=1600, hint=None):
        u, cv = self.u, self.cv
        verb, sep, rest = text.partition("  ")
        ok = verb in ("Filled", "Copied") and sep
        fv, fb = self.F(11), self.F(11, True)
        maxw = 520 * u
        fh = self.F(10)
        hw = (self.F.width(hint, fh) + 26 * u) if hint else 0
        if ok:
            rest = self.F.fit(rest.strip(), fb, maxw)
            tw = self.F.width(verb, fv) + 8 * u + self.F.width(rest, fb) + hw
        else:
            text = self.F.fit(text, fv, maxw)
            tw = self.F.width(text, fv)
        h, ic = int(44 * u), 24 * u
        w = int(10 * u + ic + 12 * u + tw + 20 * u)
        l, t, r, b = mon
        x, y = int(l + (r - l - w) // 2), int(b - h - 90 * u)
        self.w.geometry("+-20000+-20000")
        bg = None
        try:                                     # the pill is painted onto what is behind it, so its edges blend in
            from PIL import ImageGrab
            bg = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).convert("RGBA")
            if bg.size != (w, h):
                bg = None
        except Exception:
            bg = None
        img = bg if bg is not None else Image.new("RGBA", (w, h), (14, 18, 23, 255))
        img.alpha_composite(rrect_image(w, h, h // 2, C["card"], C["edge"], 1))
        self._bgph = ImageTk.PhotoImage(img, master=self.w)
        cv.delete("all")
        cv.config(width=w, height=h)
        cv.create_image(0, 0, anchor="nw", image=self._bgph)
        cy, ix = h / 2, 10 * u
        cv.create_image(ix, cy - ic / 2, anchor="nw", image=self._img(ic, ic, ic / 2, C["pick"] if ok else C["warn"]))
        cv.create_text(ix + ic / 2, cy, text="✓" if ok else "!", fill=C["pickfg"], font=self.F(11, True))
        x = ix + ic + 12 * u
        if ok:
            i = cv.create_text(x, cy, text=verb, anchor="w", fill=C["mu"], font=fv)
            i = cv.create_text(cv.bbox(i)[2] + 8 * u, cy, text=rest, anchor="w", fill=C["fg"], font=fb)
            if hint:
                hx = cv.bbox(i)[2] + 13 * u
                cv.create_line(hx, cy - 9 * u, hx, cy + 9 * u, fill=C["edge"])
                cv.create_text(hx + 13 * u, cy, text=hint, anchor="w", fill=C["pick"], font=fh)
        else:
            cv.create_text(x, cy, text=text, anchor="w", fill=C["fg"], font=fv)
        self.w.geometry("%dx%d+%d+%d" % (w, h, x, y))
        self.w.update_idletasks()
        if self.raise_fn and self.hwnd:
            self.raise_fn(self.hwnd)
        else:
            self.w.deiconify()
            self.w.lift()
        if self.job:
            self.w.after_cancel(self.job)
        self.job = self.w.after(ms, lambda: self.w.geometry("+-20000+-20000"))


class ActionBar:
    """Two small buttons next to the field that was just filled: Undo (red) and Next (green). Never takes the focus,
    so the cursor stays in the form."""
    KEY = "#010203"
    RED, RED_H, GREEN, GREEN_H = "#E5484D", "#F2555A", "#2DA44E", "#36B85A"

    def __init__(self, root, noactivate=None, raise_fn=None):
        self.root, self.raise_fn = root, raise_fn
        self.w = tk.Toplevel(root)
        self.w.overrideredirect(True)
        self.w.attributes("-topmost", True)
        self.w.configure(bg="#FFFFFF")
        self.u = max(1.0, root.winfo_fpixels("1i") / 96.0)
        self.F = Fonts(root)
        self.cv = tk.Canvas(self.w, bg="#FFFFFF", highlightthickness=0, bd=0, cursor="hand2")
        self.cv.pack(fill="both", expand=True)
        self._ph = {}
        self.w.geometry("+-20000+-20000")
        self.w.update_idletasks()
        self.hwnd = None
        try:
            self.hwnd = int(self.w.wm_frame(), 16) or self.w.winfo_id()
        except Exception:
            pass
        if noactivate and self.hwnd:
            noactivate(self.hwnd)
        self.visible, self.job, self.hot = False, None, None
        self.bg, self.size, self.can_next = None, (1, 1), True
        self.on_undo = self.on_next = None
        self.log = lambda *a: None
        self.buttons = []                # (x0, x1, name)
        self.cv.bind("<Motion>", self._motion)
        self.cv.bind("<Leave>", lambda e: self._hover(None))
        self.cv.bind("<ButtonRelease-1>", self._click)

    def _layout(self):
        u, f = self.u, self.F(10, True)
        self.buttons, x = [], 0
        for name, label in (("undo", "↶  Undo"), ("next", "Next  →")):
            if name == "next" and not self.can_next:
                continue
            w = self.F.width(label, f) + 26 * u
            self.buttons.append((x, x + w, name, label))
            x += w + 6 * u
        return int(x - 6 * u), int(30 * u)

    def _draw(self):
        """The buttons are painted onto a picture of what is behind them, so their rounded edges blend in on any page."""
        cv, (w, h) = self.cv, self.size
        cv.delete("all")
        img = self.bg.copy() if self.bg is not None else Image.new("RGBA", (w, h), (255, 255, 255, 255))
        for x0, x1, name, label in self.buttons:
            col = {"undo": (self.RED, self.RED_H), "next": (self.GREEN, self.GREEN_H)}[name][self.hot == name]
            pill = rrect_image(int(x1 - x0), h, h // 2, col)
            img.alpha_composite(pill, (int(x0), 0))
        self.last_img = img
        self._photo = ImageTk.PhotoImage(img, master=self.w)
        cv.create_image(0, 0, anchor="nw", image=self._photo)
        for x0, x1, name, label in self.buttons:
            cv.create_text((x0 + x1) / 2, h / 2, text=label, fill="#FFFFFF", font=self.F(10, True))

    def show(self, rect, mon, can_next, ms=15000):
        """rect: the filled field on screen (l, t, r, b). The buttons go just right of it, or inside its right end."""
        self.can_next, self.hot = can_next, None
        w, h = self.size = self._layout()
        l, t, r, b = rect
        ml, mt, mr, mb = mon
        x = r + 10 * self.u
        if x + w > mr - 8:
            x = r - w - 6 * self.u
        x, y = int(x), int(max(mt, min((t + b) / 2 - h / 2, mb - h)))
        self.w.geometry("+-20000+-20000")
        self.bg = None
        try:
            from PIL import ImageGrab
            self.bg = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).convert("RGBA")
            if self.bg.size != (w, h):
                self.bg = None
        except Exception:
            self.bg = None
        self._draw()
        self.cv.config(width=w, height=h)
        self.w.geometry("%dx%d+%d+%d" % (w, h, x, y))
        self.pos = (x, y, w, h)
        self.w.update_idletasks()                # in place first, then shown (as the overview does)
        if self.raise_fn and self.hwnd:
            self.raise_fn(self.hwnd)
        else:
            self.w.deiconify()
            self.w.lift()
        self.visible = True
        self.log("buttons shown at x=%d y=%d w=%d h=%d (field %s, screen %s, background %s, window %s)" % (
            x, y, w, h, rect, mon, "ok" if self.bg is not None else "none", self.hwnd))
        if self.job:
            self.w.after_cancel(self.job)
        self.job = self.w.after(ms, lambda: self.hide("15 s passed"))

    def hide(self, why=""):
        if self.job:
            self.w.after_cancel(self.job)
            self.job = None
        if self.visible:
            self.visible = False
            self.log("buttons hidden: %s" % (why or "?"))
            self.w.geometry("+-20000+-20000")

    def _at(self, x):
        return next((n for x0, x1, n, _ in self.buttons if x0 <= x <= x1), None)

    def _hover(self, name):
        if name != self.hot:
            self.hot = name
            self._draw()

    def _motion(self, ev):
        self._hover(self._at(ev.x))

    def _click(self, ev):
        name = self._at(ev.x)
        if not name:
            return
        self.hide("clicked " + name)
        cb = self.on_undo if name == "undo" else self.on_next
        if cb:
            cb()
