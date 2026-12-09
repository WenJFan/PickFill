"""Learned ranking for PickFill: which on-screen value best fits the focused field.

The hand-written rules in detect.py become *features* here, next to word features learned from data
(the words around a value, and pairs of label word + context word). A logistic-regression model,
trained offline by ml/train.py on synthetic scenarios, weighs them. At run time this file needs no
numpy or scikit-learn: the model is a JSON dict of weights and scoring is a dot product.

Personalization: when the user picks a value that was not number 1, learn_from_pick() nudges a small
per-user weight table, stored locally. Only general features (type, position, cue flags) are stored,
never words from the screen.
"""
import json
import math
import os
import re

from detect import OTHER, STALE, fill_value, score as rule_score, words

HERE = os.path.dirname(os.path.abspath(__file__))
EMB = None      # embed.Embedder when the small embedding model is installed (set by the app or the training script)
_best_cache = {}
MODEL_PATH = os.path.join(HERE, "ranker_model.json")


def _norm(v):
    return re.sub(r"[^0-9a-z@]", "", (v or "").lower())


def _cue_text(ent):
    return ent.local if len(ent.local) >= 12 else ent.before


def _warn_text(ent):
    if len(ent.local) >= 3:
        return ent.local
    return re.split(r"[.!?](?:\s|$)", ent.above)[-1]


def emb_features(ent, field, centroids):
    """Meaning-based features from the embedding model: how close the field label is to this kind of value, whether this
    kind is the closest one, and how close the label is to the words around the value."""
    from embed import cosine
    text = field.label or field.desc
    lv = EMB.vector(text)
    if not lv:
        return {}
    if text not in _best_cache:
        sims = {t: cosine(lv, c) for t, c in centroids.items()}
        _best_cache[text] = (max(sims, key=sims.get), sims)
    best, sims = _best_cache[text]
    cv = EMB.vector((_cue_text(ent)[-45:] + " " + ent.after[:16]).strip())
    return {"emb_type": sims.get(ent.type, 0.0), "emb_best": float(ent.type == best), "emb_ctx": cosine(lv, cv)}


def features(ent, field, dup=1, alpha=1.0, owner=None, centroids=None):
    """Sparse features for one (field, candidate value) pair.

    alpha scales the word features: smaller values make the model lean on general features (type, cues, layout)
    and generalize better to wording it has not seen. owner is the set of name tokens of the person the sources
    are mostly about (see owner_tokens), used to tell their email from a colleague's."""
    rule_score(ent, field)                       # fills ent.ctx / stale / other / match from the rules
    ft = field.type if field else "none"
    f = {"bias": 1.0, "match": float(ent.match), "ctx": ent.ctx, "stale": float(ent.stale), "other": float(ent.other),
         "z": ent.z, "dup": min(dup, 4) / 4.0, "ty:%s>%s" % (ft, ent.type): 1.0}
    if ent.meta.get("key"):
        f["kv"] = 1.0
    label_w = set(words(field.label + " " + field.desc)) if field else set()
    local_w = set(words(ent.local[-45:]))
    above_w = set(words(ent.above[-60:]))
    after_w = set(words(ent.after[:20]))
    fw = field.words if field else set()
    f["hit_local"] = float(bool(local_w & fw))
    f["hit_above"] = float(bool(above_w & fw))
    f["hit_after"] = float(bool(after_w & fw))
    f["hit_label_local"] = float(bool(local_w & label_w))
    if len(ent.local) < 3:
        f["starts_line"] = 1.0
    if EMB is not None and centroids and field is not None:
        f.update(emb_features(ent, field, centroids))
    if owner and ent.type in ("email", "url", "name"):
        f["owner"] = float(bool(set(re.findall(r"[a-z]+", ent.value.lower())) & owner))
    near = set(words(_cue_text(ent)[-45:] + " " + ent.after[:16]))
    warn = set(words(_warn_text(ent)[-40:]))
    block = set(words(getattr(ent, "block", "")))
    a = alpha
    for w in near:
        f["c:" + w] = a                          # a word near the value, whatever the field
        f["c:%s:%s" % (ft, w)] = a               # ... and for this kind of field
    for w in warn:
        f["w:" + w] = a                          # a word in the clause just before the value
    for w in block:
        f["b:%s:%s" % (ent.type, w)] = a         # a heading a few lines up ("Bill to", "Ship to")
    for lw in label_w:
        f["lt:%s>%s" % (lw, ent.type)] = a       # label word -> kind of value (learns what "deadline" wants)
        for cw in near:
            f["p:%s|%s" % (lw, cw)] = a          # label word paired with context word (learns synonyms)
    return f


def owner_tokens(ents):
    """Name tokens of the person the sources are mostly about: the most frequent detected name."""
    c = {}
    for e in ents:
        if e.type == "name":
            k = e.value.lower()
            c[k] = c.get(k, 0) + 1
    if not c:
        return set()
    best = max(c, key=c.get)
    return set(t for t in re.findall(r"[a-z]+", best) if len(t) > 1)


class Model:
    def __init__(self, weights=None, personal=None, alpha=1.0, centroids=None):
        self.centroids = centroids or {}
        self.w = weights or {}
        self.personal = personal if personal is not None else {}
        self.alpha = alpha

    @classmethod
    def load(cls, path=MODEL_PATH, personal_path=None):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            w, alpha, cents = data["weights"], float(data.get("alpha", 1.0)), data.get("centroids")
        except Exception:
            return None
        personal = {}
        if personal_path:
            try:
                with open(personal_path, encoding="utf-8") as fh:
                    personal = json.load(fh)
            except Exception:
                personal = {}
        return cls(w, personal, alpha, cents)

    def score(self, feats):
        w, p = self.w, self.personal
        return sum(v * (w.get(k, 0.0) + p.get(k, 0.0)) for k, v in feats.items())


def _dups(ents):
    c = {}
    for e in ents:
        c[_norm(e.value)] = c.get(_norm(e.value), 0) + 1
    return c


def rank(ents, field, model):
    """Like detect.rank, but ordered by the learned model. Sets e.sc (model score) and e.prob: the model's share of belief
    that this value is the answer, among all values on screen (a softmax over the scores)."""
    counts, owner = _dups(ents), owner_tokens(ents)
    for e in ents:
        e.num = 0
        e.feats = features(e, field, counts[_norm(e.value)], model.alpha, owner, model.centroids)
        e.sc = model.score(e.feats)
    # belief per distinct value: the same value seen in two windows counts once
    best = {}
    for e in ents:
        k = _norm(e.value)
        if k not in best or e.sc > best[k].sc:
            best[k] = e
    m = max((e.sc for e in best.values()), default=0.0)
    z = sum(math.exp(e.sc - m) for e in best.values()) or 1.0
    for e in ents:
        e.prob = math.exp(best[_norm(e.value)].sc - m) / z
    top = []
    for e in sorted(best.values(), key=lambda e: -e.sc):    # runners-up: the right kind of value, or not far behind
        if not top or e.match or e.prob >= 0.002:
            top.append(e)
        if len(top) == 3:
            break
    for i, e in enumerate(top):
        e.num = i + 1
    return top


def confident(top, min_prob=0.9, margin=0.7):
    """Is number 1 clearly the answer? If not, Enter should not fill it blindly."""
    if not top:
        return False
    if len(top) == 1:
        return top[0].prob >= min_prob
    return top[0].prob >= min_prob and top[0].prob - top[1].prob >= margin


def learn_from_pick(model, top, picked, path, lr=0.3, cap=2.0):
    """The user chose `picked` over the model's number 1: a pairwise update of the personal weights."""
    if model is None or not top or picked is None or picked is top[0] or not hasattr(picked, "feats"):
        return
    best = top[0]
    keys = set(picked.feats) | set(best.feats)
    margin = picked.sc - best.sc
    g = lr / (1 + math.exp(margin))             # larger step when the model was confidently wrong
    for k in keys:
        if ":" in k and not k.startswith("ty:"):
            continue                             # word features hold bits of on-screen text: never stored
        d = picked.feats.get(k, 0.0) - best.feats.get(k, 0.0)
        if d:
            model.personal[k] = max(-cap, min(cap, model.personal.get(k, 0.0) + g * d))
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(model.personal, fh)
    except Exception:
        pass


__all__ = ["features", "Model", "rank", "confident", "learn_from_pick", "fill_value", "STALE", "OTHER"]
