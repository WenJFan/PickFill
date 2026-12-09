"""Read the text in a window image with the OCR engine built into Windows 10/11 (Windows.Media.Ocr).

Nothing leaves the computer. Works with the modular `winrt-*` packages (Python 3.9+) or the older `winsdk` package.
Call recognize() from worker threads only: the WinRT runtime claims the COM apartment of the thread that first imports it,
and UI Automation needs a different one.
"""
import asyncio
import importlib
import threading

_mods = None
_lock = threading.Lock()
_local = threading.local()


def _load():
    global _mods
    with _lock:
        if _mods:
            return _mods
        errors = []
        for base in ("winrt.windows", "winsdk.windows"):
            try:
                m = {k: importlib.import_module("%s.%s" % (base, k)) for k in ("media.ocr", "globalization", "graphics.imaging", "storage.streams")}
                try:  # return types live in these; import them so their wrappers are registered
                    importlib.import_module(base + ".foundation")
                    importlib.import_module(base + ".foundation.collections")
                except Exception:
                    pass
                _mods = m
                return m
            except Exception as e:
                errors.append("%s: %r" % (base, e))
        raise RuntimeError("Windows OCR is not available (%s). Run install.bat again." % "; ".join(errors))


def languages():
    """Language tags Windows can OCR on this computer, e.g. ['en-US', 'zh-Hans-CN']."""
    E = _load()["media.ocr"].OcrEngine
    return [l.language_tag for l in E.available_recognizer_languages]


def _engine(prefs):
    if getattr(_local, "engine", None) is not None and _local.prefs == prefs:
        return _local.engine
    m = _load()
    E, Language = m["media.ocr"].OcrEngine, m["globalization"].Language
    eng = None
    for tag in prefs:
        try:
            if tag == "auto":
                eng = E.try_create_from_user_profile_languages()
            else:
                lang = Language(tag)
                if E.is_language_supported(lang):
                    eng = E.try_create_from_language(lang)
        except Exception:
            eng = None
        if eng is not None:
            break
    if eng is None:
        raise RuntimeError("No OCR language is installed. Settings > Time & language > Language: add English (United States).")
    _local.engine, _local.prefs = eng, prefs
    return eng


def engine_language(prefs=("en-US", "auto")):
    return _engine(tuple(prefs)).recognizer_language.language_tag


async def _recognize(eng, img):
    m = _load()
    imaging, streams = m["graphics.imaging"], m["storage.streams"]
    fmt = getattr(imaging.BitmapPixelFormat, "BGRA8", None) or getattr(imaging.BitmapPixelFormat, "Bgra8")
    data = img.convert("RGBA").tobytes("raw", "BGRA")
    w = streams.DataWriter()
    try:
        w.write_bytes(data)
    except TypeError:
        w.write_bytes(list(data))
    bmp = imaging.SoftwareBitmap.create_copy_from_buffer(w.detach_buffer(), fmt, img.width, img.height)
    return await eng.recognize_async(bmp)


def max_dimension():
    try:
        return int(_load()["media.ocr"].OcrEngine.max_image_dimension) or 4096
    except Exception:
        return 4096


def recognize(img, scale=2.0, prefs=("en-US", "auto")):
    """OCR a PIL image. Returns one list of (word, x, y, w, h) per text line, in the image's own pixels.

    Small UI text reads much better when the image is enlarged first, so `scale` > 1 is normal for 100%-scaled screens."""
    from PIL import Image
    eng = _engine(tuple(prefs))
    limit = max_dimension()
    scale = max(0.5, min(scale, (limit - 1) / max(img.width, img.height)))
    big = img if abs(scale - 1) < 0.01 else img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.LANCZOS)
    result = asyncio.run(_recognize(eng, big))
    out = []
    for line in result.lines:
        ws = []
        for wd in line.words:
            r = wd.bounding_rect
            ws.append((wd.text, r.x / scale, r.y / scale, r.width / scale, r.height / scale))
        if ws:
            out.append(ws)
    return out
