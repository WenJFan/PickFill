"""The focused text field, read through UI Automation: is it editable, what is it called, where is it, what's in it.
Call these from one thread that has entered `uiautomation.UIAutomationInitializerInThread`."""
import re

import uiautomation as auto

from winapi import foreground, root_of

FRIENDLY = {"chrome.exe": "Chrome", "msedge.exe": "Edge", "firefox.exe": "Firefox", "brave.exe": "Brave", "winword.exe": "Word",
            "excel.exe": "Excel", "outlook.exe": "Outlook", "olk.exe": "Outlook", "powerpnt.exe": "PowerPoint", "onenote.exe": "OneNote",
            "teams.exe": "Teams", "ms-teams.exe": "Teams", "slack.exe": "Slack", "discord.exe": "Discord", "wechat.exe": "WeChat",
            "weixin.exe": "WeChat", "qq.exe": "QQ", "notepad.exe": "Notepad", "code.exe": "VS Code", "notion.exe": "Notion",
            "obsidian.exe": "Obsidian", "acrobat.exe": "Acrobat", "acrord32.exe": "Acrobat", "explorer.exe": "File Explorer",
            "telegram.exe": "Telegram", "whatsapp.exe": "WhatsApp", "feishu.exe": "Feishu", "lark.exe": "Lark", "dingtalk.exe": "DingTalk",
            "wps.exe": "WPS", "et.exe": "WPS Sheets", "sumatrapdf.exe": "SumatraPDF", "foxitpdfreader.exe": "Foxit", "applicationframehost.exe": ""}
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "arc.exe", "vivaldi.exe"}
BROWSER_SUFFIX = re.compile(r"\s+[-–—]\s+(Google Chrome|Microsoft.{0,2}Edge|Mozilla Firefox|Brave|Opera|Vivaldi)$", re.I)
# Documents without a value pattern are editable only in these editors (web pages are read-only documents).
EDITORS = {"winword.exe", "wps.exe", "notepad.exe", "onenote.exe", "outlook.exe", "olk.exe", "wordpad.exe", "write.exe"}


def app_name(exe, title):
    e = (exe or "").lower()
    t = BROWSER_SUFFIX.sub("", title or "").strip()
    if e in BROWSERS:
        return "%s · %s" % (FRIENDLY.get(e, "Browser"), t[:40]) if t else FRIENDLY.get(e, "Browser")
    name = FRIENDLY.get(e, e[:-4].capitalize() if e.endswith(".exe") else e)
    return name or (t.split(" - ")[-1][:30] if t else "App")


def _pattern(c, name):
    try:
        return c.GetPattern(getattr(auto.PatternId, name))
    except Exception:
        return None


def _get(c, name):
    try:
        return str(getattr(c, name, "") or "")
    except Exception:
        return ""


def is_editable(c, exe=""):
    try:
        ct = c.ControlTypeName
        if ct not in ("EditControl", "DocumentControl", "ComboBoxControl"):
            return False
        vp = _pattern(c, "ValuePattern")
        if vp is not None:
            return not vp.IsReadOnly
        if ct == "EditControl":
            return True
        return ct == "DocumentControl" and exe in EDITORS and _pattern(c, "TextPattern") is not None
    except Exception:
        return False


def focused():
    """Describe the focused control. Returns a dict; dict['editable'] says whether PickFill can fill it."""
    hwnd, pid, exe, title = foreground()
    exe = (exe or "").lower()
    info = {"editable": False, "password": False, "label": "", "desc": "", "value": "", "rect": None, "multi": False,
            "kind": "", "exe": exe, "pid": pid, "title": title, "app": app_name(exe, title), "hwnd": hwnd, "top": root_of(hwnd) if hwnd else 0,
            "key": None}
    try:
        c = auto.GetFocusedControl()
    except Exception:
        c = None
    if c is None:
        return info
    try:
        info["password"] = bool(getattr(c, "IsPassword", False))
    except Exception:
        pass
    info["kind"] = _get(c, "ControlTypeName")
    info["editable"] = is_editable(c, exe) and not info["password"]
    info["label"] = _get(c, "Name")[:120]
    info["desc"] = " ".join(x for x in (_get(c, "HelpText"), _get(c, "AutomationId")) if x)[:200]
    try:
        vp = _pattern(c, "ValuePattern")
        info["value"] = (vp.Value or "")[:400] if vp else ""
    except Exception:
        pass
    try:
        r = c.BoundingRectangle
        info["rect"] = (r.left, r.top, r.right, r.bottom)
    except Exception:
        pass
    h = (info["rect"][3] - info["rect"][1]) if info["rect"] else 0
    info["multi"] = info["kind"] == "DocumentControl" or h > 64 or "\n" in info["value"]
    try:
        info["key"] = tuple(c.GetRuntimeId() or ())
    except Exception:
        info["key"] = (hwnd, info["label"])
    # Chrome reports a placeholder as the name when a field has no label; a value equal to the name is not content.
    if info["value"] and info["value"] == info["label"]:
        info["value"] = ""
    return info


def chainable(info):
    """Moving on with Tab only makes sense in forms: single-line fields outside word processors."""
    return info.get("editable") and not info.get("multi") and info.get("exe") not in EDITORS
