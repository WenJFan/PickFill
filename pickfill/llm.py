"""Optional help from a local large language model through Ollama (http://localhost:11434). Nothing leaves the computer.

Two jobs, both optional and both with a time limit, so PickFill never waits on the model:
* field_type(): what kind of value a field label asks for ("Best number to reach you" -> phone). Asked once per label,
  cached, and run while the windows are being read.
* choose(): when the ranking model is unsure, show the model the top candidates with the words around them and ask
  which one belongs in the field.
If Ollama is not running, or answers too slowly, PickFill simply goes on with its own ranking.
"""
import json
import re
import threading
import time
import urllib.error
import urllib.request

TYPES = {"email": "email address", "tel": "phone number", "url": "website / URL", "street": "street address", "city": "city",
         "state": "state or province", "zip": "ZIP or postal code", "org": "company or organization name",
         "name": "person's name", "amount": "amount of money", "date": "date", "id": "invoice, order, PO or reference number",
         "text": "anything else (free text)"}

TYPE_PROMPT = """You label the fields of forms. Given a form field's label, say which kind of value the field expects.
Choose exactly one of these types:
{types}
Examples: "Email addr" -> email. "Cell" -> tel. "Pay by" -> date. "Remit total" -> amount. "Your company" -> org.
"Order #" -> id. "Comments" -> text. "收件人" -> name.
Answer with JSON only, like {{"type": "tel"}}.

Field label: {label}"""

CHOOSE_PROMPT = """A person is filling in the form field "{label}" (it expects: {kind}).
These values were found in their open windows, each with the words just before and after it:
{cands}
Which value belongs in the field? Watch for values marked as old, previous or no longer used, and values that belong to
someone else (a colleague, a warehouse, a customer) or to another purpose (subtotal, tax, another date).
Answer with JSON only, like {{"choice": 1}}."""


class Ollama:
    def __init__(self, url="http://localhost:11434", model="llama3.1", timeout=2.0, log=None):
        self.url, self.model, self.timeout, self.log = url.rstrip("/"), model, timeout, log or (lambda *a: None)
        self.cache = {}
        self.ok = None              # None: not checked yet; False: unreachable or model missing
        self.lock = threading.Lock()
        self.last_ms = 0.0

    def _post(self, path, body, timeout):
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def available(self):
        """Is Ollama running with this model? Checked once, quietly."""
        if self.ok is None:
            try:
                req = urllib.request.Request(self.url + "/api/tags")
                with urllib.request.urlopen(req, timeout=1.0) as r:
                    names = [m.get("name", "") for m in json.loads(r.read().decode("utf-8")).get("models", [])]
                want = self.model if ":" in self.model else self.model + ":"
                self.ok = any(n == self.model or n.startswith(want) for n in names)
                if not self.ok:
                    self.log("ollama: model %r not found (have: %s)" % (self.model, ", ".join(names) or "none"))
            except Exception as e:
                self.ok = False
                self.log("ollama: not reachable (%s)" % e)
        return self.ok

    def warm_up(self):
        """Load the model into memory in the background so the first real question is fast."""
        def go():
            if self.available():
                try:
                    self._post("/api/generate", {"model": self.model, "prompt": "ok", "stream": False, "keep_alive": "30m",
                                                 "options": {"num_predict": 1}}, 60)
                    self.log("ollama: %s ready" % self.model)
                except Exception as e:
                    self.log("ollama: warm-up failed (%s)" % e)
        threading.Thread(target=go, name="pickfill-llm-warmup", daemon=True).start()

    def _ask(self, prompt, timeout=None, num_predict=16):
        t0 = time.time()
        out = self._post("/api/generate", {"model": self.model, "prompt": prompt, "stream": False, "format": "json",
                                           "keep_alive": "30m", "options": {"temperature": 0, "num_predict": num_predict}},
                         timeout or self.timeout)
        self.last_ms = (time.time() - t0) * 1000
        return json.loads(out.get("response") or "{}")

    def field_type(self, label, timeout=None):
        """One of TYPES for this field label, or None if the model can't say (or isn't there)."""
        label = (label or "").strip()
        if not label:
            return None
        with self.lock:
            if label in self.cache:
                return self.cache[label]
        if not self.available():
            return None
        try:
            ans = self._ask(TYPE_PROMPT.format(types="\n".join("- %s: %s" % kv for kv in TYPES.items()), label=label[:120]),
                            timeout)
            t = str(ans.get("type", "")).strip().lower()
            t = {"phone": "tel", "telephone": "tel", "website": "url", "zipcode": "zip", "postal": "zip", "organization": "org",
                 "company": "org", "address": "street", "money": "amount", "number": "id"}.get(t, t)
            t = t if t in TYPES else None
        except Exception as e:
            self.log("ollama: field_type failed for %r (%s)" % (label, e))
            return None
        with self.lock:
            self.cache[label] = t
        return t

    def choose(self, label, kind, cands, timeout=None):
        """cands: [(value, before, after)]. Returns the index the model picks, or None."""
        if not cands or not self.available():
            return None
        lines = "\n".join("%d) %s   [before: \"%s\"  after: \"%s\"]" % (i + 1, v, re.sub(r"\s+", " ", b)[-70:], re.sub(r"\s+", " ", a)[:30])
                          for i, (v, b, a) in enumerate(cands))
        try:
            ans = self._ask(CHOOSE_PROMPT.format(label=label[:120], kind=TYPES.get(kind, kind), cands=lines), timeout)
            n = int(ans.get("choice"))
            return n - 1 if 1 <= n <= len(cands) else None
        except Exception as e:
            self.log("ollama: choose failed (%s)" % e)
            return None
