"""Synthetic form-filling scenarios for training and testing the PickFill ranker.

Each scenario is a vendor-onboarding task: a few source windows (email, invoice, chat, notes) as OCR-like lines with word
boxes, and the fields to fill with their correct values. Every scenario also plants the traps real work has: an old phone
number, a colleague's email, a retired website, a warehouse address, subtotal / tax / deposit amounts, other dates and IDs.

split="train", "val" and "test" draw sentence templates and field labels from separate pools, so validation and test
scenarios are worded in ways the model never saw while training.
"""
import random

FIRST = "Dana Ravi Mei Lucas Priya Omar Elena Marcus Aisha Tom Sofia Kenji Grace Hugo Nadia Ben Chloe Ivan Leila Sam Wei Rosa".split()
LAST = "Reyes Patel Chen Moreau Shah Haddad Rossi Brooks Bello Hart Silva Tanaka Kim Laurent Ali Carter Novak Petrov Amini Ortiz".split()
CO_A = "Brightline Northwind Bluepeak Cedar Harbor Silverleaf Redwood Granite Lumen Maple Summit Coastal Ironbridge Willow".split()
CO_B = "Foods Supply Labs Logistics Textiles Robotics Analytics Farms Studio Metals Organics Systems".split()
CO_S = "Inc. LLC Ltd. Corp. Co.".split()
STREETS = "Alder Pine Oak Maple Cedar Birch Willow Elm Spruce Harbor Lake Hill Market Mission Union".split()
SUFF = "Ln St Ave Rd Blvd Dr Way Ct".split()
CITIES = [("San Francisco", "CA"), ("Seattle", "WA"), ("Austin", "TX"), ("Denver", "CO"), ("Boston", "MA"), ("Chicago", "IL"),
          ("Portland", "OR"), ("Atlanta", "GA"), ("Albany", "NY"), ("Phoenix", "AZ")]
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


class Values:
    def __init__(self, r):
        self.r = r
        self.first, self.last = r.choice(FIRST), r.choice(LAST)
        self.name = "%s %s" % (self.first, self.last)
        cf, cl = r.choice([f for f in FIRST if f != self.first]), r.choice(LAST)
        self.colleague = "%s %s" % (cf, cl)
        a, b = r.choice(CO_A), r.choice(CO_B)
        self.co = "%s %s %s" % (a, b, r.choice(CO_S))
        self.customer = "%s %s %s" % (r.choice([x for x in CO_A if x != a]), r.choice(CO_B), r.choice(CO_S))
        slug = (a + b).lower()
        self.domain = "%s.example.com" % slug
        self.url = r.choice(["https://%s", "https://www.%s", "www.%s"]) % self.domain
        self.oldurl = "https://%s.example.net" % (a.lower() + r.choice(["co", "inc", "hq"]))
        self.email = r.choice(["%s.%s@%s", "%s%s@%s"]) % (self.first.lower(), self.last.lower(), self.domain) if r.random() < .5 else \
            "%s.%s@example.com" % (self.first.lower(), self.last.lower())
        self.cemail = "%s.%s@%s" % (cf.lower(), cl.lower(), self.domain)
        self.info = r.choice(["info", "ap", "billing", "hello"]) + "@" + self.domain
        fmt = r.choice(["({a}) {b}-{c}", "{a}-{b}-{c}", "{a}.{b}.{c}"])
        area = r.randint(201, 989)
        self.phone = self._ph(fmt, area)
        self.old = self._ph(fmt, area)
        self.cphone = self._ph(fmt, area)
        self.main = self._ph(fmt, area)
        self.street = "%d %s %s" % (r.randint(10, 9999), r.choice(STREETS), r.choice(SUFF))
        self.wstreet = "%d %s %s" % (r.randint(10, 9999), r.choice(STREETS), r.choice(SUFF))
        self.city, self.st = r.choice(CITIES)
        self.wcity, self.wst = r.choice(CITIES)
        self.zip = "%05d" % r.randint(10000, 99950)
        self.wzip = "%05d" % r.randint(10000, 99950)
        self.inv = r.choice(["INV-%d", "IN-%d", "INV-2026-%d"]) % r.randint(1000, 99999)
        self.po = "PO-%d" % r.randint(10000, 99999)
        self.order = "ORD-%d" % r.randint(100000, 999999)
        mon = r.randrange(12)
        d1 = r.randint(1, 15)
        self.inv_date = "%s %d, 2026" % (MONTHS[mon], d1)
        self.due = "%s %d, 2026" % (MONTHS[mon], d1 + r.randint(8, 13))
        self.internal = "%s %d, 2026" % (MONTHS[mon], d1 + r.randint(2, 7))
        items = [r.randint(20, 2000) + r.choice([0, .5, .25, .99]) for _ in range(r.randint(1, 3))]
        self.items = items
        self.sub = sum(items)
        self.ship = float(r.choice([0, 15, 25, 40, 120, 200]))
        self.tax = round(self.sub * r.choice([.06, .0725, .08, .0875]), 2)
        self.total = round(self.sub + self.ship + self.tax, 2)
        self.deposit = round(self.total * r.choice([.2, .25, .3]), 2) if r.random() < .35 else 0.0
        self.balance = round(self.total - self.deposit, 2)

    def _ph(self, fmt, area):
        return fmt.format(a=area, b=self.r.randint(200, 999), c="%04d" % self.r.randint(0, 9999))


def money(x):
    return "${:,.2f}".format(x)


# ---------------------------------------------------------------- sentence templates: (train pool, test pool)
T = {  # key: (train pool, validation pool, test pool)
    "company": (["Our company is {co}.", "This is {name} from {co}.", "I'm writing on behalf of {co}."],
                ["The legal entity is {co}."],
                ["We are {co}, based in {city}.", "Please register us as {co}."]),
    "phone": (["You can reach me directly at {phone}.", "My direct line is {phone}.", "Call me on {phone} anytime."],
              ["My cell is {phone}."],
              ["The best number for me is {phone}.", "Text or call {phone}."]),
    "old": (["Please don't use my old number, {old}.", "{old} was my previous number and it no longer works.",
             "Ignore {old}, that line was disconnected."],
            ["{old} is an outdated number."],
            ["I no longer use {old}.", "My former number {old} is retired."]),
    "colleague": (["Please cc my colleague {colleague} at {cemail} on anything about invoices.",
                   "For billing questions call my colleague {colleague} at {cphone}."],
                  ["My assistant {colleague} ({cemail}) can help too."],
                  ["Our accountant {colleague} ({cemail}, {cphone}) handles payments.",
                   "You can also cc {colleague} at {cemail}."]),
    "email": (["Best email for me is {email}.", "Reply to {email}.", "My email is {email}."],
              ["Write to me at {email}."],
              ["Send the paperwork to {email}.", "Reach me by email at {email}."]),
    "info": (["General inquiries go to {info}."], ["The team mailbox is {info}."], ["Our shared inbox is {info}."]),
    "site": (["Our website is {url}.", "More info at {url}."], ["See {url} for details."], ["You can find us online at {url}."]),
    "oldsite": (["Our old site {oldurl} is retired, use the new one.", "Please don't use {oldurl}, it's outdated."],
                ["{oldurl} was our former site."],
                ["The previous site {oldurl} is no longer maintained."]),
    "addr": (["Please ship samples to {street}, {city}, {st} {zip}.", "Our office is at {street}, {city}, {st} {zip}."],
             ["Deliveries: {street}, {city}, {st} {zip}."],
             ["Mail anything physical to {street}, {city}, {st} {zip}."]),
    "waddr": (["Our warehouse is at {wstreet}, {wcity}, {wst} {wzip}."], ["Overflow stock sits at our warehouse, {wstreet}, {wcity}, {wst} {wzip}."],
              ["Returns go to the warehouse: {wstreet}, {wcity}, {wst} {wzip}."]),
}

# field labels: (type key, train labels, validation labels, test labels, truth attribute)
FIELDS = [
    ("org", ["Company name", "Vendor name", "Business name", "Supplier"], ["Company"], ["Organization", "Legal company name", "公司名称"], "co"),
    ("name", ["Contact name", "Contact person", "Full name"], ["Name"], ["Your name", "Point of contact", "联系人"], "name"),
    ("email", ["Email", "Contact email", "Email address"], ["Email (work)"], ["E-mail", "Work email", "邮箱"], "email"),
    ("tel", ["Phone", "Phone number", "Contact phone"], ["Cell phone"], ["Mobile", "Best number to reach you", "Telephone", "联系电话"], "phone"),
    ("url", ["Website", "Company website", "Web site"], ["Site URL"], ["Homepage", "URL", "网址"], "url"),
    ("street", ["Street address", "Address", "Shipping address"], ["Street"], ["Mailing address", "Address line 1", "地址"], "street"),
    ("zip", ["ZIP code", "Postal code", "ZIP"], ["Postcode"], ["Zip/Postal", "邮编"], "zip"),
    ("inv", ["Invoice number", "Invoice #", "Invoice no."], ["Invoice ref"], ["Invoice ID", "Bill number"], "inv"),
    ("po", ["PO number", "Purchase order"], ["PO"], ["Purchase order #", "PO #"], "po"),
    ("amount", ["Amount due", "Total amount", "Payment amount"], ["Amount owed"], ["Amount to pay", "Balance", "金额"], "amount_due"),
    ("date", ["Due date", "Payment due date"], ["Date due"], ["Payment deadline", "截止日期"], "due"),
]


EXTRA = {}      # optional extra training labels per field kind (e.g. written by a teacher model); used only for split="train"


class Page:
    """Text laid out like a window, turned into OCR-like lines of word boxes."""

    def __init__(self, r, noise):
        self.r, self.noise, self.raw, self.y = r, noise, [], 30

    def _words(self, text, x):
        ws, pos = [], 0
        for w in text.split(" "):
            if w:
                if self.noise and any(c.isdigit() for c in w) and self.r.random() < self.noise:
                    w = w.replace("0", "O", 1) if "0" in w else w.replace("1", "l", 1)
                ws.append((w, x + pos * 7, self.y, len(w) * 7, 16))
            pos += len(w) + 1
        return ws

    def line(self, text, x=10):
        if text.strip():
            self.raw.append(self._words(text, x))
        self.y += 22

    def prose(self, paragraphs, width):
        for p in paragraphs:
            cur = ""
            for w in p.split(" "):
                if len(cur) + len(w) + 1 > width and cur:
                    self.line(cur)
                    cur = w
                else:
                    cur = (cur + " " + w).strip()
            self.line(cur)

    def row(self, label, value, gap=380):
        """A table row: label on the left, value in a column on the right. OCR often reads these as two lines."""
        if self.r.random() < 0.65:
            self.raw.append(self._words(label, 20))
            self.raw.append(self._words(value, 20 + gap))
            self.y += 24
        else:
            self.line("%s %s" % (label, value), 20)


def scenario(seed, split="train", noise=0.03):
    r = random.Random(seed)
    v = Values(r)
    k = {"train": 0, "val": 1, "test": 2}[split]
    pick = lambda key: r.choice(T[key][k])  # noqa: E731
    fmt = lambda s: s.format(**vars(v)).replace("..", ".")  # noqa: E731
    sources = {}

    # email
    pe = Page(r, noise)
    pe.line("Vendor setup for %s" % v.co.split()[0])
    pe.line("From %s · to me · %d:%02d AM" % (v.name, r.randint(7, 11), r.randint(0, 59)))
    paras = [fmt(pick("company")), fmt(pick("email")), fmt(pick("phone")), fmt(pick("old"))]
    if r.random() < .8:
        paras.append(fmt(pick("colleague")))
    if r.random() < .5:
        paras.append(fmt(pick("info")))
    paras.append(fmt(pick("site")))
    if r.random() < .6:
        paras.append(fmt(pick("oldsite")))
    paras.append(fmt(pick("addr")))
    if r.random() < .5:
        paras.append(fmt(pick("waddr")))
    r.shuffle(paras)
    body = " ".join(paras) if r.random() < .5 else None
    pe.prose([body] if body else paras, r.randint(45, 95))
    pe.line("")
    pe.line(r.choice(["Thanks,", "Best,", "Regards,", "Cheers,"]))
    pe.line(v.name)
    pe.line("Head of %s, %s" % (r.choice(["Sales", "Operations", "Accounts"]), v.co.split()[0]))
    sources["Mail"] = pe.raw

    # invoice
    pi = Page(r, noise)
    pi.line(v.co.upper())
    pi.line("%s, %s, %s %s" % (v.street, v.city, v.st, v.zip))
    pi.line("Main line %s" % v.main)
    pi.line("")
    pi.line("Bill to")
    pi.line(v.customer)
    pi.line("%s, %s, %s %s" % (v.wstreet, v.wcity, v.wst, v.wzip))
    pi.row(r.choice(["Invoice no.", "Invoice #", "Invoice number"]), v.inv)
    pi.row("Invoice date", v.inv_date)
    pi.row(r.choice(["Due date", "Payment due", "Due by"]), v.due)
    pi.row(r.choice(["PO number", "PO #", "Purchase order"]), v.po)
    for it in v.items:
        pi.row(r.choice(["Sample kit, 12 units", "Consulting, 10 hours", "Widgets x 40", "Annual license", "Setup fee"]), money(it))
    pi.row("Subtotal", money(v.sub))
    if v.ship:
        pi.row(r.choice(["Shipping", "Freight"]), money(v.ship))
    pi.row(r.choice(["Tax", "Sales tax"]), money(v.tax))
    pi.row(r.choice(["Total", "Total due", "Invoice total"]) if v.deposit else r.choice(["Total due", "Amount due", "Total"]), money(v.total))
    if v.deposit:
        pi.row(r.choice(["Deposit paid", "Less deposit"]), money(v.deposit))
        pi.row(r.choice(["Balance due", "Amount due"]), money(v.balance))
    sources["Invoice PDF"] = pi.raw

    # chat
    pc = Page(r, noise)
    pc.line("%s %d:%02d AM" % (v.colleague, r.randint(8, 11), r.randint(0, 59)))
    pc.prose([r.choice(["Heads up: their sample order is %s." % v.order, "Order %s shipped yesterday." % v.order]),
              "Finance wants it in by %s so we can pay early." % v.internal], r.randint(40, 70))
    if r.random() < .6:
        pc.prose(["Their warehouse ZIP is %s if receiving asks." % v.wzip], 60)
    sources["Chat"] = pc.raw

    # notes
    pn = Page(r, noise)
    pn.line("%s call, %s" % (v.co.split()[0], v.inv_date.rsplit(",", 1)[0]))
    pn.line("Primary contact: %s, Head of Sales" % v.name)
    if r.random() < .5:
        pn.line("Old phone: %s" % v.old)
    pn.line("AP inbox for invoices: %s" % v.info)
    if r.random() < .5:
        pn.line("Website: %s" % v.url)
    sources["Notes"] = pn.raw

    names = list(sources)
    r.shuffle(names)
    truth = dict(co=v.co, name=v.name, email=v.email, phone=v.phone, url=v.url, street=v.street, zip=v.zip, inv=v.inv, po=v.po,
                 amount_due=money(v.balance), due=v.due)
    fields = []
    for f in FIELDS:
        pool = f[1 + k]
        if split == "train" and EXTRA.get(f[0]) and r.random() < 0.5:
            pool = EXTRA[f[0]]
        fields.append((r.choice(pool), truth[f[4]]))
    return [(n, sources[n]) for n in names], fields
