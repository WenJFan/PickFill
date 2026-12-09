"""PickFill self-test for Windows: checks the parts one by one and prints what it finds.

    python pickfill\\selftest.py           (or double-click selftest.bat)

1. libraries, 2. OCR languages, 3. which windows PickFill would read and what values it finds in each
(annotated screenshots go to %TEMP%\\PickFill-selftest), 4. the text field you click into.
Nothing is sent anywhere."""
import os
import queue
import sys
import tempfile
import time
import types
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def section(t):
    print("\n" + "=" * 70 + "\n" + t + "\n" + "=" * 70)


def main():
    section("1. Python and libraries")
    print("Python", sys.version.split()[0], sys.executable)
    ok = True
    for mod in ("PIL", "uiautomation", "pystray"):
        try:
            __import__(mod)
            print("  ok     ", mod)
        except Exception as e:
            ok = False
            print("  MISSING", mod, "->", e)
    import winapi as W
    W.set_dpi_aware()
    pool = ThreadPoolExecutor(max_workers=1)   # OCR in its own thread, as in the app

    section("2. Windows OCR")

    def ocr_info():
        import ocr
        return ocr.languages(), ocr.engine_language()
    try:
        langs, using = pool.submit(ocr_info).result()
        print("  installed OCR languages:", ", ".join(langs))
        print("  PickFill will use:", using)
        if not using.lower().startswith("en"):
            print("  Tip: for English documents add English (United States) in Settings > Time & language > Language & region.")
    except Exception as e:
        ok = False
        print("  OCR NOT AVAILABLE ->", e)

    section("3. Windows PickFill can read (front to back)")
    import app as A
    from detect import build_lines, find_entities
    cfg = A.load_config()
    fake = types.SimpleNamespace(cfg=cfg, q=queue.Queue())
    eng = A.Engine(fake)
    t0 = time.time()
    fg = W.root_of(W.user32.GetForegroundWindow())
    sources = eng.collect(fg, cfg)   # skip this console window
    print("  captured %d windows in %.0f ms" % (len(sources), (time.time() - t0) * 1000))
    out_dir = os.path.join(tempfile.gettempdir(), "PickFill-selftest")
    os.makedirs(out_dir, exist_ok=True)
    import ocr
    from PIL import ImageDraw
    for k, src in enumerate(sources):
        t1 = time.time()
        try:
            raw = pool.submit(ocr.recognize, src.img, eng._scale(src.hwnd), tuple(cfg.get("ocr_languages", ["en-US", "auto"]))).result()
        except Exception as e:
            print("\n  [%d] %s  -- OCR failed: %r" % (k + 1, src.app, e))
            continue
        lines = build_lines(raw)
        ents = find_entities(lines)
        print("\n  [%d] %s  (%dx%d)  %d lines, %d values, %.0f ms" % (k + 1, src.app, src.img.width, src.img.height, len(lines), len(ents),
                                                                     (time.time() - t1) * 1000))
        for e in ents[:25]:
            print("       %-7s %s" % (e.type, e.value))
        if len(ents) > 25:
            print("       … %d more" % (len(ents) - 25))
        img = src.img.convert("RGB")
        d = ImageDraw.Draw(img)
        for L in lines:
            for w in L.words:
                d.rectangle([w[1], w[2], w[1] + w[3], w[2] + w[4]], outline=(120, 170, 255))
        for e in ents:
            x, y, w, h = e.box
            d.rectangle([x - 2, y - 2, x + w + 2, y + h + 2], outline=(245, 165, 36), width=3)
        img.save(os.path.join(out_dir, "%02d.png" % (k + 1)))
        with open(os.path.join(out_dir, "%02d.txt" % (k + 1)), "w", encoding="utf-8") as fh:
            fh.write(src.app + "\n\n" + "\n".join(L.text for L in lines))
    print("\n  annotated screenshots and the text read from each window:", out_dir)

    section("4. The focused text field")
    print("  Click into a text field in another window (a web form, Word, ...) within 6 seconds.")
    for i in range(6, 0, -1):
        print("   ", i, end="\r", flush=True)
        time.sleep(1)
    import uiautomation as auto
    import field as FD
    from detect import Field
    with auto.UIAutomationInitializerInThread(debug=False):
        info = FD.focused()
    f = Field(info["label"], info["desc"])
    print("  app:       ", info["app"])
    print("  control:   ", info["kind"], "| editable:", info["editable"], "| password:", info["password"])
    print("  label:     ", repr(info["label"]), "| description:", repr(info["desc"]))
    print("  value:     ", repr(info["value"][:80]))
    print("  PickFill reads it as:", f.title, "(type %s)" % f.type)
    print("  next-field chaining:", "yes" if FD.chainable(info) else "no")

    section("Done")
    print("Everything needed is here." if ok else "Something is missing: run install.bat again, or send this output to whoever helps you.")
    pool.shutdown()


if __name__ == "__main__":
    main()
