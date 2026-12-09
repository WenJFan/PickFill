"""PickFill for Windows.

Click into a text field anywhere (a web form, Word, Outlook, a desktop app) and press Alt+P.
PickFill shows all your other windows side by side, as they really look, with every value it can read in them marked:
emails, phone numbers, websites, amounts, dates, invoice and order numbers, ZIP codes, addresses, names, companies.
Values that fit the field glow, the three best are numbered. Click one (or press 1/2/3, or Enter for the best) and it is
typed into the field. With "next empty field" on, PickFill then tabs to the next empty field and opens again.
Nothing is stored and nothing leaves the computer: windows are read with Windows' own OCR, only while the overview is open.
"""
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import winapi as W  # noqa: E402
from detect import TYPE_LABEL, Field, build_lines, find_entities  # noqa: E402
from overlay import ActionBar, Overlay, Session, Source, Toast  # noqa: E402

DATA_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "PickFill")
CONFIG = os.path.join(DATA_DIR, "config.json")
LOG = os.path.join(DATA_DIR, "pickfill.log")
PERSONAL = os.path.join(DATA_DIR, "personal_weights.json")
DEFAULTS = {
    "hotkey": "Alt+P",
    "chain": True,                       # after filling a form field, move the cursor to the next empty one
    "chain_open": False,                 # ...and open the overview there at once (off: check the form, then press the hotkey)
    "ranker": "ml",                      # "ml": learned model (ranker_model.json); "rules": the hand-written rules
    "learn_from_picks": True,            # when you pick something other than number 1, adjust your personal weights
    "llm": "auto",                       # "auto": use a local model through Ollama when it is running; "off": never
    "llm_model": "llama3.1",             # any model you have in Ollama, e.g. "gemma4:12b"
    "ollama_url": "http://localhost:11434",
    "llm_timeout": 6.0,                  # seconds; asked in the background, so the overview never waits; later answers are dropped
    "llm_rerank": False,                 # when unsure, ask the local model to choose (off: in tests it broke as many as it fixed)
    "max_windows": 8,                    # how many windows (front to back) to read
    "ocr_languages": ["en-US", "auto"],  # first one installed wins; "auto" = your Windows display language
    "ocr_scale": "auto",                 # enlarge window images before OCR; "auto" = 2.5x at 100% display scaling
    "skip_apps": ["1password.exe", "keepass.exe", "keepassxc.exe", "bitwarden.exe", "dashlane.exe", "lastpass.exe",
                  "enpass.exe", "nordpass.exe", "proton pass.exe", "roboform.exe"],
    "type_limit": 300,                   # longer values are pasted (clipboard restored afterwards) instead of typed
}
SKIP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow",
                "XamlExplorerHostIslandWindow", "TopLevelWindowForOverflowXamlIsland", "ApplicationManager_ImmersiveShellWindow",
                "Internet Explorer_Hidden", "MSCTFIME UI", "tooltips_class32", "TaskListThumbnailWnd", "NotifyIconOverflowWindow",
                "ForegroundStaging", "MultitaskingViewFrame", "TaskManagerWindow"}

DEBUG = False


def log(*a):
    line = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
    if DEBUG:
        print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def load_config():
    os.makedirs(DATA_DIR, exist_ok=True)
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        save_config(cfg)
    except Exception as e:
        log("config unreadable, using defaults:", repr(e))
    return cfg


def save_config(cfg):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception as e:
        log("config not saved:", repr(e))


VK_NAMES = {"SPACE": 0x20, "ENTER": 0x0D, "TAB": 0x09, "INSERT": 0x2D, "HOME": 0x24, "END": 0x23, "`": 0xC0, ";": 0xBA,
            "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF}


def parse_hotkey(s):
    """'Alt+P' -> ({'alt'}, 0x50). Supports Ctrl, Alt, Shift, Win, letters, digits, F1-F24 and a few named keys."""
    parts = [p.strip() for p in (s or "Alt+P").replace("-", "+").split("+") if p.strip()]
    mods, vk = set(), 0x50
    for p in parts[:-1]:
        q = p.lower()
        mods.add({"control": "ctrl", "option": "alt", "windows": "win", "cmd": "win"}.get(q, q))
    k = parts[-1].upper() if parts else "P"
    if len(k) == 1 and (k.isalpha() or k.isdigit()):
        vk = ord(k)
    elif k.startswith("F") and k[1:].isdigit():
        vk = 0x6F + int(k[1:])
    else:
        vk = VK_NAMES.get(k, 0x50)
    return frozenset(mods), vk


def _same_image(a, b):
    """True when a window looks exactly as it did last time, so its text can be reused without reading it again."""
    if a.size != b.size:
        return False
    from PIL import ImageChops
    return ImageChops.difference(a.convert("RGB"), b.convert("RGB")).getbbox() is None


# ======================================================================= worker: UI Automation, capture, typing
class Engine(threading.Thread):
    def __init__(self, app):
        super().__init__(name="pickfill-engine", daemon=True)
        self.app, self.cmds = app, queue.Queue()
        self.read_cache = {}             # hwnd -> (image, lines, entities): windows that haven't changed aren't read again
        # OCR runs in its own threads: WinRT needs a different COM apartment from UI Automation.
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="pickfill-ocr")

    def post(self, *m):
        self.app.q.put(m)

    def run(self):
        import uiautomation as auto
        with auto.UIAutomationInitializerInThread(debug=False):
            while True:
                cmd = self.cmds.get()
                if cmd[0] == "quit":
                    break
                try:
                    getattr(self, "do_" + cmd[0])(*cmd[1:])
                except Exception as e:
                    log("engine error in", cmd[0], repr(e))
                    self.post("toast", "PickFill hit an error: %s" % e)
                    self.post("idle")
        self.pool.shutdown(wait=False)

    # ---------------- open the overview
    def do_open(self):
        import field as FD
        cfg, t0 = self.app.cfg, time.time()
        info = FD.focused()
        if info["password"]:
            self.post("toast", "PickFill doesn't fill password fields.")
            self.post("idle")
            return
        target = info if info["editable"] else None
        fld = Field(info["label"], info["desc"]) if target else None
        sources = self.collect(info["top"] if target else None, cfg)
        log("open: field=%r type=%s app=%s | %d windows captured in %.0f ms" % (
            info["label"], fld.type if fld else "-", info["app"], len(sources), (time.time() - t0) * 1000))
        session = Session(target, fld, sources, chain=bool(cfg.get("chain", True)))
        session.minimized = getattr(self, "minimized", 0)
        fh = self.app.form_history                 # filled earlier in this form: show it, and let Backspace go back to it
        if target and fh and fh["top"] == info["top"] and time.time() - fh["t"] < 900:
            session.history = [h for h in fh["items"] if h["key"] != info["key"]]
            fh["items"] = session.history
        mon = W.monitor_rect(info["hwnd"] or W.user32.GetForegroundWindow())
        self.post("open", session, mon)
        if target and not (info["label"] or info["desc"]) and info["rect"]:
            self.pool.submit(self.label_job, session, info["top"], info["rect"])
        elif target:
            self.ask_type(session, info["label"], info["desc"])
        for src in sources:
            hit = self.read_cache.get(src.hwnd)
            if hit is not None and _same_image(hit[0], src.img):
                lines, ents = hit[1], hit[2]
                for e in ents:
                    e.win, e.z, e.num = src, src.z, 0
                self.post("ocr", session, src, lines, ents, "")
            else:
                self.pool.submit(self.ocr_job, session, src)

    def collect(self, exclude_top, cfg):
        own, skip = os.getpid(), {x.lower() for x in cfg.get("skip_apps", [])}
        out = []
        self.minimized = 0
        for h in W.top_windows():
            if len(out) >= int(cfg.get("max_windows", 8)):
                break
            if h == exclude_top:
                continue
            try:
                wi = W.window_info(h)
            except Exception:
                continue
            l, t, r, b = wi["rect"]
            ex = wi["exstyle"]
            if "pickfill debug" in wi["title"].lower():     # PickFill's own log window: never a source
                continue
            if (wi["minimized"] and wi["visible"] and not wi["cloaked"] and wi["pid"] != own and wi["cls"] not in SKIP_CLASSES
                    and wi["title"].strip() and not (wi["owner"] and not ex & W.WS_EX_APPWINDOW)
                    and not (ex & W.WS_EX_TOOLWINDOW and not ex & W.WS_EX_APPWINDOW) and wi["exe"] not in skip):
                self.minimized += 1          # Windows doesn't draw minimized windows, so there is nothing to read
                continue
            if (not wi["visible"] or wi["minimized"] or wi["cloaked"] or wi["pid"] == own or wi["cls"] in SKIP_CLASSES
                    or not wi["title"].strip() or r - l < 160 or b - t < 100 or l <= -30000
                    or (wi["owner"] and not ex & W.WS_EX_APPWINDOW) or (ex & W.WS_EX_TOOLWINDOW and not ex & W.WS_EX_APPWINDOW)
                    or wi["exe"] in skip or W.capture_protected(h)):
                continue
            img = W.capture(h)
            if img is None:
                log("  skipped (no image):", wi["exe"], wi["title"][:60])
                continue
            import field as FD
            out.append(Source(h, FD.app_name(wi["exe"], wi["title"]), wi["title"], img, wi["rect"]))
        n = len(out)
        for k, s in enumerate(out):
            s.z = 1 - k / max(1, n)
        return out

    def _scale(self, hwnd):
        v = self.app.cfg.get("ocr_scale", "auto")
        if isinstance(v, (int, float)):
            return float(v)
        return max(1.5, min(2.5, 240.0 / W.dpi_of(hwnd)))   # bigger text reads better (2.5x at 100% scaling)

    def ocr_job(self, session, src):
        import ocr
        t0 = time.time()
        try:
            raw = ocr.recognize(src.img, self._scale(src.hwnd), tuple(self.app.cfg.get("ocr_languages", ["en-US", "auto"])))
            lines = build_lines(raw)
            ents = find_entities(lines)
            for e in ents:
                e.win, e.z = src, src.z
            if len(self.read_cache) > 24:
                self.read_cache.clear()
            self.read_cache[src.hwnd] = (src.img, lines, ents)
            log("  ocr %-28s %3d lines %3d values %5.0f ms" % (src.app[:28], len(lines), len(ents), (time.time() - t0) * 1000))
            self.post("ocr", session, src, lines, ents, "")
        except Exception as e:
            log("  ocr failed for", src.app, repr(e))
            self.post("ocr", session, src, [], [], str(e))

    def ask_type(self, session, label, desc):
        """Ask the local language model (if any) what this field wants; the answer arrives as ("llmtype", ...)."""
        llm = self.app.llm
        if llm is None or not (label or desc):
            return
        def job():
            t = llm.field_type(label or desc)
            log("  local model says %r wants %s (%.0f ms)" % (label or desc, t, llm.last_ms))
            if t:
                self.post("llmtype", session, label, desc, t)
        self.pool.submit(job)

    def ask_choice(self, session, field, cands):
        llm = self.app.llm
        def job():
            i = llm.choose(field.label or field.desc, field.type, [(e.value, e.before, e.after) for e in cands])
            log("  local model chose %s for %r (%.0f ms)" % (cands[i].value if i is not None else None, field.label, llm.last_ms))
            if i is not None:
                self.post("llmpick", session, field.label, cands[i].value)
        self.pool.submit(job)

    def label_job(self, session, top, rect):
        """The field has no accessible name: read the words just left of it and just above it in its own window."""
        import ocr
        img = W.capture(top)
        if img is None:
            return
        fl, ft, _, _ = W.frame_rect(top)
        l, t, r, b = rect
        box = (max(0, l - fl - 420), max(0, t - ft - 70), max(1, r - fl), max(1, b - ft))
        if box[2] <= box[0] + 4 or box[3] <= box[1] + 4:
            return
        crop = img.crop(box)
        raw = ocr.recognize(crop, self._scale(top), tuple(self.app.cfg.get("ocr_languages", ["en-US", "auto"])))
        fx0, fy0, fy1 = l - fl - box[0], t - ft - box[1], b - ft - box[1]
        left = [w[0] for ln in raw for w in ln if w[1] + w[3] <= fx0 + 4 and w[2] < fy1 and w[2] + w[4] > fy0]
        above = [w[0] for ln in raw for w in ln if w[2] + w[4] <= fy0 + 4 and w[1] < fx0 + (r - l)]
        label = " ".join(left[-6:]) or " ".join(above[-6:])
        log("  label from screen:", repr(label))
        if label:
            self.post("label", session, label)

    # ---------------- fill
    def do_fill(self, text, session):
        import field as FD
        target = session.target
        W.wait_modifiers_up()
        time.sleep(0.04)
        if target.get("value") and not target.get("multi"):
            W.ctrl_a()  # replace what's in a single-line field
            time.sleep(0.02)
        self.insert(text)
        log("filled %r into %r" % (text[:60], target.get("label")))
        undo = None
        if FD.chainable(target):                 # single-line form field: it can be put back the way it was
            time.sleep(0.05)
            now = FD.focused()
            rect = now["rect"] if now["key"] == target["key"] and now["rect"] else target["rect"]
            if rect:
                undo = {"key": target["key"], "old": target.get("value", ""), "rect": rect, "top": target["top"]}
        log("  undo: %s" % ("ready" if undo else "not offered (single-line form field: %s)" % FD.chainable(target)))
        if not (session.chain and FD.chainable(target)):
            self.post("filled", text, None, undo)
            return
        cur = target
        for _ in range(5):
            time.sleep(0.06)
            W.tap(W.VK_TAB)
            time.sleep(0.2)
            nxt = FD.focused()
            if nxt["top"] != target["top"] or nxt["key"] == cur["key"] or nxt["password"]:
                break
            if nxt["kind"] == "ButtonControl":
                break
            cur = nxt
            if nxt["editable"] and not nxt["value"]:
                self.post("filled", text, nxt, undo)
                return
        self.post("filled", text, None, undo)

    def _find(self, key, top, steps=6):
        """Shift+Tab back through the form until the control with this key has the focus. Returns its info or None."""
        import field as FD
        f = FD.focused()
        for _ in range(steps):
            if f["key"] == key:
                return f
            if f["top"] != top:
                return None
            W.tap(W.VK_TAB, shift=True)
            time.sleep(0.2)
            f = FD.focused()
        return f if f["key"] == key else None

    def do_undo(self, session, u):
        """Put the field back the way it was before PickFill filled it, and open the overview there to pick again."""
        import field as FD
        W.wait_modifiers_up()
        f = self._find(u["key"], u["top"])
        if f is None:
            self.post("toast", "Couldn't find that field again. Click it and press %s." % self.app.cfg.get("hotkey", "Alt+P"))
            self.post("idle")
            return
        W.ctrl_a()
        time.sleep(0.03)
        if u["old"]:
            self.insert(u["old"])
        else:
            W.tap(0x2E)                          # Delete
        time.sleep(0.1)
        session.history[:] = [h for h in session.history if h["key"] != u["key"]]
        log("undid fill of %r" % f["label"])
        self.post("refocus", session, FD.focused())

    def do_back(self, session):
        import field as FD
        last = session.history[-1]
        W.wait_modifiers_up()
        start = session.target
        for _ in range(6):
            W.tap(W.VK_TAB, shift=True)
            time.sleep(0.2)
            f = FD.focused()
            if f["top"] != start["top"]:
                break
            if f["key"] == last["key"] and f["editable"]:
                session.history.pop()
                log("back to %r" % f["label"])
                self.post("refocus", session, f)
                return
        self.post("toast", "Couldn't go back. Click the field and press %s." % self.app.cfg.get("hotkey", "Alt+P"))
        self.post("idle")

    def insert(self, text):
        if len(text) <= int(self.app.cfg.get("type_limit", 300)) and "\n" not in text:
            W.type_text(text)
            return
        old, _ = W.read_clipboard()
        if W.write_clipboard(text):
            W.ctrl_v()
            time.sleep(0.4)
            if old is not None:
                W.write_clipboard(old)


# ======================================================================= the app (UI thread)
class App:
    def __init__(self):
        W.set_dpi_aware()
        self.cfg = load_config()
        self.mods, self.vk = parse_hotkey(self.cfg.get("hotkey"))
        self.root = tk.Tk()
        self.root.withdraw()
        self.q = queue.Queue()
        self.session, self.mon = None, None
        self.form_history = None       # dict(top, items, t): fields filled in the current form, across hotkey presses
        self.busy = False
        self.beat = time.time()
        self.swallow_up = set()
        self.overlay = Overlay(self.root, self.pick, self.close, self.toggle_chain, on_show=self._show_win, on_hide=None)
        W.make_noactivate(self.overlay.hwnd)
        self.model = None
        self.llm = None
        self.asked = set()
        self.setup_ranker()
        self.setup_llm()
        self.overlay.on_ranked = self.on_ranked
        self.overlay.on_back = self.back
        self.toast = Toast(self.root, W.make_noactivate, W.raise_noactivate)
        self.bar = ActionBar(self.root, W.make_noactivate, W.raise_noactivate)
        self.bar.on_undo, self.bar.on_next = self.undo_fill, self.next_field
        self.bar.log = log
        self.last_fill = None
        self.engine = Engine(self)
        self.hook = W.KeyboardHook(self.on_key)
        self.tray = None

    @staticmethod
    def _show_win(hwnd):
        W.raise_noactivate(hwnd)

    # ---------------- keyboard (hook thread: decide fast)
    def on_key(self, vk, down, alt):
        if vk in W.MODIFIERS:
            return False
        if not down:
            if vk in self.swallow_up:
                self.swallow_up.discard(vk)
                return True
            return False
        alive = time.time() - self.beat < 2.0   # never hold the keyboard if the UI thread is stuck
        ctrl = W.key_down(W.VK_CONTROL)
        shift = W.key_down(W.VK_SHIFT)
        win = W.key_down(W.VK_LWIN) or W.key_down(W.VK_RWIN)
        held = {m for m, on in (("alt", alt), ("ctrl", ctrl), ("shift", shift), ("win", win)) if on}
        if vk == self.vk and held == set(self.mods) and alive:
            self.swallow_up.add(vk)
            if alt:
                W.mask_key()
            self.q.put(("hotkey",))
            return True
        if self.bar.visible and not self.overlay.visible and alive:
            if vk == 0x5A and held == {"ctrl"}:          # Ctrl+Z
                self.swallow_up.add(vk)
                self.q.put(("bar", "undo"))
                return True
            self.q.put(("bar", "hide", hex(vk)))
        if self.overlay.visible and alive:
            self.swallow_up.add(vk)
            if alt:
                W.mask_key()
            self.q.put(("key", vk, shift))
            return True
        return False

    # ---------------- UI-thread message pump
    def pump(self):
        self.beat = time.time()
        try:
            for _ in range(50):
                self.handle(self.q.get_nowait())
        except queue.Empty:
            pass
        except Exception as e:
            log("handler error", repr(e))
        self.root.after(15, self.pump)

    def handle(self, m):
        kind = m[0]
        if kind == "hotkey":
            self.bar.hide("hotkey")
            if self.overlay.visible:
                self.close()
            elif not self.busy:
                self.busy = True
                self.engine.cmds.put(("open",))
        elif kind == "key":
            if self.overlay.visible:
                self.overlay.key(m[1], m[2])
        elif kind == "open":
            self.session, self.mon = m[1], m[2]
            self.overlay.boost = None
            self.asked = set()
            self.overlay.open(self.session, self.mon)
        elif kind == "llmtype":
            session, label, desc, t = m[1:]
            f = session.field
            if session is self.session and f is not None and f.label == label and t not in ("text", f.type):
                session.field = Field(label, desc, kind=t)
                log("  field type %s -> %s (local model)" % (f.type, t))
                if self.overlay.visible:
                    self.overlay.rerank_soon()
        elif kind == "llmpick":
            session, label, value = m[1:]
            if session is self.session and session.field is not None and session.field.label == label:
                self.overlay.boost = (label, value)
                if self.overlay.visible:
                    self.overlay.rerank_soon()
        elif kind == "ocr":
            session, src, lines, ents, err = m[1:]
            src.lines, src.ents = lines, ents
            src.status, src.error = ("error", err) if err else ("done", "")
            if session is self.session and self.overlay.visible:
                self.overlay.rerank_soon()
            if DEBUG:
                log("  text read from %s:" % src.app)
                for L in lines[:60]:
                    log("     | " + L.text)
                if all(x.status != "reading" for x in session.sources):
                    self.log_ranking(session)
        elif kind == "label":
            session, label = m[1:]
            if session is self.session and session.field is not None and not session.field.label:
                session.field = Field(label)
                self.engine.ask_type(session, label, "")
                if DEBUG:
                    self.log_ranking(session)
                if self.overlay.visible:
                    self.overlay.rerank_soon()
        elif kind == "filled":
            text, nxt, undo = m[1:]
            if nxt is not None and self.session is not None and self.cfg.get("chain_open", False):
                self.open_field(nxt)
            elif undo is not None and self.session is not None:     # Undo / Next buttons next to the field
                log("filled: showing buttons next to %r (next field: %s)" % (undo["rect"], "yes" if nxt is not None else "no"))
                self.busy = False
                self.last_fill = (self.session, undo)
                self.bar.show(undo["rect"], self.mon or W.monitor_rect(W.user32.GetForegroundWindow()), nxt is not None)
                self._watch_bar(undo["top"])
                if DEBUG:
                    self.root.after(400, self._probe_bar)
            elif nxt is not None:
                self.busy = False
                nf = Field(nxt["label"], nxt["desc"])
                nxt_name = nf.label or TYPE_LABEL[nf.type]
                self.toast.show("Filled  %s" % (text if len(text) < 48 else text[:46] + "…"), self.mon or (0, 0, 1280, 800), 3500,
                                hint="Next: %s — press %s" % (nxt_name[:30], self.cfg.get("hotkey", "Alt+P")))
            else:
                self.busy = False
                self.toast.show("Filled  %s" % (text if len(text) < 60 else text[:58] + "…"), self.mon or (0, 0, 1280, 800), 1200)
        elif kind == "bar":
            if m[1] == "undo":
                self.undo_fill()
            else:
                self.bar.hide("key pressed (vk %s)" % (m[2] if len(m) > 2 else "?"))
        elif kind == "refocus":
            session, f = m[1:]
            if session is self.session:
                self.open_field(f)
        elif kind == "toast":
            self.toast.show(m[1], self.mon or W.monitor_rect(W.user32.GetForegroundWindow()))
        elif kind == "idle":
            self.busy = False
        elif kind == "tray":
            self.on_tray(m[1])

    def open_field(self, nxt):
        """Open the overview again for another field of the same form (the next empty one, or the previous one)."""
        self.session.target, self.session.field = nxt, Field(nxt["label"], nxt["desc"])
        cached = self.llm.cache.get(nxt["label"] or nxt["desc"]) if self.llm else None
        if cached and cached not in ("text", self.session.field.type):
            self.session.field = Field(nxt["label"], nxt["desc"], kind=cached)
        self.overlay.open(self.session, self.mon)
        if not cached:
            self.engine.ask_type(self.session, nxt["label"], nxt["desc"])
        if DEBUG:
            self.log_ranking(self.session)
        if not (nxt["label"] or nxt["desc"]) and nxt["rect"]:
            self.engine.pool.submit(self.engine.label_job, self.session, nxt["top"], nxt["rect"])

    def setup_ranker(self):
        """Use the learned ranking model when it is there and wanted, else the rules."""
        import detect
        import rankml
        self.model = None
        if self.cfg.get("ranker", "ml") == "ml":
            self.model = rankml.Model.load(personal_path=PERSONAL if self.cfg.get("learn_from_picks", True) else None)
        if self.model is not None and self.model.centroids and rankml.EMB is None:
            import embed
            rankml.EMB = embed.Embedder.load()      # word meanings for the model's embedding features (pure Python)
            log("embedding model: %s" % ("loaded" if rankml.EMB else "missing (models/potion-base-8M), features off"))
        if self.model is not None:
            m = self.model
            self.overlay.ranker = lambda ents, f: rankml.rank(ents, f, m)
            self.overlay.confident = rankml.confident
            log("ranking: learned model (%d weights, %d personal)" % (len(m.w), len(m.personal)))
        else:
            self.overlay.ranker, self.overlay.confident = detect.rank, None
            log("ranking: rules")

    def setup_llm(self):
        self.llm = None
        if self.cfg.get("llm", "auto") == "off":
            return
        from llm import Ollama
        self.llm = Ollama(self.cfg.get("ollama_url", "http://localhost:11434"), self.cfg.get("llm_model", "llama3.1"),
                          float(self.cfg.get("llm_timeout", 6.0)), log)
        self.llm.warm_up()

    def on_ranked(self, best3, sure):
        """The overlay just ranked: if it is unsure, ask the local model to choose (once per field and set of values)."""
        s = self.session
        if sure or s is None or s.field is None or self.llm is None or not self.cfg.get("llm_rerank", True):
            return
        if any(src.status == "reading" for src in s.sources) or self.llm.ok is False:
            return
        seen, cands = set(), []
        for e in sorted(s.ents, key=lambda e: -e.sc):
            k = e.value.lower()
            if k not in seen:
                seen.add(k)
                cands.append(e)
            if len(cands) == 5:
                break
        key = (s.field.label, tuple(e.value for e in cands))
        if len(cands) < 2 or key in self.asked:
            return
        self.asked.add(key)
        self.engine.ask_choice(s, s.field, cands)

    def log_ranking(self, session):
        f = session.field
        top = self.overlay.ranker(session.ents, f)
        log("ranking for %s (%s):" % (f.title if f else "copy mode", "model" if self.model else "rules"))
        for e in sorted(session.ents, key=lambda e: -e.sc)[:8]:
            log("   %s %-28s sc=%6.2f p=%.2f ctx=%.2f%s%s  from %s  | before=%r" % (
                e.num or "-", e.value[:28], e.sc, getattr(e, "prob", 0.0), e.ctx, " OLD" if e.stale else "",
                " OTHER" if e.other else "", e.win.app, e.before[-50:]))
        return top

    # ---------------- overlay callbacks
    def pick(self, text, ent):
        s = self.session
        if ent is not None and self.model is not None and self.cfg.get("learn_from_picks", True) and s and s.field is not None:
            import rankml
            if self.overlay.best3 and ent is not self.overlay.best3[0]:
                rankml.learn_from_pick(self.model, self.overlay.best3, ent, PERSONAL)
                log("learned from pick: chose %r over %r" % (ent.value[:30], self.overlay.best3[0].value[:30]))
        self.overlay.hide()
        if s is None or not text:
            self.busy = False
            return
        if s.target is not None:
            if s.field is not None:
                f = s.field
                kind = {"given": "First name", "family": "Last name"}.get(f.sub) or TYPE_LABEL[f.type]
                s.history[:] = [h for h in s.history if h["key"] != s.target.get("key")]
                s.history.append({"title": f.label or kind, "text": text, "key": s.target.get("key")})
                self.form_history = {"top": s.target.get("top"), "items": s.history, "t": time.time()}
            self.engine.cmds.put(("fill", text, s))
        else:
            self.busy = False
            W.write_clipboard(text)
            self.toast.show("Copied  %s" % (text if len(text) < 60 else text[:58] + "…"), self.mon)

    def close(self):
        self.overlay.hide()
        self.busy = False

    def undo_fill(self):
        """The red button (or Ctrl+Z right after a fill): put the field back and pick again."""
        self.bar.hide("undo")
        if self.busy or not self.last_fill:
            return
        session, undo = self.last_fill
        self.last_fill = None
        self.busy = True
        self.engine.cmds.put(("undo", session, undo))

    def next_field(self):
        """The green button: the same as pressing the hotkey in the field the cursor moved to."""
        self.bar.hide("next")
        if not self.busy and not self.overlay.visible:
            self.busy = True
            self.engine.cmds.put(("open",))

    def _probe_bar(self):
        """Diagnostics: is the button window really on screen where it should be?"""
        b = self.bar
        if not b.visible:
            return
        try:
            import ctypes
            from ctypes import wintypes as wt
            from PIL import ImageChops, ImageGrab, ImageStat
            x, y, w, h = b.pos
            u32 = W.user32
            u32.WindowFromPoint.argtypes = [wt.POINT]
            u32.WindowFromPoint.restype = wt.HWND
            at = W.root_of(u32.WindowFromPoint(wt.POINT(x + w // 2, y + h // 2)) or 0)
            r = wt.RECT()
            u32.GetWindowRect(b.hwnd, ctypes.byref(r))
            shot = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).convert("RGB")
            diff = sum(ImageStat.Stat(ImageChops.difference(shot, b.last_img.convert("RGB"))).mean) / 3
            log("buttons check: window at that spot %s (buttons %s), button window rect %s, visible %s, exstyle %#x, "
                "screen vs drawn: mean difference %.1f%s" % (
                    at, b.hwnd, (r.left, r.top, r.right, r.bottom), bool(u32.IsWindowVisible(b.hwnd)),
                    u32.GetWindowLongPtrW(b.hwnd, -20) & 0xFFFFFFFF, diff, " (on screen)" if diff < 12 else " (NOT what is on screen)"))
        except Exception as e:
            log("buttons check failed:", repr(e))

    def _watch_bar(self, top):
        """Hide the buttons once the user is somewhere else."""
        def check():
            if not self.bar.visible:
                return
            fg = W.root_of(W.user32.GetForegroundWindow())
            if fg != top:
                self.bar.hide("another window came to the front (%s, form was %s)" % (fg, top))
                return
            self.root.after(300, check)
        self.root.after(300, check)

    def back(self):
        """Backspace in the overview: return to the field filled last and pick for it again."""
        s = self.session
        if s is None or not s.history or s.target is None:
            return
        self.overlay.hide()
        self.engine.cmds.put(("back", s))

    def toggle_chain(self):
        self.cfg["chain"] = not self.cfg.get("chain", True)
        save_config(self.cfg)
        if self.session:
            self.session.chain = self.cfg["chain"]
        if self.overlay.visible:
            self.overlay.layout()
        if self.tray:
            self.tray.update_menu()

    # ---------------- tray
    def on_tray(self, action):
        if action == "chain":
            self.toggle_chain()
        elif action == "settings":
            os.startfile(CONFIG)
        elif action == "reload":
            self.cfg = load_config()
            self.mods, self.vk = parse_hotkey(self.cfg.get("hotkey"))
            self.setup_ranker()
            self.setup_llm()
        elif action == "forget":
            try:
                os.remove(PERSONAL)
            except OSError:
                pass
            self.setup_ranker()
        elif action == "log":
            if not os.path.exists(LOG):
                open(LOG, "a").close()
            os.startfile(LOG)
        elif action == "startup":
            toggle_startup()
        elif action == "quit":
            self.quit()
            return
        if self.tray:
            self.tray.update_menu()

    def quit(self):
        self.hook.stop()
        self.engine.cmds.put(("quit",))
        if self.tray:
            self.tray.stop()
        self.root.after(50, self.root.destroy)

    def run(self):
        self.engine.start()
        self.hook.start()
        try:
            self.tray = make_tray(self)
        except Exception as e:
            log("tray failed", repr(e))
        self.root.after(15, self.pump)
        log("started. hotkey:", self.cfg.get("hotkey"), "| settings:", CONFIG)
        self.root.mainloop()


# ======================================================================= start with Windows
def _startup_path():
    return os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup", "PickFill.vbs")


def startup_enabled():
    return os.path.exists(_startup_path())


def toggle_startup():
    p = _startup_path()
    if os.path.exists(p):
        os.remove(p)
        return
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(pyw):
        exe = pyw
    with open(p, "w", encoding="utf-16") as f:
        f.write('CreateObject("WScript.Shell").Run """%s"" ""%s""", 0\n' % (exe, os.path.abspath(__file__)))


# ======================================================================= tray icon
def make_icon_image(size=64):
    from PIL import Image, ImageDraw
    s = size * 4
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * .22), fill=(31, 39, 48, 255))
    # two little windows with a highlighted value, and a field below
    d.rounded_rectangle([s * .14, s * .14, s * .56, s * .5], radius=int(s * .04), fill=(233, 237, 241, 255))
    d.rounded_rectangle([s * .44, s * .24, s * .86, s * .6], radius=int(s * .04), fill=(233, 237, 241, 255), outline=(31, 39, 48, 255), width=int(s * .02))
    d.rounded_rectangle([s * .52, s * .36, s * .78, s * .46], radius=int(s * .02), fill=(245, 178, 61, 255))
    d.rounded_rectangle([s * .14, s * .68, s * .86, s * .86], radius=int(s * .04), fill=(245, 178, 61, 255))
    return im.resize((size, size), Image.LANCZOS)


def make_tray(app):
    import pystray
    from pystray import Menu, MenuItem as Item
    post = lambda a: (lambda icon, item: app.q.put(("tray", a)))
    hk = app.cfg.get("hotkey", "Alt+P")
    menu = Menu(
        Item("PickFill: click a field, press %s" % hk, None, enabled=False),
        Item("Then go to the next empty field", post("chain"), checked=lambda i: bool(app.cfg.get("chain", True))),
        Menu.SEPARATOR,
        Item("Settings file…", post("settings")),
        Item("Reload settings", post("reload")),
        Item("Log file…", post("log")),
        Item("Forget what PickFill learned from my picks", post("forget")),
        Item("Start with Windows", post("startup"), checked=lambda i: startup_enabled()),
        Menu.SEPARATOR,
        Item("Quit", post("quit")),
    )
    icon = pystray.Icon("PickFill", make_icon_image(), "PickFill: click a text field, press %s" % hk, menu)
    icon.run_detached()
    return icon


def main():
    global DEBUG
    DEBUG = "--debug" in sys.argv
    os.makedirs(DATA_DIR, exist_ok=True)
    if W.single_instance() is None:
        W.message_box("PickFill is already running. Look for its icon in the system tray.")
        return
    if DEBUG:
        print("PickFill debug mode. Log:", LOG)
    App().run()


if __name__ == "__main__":
    main()
