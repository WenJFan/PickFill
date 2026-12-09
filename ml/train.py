"""Train the PickFill ranker and compare it with the hand-written rules.

    python ml/train.py [--train 3000] [--test 600]

Writes pickfill/ranker_model.json (the weights PickFill loads) and ml/results.md (the comparison table).
Needs numpy and scikit-learn here; PickFill itself does not.
"""
import argparse
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "pickfill"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402
from sklearn.feature_extraction import DictVectorizer  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402

import detect  # noqa: E402
import rankml  # noqa: E402
from detect import Field, build_lines, find_entities  # noqa: E402
from synth import scenario  # noqa: E402

CENTROIDS = None


def teacher_labels():
    """Labels written by the teacher model, without validation and test labels: [(label, kind)]."""
    from synth import FIELDS
    held = {l.lower() for f in FIELDS for l in f[2] + f[3]}
    out = []
    tl = os.path.join(HERE, "teacher_labels.jsonl")
    if os.path.exists(tl):
        for line in open(tl, encoding="utf-8"):
            r = json.loads(line)
            out += [(l, r["type"]) for l in r.get("labels", []) if l.lower() not in held]
    return out


def use_teacher_labels():
    """The teacher's labels also become training labels, so the ranker meets labels the rules get wrong and learns when to
    trust the meaning-based features. ID labels are left out: the teacher mixes invoice, PO and order numbers."""
    import synth
    labels = teacher_labels()
    kinds = ("org", "name", "email", "tel", "url", "street", "zip", "amount", "date")
    synth.EXTRA = {k: [l for l, t in labels if t == k] for k in kinds}
    return sum(len(v) for v in synth.EXTRA.values())


def build_centroids():
    """Mean embedding of the training labels of each kind of value (the ranker's own training labels plus the labels the
    teacher model wrote). Validation and test labels are never used."""
    import embed
    from synth import FIELDS
    rankml.EMB = embed.Embedder.load()
    if rankml.EMB is None:
        return None
    expect = {"org": "org", "name": "name", "email": "email", "tel": "tel", "url": "url", "street": "street", "zip": "zip",
              "inv": "id", "po": "id", "amount": "amount", "date": "date"}
    labels = [(l, expect[f[0]]) for f in FIELDS for l in f[1]] + teacher_labels()
    sums = {}
    for l, t in labels:
        v = rankml.EMB.vector(l)
        if v:
            acc = sums.setdefault(t, [0.0] * len(v) + [0])
            for i, x in enumerate(v):
                acc[i] += x
            acc[-1] += 1
    cents = {}
    for t, acc in sums.items():
        v = [x / acc[-1] for x in acc[:-1]]
        n = sum(x * x for x in v) ** .5
        cents[t] = [round(x / n, 5) for x in v]
    return cents


NUMERIC = {"emb_type", "emb_best", "emb_ctx", "bias", "match", "ctx", "stale", "other", "z", "dup", "kv", "hit_local", "hit_above", "hit_after", "hit_label_local",
           "starts_line", "owner"}


def is_word(k):
    return ":" in k and not k.startswith("ty:")


def scaled(f, alpha):
    return {k: (v * alpha if is_word(k) else v) for k, v in f.items()}


def norm(v):
    return re.sub(r"[^0-9a-z@]", "", (v or "").lower())


def entities(sources):
    ents, n = [], len(sources)
    for k, (name, raw) in enumerate(sources):
        for e in find_entities(build_lines(raw)):
            e.win, e.z = name, 1 - k / n
            ents.append(e)
    return ents


def groups(scenarios, slim=False):
    """One group per (scenario, field): all candidate values with their features, and which ones are correct."""
    out = []
    for sources, fields in scenarios:
        ents = entities(sources)
        counts, owner = rankml._dups(ents), rankml.owner_tokens(ents)
        for label, truth in fields:
            f = Field(label)
            feats = [rankml.features(e, f, counts[rankml._norm(e.value)], 1.0, owner, CENTROIDS) for e in ents]
            ys = [int(norm(e.value) == norm(truth)) for e in ents]
            out.append({"label": label, "truth": truth, "field": f, "ents": None if slim else ents, "feats": feats, "y": ys})
    return out


def top_values(scores, ents, k=3):
    order = sorted(range(len(ents)), key=lambda i: -scores[i])
    seen, top = set(), []
    for i in order:
        v = norm(ents[i].value)
        if v not in seen:
            seen.add(v)
            top.append(v)
        if len(top) == k:
            break
    return top


def evaluate(gs, scorer):
    n = len(gs)
    ans = sum(1 for g in gs if any(g["y"]))
    t1 = t3 = 0
    for g in gs:
        tops = scorer(g)
        t = norm(g["truth"])
        t1 += bool(tops) and tops[0] == t
        t3 += t in tops[:3]
    return {"n": n, "answerable": ans, "top1": t1 / n, "top3": t3 / n, "top1_ans": t1 / max(ans, 1), "top3_ans": t3 / max(ans, 1)}


def rule_scorer(g):
    top = detect.rank(g["ents"], g["field"])
    return [norm(e.value) for e in top]


def model_scorer(w, numeric_only=False, alpha=1.0):
    def s(g):
        sc = []
        for f in g["feats"]:
            f = scaled(f, alpha)
            sc.append(sum(v * w.get(k, 0.0) for k, v in f.items() if not numeric_only or not is_word(k)))
        return top_values(sc, g["ents"])
    return s


def train(gs, C=1.0, numeric_only=False, alpha=1.0):
    X, y = [], []
    for g in gs:
        for f, lab in zip(g["feats"], g["y"]):
            f = {k: v for k, v in f.items() if not is_word(k)} if numeric_only else scaled(f, alpha)
            X.append(f)
            y.append(lab)
    vec = DictVectorizer()
    Xm = vec.fit_transform(X)
    # rare word features only add noise: keep features seen at least 3 times
    keep = np.asarray((Xm != 0).sum(axis=0)).ravel() >= 3
    Xm = Xm[:, keep]
    names = np.array(vec.get_feature_names_out())[keep]
    clf = LogisticRegression(C=C, max_iter=3000, class_weight="balanced", fit_intercept=False)
    clf.fit(Xm, y)
    return {n: round(float(c), 4) for n, c in zip(names, clf.coef_[0]) if abs(c) >= 0.005}


def demo_groups():
    """The hand-written demo scenario from tests/test_detect.py, laid out like the recording, as an extra test."""
    from test_detect import FIELDS, WINDOWS, ocr_like
    sources = [(n, ocr_like(t)) for n, t in WINDOWS.items()]
    return groups([(sources, [(lab, want) for lab, _, want in FIELDS])])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", type=int, default=3000)
    ap.add_argument("--test", type=int, default=600)
    ap.add_argument("--embed", action="store_true", help="add embedding features (needs models/potion-base-8M)")
    ap.add_argument("--teacher", action="store_true", help="also train on labels written by the teacher model")
    a = ap.parse_args()
    global CENTROIDS
    CENTROIDS = build_centroids() if a.embed else None
    print("embedding features:", "on (%d kinds)" % len(CENTROIDS) if CENTROIDS else "off")
    if a.teacher:
        print("teacher labels used as extra training labels:", use_teacher_labels())
    t0 = time.time()
    tr = groups((scenario(i, "train") for i in range(a.train)), slim=True)
    te = groups([scenario(10_000_000 + i, "test") for i in range(a.test)])
    te_in = groups([scenario(20_000_000 + i, "train") for i in range(a.test)])   # unseen scenarios, familiar wording
    va = groups([scenario(30_000_000 + i, "val") for i in range(a.test // 2)])     # tuning set, its own wording
    demo = demo_groups()
    print("built %d / %d / %d groups in %.0fs" % (len(tr), len(te), len(te_in), time.time() - t0))

    # choose regularisation C and word-feature scale alpha on the validation set, which uses its own wording
    best = None
    for C in (0.3, 1.0, 3.0):
        for alpha in (0.25, 0.5, 1.0):
            w = train(tr, C, alpha=alpha)
            acc = evaluate(va, model_scorer(w, alpha=alpha))["top1"]
            print("  C=%-4s alpha=%-4s val top-1 %.3f" % (C, alpha, acc))
            if best is None or acc > best[0]:
                best = (acc, C, alpha)
    _, C, alpha = best
    w_full = train(tr, C, alpha=alpha)
    w_num = train(tr, C, numeric_only=True)

    rows = []
    for name, gs in [("Test: new wording", te), ("Test: familiar wording", te_in), ("Demo scenario (hand-made)", demo)]:
        r_rule = evaluate(gs, rule_scorer)
        r_num = evaluate(gs, model_scorer(w_num, True))
        r_ml = evaluate(gs, model_scorer(w_full, alpha=alpha))
        rows.append((name, r_rule, r_num, r_ml))
        print("%-28s rules %.3f/%.3f   ML numeric %.3f/%.3f   ML full %.3f/%.3f   (answerable %d/%d)" % (
            name, r_rule["top1"], r_rule["top3"], r_num["top1"], r_num["top3"], r_ml["top1"], r_ml["top3"],
            r_rule["answerable"], r_rule["n"]))

    # per field type on the new-wording test set
    per = {}
    for g in te:
        per.setdefault(g["field"].type if g["field"].type != "text" else "text (" + g["label"] + ")", []).append(g)

    model = {"version": 1, "trained": time.strftime("%Y-%m-%d"), "C": C, "alpha": alpha, "train_groups": len(tr), "weights": w_full}
    if CENTROIDS:
        model["centroids"] = CENTROIDS
    with open(os.path.join(ROOT, "pickfill", "ranker_model.json"), "w", encoding="utf-8") as fh:
        json.dump(model, fh, ensure_ascii=False, separators=(",", ":"))

    top_w = sorted(w_full.items(), key=lambda kv: -abs(kv[1]))
    with open(os.path.join(HERE, "results.md"), "w", encoding="utf-8") as fh:
        fh.write("# PickFill ranker: rules vs. learned model\n\n")
        fh.write("Trained on %d synthetic field-filling tasks (%d scenarios); logistic regression, C=%s, word-feature scale %s, "
                 "%d weights. C and the scale were chosen on a separate validation set with its own wording.\n\n"
                 % (len(tr), a.train, C, alpha, len(w_full)))
        fh.write("Top-1 = the number-1 suggestion is the correct value. Top-3 = the correct value is among 1, 2, 3.\n\n")
        fh.write("| Test set | Tasks | Rules top-1 | Rules top-3 | ML (rule features only) top-1 | ML (full) top-1 | ML (full) top-3 |\n")
        fh.write("|---|---|---|---|---|---|---|\n")
        for name, r1, r2, r3 in rows:
            fh.write("| %s | %d | %.1f%% | %.1f%% | %.1f%% | **%.1f%%** | %.1f%% |\n" % (
                name, r1["n"], 100 * r1["top1"], 100 * r1["top3"], 100 * r2["top1"], 100 * r3["top1"], 100 * r3["top3"]))
        fh.write("\nCeiling: the correct value was detected at all in %.1f%% of the new-wording tasks.\n\n"
                 % (100 * rows[0][1]["answerable"] / rows[0][1]["n"]))
        fh.write("## Top-1 by field type (new wording)\n\n| Field type | Tasks | Rules | ML |\n|---|---|---|---|\n")
        for t, gs in sorted(per.items()):
            fh.write("| %s | %d | %.0f%% | %.0f%% |\n" % (t, len(gs), 100 * evaluate(gs, rule_scorer)["top1"],
                                                    100 * evaluate(gs, model_scorer(w_full, alpha=alpha))["top1"]))
        fh.write("\n## Largest learned weights\n\n| Feature | Weight |\n|---|---|\n")
        for k, val in top_w[:30]:
            fh.write("| `%s` | %+.2f |\n" % (k, val))
    print("wrote pickfill/ranker_model.json (%d weights) and ml/results.md in %.0fs" % (len(w_full), time.time() - t0))


if __name__ == "__main__":
    main()
