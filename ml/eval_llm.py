"""Does a local language model (through Ollama) make PickFill's suggestions better, and how long does it take?

    python ml\\eval_llm.py --models llama3.1 gemma4:12b        (or double-click eval_llm.bat)

Runs on the new-wording test scenarios from ml/synth.py and compares, for each model:
  1. the learned ranker alone (no language model),
  2. + the language model deciding what kind of value each field label wants,
  3. + the language model choosing among the top values when the ranker is unsure.
Prints a table and writes ml/results_llm.md. Needs only Ollama running; no numpy or scikit-learn.
"""
import argparse
import os
import re
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "pickfill"), HERE]
import rankml  # noqa: E402
from detect import Field, build_lines, find_entities  # noqa: E402
from llm import Ollama  # noqa: E402
from synth import FIELDS, scenario  # noqa: E402

EXPECT = {"org": "org", "name": "name", "email": "email", "tel": "tel", "url": "url", "street": "street", "zip": "zip",
          "inv": "id", "po": "id", "amount": "amount", "date": "date"}
LABEL_TYPE = {lab: EXPECT[f[0]] for f in FIELDS for lab in f[3]}   # test labels -> the type they really ask for


def norm(v):
    return re.sub(r"[^0-9a-z@]", "", (v or "").lower())


def entities(sources):
    ents, n = [], len(sources)
    for k, (name, raw) in enumerate(sources):
        for e in find_entities(build_lines(raw)):
            e.win, e.z = name, 1 - k / n
            ents.append(e)
    return ents


def run(model_name, tasks, ranker, max_rerank, timeout):
    llm = Ollama(model=model_name, timeout=timeout)
    if not llm.available():
        return None
    llm._ask("Reply with JSON {\"ok\": 1}", 120)          # load the model before timing anything
    t_type = []
    types = {}
    for lab in sorted({t[2] for t in tasks}):
        t0 = time.time()
        types[lab] = llm.field_type(lab, timeout=30)
        t_type.append((time.time() - t0) * 1000)
    type_acc = sum(types[lab] == LABEL_TYPE.get(lab) for lab in types) / len(types)
    base = typed = reranked = 0
    t_choose, n_unsure, n_asked, fixed, broken = [], 0, 0, 0, 0
    for ents, truth, lab in tasks:
        top0 = rankml.rank(ents, Field(lab), ranker)
        base += bool(top0) and norm(top0[0].value) == norm(truth)
        t = types.get(lab)
        f = Field(lab, kind=t) if t and t != "text" else Field(lab)
        top = rankml.rank(ents, f, ranker)
        ok = bool(top) and norm(top[0].value) == norm(truth)
        typed += ok
        if not rankml.confident(top) and n_asked < max_rerank:
            n_unsure += 1
            seen, cands = set(), []
            for e in sorted(ents, key=lambda e: -e.sc):
                if norm(e.value) not in seen:
                    seen.add(norm(e.value))
                    cands.append(e)
                if len(cands) == 5:
                    break
            n_asked += 1
            t0 = time.time()
            i = llm.choose(lab, f.type, [(e.value, e.before, e.after) for e in cands], timeout=30)
            t_choose.append((time.time() - t0) * 1000)
            if i is not None:
                now = norm(cands[i].value) == norm(truth)
                fixed += now and not ok
                broken += ok and not now
                ok = now
        reranked += ok
    n = len(tasks)
    return {"model": model_name, "type_acc": type_acc, "types": types, "base": base / n, "typed": typed / n,
            "reranked": reranked / n, "unsure": n_unsure, "fixed": fixed, "broken": broken,
            "ms_type": statistics.median(t_type), "ms_choose": statistics.median(t_choose) if t_choose else 0.0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=["llama3.1", "gemma4:12b"])
    ap.add_argument("--scenarios", type=int, default=150)
    ap.add_argument("--max-rerank", type=int, default=200)
    ap.add_argument("--timeout", type=float, default=2.0)
    a = ap.parse_args()
    ranker = rankml.Model.load()
    print("building %d test scenarios..." % a.scenarios)
    tasks = []
    for i in range(a.scenarios):
        sources, fields = scenario(10_000_000 + i, "test")
        ents = entities(sources)
        tasks += [(ents, truth, lab) for lab, truth in fields]
    rows = []
    for m in a.models:
        print("evaluating %s ..." % m)
        try:
            r = run(m, tasks, ranker, a.max_rerank, a.timeout)
        except Exception as e:
            print("  %s failed: %s (often: not enough memory for this model; see the Ollama log)" % (m, e))
            continue
        if r is None:
            print("  %s is not available in Ollama (is Ollama running? `ollama list`)" % m)
            continue
        rows.append(r)
        print("  field types right: %.0f%%   top-1: %.1f%% -> %.1f%% (types) -> %.1f%% (choosing when unsure)   "
              "median %.0f ms per type, %.0f ms per choice" % (100 * r["type_acc"], 100 * r["base"], 100 * r["typed"],
                                                               100 * r["reranked"], r["ms_type"], r["ms_choose"]))
    if not rows:
        return
    out = ["# PickFill + a local language model (Ollama)", "",
           "New-wording test set: %d field-filling tasks from %d scenarios. Ranker: the learned model in "
           "pickfill/ranker_model.json." % (len(tasks), a.scenarios), "",
           "| Model | Field types right | Top-1: ranker alone | + model decides field type | + model chooses when unsure "
           "| Unsure cases asked | Fixed / broken | Time per type question | Time per choice |",
           "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        out.append("| %s | %.0f%% | %.1f%% | %.1f%% | **%.1f%%** | %d | %d / %d | %.0f ms | %.0f ms |" % (
            r["model"], 100 * r["type_acc"], 100 * r["base"], 100 * r["typed"], 100 * r["reranked"], r["unsure"],
            r["fixed"], r["broken"], r["ms_type"], r["ms_choose"]))
    out += ["", "## Field types the models gave", "", "| Label | Expected | " + " | ".join(r["model"] for r in rows) + " |",
            "|---|---|" + "---|" * len(rows)]
    for lab in sorted(rows[0]["types"]):
        out.append("| %s | %s | %s |" % (lab, LABEL_TYPE.get(lab), " | ".join(str(r["types"].get(lab)) for r in rows)))
    with open(os.path.join(HERE, "results_llm.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")
    print("\n".join(out))
    print("\nwrote ml\\results_llm.md")


if __name__ == "__main__":
    main()
