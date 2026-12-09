"""PickFill core, with no Windows dependencies:

* classify_field(): what kind of value a text field wants, from its label (English and Chinese).
* build_lines() + find_entities(): which values are visible in a window's OCR text, with their boxes and the words around them.
* rank(): how well each value fits the field: type match, overlap between the field's words and the words around the value,
  and penalties for "old / previous / don't use" and "someone else's" cues.
"""
import math
import re
from dataclasses import dataclass, field as dfield

TYPE_LABEL = {"email": "Email", "tel": "Phone", "url": "Website", "street": "Street address", "city": "City", "state": "State",
              "zip": "ZIP code", "org": "Organization", "name": "Name", "amount": "Amount", "date": "Date", "id": "ID / number",
              "text": "Text"}

# ------------------------------------------------------------------ words
_CJK = "㐀-鿿豈-﫿"
STOP = {"the", "a", "an", "of", "to", "and", "or", "for", "in", "on", "at", "is", "are", "be", "my", "your", "our", "please",
        "use", "with", "this", "that", "it", "i", "we", "you", "me", "us", "will", "can", "here", "there", "if", "as", "so",
        "was", "has", "have", "its", "it's", "just", "also", "any", "all", "enter", "required", "optional"}


def _stem(w):
    if len(w) > 4 and w.endswith("es") and w[-3] in "sxz":
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def words(text):
    out = []
    for t in re.findall(r"[a-z]+|[%s]+" % _CJK, (text or "").lower()):
        if t[0] < "㐀":
            if t not in STOP and len(t) > 1:
                out.append(_stem(t))
        elif len(t) <= 2:
            out.append(t)
        else:
            out += [t[i:i + 2] for i in range(len(t) - 1)]
    return out


# ------------------------------------------------------------------ fields
FIELD_RULES = [  # first match wins, so the order matters ("Company name" is an organization, "Phone number" a phone)
    ("text", r"user ?name|login|password|passcode|search|query|message|comment|subject|description|notes?\b|remarks?|用户名|密码|搜索|备注|留言"),
    ("email", r"e-?mail|邮箱|电子邮件|邮件地址"),
    ("url", r"web ?site|\burl\b|homepage|home page|web address|\blink\b|网址|网站|主页|链接"),
    ("tel", r"phone|\btel\b|telephone|mobile|\bcell\b|\bfax\b|whats ?app|电话|手机|联系电话"),
    ("zip", r"\bzip\b|zip ?code|postal|post ?code|postcode|邮编|邮政编码"),
    ("state", r"\bstate\b|province|省份|^省$|州"),
    ("city", r"\bcity\b|\btown\b|城市|^市$"),
    ("street", r"address|street|\baddr\b|line ?1|地址|街道"),
    ("amount", r"amount|total|price|\bcost\b|balance|payment|\bfee\b|\bsum\b|\$|金额|价格|总计|费用|总价"),
    ("date", r"date|\bdue\b|deadline|\bdob\b|birth|expir|日期|截止|生日"),
    ("org", r"company|organi[sz]ation|business|vendor|supplier|employer|\bfirm\b|institution|school|university|公司|单位|机构|学校"),
    ("id", r"invoice|\border\b|\bpo\b|purchase order|reference|\bref\b|number|\bno\.|#|\bid\b|account|confirmation|tracking|编号|单号|号码|订单"),
    ("name", r"name|contact|person|\battn\b|attention|recipient|\bfrom\b|sender|姓名|名字|联系人|收件人"),
]
FIELD_RULES = [(t, re.compile(p)) for t, p in FIELD_RULES]
GIVEN = re.compile(r"\bfirst\b|given|forename|名(?!字|称)")
FAMILY = re.compile(r"\blast\b|family|surname|^姓$|姓氏")

SYN = {"org": "company vendor business organization supplier", "name": "contact name person attn regards from",
       "email": "email mail contact", "tel": "phone reach call mobile direct directly tel cell", "url": "website site web homepage",
       "street": "address street ship shipping mailing", "city": "city address", "state": "state address",
       "zip": "zip postal address", "id": "invoice number order reference", "amount": "amount due total balance pay",
       "date": "due date deadline"}
SYN = {k: set(words(v)) for k, v in SYN.items()}


def classify_field(text):
    """(type, subtype) for a field label; type is 'text' when nothing matches."""
    t = (text or "").lower().strip()
    for typ, rx in FIELD_RULES:
        if rx.search(t):
            sub = None
            if typ == "name":
                sub = "given" if GIVEN.search(t) else ("family" if FAMILY.search(t) else None)
            return typ, sub
    if GIVEN.search(t):
        return "name", "given"
    if FAMILY.search(t):
        return "name", "family"
    return "text", None


TYPER = None    # optional callable(label) -> type, set by the app (pickfill/labeltype.py); None: rules only


class Field:
    def __init__(self, label="", desc="", kind=None):
        self.label, self.desc = (label or "").strip(), (desc or "").strip()
        self.type, self.sub = classify_field(self.label + " " + self.desc)
        if kind is None and TYPER is not None and (self.label or self.desc):
            k = TYPER(self.label or self.desc)          # the distilled label classifier, when installed
            kind = k if k and k != "text" else None
        if kind and kind != self.type:      # a type decided elsewhere (classifier or local language model) wins
            self.type, self.sub = kind, (self.sub if kind == "name" else None)
        self.kind_from = "given" if kind else "rules"
        self.words = set(words(self.label + " " + self.desc)) | SYN.get(self.type, set())

    @property
    def title(self):
        """'Contact email' -> 'Contact email'; 'Vendor' -> 'Vendor · Organization'; first/last name made explicit."""
        kind = {"given": "First name", "family": "Last name"}.get(self.sub) or TYPE_LABEL[self.type]
        if not self.label:
            return kind
        if self.type == "text" or set(words(kind)) <= set(words(self.label)):
            return self.label
        return "%s  ·  %s" % (self.label, kind)


# ------------------------------------------------------------------ OCR lines
@dataclass
class Line:
    text: str
    fixed: str                      # same text with O/l mistaken for 0/1 next to digits repaired (same length)
    words: list                     # [(text, x, y, w, h, start, end)]
    box: tuple                      # (x, y, w, h)


def _fix_digits(s):
    s = re.sub(r"(?<=\d)[Oo]|[Oo](?=\d)", "0", s)
    return re.sub(r"(?<=\d)[lI|]|[lI|](?=\d)", "1", s)


def _cjk(ch):
    return "㐀" <= ch <= "鿿" or "豈" <= ch <= "﫿" or "　" <= ch <= "〿" or "＀" <= ch <= "￯"


def build_lines(raw):
    """raw: [[(text, x, y, w, h), ...], ...] one list per OCR line, in window pixels."""
    lines = []
    for ws in raw:
        ws = [w for w in ws if w[0].strip()]
        if not ws:
            continue
        text, out = "", []
        for (t, x, y, w, h) in ws:
            if text and not (_cjk(text[-1]) and _cjk(t[0])):
                text += " "
            out.append((t, x, y, w, h, len(text), len(text) + len(t)))
            text += t
        x0, y0 = min(w[1] for w in ws), min(w[2] for w in ws)
        x1, y1 = max(w[1] + w[3] for w in ws), max(w[2] + w[4] for w in ws)
        lines.append(Line(text, _fix_digits(text), out, (x0, y0, x1 - x0, y1 - y0)))
    return lines


# ------------------------------------------------------------------ entities
@dataclass
class Entity:
    type: str
    value: str
    box: tuple                      # (x, y, w, h) in window pixels
    before: str = ""                # the line above + this line up to the value
    after: str = ""
    local: str = ""                 # this row up to the value (including a label OCR read as a separate line)
    above: str = ""                 # the line just above the value
    block: str = ""                 # short heading lines a little above, e.g. "Bill to"
    line: int = 0
    win: object = None              # which source window (set by the caller)
    z: float = 0.0                  # 1.0 for the top window, falling toward 0 further back
    # filled by rank()
    match: bool = False
    sc: float = 0.0
    ctx: float = 0.0
    stale: bool = False
    other: bool = False
    num: int = 0                    # 1..3 for the numbered suggestions, 0 otherwise
    meta: dict = dfield(default_factory=dict)


MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
STATES = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI "
             "SC SD TN TX UT VT VA WA WV WI WY DC PR".split())
SUFFIX = (r"St|Street|Ave|Avenue|Rd|Road|Blvd|Boulevard|Ln|Lane|Dr|Drive|Way|Ct|Court|Pl|Place|Pkwy|Parkway|Hwy|Highway|"
          r"Ter|Terrace|Cir|Circle|Sq|Square|Trl|Trail|Loop|Row|Plaza|Broadway")
_ORG = "Inc LLC Ltd Limited Corp Corporation Co Company GmbH LLP PLC Group Holdings Partners Foundation University College Institute".split()
ORG_SUFFIX = "|".join(sorted(set(_ORG + [o.upper() for o in _ORG]), key=len, reverse=True)) + r"|L\.L\.C"
LEADING = re.compile(r"^(?:(?:Thanks|Thank you|Hi|Hello|Dear|From|To|At|With|For|Re|Fwd|And|Via|By|Cc|Attn"
                     r"|We['’]re|We|Our|I['’]m|It['’]s|Here['’]s|This|That|Meet|Visit|Join|Welcome)\b[,:]?\s+)+", re.I)

# (type, regex, which text to match on: "o" original, "f" digit-repaired). Earlier patterns claim their span first.
PATTERNS = [
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "o"),
    ("url", re.compile(r"(?:https?://|www\.)[^\s,;)<>\"']*[^\s,;)<>\"'.]", re.I), "o"),
    ("tel", re.compile(r"(?<![\w$.])(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]\d{4}(?:\s?(?:x|ext\.?)\s?\d{1,5})?(?![\d])"), "f"),
    ("tel", re.compile(r"(?<![\w$])\+\d{1,3}[\s.-]?(?:\(?\d{1,4}\)?[\s.-]?){2,4}\d{2,4}(?!\d)"), "f"),
    ("tel", re.compile(r"(?<!\d)1[3-9]\d[\s-]?\d{4}[\s-]?\d{4}(?!\d)"), "f"),
    ("amount", re.compile(r"(?:[$€£¥]|USD|US\$|EUR|GBP|CNY|RMB)\s?-?\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?(?![\d,])|"
                          r"(?<![\d.,])\d{1,3}(?:,\d{3})*(?:\.\d{2})?\s?(?:USD|EUR|GBP|CNY|RMB|元|美元)"), "f"),
    ("date", re.compile(r"%s\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}|\d{1,2}\s+%s,?\s+\d{4}|\d{4}-\d{1,2}-\d{1,2}|"
                        r"(?<![\d/])\d{1,2}/\d{1,2}/\d{2,4}(?![\d/])|\d{4}年\d{1,2}月\d{1,2}日" % (MONTH, MONTH)), "f"),
    ("id", re.compile(r"(?<![\w-])(?:[A-Z]{1,5}[-#]\s?\d{3,}[A-Z0-9-]*|[A-Z]{2,5}\d{4,}|#\s?\d{4,})(?!\w)"), "f"),
    ("csz", re.compile(r"\b([A-Z][A-Za-z.'-]+(?: [A-Z][A-Za-z.'-]+){0,3}),\s*([A-Z]{2})\s+(\d{5}(?:-\d{4})?)\b"), "f"),
    ("street", re.compile(r"(?<![\w$.,])\d{1,6}\s+(?:[NSEW]\.?\s+)?(?:[A-Z0-9][A-Za-z0-9.'-]*\s+){1,4}(?:%s)\b\.?"
                          r"(?:,?\s*(?:Suite|Ste\.?|Apt\.?|Unit|Fl\.?|Floor|#)\s*[A-Za-z0-9-]+)?" % SUFFIX), "o"),
    ("org", re.compile(r"(?:[A-Z][A-Za-z0-9&'.-]*\s+){0,4}[A-Z][A-Za-z0-9&'.-]*,?\s+(?:%s)\b\.?|[%s]{2,20}(?:有限公司|公司|大学|学院)"
                       % (ORG_SUFFIX, _CJK)), "o"),
    ("zip", re.compile(r"(?<![\d,.$#-])\d{5}(?:-\d{4})?(?![\d,.%])"), "f"),
    ("url", re.compile(r"(?<![@\w.-])(?:[a-z0-9-]+\.)+(?:com|org|net|edu|gov|io|ai|co|us|dev|app|info|biz|me|cn|uk|ca)(?:/[^\s,;)]*)?(?![\w@.])",
                       re.I), "o"),
    ("name", re.compile(r"([A-Z][a-z]+(?:\s+[A-Z]\.?)?(?:\s+[A-Z][a-z'-]+){1,2})\s*<[^>]*@"), "o"),
    ("name", re.compile(r"\b(?:From|Sender|Attn|Contact)\b:?\s+([A-Z][a-z]+(?:\s+[A-Z]\.?)?(?:\s+[A-Z][a-z'-]+){1,2})\b"), "o"),
]
SIGNOFF = re.compile(r"^(?:thanks|thank you|best|regards|best regards|kind regards|warm regards|cheers|sincerely|warmly|thx)[,.!]?$", re.I)
NAME_LINE = re.compile(r"^[A-Z][a-z]+(?:\s+[A-Z]\.?)?(?:\s+[A-Z][a-z'-]+){1,2}$")
KV = re.compile(r"^\s*([A-Za-z][A-Za-z ./#&()-]{0,28}?|[%s]{1,8})\s*[:：]\s*(\S.{0,90}?)\s*$" % _CJK)
KV_KEYS = {"from": "name", "sender": "name", "attn": "name", "to": "name", "bill to": "name", "ship to": "name"}
REGEX_TYPES = {"email", "tel", "url", "amount", "date", "zip"}   # a KV value of these types must also match the type's pattern


def _box(line, s, e):
    """Union of the word boxes covered by characters [s, e), trimmed proportionally inside partly covered words."""
    xs, ys, xe, ye = [], [], [], []
    for (t, x, y, w, h, ws, we) in line.words:
        if we <= s or ws >= e:
            continue
        n = max(1, we - ws)
        a = x + w * max(0, s - ws) / n
        b = x + w * min(n, e - ws) / n
        xs.append(a), ys.append(y), xe.append(b), ye.append(y + h)
    if not xs:
        return line.box
    return (min(xs), min(ys), max(xe) - min(xs), max(ye) - min(ys))


def _above(lines, i, box=None):
    """The line just above line i that overlaps the value horizontally (a label above its value), or ''."""
    x, y, w, h = lines[i].box
    if box:
        x, w = box[0], box[2]
    best, gap = None, 1e9
    for j, L in enumerate(lines):
        if j == i:
            continue
        lx, ly, lw, lh = L.box
        d = y - (ly + lh)
        if -h * 0.3 < d < max(h, lh) * 2.2 and lx < x + w and x < lx + lw and d < gap:
            best, gap = L, d
    return best.text if best else ""


def _left(lines, i, box):
    """Text on the same row to the left of the value that OCR put in a separate line: a label in a table or form
    column ("Total due ........ $1,284.50")."""
    x, y, w, h = box
    best, right = None, -1e9
    for j, L in enumerate(lines):
        if j == i:
            continue
        lx, ly, lw, lh = L.box
        overlap = min(y + h, ly + lh) - max(y, ly)
        if overlap > 0.5 * min(h, lh) and lx + lw <= x + 2 and lx + lw > right and x - (lx + lw) < 40 * max(h, lh):
            best, right = L, lx + lw
    return best.text if best else ""


def _block(lines, i, box, n=3):
    """Short lines a little above the value in its column: headings such as "Bill to" or "Ship to"."""
    x, y, w, h = box
    above = [L for L in lines if L.box[1] + L.box[3] <= y + 2 and y - L.box[1] < 5 * max(h, 12)
             and L.box[0] < x + w and x < L.box[0] + L.box[2] + 200]
    above.sort(key=lambda L: -L.box[1])
    return " ".join(L.text for L in above[:n] if len(L.text) <= 40)


def find_entities(lines):
    ents = []
    for i, L in enumerate(lines):
        claimed = []

        def free(s, e):
            return all(e <= a or s >= b for a, b in claimed)

        def add(typ, s, e, text, **meta):
            v = text[s:e].strip()
            if not v:
                return
            claimed.append((s, e))
            ents.append(Entity(typ, v, _box(L, s, e), line=i, meta=meta))

        for typ, rx, src in PATTERNS:
            text = L.fixed if src == "f" else L.text
            for m in rx.finditer(text):
                if typ == "csz":
                    if m.group(2) not in STATES or not free(m.start(1), m.end(3)):
                        continue
                    for g, t in ((1, "city"), (2, "state"), (3, "zip")):
                        add(t, m.start(g), m.end(g), text)
                    continue
                s, e = (m.start(1), m.end(1)) if typ == "name" else m.span()
                if typ == "org":
                    lead = LEADING.match(text[s:e])
                    if lead:
                        s += lead.end()
                if typ == "id" and not re.search(r"\d", text[s:e]):
                    continue
                if free(s, e):
                    add(typ, s, e, text)
        # a name on its own line after a sign-off ("Thanks,\nDana Reyes")
        if NAME_LINE.match(L.text) and free(0, len(L.text)) and i > 0 and SIGNOFF.match(lines[i - 1].text.strip()):
            add("name", 0, len(L.text), L.text)
        # "Key: value" pairs: the key says what the value is
        m = KV.match(L.text)
        if m and free(m.start(2), m.end(2)):
            key = m.group(1).strip().lower()
            typ = KV_KEYS.get(key) or classify_field(key)[0]
            if typ in REGEX_TYPES:
                typ = "text"
            s, e = m.start(2), m.end(2)
            if typ in ("name", "org"):
                cut = re.search(r"\s*[,·|(;]", L.text[s:e])   # "Dana Reyes, Head of Sales" -> "Dana Reyes"
                if cut:
                    e = s + cut.start()
            if typ == "name" and not re.match(r"^(?:[A-Z][\w'.-]*\s*){1,4}$|^[%s]{2,4}$" % _CJK, L.text[s:e]):
                typ = "text"
            add(typ, s, e, L.text, key=key)
    # words around each value: the line above (labels often sit above values), then this line up to the value; and after it
    for e in ents:
        L = lines[e.line]
        s = L.text.find(e.value)
        if s < 0:
            s = L.fixed.find(e.value)
        s = max(s, 0)
        e.local = (_left(lines, e.line, e.box) + " " + L.text[:s]).strip()[-90:]
        e.block = _block(lines, e.line, e.box)
        e.above = _above(lines, e.line, e.box)
        e.before = (e.above + " | " + e.local).strip(" |")[-90:]
        e.after = L.text[s + len(e.value):][:30]
    return ents


# ------------------------------------------------------------------ ranking
STALE = re.compile(r"\b(old|older|previous|former|no longer|don'?t use|do not use|retired|expired|outdated|disconnected|"
                   r"cancell?ed|deprecated|obsolete)\b|旧|以前|不再|停用|作废|过期", re.I)
OTHER = re.compile(r"\b(colleague|cc|warehouse|main line|subtotal|tax|shipping fee|discount|deposit|fax|sample|example|"
                   r"assistant|manager'?s|invoice date|order date|internal|po|bill to)\b|同事|传真|税|小计", re.I)


def fill_value(field, ent):
    """The text that goes into the field: the whole value, or the first / last name for split name fields."""
    v = ent.value
    if field and ent.type == "name" and field.type == "name" and field.sub and " " in v:
        parts = v.split()
        return parts[0] if field.sub == "given" else parts[-1]
    return v


def score(ent, field):
    # Words around the value: on its own line when there are enough of them, otherwise including the line above
    # (a label above a value, or a sentence that wrapped just before it).
    cue = ent.local if len(ent.local) >= 12 else ent.before
    near = set(words(cue[-45:] + " " + ent.after[:16]))
    fw = field.words if field else set()
    inter = len(near & fw)
    ent.ctx = inter / math.sqrt(len(near) * len(fw)) if near and fw else 0.0
    # Warnings ("don't use my old number") count from the line above only when that sentence runs on into this line.
    if len(ent.local) >= 3:
        warn = ent.local
    else:
        warn = re.split(r"[.!?](?:\s|$)", ent.above)[-1]
    tail = re.split(r"[;,.!?|]", ent.after, maxsplit=1)[0][:20]   # "(old)" right after the value, not the next clause
    ent.stale = bool(STALE.search(warn[-50:] + " " + tail))
    hits = {h.lower() for h in OTHER.findall(warn[-40:])}
    ent.other = any(not set(words(h)) <= fw for h in hits)
    ent.match = bool(field) and field.type != "text" and ent.type == field.type
    ent.sc = 2 * ent.ctx - 2 * ent.stale - 1.5 * ent.other + 0.25 * ent.z
    return ent


def rank(ents, field):
    """Score every entity for this field and number the top three distinct values (1 = best). Returns them in order."""
    for e in ents:
        score(e, field)
        e.num = 0
    if field is not None and field.type != "text":
        pool = [e for e in ents if e.match]
    else:
        pool = [e for e in ents if e.ctx > 0.2]
    pool.sort(key=lambda e: -e.sc)
    top, seen = [], set()
    for e in pool:
        if e.value in seen:
            continue
        seen.add(e.value)
        top.append(e)
        e.num = len(top)
        if len(top) == 3:
            break
    return top
