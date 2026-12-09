"""Open the PickFill overview on four made-up windows (no OCR, no real windows needed) to see how it looks and behaves.

    python tests/preview_overlay.py [field label]        e.g.  python tests/preview_overlay.py "Phone"

Click a value or press 1/2/3/Enter: the picked text is printed. Esc closes."""
import os
import sys
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "pickfill"))
sys.path.insert(0, HERE)
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from detect import Field, build_lines, find_entities  # noqa: E402
from overlay import Overlay, Session, Source  # noqa: E402
from test_detect import WINDOWS  # noqa: E402

FONTS = [r"C:\Windows\Fonts\segoeui.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]


def font(size):
    for f in FONTS:
        if os.path.exists(f):
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def fake_window(app, text, width=720, accent=(44, 82, 206)):
    """Draw a plain window with the text, and return (image, OCR-like lines with exact word boxes)."""
    f, ft = font(15), font(13)
    d0 = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    lines, raw = [], []
    for para in text.split("\n"):
        cur = ""
        for w in para.split(" "):
            t = (cur + " " + w).strip()
            if d0.textlength(t, font=f) > width - 48 and cur:
                lines.append(cur)
                cur = w
            else:
                cur = t
        lines.append(cur)
    h = 52 + len(lines) * 26 + 24
    img = Image.new("RGB", (width, h), (255, 255, 255))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, width, 36], fill=(243, 244, 246))
    d.rectangle([14, 11, 28, 25], fill=accent)
    d.text((38, 9), app, fill=(40, 46, 52), font=ft)
    y = 52
    for ln in lines:
        x, ws = 24, []
        for w in ln.split(" "):
            if w:
                wl = d.textlength(w, font=f)
                d.text((x, y), w, fill=(27, 33, 39), font=f)
                ws.append((w, x, y + 2, wl, 17))
                x += wl + d.textlength(" ", font=f)
        raw.append(ws)
        y += 26
    return img, raw


def make_session(label):
    accents = [(44, 82, 206), (200, 60, 60), (90, 60, 170), (40, 140, 90)]
    srcs = []
    for k, (app, text) in enumerate(WINDOWS.items()):
        wide = int(os.environ.get("PICKFILL_WIDTH", "740"))
        img, raw = fake_window(app, text, wide - 40 * (k % 2), accents[k % 4])
        s = Source(k + 1, app, "", img, (0, 0) + img.size, z=1 - k / len(WINDOWS))
        s._raw = raw
        srcs.append(s)
    target = {"app": "Chrome · Vendor Onboarding", "label": label}
    return Session(target, Field(label) if label != "-" else None, srcs)


def main():
    label = sys.argv[1] if len(sys.argv) > 1 else "Email"
    root = tk.Tk()
    root.withdraw()
    shot = os.environ.get("PICKFILL_SHOT")
    picked = []

    def on_pick(text, ent):
        print("PICKED:", text)
        picked.append(text)
        if not shot:
            root.destroy()

    ov = Overlay(root, on_pick, root.destroy, lambda: (setattr(s, "chain", not s.chain), ov.layout()))
    s = make_session(label)
    if os.environ.get("PICKFILL_HISTORY"):     # pretend a few fields were already filled in this run
        s.history = [{"title": "Company name", "text": "Brightline Foods Inc.", "key": 1},
                     {"title": "Contact name", "text": "Dana Reyes", "key": 2},
                     {"title": "Contact email", "text": "dana.reyes@example.com", "key": 3}]
    s.minimized = int(os.environ.get("PICKFILL_MIN", "0"))
    ov.on_back = lambda: print("BACK")
    if os.environ.get("PICKFILL_UNSURE"):
        ov.confident = lambda top: False
    W, H = root.winfo_screenwidth(), root.winfo_screenheight()
    ov.open(s, (0, 0, W, H))
    root.bind_all("<Key>", lambda e: ov.key(e.keycode if sys.platform == "win32" else {"Escape": 0x1B, "Return": 0x0D, "Tab": 0x09,
                                                                                      "space": 0x20, "c": 0x43}.get(e.keysym, ord(e.keysym[0].upper()) if len(e.keysym) == 1 else 0),
                                                 bool(e.state & 1)))
    ov.w.focus_force()

    def arrive(k):  # windows finish "reading" one after another, like the real thing
        src = s.sources[k]
        src.lines = build_lines(src._raw)
        src.ents = find_entities(src.lines)
        for e in src.ents:
            e.win, e.z = src, src.z
        src.status = "done"
        ov.rerank_soon(10)
        if k + 1 < len(s.sources):
            root.after(150, arrive, k + 1)
        elif shot:
            root.after(400, lambda: snap(shot))

    def snap(path):
        from PIL import ImageGrab
        root.update()
        ImageGrab.grab(xdisplay=os.environ.get("DISPLAY")).save(path)
        steps = os.environ.get("PICKFILL_STEPS", "")
        for i, step in enumerate(filter(None, steps.split(","))):
            if step.startswith("key:"):
                ov.key(int(step[4:], 16))
            elif step.startswith("hover:"):
                x, y = map(int, step[6:].split("x"))
                ov._motion(type("E", (), {"x": x, "y": y})())
            root.update()
            ImageGrab.grab(xdisplay=os.environ.get("DISPLAY")).save(path.replace(".png", "-%d.png" % (i + 1)))
        print("picked:", picked)
        root.destroy()

    root.after(300, arrive, 0)
    root.mainloop()


if __name__ == "__main__":
    main()
