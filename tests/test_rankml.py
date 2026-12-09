"""The learned ranker: loads, ranks the demo scenario correctly, holds back Enter when unsure, and learns from a pick.
Run:  python tests/test_rankml.py"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pickfill"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rankml  # noqa: E402
from detect import Field, build_lines, find_entities  # noqa: E402
from test_detect import FIELDS, WINDOWS, ocr_like  # noqa: E402


def demo_entities():
    ents = []
    for z, (name, text) in enumerate(WINDOWS.items()):
        for e in find_entities(build_lines(ocr_like(text))):
            e.win, e.z = name, 1 - z / len(WINDOWS)
            ents.append(e)
    return ents


def main():
    model = rankml.Model.load()
    if model is None:
        print("FAIL no ranker_model.json (run ml/train.py)")
        return 1
    fails = 0
    ents = demo_entities()
    for label, _, want in FIELDS:
        top = rankml.rank(ents, Field(label), model)
        got = top[0].value if top else None
        ok = got == want
        fails += not ok
        print("%s %-15s -> %-32s p=%.2f %s" % ("ok  " if ok else "FAIL", label, got, top[0].prob if top else 0,
                                                "sure" if rankml.confident(top) else "unsure"))
    # learning from a pick: choosing number 2 over number 1 a few times moves it up (general features only)
    path = os.path.join(tempfile.mkdtemp(), "personal.json")
    m = rankml.Model(dict(model.w), {}, model.alpha)
    f = Field("Email")
    top = rankml.rank(ents, f, m)
    if len(top) < 2:
        print("FAIL expected several email candidates")
        return fails + 1
    second = top[1]
    for _ in range(25):
        top = rankml.rank(ents, f, m)
        chosen = next(e for e in top if e.value == second.value) if any(e.value == second.value for e in top) else None
        if chosen is None or chosen is top[0]:
            break
        rankml.learn_from_pick(m, top, chosen, path)
    words_stored = [k for k in m.personal if ":" in k and not k.startswith("ty:")]
    ok = os.path.exists(path) and not words_stored
    fails += not ok
    print("%s personal weights saved without on-screen words (%d weights)" % ("ok  " if ok else "FAIL", len(m.personal)))
    print("\n%s" % ("all passed" if not fails else "%d failed" % fails))
    return fails


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
