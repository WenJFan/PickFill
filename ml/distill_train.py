"""Step 2 of distillation: train the small label classifier from the teacher's labels, and measure what it changes.

    python ml/distill_train.py        (needs numpy + scikit-learn; writes pickfill/labeltype_model.json, ml/results_distill.md)
"""
import json
import os
import random
import re
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(ROOT, "pickfill"), HERE, os.path.join(ROOT, "tests")]
import numpy as np  # noqa: E402
from sklearn.feature_extraction import DictVectorizer  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402

import detect  # noqa: E402
import train as T  # noqa: E402
from labeltype import LabelTyper, label_features  # noqa: E402
from synth import FIELDS, scenario  # noqa: E402

EXPECT = {"org": "org", "name": "name", "email": "email", "tel": "tel", "url": "url", "street": "street", "zip": "zip",
          "inv": "id", "po": "id", "amount": "amount", "date": "date"}


def key(s):
    return re.sub(r"\s+", " ", s.strip().lower())


def load_teacher():
    by_label = defaultdict(Counter)
    verified = {}
    with open(os.path.join(HERE, "teacher_labels.jsonl"), encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            if r.get("key") == "verify":
                for lab, t, got in r["checked"]:
                    verified[key(lab)] = got
                continue
            for lab in r.get("labels", []):
                by_label[key(lab)][r["type"]] += 1
    data, dropped = [], 0
    for lab, c in by_label.items():
        t, n = c.most_common(1)[0]
        if len(c) > 1 and n / sum(c.values()) < 0.75:      # written for several kinds of value: ambiguous, leave it out
            dropped += 1
            continue
        if lab in verified and verified[lab] != t:          # the teacher contradicted itself on this one
            dropped += 1
            continue
        data.append((lab, t))
    return data, dropped


def main():
    held = {key(l): EXPECT[f[0]] for f in FIELDS for l in f[2] + f[3]}      # validation + test labels: never trained on
    train_rows = {key(l): EXPECT[f[0]] for f in FIELDS for l in f[1]}        # the ranker's own training labels
    teacher, dropped = load_teacher()
    data = [(l, t) for l, t in teacher if l not in held]
    leaked = len(teacher) - len(data)
    data += [(l, t) for l, t in train_rows.items()]
    random.Random(0).shuffle(data)
    print("teacher labels: %d kept, %d dropped as ambiguous, %d removed because they are test/validation labels"
          % (len(teacher), dropped, leaked))
    vec = DictVectorizer()
    X = vec.fit_transform([label_features(l) for l, _ in data])
    y = [t for _, t in data]
    # choose C and the confidence threshold on the validation scenarios (their own wording and labels), end to end:
    # below the threshold PickFill keeps the rules' answer
    ranker_w = json.load(open(os.path.join(ROOT, "pickfill", "ranker_model.json"), encoding="utf-8"))
    w, alpha = ranker_w["weights"], ranker_w.get("alpha", 1.0)
    val_sc = [scenario(30_000_000 + i, "val") for i in range(200)]
    best = None
    for C in (1, 3, 10):
        clf_c = LogisticRegression(C=C, max_iter=5000).fit(X, y)
        for th in (0.3, 0.4, 0.5, 0.6, 0.7):
            detect.TYPER = export(clf_c, vec, th)
            acc = T.evaluate(T.groups(val_sc), T.model_scorer(w, alpha=alpha))["top1"]
            detect.TYPER = None
            print("  C=%-3s threshold=%.1f  validation top-1 %.3f" % (C, th, acc))
            if best is None or acc > best[0] + 1e-9:
                best = (acc, C, th, clf_c)
    _, C, th, clf = best
    model = export(clf, vec, th)
    with open(os.path.join(ROOT, "pickfill", "labeltype_model.json"), "w", encoding="utf-8") as fh:
        json.dump({"classes": model.classes, "bias": model.bias, "weights": model.w, "threshold": model.threshold,
                   "teacher": "llama3.1", "labels": len(data)}, fh, ensure_ascii=False, separators=(",", ":"))

    test = {key(l): EXPECT[f[0]] for f in FIELDS for l in f[3]}
    rule_acc = np.mean([detect.classify_field(l)[0] == t for l, t in test.items()])
    stud_acc = np.mean([(model(l) or detect.classify_field(l)[0]) == t for l, t in test.items()])
    rows = [(l, t, detect.classify_field(l)[0], model.predict(l)) for l, t in sorted(test.items())]

    # end to end: the same learned ranker, field types from rules vs. from the distilled classifier
    sc = [scenario(10_000_000 + i, "test") for i in range(400)]
    detect.TYPER = None
    r_rules = T.evaluate(T.groups(sc), T.model_scorer(w, alpha=alpha))
    detect.TYPER = model
    r_stud = T.evaluate(T.groups(sc), T.model_scorer(w, alpha=alpha))
    detect.TYPER = None
    demo_r = T.evaluate(T.demo_groups(), T.model_scorer(w, alpha=alpha))
    detect.TYPER = model
    demo_s = T.evaluate(T.demo_groups(), T.model_scorer(w, alpha=alpha))
    detect.TYPER = None

    out = ["# Distillation: a small label classifier taught by llama3.1", "",
           "The teacher (llama3.1 8B through Ollama) wrote %d labels for 13 kinds of value in 8 settings (6 English, 2 Chinese); "
           "it classified a random 200 of them back to the same kind 94%% of the time. Labels written for several kinds were "
           "dropped (%d), as were any that matched a validation or test label (%d). The student is a logistic regression over "
           "words and 3-4 character pieces, trained on %d labels; C=%s and confidence threshold %.1f chosen on the validation scenarios (below the threshold the rules' "
           "answer is kept). Size: %d KB."
           % (len(teacher) + dropped, dropped, leaked, len(data), C, th,
              os.path.getsize(os.path.join(ROOT, "pickfill", "labeltype_model.json")) // 1024), "",
           "| | Field types right (%d unseen test labels) | Top-1, new-wording test (%d tasks) | Top-1, demo scenario | Extra cost for the user |"
           % (len(test), r_rules["n"]), "|---|---|---|---|---|",
           "| Rules decide the field type | %.0f%% | %.1f%% | %.0f%% | none |" % (100 * rule_acc, 100 * r_rules["top1"], 100 * demo_r["top1"]),
           "| Distilled classifier decides | %.0f%% | **%.1f%%** | %.0f%% | none (a small file, < 1 ms) |"
           % (100 * stud_acc, 100 * r_stud["top1"], 100 * demo_s["top1"]),
           "| llama3.1 decides at run time (from ml/eval_llm.py) | 100% | 96.7% | – | ~5 GB model, ~2.2 s per field |", "",
           "## Test labels", "", "| Label | Expected | Rules | Distilled (confidence) |", "|---|---|---|---|"]
    for l, t, r, (p, conf) in rows:
        out.append("| %s | %s | %s | %s (%.2f) |" % (l, t, r, p or "→ rules", conf))
    with open(os.path.join(HERE, "results_distill.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")
    print("\n".join(out))


def export(clf, vec, threshold):
    names = vec.get_feature_names_out()
    W = clf.coef_.T
    weights = {n: [round(float(v), 4) for v in row] for n, row in zip(names, W) if np.abs(row).max() >= 0.01}
    return LabelTyper({"classes": list(clf.classes_), "bias": [round(float(b), 4) for b in clf.intercept_],
                       "weights": weights, "threshold": threshold})


if __name__ == "__main__":
    main()
