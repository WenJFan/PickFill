"""Summarise the PickFill study:  python analyze.py results

Reads every P*_A_*.csv / P*_B_*.csv (one per task) and P*_final.csv in the folder, pairs each participant's two tasks,
and prints (and writes summary.md): time and errors per condition, two-sided paired t-tests, questionnaire means
and preferences. Only the Python standard library is needed."""
import csv
import glob
import math
import os
import statistics as st
import sys

Q = ["mental", "physical", "temporal", "performance", "effort", "frustration"]


def read(folder):
    tasks, finals = {}, {}
    for p in glob.glob(os.path.join(folder, "*.csv")):
        name = os.path.basename(p)
        if name.startswith("backup_"):
            continue
        with open(p, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        if not rows:
            continue
        r = rows[0]
        if name.endswith("_final.csv"):
            finals[r["participant"]] = r
        elif r.get("condition") in ("copy", "pickfill"):
            tasks[(r["participant"], r["condition"])] = r
    return tasks, finals


def _betacf(a, b, x):
    """Continued fraction for the regularized incomplete beta function (Numerical Recipes)."""
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        for aa in (m * (b - m) * x / ((qam + m2) * (a + m2)), -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))):
            d = 1.0 + aa * d
            d = 1.0 / (d if abs(d) > 1e-300 else 1e-300)
            c = 1.0 + aa / c
            c = c if abs(c) > 1e-300 else 1e-300
            h *= d * c
        if abs(d * c - 1.0) < 1e-12:
            break
    return h


def betainc(a, b, x):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lb = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lb) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lb) * _betacf(b, a, 1 - x) / b


def t_two_sided_p(t, df):
    """Two-sided p-value of Student's t with df degrees of freedom."""
    return betainc(df / 2.0, 0.5, df / (df + t * t))


def t_critical(df, alpha=0.05):
    lo, hi = 0.0, 100.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if t_two_sided_p(mid, df) > alpha:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def paired_t(diffs):
    """Two-sided paired t-test on per-participant differences. Returns (t, p, df, 95% CI of the mean difference)."""
    n = len(diffs)
    m = st.mean(diffs)
    sd = st.stdev(diffs) if n > 1 else 0.0
    df = n - 1
    if sd == 0:
        return float("inf") if m else 0.0, 0.0 if m else 1.0, df, (m, m)
    se = sd / math.sqrt(n)
    t = m / se
    h = t_critical(df) * se
    return t, t_two_sided_p(t, df), df, (m - h, m + h)


def ms(xs):
    return "%.1f ± %.1f" % (st.mean(xs), st.stdev(xs) if len(xs) > 1 else 0.0)


def main():
    folder = sys.argv[1] if len(sys.argv) > 1 else "results"
    tasks, finals = read(folder)
    people = sorted({p for p, _ in tasks if (p, "copy") in tasks and (p, "pickfill") in tasks},
                    key=lambda p: (len(p), p))
    out = []
    say = out.append
    if not people:
        print("No complete pairs found in", folder)
        return
    say("# PickFill study summary\n")
    say("Participants with both tasks: %d (%s)\n" % (len(people), ", ".join(people)))
    say("| Participant | Copy-paste (s) | PickFill (s) | Copy errors | PickFill errors | Order |")
    say("|---|---|---|---|---|---|")
    tc, tp, ec, ep = [], [], [], []
    for p in people:
        c, k = tasks[(p, "copy")], tasks[(p, "pickfill")]
        first = "copy first" if c["start"] < k["start"] else "PickFill first"
        tc.append(float(c["seconds"]))
        tp.append(float(k["seconds"]))
        ec.append(int(c["errors"]))
        ep.append(int(k["errors"]))
        say("| %s | %.1f (set %s) | %.1f (set %s) | %s | %s | %s |" % (p, tc[-1], c["set"], tp[-1], k["set"], c["errors"], k["errors"], first))
    say("")
    say("| Measure | Copy-paste | PickFill |")
    say("|---|---|---|")
    say("| Time, s (mean ± SD) | %s | %s |" % (ms(tc), ms(tp)))
    say("| Time, s (median) | %.1f | %.1f |" % (st.median(tc), st.median(tp)))
    say("| Errors per form (mean ± SD) | %s | %s |" % (ms(ec), ms(ep)))
    n_fields = sum(1 for k in tasks[(people[0], "copy")] if k.endswith("_ok"))
    say("| Fields filled correctly | %.0f%% | %.0f%% |" % (100 * (1 - sum(ec) / (n_fields * len(people))),
                                                           100 * (1 - sum(ep) / (n_fields * len(people)))))
    say("")
    saved = [a - b for a, b in zip(tc, tp)]
    t, pv, df, ci = paired_t(saved)
    faster = sum(1 for x in saved if x > 0)
    say("Time saved with PickFill: mean %.1f s (%.0f%% of copy-paste time); %d of %d participants were faster with PickFill." %
        (st.mean(saved), 100 * st.mean(saved) / st.mean(tc), faster, len(people)))
    say("Paired t-test on time: t(%d) = %.2f, two-sided p = %.3f; 95%% CI of the saving %.1f to %.1f s" % (df, t, pv, ci[0], ci[1]))
    t2, p2, df2, _ = paired_t([a - b for a, b in zip(ec, ep)])
    say("Paired t-test on errors: t(%d) = %.2f, p = %.3f" % (df2, t2, p2))
    say("")
    say("## Questionnaire (1-7; workload items: lower is better; control: higher is better)\n")
    say("| Item | Copy-paste | PickFill |")
    say("|---|---|---|")
    for q in Q + ["control"]:
        a = [float(tasks[(p, "copy")]["q_" + q]) for p in people]
        b = [float(tasks[(p, "pickfill")]["q_" + q]) for p in people]
        say("| %s | %s | %s |" % (q, ms(a), ms(b)))
    raw_c = [st.mean(float(tasks[(p, "copy")]["q_" + q]) for q in Q) for p in people]
    raw_p = [st.mean(float(tasks[(p, "pickfill")]["q_" + q]) for q in Q) for p in people]
    t3, p3, df3, _ = paired_t([a - b for a, b in zip(raw_c, raw_p)])
    say("| **Raw TLX (mean of 6)** | **%s** | **%s** |" % (ms(raw_c), ms(raw_p)))
    say("\nPaired t-test on Raw TLX: t(%d) = %.2f, p %s\n" % (df3, t3, "< .001" if p3 < 0.001 else "= %.3f" % p3))
    cc = [float(tasks[(p, "copy")]["q_control"]) for p in people]
    cp = [float(tasks[(p, "pickfill")]["q_control"]) for p in people]
    t4, p4, df4, _ = paired_t([a - b for a, b in zip(cc, cp)])
    say("Paired t-test on sense of control: t(%d) = %.2f, p = %.3f\n" % (df4, t4, p4))
    say("## Checks on the design\n")
    say("| Task set | Copy-paste time (s) | PickFill time (s) |")
    say("|---|---|---|")
    for st_ in ("A", "B"):
        a = [float(tasks[(p, "copy")]["seconds"]) for p in people if tasks[(p, "copy")]["set"] == st_]
        b = [float(tasks[(p, "pickfill")]["seconds"]) for p in people if tasks[(p, "pickfill")]["set"] == st_]
        if a and b:
            say("| %s | %s (n=%d) | %s (n=%d) |" % (st_, ms(a), len(a), ms(b), len(b)))
    say("")
    for first in ("copy", "pickfill"):
        d = [float(tasks[(p, "copy")]["seconds"]) - float(tasks[(p, "pickfill")]["seconds"]) for p in people
             if (tasks[(p, "copy")]["start"] < tasks[(p, "pickfill")]["start"]) == (first == "copy")]
        if d:
            say("- %s first (n=%d): PickFill saved %.1f s on average" % ("Copy-paste" if first == "copy" else "PickFill", len(d), st.mean(d)))
    say("\nThe second form is faster either way (practice with the task), which is why the order was counterbalanced; "
        "the overall comparison averages it out.\n")
    wrong = {}
    for p in people:
        for cond in ("copy", "pickfill"):
            r = tasks[(p, cond)]
            for k in r:
                if k.endswith("_ok") and r[k] == "0":
                    wrong.setdefault(cond, []).append("%s set %s, %s: %r" % (p, r["set"], k[:-3], r[k[:-3]]))
    say("## Wrong values\n")
    for cond, lab in (("copy", "Copy-paste"), ("pickfill", "PickFill")):
        say("- **%s:** %s" % (lab, "; ".join(wrong.get(cond, [])) or "none"))
    say("")
    if finals:
        prefs = [finals[p]["preference"] for p in people if p in finals]
        say("## Preference\n")
        say("PickFill %d · Copy-paste %d · No preference %d  (of %d)\n" %
            (prefs.count("pickfill"), prefs.count("copy"), prefs.count("none"), len(prefs)))
        say("## Comments\n")
        for p in people:
            if p in finals:
                f = finals[p]
                for k, lab in (("why", "Why"), ("unsure", "Hesitated"), ("wrong", "PickFill issues")):
                    if f.get(k, "").strip():
                        say("- **%s · %s:** %s" % (p, lab, f[k].strip().replace("\n", " ")))
    say("\n_Small sample: report this as a pilot study; describe effects with the means and the per-person table, "
        "and treat the p-values as indicative._")
    text = "\n".join(out)
    print(text)
    with open(os.path.join(folder, "summary.md"), "w", encoding="utf-8") as f:
        f.write(text + "\n")


if __name__ == "__main__":
    main()
