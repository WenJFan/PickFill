"""How often PickFill should hold back Enter, and how many silent mistakes that prevents.

    python ml/gate.py        (after ml/train.py; appends a table to ml/results.md)"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "pickfill"), HERE, os.path.join(HERE, "..", "tests")]
import rankml  # noqa: E402
import train as T  # noqa: E402
from detect import Field  # noqa: E402
from synth import scenario  # noqa: E402


def main(n=300):
    m = rankml.Model.load()
    rows = []
    for i in range(n):
        sources, fields = scenario(10_000_000 + i, "test")
        ents = T.entities(sources)
        for label, truth in fields:
            top = rankml.rank(ents, Field(label), m)
            ok = bool(top) and T.norm(top[0].value) == T.norm(truth)
            rows.append((ok, top[0].prob if top else 0.0, top[1].prob if len(top) > 1 else 0.0))
    out = ["", "## When Enter is allowed to fill (new-wording test set, %d tasks)" % len(rows), "",
           "PickFill fills on Enter only when the model is sure; otherwise the user presses 1, 2, 3 or clicks.", "",
           "| Rule for \"sure\" | Sure on | Correct when sure | Silent mistakes (all tasks) |", "|---|---|---|---|",
           "| always (no gate) | 100%% | %.1f%% | %.1f%% |" % (100 * sum(r[0] for r in rows) / len(rows),
                                                          100 * sum(not r[0] for r in rows) / len(rows))]
    for mp, mg in ((0.8, 0.5), (0.9, 0.7), (0.95, 0.9)):
        s = [r for r in rows if r[1] >= mp and r[1] - r[2] >= mg]
        mark = " **(used)**" if (mp, mg) == (0.9, 0.7) else ""
        out.append("| top ≥ %.2f and lead ≥ %.2f%s | %.0f%% | %.1f%% | %.1f%% |" % (
            mp, mg, mark, 100 * len(s) / len(rows), 100 * sum(r[0] for r in s) / max(1, len(s)),
            100 * sum(not r[0] for r in s) / len(rows)))
    with open(os.path.join(HERE, "results.md"), "a", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")
    print("\n".join(out))


if __name__ == "__main__":
    main()
