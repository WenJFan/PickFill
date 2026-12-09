"""Word meaning from a small pretrained embedding model (model2vec potion-base-8M, distilled from BGE), with no extra
libraries: a WordPiece tokenizer in plain Python and the token vectors stored as int8 (models/potion-base-8M/embed.bin).

A text's vector is the mean of its token vectors, normalized, as model2vec does. Cosine similarity between two such
vectors says how close their meanings are ("reach you" is close to "phone", "deadline" to "date").
"""
import array
import json
import math
import os
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(os.path.dirname(HERE), "models", "potion-base-8M")


def _is_punct(ch):
    cp = ord(ch)
    if 33 <= cp <= 47 or 58 <= cp <= 64 or 91 <= cp <= 96 or 123 <= cp <= 126:
        return True
    return unicodedata.category(ch).startswith("P")


def _is_cjk(ch):
    cp = ord(ch)
    return 0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF or 0xF900 <= cp <= 0xFAFF or 0x20000 <= cp <= 0x2FA1F


def basic_tokens(text):
    """BERT's basic tokenizer: lower case, strip accents, split on spaces and punctuation, CJK characters on their own."""
    text = unicodedata.normalize("NFD", (text or "").lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    out, cur = [], ""
    for ch in text:
        if ch.isspace():
            if cur:
                out.append(cur)
            cur = ""
        elif _is_punct(ch) or _is_cjk(ch):
            if cur:
                out.append(cur)
            out.append(ch)
            cur = ""
        else:
            cur += ch
    if cur:
        out.append(cur)
    return out


class Embedder:
    def __init__(self, vocab, dim, data, scales):
        self.vocab, self.dim, self.data, self.scales = vocab, dim, data, scales
        self.cache = {}

    @classmethod
    def load(cls, model_dir=MODEL_DIR):
        try:
            with open(os.path.join(model_dir, "embed.json"), encoding="utf-8") as fh:
                meta = json.load(fh)
            data = array.array("b")
            with open(os.path.join(model_dir, "embed.bin"), "rb") as fh:
                data.frombytes(fh.read())
            return cls({t: i for i, t in enumerate(meta["vocab"])}, meta["dim"], data, meta["scales"])
        except Exception:
            return None

    def wordpiece(self, word):
        if word in self.vocab:
            return [word]
        pieces, start = [], 0
        while start < len(word):
            end, cur = len(word), None
            while start < end:
                sub = word[start:end] if start == 0 else "##" + word[start:end]
                if sub in self.vocab:
                    cur = sub
                    break
                end -= 1
            if cur is None:
                return ["[UNK]"]
            pieces.append(cur)
            start = end
        return pieces

    def tokens(self, text):
        return [p for w in basic_tokens(text) for p in self.wordpiece(w)]

    def vector(self, text):
        """Normalized mean of the token vectors, as a list of floats (empty list if no known token)."""
        if text in self.cache:
            return self.cache[text]
        ids = [self.vocab[t] for t in self.tokens(text) if t in self.vocab and t != "[UNK]"]
        v = [0.0] * self.dim
        d = self.dim
        for i in ids:
            s = self.scales[i]
            row = self.data[i * d:(i + 1) * d]
            for k in range(d):
                v[k] += row[k] * s
        n = math.sqrt(sum(x * x for x in v))
        out = [x / n for x in v] if n > 0 else []
        if len(self.cache) < 20000:
            self.cache[text] = out
        return out


def cosine(a, b):
    if not a or not b:
        return 0.0
    return sum(x * y for x, y in zip(a, b))
