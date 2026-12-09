"""Distillation, second try: ask the local language model for *words*, not whole labels.

    python ml\\distill_words.py [--model llama3.1]        (or double-click distill_words.bat)

For each kind of value, the teacher lists words and short phrases that, inside a form label, point to that kind of value
("due", "expires", "到期" -> date; "dial", "cell", "手机" -> phone). It is asked several times, in English and Chinese,
and a word only counts when the teacher keeps giving it for the same kind. The examples in the prompt avoid every word of
the test labels, so the test stays fair. Writes ml/teacher_words.jsonl (resumable).
About 5-15 minutes with an 8B model.
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "pickfill")]
from llm import TYPES, Ollama  # noqa: E402

OUT = os.path.join(HERE, "teacher_words.jsonl")

PROMPT = """You are building a keyword list for recognising form fields.
List {n} different words or short phrases (1 to 3 words) that, when they appear in a form field's label, show that the
field asks for: {desc}.
Include synonyms, abbreviations, informal words and verbs (for example "call" or "dial" suggest a phone number,
"due" or "expires" suggest a date). Only include words that would NOT usually point to a different kind of value.
{lang}
Answer with JSON only: {{"words": ["...", "..."]}}"""

LANGS = [("en", "Write them in English, lower case."), ("zh", "Write them in Simplified Chinese.")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="llama3.1")
    ap.add_argument("--rounds", type=int, default=3)
    a = ap.parse_args()
    llm = Ollama(model=a.model, timeout=300)
    if not llm.available():
        print("Ollama is not running, or %s is not installed (`ollama list`)." % a.model)
        return
    done = set()
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as fh:
            done = {json.loads(line)["key"] for line in fh if line.strip()}
    jobs = [(t, lang, r) for t in TYPES for lang in LANGS for r in range(a.rounds)]
    todo = [j for j in jobs if "%s|%s|%d" % (j[0], j[1][0], j[2]) not in done]
    print("teacher: %s   requests: %d (%d already done)" % (a.model, len(jobs), len(jobs) - len(todo)))
    t0 = time.time()
    for k, (t, (code, lang), r) in enumerate(todo):
        n = 50 if code == "en" else 30
        try:
            out = llm._post("/api/generate", {"model": a.model, "prompt": PROMPT.format(n=n, desc=TYPES[t], lang=lang),
                                              "stream": False, "format": "json", "keep_alive": "30m",
                                              "options": {"temperature": 0.8, "seed": 100 + r, "num_predict": 900}}, 300)
            ws = json.loads(out.get("response") or "{}").get("words", [])
            ws = [str(w).strip().lower()[:40] for w in ws if isinstance(w, str) and str(w).strip()]
        except Exception as e:
            print("  skipped %s %s round %d: %s" % (t, code, r, e))
            continue
        with open(OUT, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"key": "%s|%s|%d" % (t, code, r), "type": t, "lang": code, "words": ws}, ensure_ascii=False) + "\n")
        el = time.time() - t0
        print("  [%d/%d] %-6s %s round %d: %2d words   (%.0f min left)" % (k + 1, len(todo), t, code, r + 1, len(ws),
                                                                       el / (k + 1) * (len(todo) - k - 1) / 60))
    print("done: %s" % OUT)


if __name__ == "__main__":
    main()
