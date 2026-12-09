"""Step 1 of distillation: let a local language model (the "teacher") write many different form-field labels for each kind
of value, then check a sample of them by asking it to classify them back.

    python ml\\distill_gen.py [--model llama3.1]        (or double-click distill.bat)

Writes ml/teacher_labels.jsonl. It can be stopped and started again: finished requests are not repeated.
Takes roughly 30-60 minutes with an 8B model; the computer can be used meanwhile.
Step 2 (ml/distill_train.py) trains a small label classifier from this file, so PickFill users never need the big model.
"""
import argparse
import json
import os
import random
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "pickfill")]
from llm import TYPES, Ollama  # noqa: E402

OUT = os.path.join(HERE, "teacher_labels.jsonl")
CONTEXTS_EN = ["business supplier and vendor registration forms", "online shop checkout and shipping forms",
               "job applications and HR onboarding forms", "invoices, accounting and payment forms",
               "government, bank and insurance forms", "casual sign-up and contact forms on websites"]
CONTEXTS_ZH = ["中文的企业、供应商登记表和财务表格", "中文的网购、快递、注册和求职表格"]

GEN_PROMPT = """You are helping build a dataset of form-field labels.
Write {n} different labels that real {context} use for a field that asks for: {desc}.
Vary them a lot: short and long, abbreviations, with "#" or "No.", questions such as "Where can we reach you?",
instructions such as "Enter your ...", formal and casual wording. Do not number them. {lang}
Answer with JSON only: {{"labels": ["...", "..."]}}"""


def done_keys():
    keys = set()
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as fh:
            for line in fh:
                try:
                    keys.add(json.loads(line).get("key"))
                except Exception:
                    pass
    return keys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="llama3.1")
    ap.add_argument("--per-request", type=int, default=20)
    ap.add_argument("--verify", type=int, default=200, help="how many generated labels to classify back as a check")
    a = ap.parse_args()
    llm = Ollama(model=a.model, timeout=180)
    if not llm.available():
        print("Ollama is not running, or %s is not installed (`ollama list`)." % a.model)
        return
    jobs = [(t, c, "Write them in English.") for t in TYPES for c in CONTEXTS_EN]
    jobs += [(t, c, "Write them in Simplified Chinese.") for t in TYPES for c in CONTEXTS_ZH]
    seen = done_keys()
    todo = [j for j in jobs if "%s|%s" % (j[0], j[1]) not in seen]
    print("teacher: %s   requests: %d (%d already done)" % (a.model, len(jobs), len(jobs) - len(todo)))
    t0 = time.time()
    for k, (t, ctx, lang) in enumerate(todo):
        prompt = GEN_PROMPT.format(n=a.per_request, context=ctx, desc=TYPES[t], lang=lang)
        try:
            out = llm._post("/api/generate", {"model": a.model, "prompt": prompt, "stream": False, "format": "json",
                                              "keep_alive": "30m", "options": {"temperature": 0.9, "num_predict": 700}}, 300)
            labels = json.loads(out.get("response") or "{}").get("labels", [])
            labels = [str(x).strip()[:80] for x in labels if isinstance(x, (str, int)) and str(x).strip()]
        except Exception as e:
            print("  skipped %s / %s: %s" % (t, ctx, e))
            continue
        with open(OUT, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"key": "%s|%s" % (t, ctx), "type": t, "context": ctx, "labels": labels}, ensure_ascii=False) + "\n")
        el = time.time() - t0
        print("  [%d/%d] %-6s %-55s %2d labels   (%.0f min left)" % (k + 1, len(todo), t, ctx[:55], len(labels),
                                                                     el / (k + 1) * (len(todo) - k - 1) / 60))
    # check: does the teacher classify its own labels back to the same type?
    if a.verify and "verify" not in seen:
        pool = []
        with open(OUT, encoding="utf-8") as fh:
            for line in fh:
                r = json.loads(line)
                pool += [(lab, r["type"]) for lab in r.get("labels", [])]
        random.Random(0).shuffle(pool)
        agree, checked = 0, []
        print("checking %d labels ..." % min(a.verify, len(pool)))
        for lab, t in pool[:a.verify]:
            got = llm.field_type(lab, timeout=60)
            agree += got == t
            checked.append([lab, t, got])
        with open(OUT, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"key": "verify", "checked": checked, "agree": agree}, ensure_ascii=False) + "\n")
        print("teacher agrees with itself on %d of %d labels (%.0f%%)" % (agree, len(checked), 100 * agree / max(1, len(checked))))
    print("done: %s" % OUT)


if __name__ == "__main__":
    main()
