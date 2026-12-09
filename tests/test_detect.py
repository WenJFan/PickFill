"""Detection and ranking on OCR-like text from four source windows (the scenario from the PickFill demo).
Run:  python tests/test_detect.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pickfill"))
from detect import Field, build_lines, classify_field, fill_value, find_entities, rank  # noqa: E402

WINDOWS = {
    "Mail": """Vendor setup for Brightline Foods
From Dana Reyes · to me · 9:14 AM
Hi! Thanks for the call this morning. Here is everything for the vendor form.
Our company is Brightline Foods Inc. and the website is https://brightline.example.com.
You can reach me directly at (415) 555-0142; please don't use my old number, (415) 555-O199.
Best email for me is dana.reyes@example.com. Please cc my colleague Ravi at
ravi.patel@example.com on anything about invoices.
The invoice is attached.
Thanks,
Dana Reyes
Head of Sales, Brightline Foods""",
    "Invoice PDF": """BRIGHTLINE FOODS INC.
1842 Alder Ln , San Francisco, CA 94107
Main line (415) 555-0100
Bill to
Northwind Supply Co.
300 Pine St , Seattle, WA 98101
Invoice no. INV-20418
Invoice date Nov 3, 2026
Due date Nov 20, 2026
PO number PO-77310
Sample kit, 12 units $980.00
Shipping $200.00
Subtotal $1,180.00
Tax $104.50
Total due $1,284.50""",
    "Chat": """Ravi Patel 9:31 AM
Heads up: Brightline's sample order is ORD-558213. Their warehouse ZIP is 94016 if receiving asks.
Mei Chen 9:40 AM
Their old site https://brightlinefoods.example.net is retired, use the new one.
Ravi Patel 9:42 AM
Finance wants it in by Nov 14, 2026 so we can pay before the due date.""",
    "Notes": """Brightline call, Nov 3
Primary contact: Dana Reyes, Head of Sales
Ship samples to 1842 Alder Ln , ZIP 94107
AP inbox for invoices: ap@brightline.example.com
Net 30, first payment after samples arrive""",
}

FIELDS = [  # (label, expected type, expected best value)
    ("Company name", "org", "Brightline Foods Inc."),
    ("Contact name", "name", "Dana Reyes"),
    ("Email", "email", "dana.reyes@example.com"),
    ("Phone", "tel", "(415) 555-0142"),
    ("Website", "url", "https://brightline.example.com"),
    ("Street address", "street", "1842 Alder Ln"),
    ("ZIP code", "zip", "94107"),
    ("Invoice number", "id", "INV-20418"),
    ("Amount due", "amount", "$1,284.50"),
    ("Due date", "date", "Nov 20, 2026"),
]


def ocr_like(text):
    """Fake OCR output: one list of (word, x, y, w, h) per line, 7 px per character, 22 px per line."""
    raw = []
    for i, line in enumerate(text.split("\n")):
        pos, ws = 0, []
        for w in line.split(" "):
            if w:
                ws.append((w, 10 + pos * 7, 30 + i * 22, len(w) * 7, 16))
            pos += len(w) + 1
        raw.append(ws)
    return raw


def all_entities():
    ents = []
    for z, (name, text) in enumerate(WINDOWS.items()):
        for e in find_entities(build_lines(ocr_like(text))):
            e.win, e.z = name, 1 - z / len(WINDOWS)
            ents.append(e)
    return ents


def main():
    ents = all_entities()
    if "-v" in sys.argv:
        for e in ents:
            print("%-7s %-34s %-12s before=%r" % (e.type, e.value, e.win, e.before[-40:]))
    fails = 0
    for label, typ, want in FIELDS:
        f = Field(label)
        top = rank(ents, f)
        got = top[0].value if top else None
        ok = f.type == typ and got == want
        fails += not ok
        print("%s %-15s %-7s -> %-32s %s" % ("ok  " if ok else "FAIL", label, f.type, got,
                                             " | ".join("%d:%s%s" % (e.num, e.value, " (old?)" if e.stale else "") for e in top[1:])))
    # stale flag on the old phone number, repaired O->0 by the OCR fix
    old = [e for e in ents if e.value == "(415) 555-0199"]
    fails += not (old and old[0].stale)
    print("ok   old number flagged" if old and old[0].stale else "FAIL old number not flagged")
    # a warning about the next value in the same sentence doesn't make this one old
    one = find_entities(build_lines(ocr_like("You can reach me directly at (415) 555-0142; please don't use my old number, (415) 555-0199.")))
    top = rank(one, Field("Phone"))
    ok = top and top[0].value == "(415) 555-0142" and not top[0].stale and top[1].stale
    fails += not ok
    print("ok   same-line warning applies to the right number" if ok else "FAIL same-line warning")
    # layouts as real OCR returns them: table labels and amounts as separate lines on one row; a value that starts a line
    def placed(rows):
        return build_lines([[(w, x + 8 * k, y, 7 * len(w), 16) for k, w in enumerate(t.split())] for t, x, y in rows])
    table = placed([("Sample kit, 12 units", 10, 30), ("$980.00", 600, 30), ("Shipping", 10, 60), ("$200.00", 600, 60),
                    ("Subtotal", 10, 90), ("$1,180.00", 600, 90), ("Tax", 10, 120), ("$104.50", 600, 120),
                    ("Total due", 10, 150), ("$1,284.50", 600, 150)])
    top = rank(find_entities(table), Field("Amount due"))
    ok = top and top[0].value == "$1,284.50"
    fails += not ok
    print("ok   amount in a table column" if ok else "FAIL amount in a table column: %s" % [e.value for e in top])
    wrap = find_entities(placed([("Please don't use my old number, (415) 555-0199. Best email for me is", 10, 30),
                                 ("dana.reyes@example.com. Please cc my colleague", 10, 52)]))
    notes = find_entities(placed([("AP inbox for invoices: ap@brightline.example.com", 10, 30)]))
    for e in wrap:
        e.z = 0.3
    for e in notes:
        e.z = 1.0
    top = rank(wrap + notes, Field("Contact email"))
    ok = top and top[0].value == "dana.reyes@example.com" and not top[0].stale
    fails += not ok
    print("ok   finished sentence above doesn't mark the next line old" if ok else "FAIL wrap: %s" % [(e.value, e.stale) for e in top])
    # first / last name fields take part of a full name
    f = Field("First name")
    e = rank(ents, f)[0]
    fails += fill_value(f, e) != "Dana"
    f = Field("Last name")
    fails += fill_value(f, rank(ents, f)[0]) != "Reyes"
    # Chinese labels
    for label, typ in [("邮箱", "email"), ("手机号码", "tel"), ("公司名称", "org"), ("邮政编码", "zip"), ("联系人", "name"), ("截止日期", "date")]:
        t = classify_field(label)[0]
        if t != typ:
            fails += 1
            print("FAIL classify", label, t)
    # Chinese "key：value" text
    cn = find_entities(build_lines(ocr_like("联系人：王芳\n手机：138 1234 5678\n邮箱：wang.fang@example.cn\n公司：北京晨光科技有限公司")))
    for label, want in [("联系人", "王芳"), ("手机号码", "138 1234 5678"), ("邮箱", "wang.fang@example.cn"), ("公司名称", "北京晨光科技有限公司")]:
        top = rank(cn, Field(label))
        got = top[0].value if top else None
        if got != want:
            fails += 1
            print("FAIL", label, got)
        else:
            print("ok   %-15s -> %s" % (label, got))
    print("\n%s" % ("all passed" if not fails else "%d failed" % fails))
    return fails


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
