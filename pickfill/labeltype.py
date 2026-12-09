"""A small classifier that says what kind of value a form-field label asks for ("Best number to reach you" -> tel).

It was distilled from a local language model (llama3.1): the big model wrote ~2,000 labels for 13 kinds of value, and
this logistic regression over words and character pieces learned from them (ml/distill_train.py). At run time it is a
dictionary of weights: no language model, no download, well under a millisecond per label.
"""
import json
import math
import os
import re

from detect import words

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.path.join(HERE, "labeltype_model.json")


def label_features(label):
    s = (label or "").lower().strip()
    f = {}
    for w in words(s):
        f["w:" + w] = 1.0
    t = " " + re.sub(r"[^0-9a-z㐀-鿿#$@]+", " ", s).strip() + " "
    for n in (3, 4):
        for i in range(len(t) - n + 1):
            g = t[i:i + n]
            if g.strip():
                f["g:" + g] = 1.0
    for ch in re.findall(r"[㐀-鿿]", s):
        f["z:" + ch] = 1.0
    for a, b in zip(s, s[1:]):
        if "㐀" <= a <= "鿿" and "㐀" <= b <= "鿿":
            f["zz:" + a + b] = 1.0
    if "#" in s or re.search(r"\bno\b\.?", s):
        f["sym:no"] = 1.0
    if "$" in s:
        f["sym:$"] = 1.0
    if s.endswith("?"):
        f["sym:?"] = 1.0
    return f


class LabelTyper:
    def __init__(self, data):
        self.classes = data["classes"]
        self.bias = data["bias"]
        self.w = data["weights"]
        self.threshold = data.get("threshold", 0.6)
        self.cache = {}

    @classmethod
    def load(cls, path=MODEL_PATH):
        try:
            with open(path, encoding="utf-8") as fh:
                return cls(json.load(fh))
        except Exception:
            return None

    def probs(self, label):
        z = list(self.bias)
        for k in label_features(label):
            row = self.w.get(k)
            if row:
                for i, v in enumerate(row):
                    z[i] += v
        m = max(z)
        e = [math.exp(v - m) for v in z]
        s = sum(e)
        return {c: v / s for c, v in zip(self.classes, e)}

    def predict(self, label):
        """(type, probability), or (None, p) when the classifier is not sure enough."""
        if label in self.cache:
            return self.cache[label]
        p = self.probs(label)
        best = max(p, key=p.get)
        out = (best if p[best] >= self.threshold else None, p[best])
        self.cache[label] = out
        return out

    def __call__(self, text):
        return self.predict(text)[0]
