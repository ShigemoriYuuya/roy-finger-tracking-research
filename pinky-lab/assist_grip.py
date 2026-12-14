"""PINKY_WIP 02H: offline grip holding / release comparison (REVIEW_OPUS_5_5_02G 2.1, 3 and 4). Synthetic only.

  python -B assist_grip.py run  <out.json> [--seeds 3,101,...] [--jobs N]   compute every case / seed / formula
  python -B assist_grip.py report <out.json>                                text tables from the stored results
  python -B assist_grip.py table <out.json>                                 compact matrices for the report
  python -B assist_grip.py shift                                            open-reference drift sweep (supplement)

Each case: the 10 s calibration (02H calibrator) of both hands from the same synthetic person, then 4 grips per
finger on a fresh input. Every formula and setting sees exactly the same frames. Two scorings:
  old (02G): assist_eval.metrics / together on the calibrated-frame curl F/T (kept for comparison)
  new (02H): assist_score on the curl of the candidate pose measured with the synthetic device's KNOWN open pose
             and axis (scoring only; never fed to the corrector), so an uncalibrated or skipped finger is still
             measured (its candidate is the sent pose itself).
Test thresholds (fixed before the runs; NOT VRChat's): grip 0.85, open 0.15, 100 ms, one input update = 11 ms.
"""
import json
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import median

import assist_calib as C
import assist_core as K
import assist_eval as E
import assist_scenarios as S
import assist_score as R

SETTINGS = [("無補正", 0, 0), ("D25 L50", 25, 50), ("D25 L75", 25, 75), ("D25 L90", 25, 90), ("D25 L100", 25, 100),
            ("D0 L100", 0, 100), ("D50 L50", 50, 50), ("D50 L100", 50, 100), ("D100 L100", 100, 100)]
FORMS = ("A", "B", "C")
SEED_FIRST = 3                                   # the 02G seed
SEEDS_MORE = (101, 202, 303, 404, 505)           # fixed before the 02H runs, never tuned
CASES = S.EVALUATION + S.EVALUATION_02H
UPDATE_MS = 11.                                  # synthetic input period (one input update)


def truth_curl(joints, hand, finger):
    """Test-only curl of a candidate pose in the synthetic device's known frame (o, u, T)."""
    d = C.SYN[hand][finger]
    ang = {}
    for j in K.FINGER[finger]["joints"]:
        r = K.split(d["o"][j], d["u"][j], joints[j])
        if r is None:
            return None
        ang[j] = r[0]
    return K.curl(ang, d["T"])


def run_case(name, seed, open_shift=None, settings=None):
    calib_sims, ev_builder = S.evaluation(name)
    profs, cal = E.calibrate_for(calib_sims, seed)
    ev = ev_builder(0.)
    if open_shift is not None:                    # supplement: the same case with another open-reference drift
        for sim, _ in ev.values():
            sim.open_shift = open_shift
    settings = settings or SETTINGS
    st = C.SyntheticStream({k: v[0] for k, v in ev.items()}, seed=seed + 100)
    total = max((p[-1]["next_open"][1] for _, p in ev.values() if p), default=8000) + 200
    frames = [f for f in st.frames_until(total) if f.rng == "1"]
    tg = C.syn_targets()
    series = {}            # (form, label, hand, finger) -> {"new": [(t, v)], "old": [(t, cu, raw, status, why)]}
    status = {}
    for f in frames:
        for finger in K.FINGERS:
            key = (f.hand, finger, "1")
            sent_j = {j: tuple(f.sent[j][3:]) for j in K.FINGER[finger]["joints"]}
            raw_new = truth_curl(sent_j, f.hand, finger)
            th = E.input_angles(f.sent, finger, profs.get(key))
            raw_old = K.curl(th, tg[key]) if th else None
            for form in FORMS:
                for label, D, L in settings:
                    if label == "無補正" and form != "A":
                        continue
                    ctl = dict(K.DEFAULT_CONTROL, deadZone=D, level=L)
                    r = K.correct_finger(f.sent, finger, ctl, profs.get(key), tg.get(key), formula=form, aux=False)
                    if r["status"] == "ok":
                        new, old = truth_curl(r["joints"], f.hand, finger), K.curl(r["F"], tg[key])
                    elif r["status"] == "pass":
                        new, old = raw_new, raw_old
                    else:
                        new, old = raw_new, None
                    s = series.setdefault((form, label, f.hand, finger), {"new": [], "old": []})
                    s["new"].append((f.t, new))
                    s["old"].append((f.t, old, raw_old, r["status"], r.get("why", "")))
                    cnt = status.setdefault((form, label, f.hand, finger), {})
                    cnt[r["status"]] = cnt.get(r["status"], 0) + 1
    out = {"case": name, "seed": seed, "frames": len(frames),
           "calibration": {f"{h}|{fi}": {"ok": v["ok"], "why": v["why"]} for (h, fi, _), v in cal.results.items()},
           "used": cal.used, "rows": {}}
    raw = {(h, fi): series[("A", "無補正", h, fi)]["new"] for h in K.HANDS for fi in K.FINGERS}
    for (form, label, hand, finger), s in series.items():
        ph = ev[(hand, finger)][1]
        row = {"status": status[(form, label, hand, finger)],
               "old": E.metrics(s["old"], ph),
               "trials": R.trial_scores(s["new"], ph) if ph else [],
               "still": None}
        row["old_unscored"] = sum(1 for p in ph if all(x[1] is None for x in s["old"]
                                                       if p["open"][0] <= x[0] < p["next_open"][1]))
        row["old_none_frames"] = sum(1 for x in s["old"] if x[1] is None)
        row["new_none_frames"] = sum(1 for _, v in s["new"] if v is None)
        if not ph:                                 # a finger that does not move: false grips over the whole input
            up = R.runs(s["new"], lambda v: v >= R.GRIP)
            row["still"] = {"frames": sum(1 for _, v in s["new"] if v is not None and v >= R.GRIP),
                            "stable": sum(1 for x in up if x[1] - x[0] >= R.STABLE_MS)}
        # release delay against the same trial without correction
        if ph:
            raw_tr = R.trial_scores(raw[(hand, finger)], ph)
            for a, b in zip(row["trials"], raw_tr):
                ra, rb = a["release"].get("stable"), b["release"].get("stable")
                a["release"]["raw_stable"] = rb
                a["release"]["extra"] = None if ra is None or rb is None else ra - rb
        out["rows"][f"{form}|{label}|{hand}|{finger}"] = row
    for form in FORMS:
        for label, _, _ in settings:
            if label == "無補正" and form != "A":
                continue
            for hand in K.HANDS:
                pr, pp = ev[(hand, "ring")][1], ev[(hand, "pinky")][1]
                if not pr or not pp:
                    continue
                sr, sp = series[(form, label, hand, "ring")], series[(form, label, hand, "pinky")]
                out["rows"][f"{form}|{label}|{hand}|both"] = {
                    "new": R.together(sr["new"], sp["new"], pr, pp),
                    "old": E.together(sr["old"], sp["old"], pr, pp)}
    return out


def _job(arg):
    return run_case(*arg)


def cmd_run(path, seeds, jobs):
    tasks = [(c, s) for s in seeds for c in CASES]
    with ProcessPoolExecutor(max_workers=jobs) as ex:
        res = list(ex.map(_job, tasks))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps({"seeds": list(seeds), "settings": SETTINGS, "forms": FORMS, "runs": res},
                                     ensure_ascii=False, separators=(",", ":"), allow_nan=True), encoding="utf8")
    print(f"{len(res)} runs written")
    return 0


# ---------------------------------------------------------------- aggregation
def rows_of(runs, case=None, seeds=None):
    for r in runs:
        if (case is None or r["case"] == case) and (seeds is None or r["seed"] in seeds):
            yield r


def agg(runs, form, label, hand, finger):
    """Totals over the given runs for one candidate / hand / finger (new scoring and the 02G scoring)."""
    t = {"trials": 0, "evaluated": 0, "stable": 0, "reached": 0, "drops": 0, "regrips": 0, "longest": [],
         "ratio": [], "t_stable": [], "first": [], "rel": [], "notrel": 0, "rel_unevaluated": 0, "rerise": 0,
         "extra": [], "false_any": 0, "false_stable": 0, "residual": [], "level": [], "shallow": 0,
         "shallow_stable": 0, "old_reach": 0, "old_breaks": 0, "old_false": 0, "old_notrel": 0, "old_rel": [],
         "still_frames": 0, "still_stable": 0, "status": {}, "old_unscored": 0, "old_none_frames": 0,
         "new_none_frames": 0}
    for r in runs:
        row = r["rows"].get(f"{form}|{label}|{hand}|{finger}")
        if row is None:
            continue
        for k, v in row["status"].items():
            t["status"][k] = t["status"].get(k, 0) + v
        for k in ("old_unscored", "old_none_frames", "new_none_frames"):
            t[k] += row.get(k, 0)
        if row["still"] is not None:
            t["still_frames"] += row["still"]["frames"]
            t["still_stable"] += row["still"]["stable"]
        o = row["old"]
        if o.get("n"):
            t["old_reach"] += o["reach"]
            t["old_breaks"] += o["breaks"]
            t["old_false"] += o["false"]
            t["old_notrel"] += o["not_released"]
            t["old_rel"] += o["release"]
        for tr in row["trials"]:
            h, rl, fg = tr["hold"], tr["release"], tr["false"]
            if tr["intent"] == "shallow":
                t["shallow"] += 1
                if h.get("evaluated"):
                    t["level"].append(tr["level"] - tr["target"])
                    t["shallow_stable"] += h["stable"]
            else:
                t["trials"] += 1
                if h.get("evaluated"):
                    t["evaluated"] += 1
                    t["stable"] += h["stable"]
                    t["reached"] += h["reached"]
                    t["drops"] += h["drops"]
                    t["regrips"] += h["regrips"]
                    t["longest"].append(h["longest"])
                    t["ratio"].append(h["ratio"])
                    if h["t_stable"] is not None:
                        t["t_stable"].append(h["t_stable"])
            if not rl.get("evaluated"):
                t["rel_unevaluated"] += 1
            else:
                if rl["first"] is not None:
                    t["first"].append(rl["first"])
                if rl["stable"] is None:
                    t["notrel"] += 1
                else:
                    t["rel"].append(rl["stable"])
                t["rerise"] += rl["rerise"]
                if rl.get("raw_stable") is not None:
                    t["extra"].append(math.inf if rl["stable"] is None else rl["extra"])
            if fg.get("evaluated"):
                t["false_any"] += fg["any"]
                t["false_stable"] += fg["stable"]
            if tr["residual"] is not None:
                t["residual"].append(tr["residual"])
    return t


def agg_both(runs, form, label, hand):
    t = {"pairs": 0, "common": 0, "evaluated": 0, "stable": 0, "old": 0, "old_n": 0}
    for r in runs:
        row = r["rows"].get(f"{form}|{label}|{hand}|both")
        if row is None:
            continue
        t["old"] += row["old"].get("both", 0)
        t["old_n"] += row["old"].get("n", 0)
        for x in row["new"]:
            t["pairs"] += 1
            if x["common"] is None:
                continue
            t["common"] += 1
            if x.get("evaluated"):
                t["evaluated"] += 1
                t["stable"] += x["stable"]
    return t


def candidates():
    yield "A", "無補正"
    for form in FORMS:
        for label, _, _ in SETTINGS[1:]:
            yield form, label


def f0(v):
    return "-" if v is None else f"{v:.0f}"


def med(v):
    return median(v) if v else None


def p95(v):
    return R.pctl(v, .95)


def fmt_ms(v):
    return "-" if v is None else ("inf" if v == math.inf else f"{v:.0f}")


def report(data, seeds=None, out=print):
    runs = list(rows_of(data["runs"], seeds=seeds))
    cases = [c for c in CASES if any(r["case"] == c for r in runs)]
    out(f"seeds {sorted({r['seed'] for r in runs})}; runs {len(runs)}; formulas {', '.join(FORMS)}; "
        f"test thresholds grip {R.GRIP} open {R.OPEN} for {R.STABLE_MS:.0f} ms; one input update {UPDATE_MS:.0f} ms")
    for case in cases:
        cr = list(rows_of(runs, case))
        out(f"\n## {case}")
        cal = {}
        for r in cr:
            for k, v in r["calibration"].items():
                cal.setdefault(k, [0, 0])[0 if v["ok"] else 1] += 1
        out("   calibration ok/failed per finger over seeds: "
            + "  ".join(f"{k.replace('|', ' ')} {a}/{b}" for k, (a, b) in sorted(cal.items())))
        for hand in K.HANDS:
            for finger in K.FINGERS:
                base = agg(cr, "A", "無補正", hand, finger)
                head = f"   {hand:5s} {finger:5s}"
                if base["trials"] == 0 and base["shallow"] == 0:
                    out(f"{head}: does not move. frames >= {R.GRIP} / >=100 ms episodes per candidate:")
                    out("      " + "  ".join(f"{fm}{lab.replace(' ', '')} {agg(cr, fm, lab, hand, finger)['still_frames']}"
                                            f"/{agg(cr, fm, lab, hand, finger)['still_stable']}"
                                            for fm, lab in candidates()))
                    continue
                out(f"{head}: n {base['trials'] or base['shallow']} trials. stable = new criterion; old reach/breaks ="
                    f" 02G; rel = ms to a 100 ms open stretch (median / worst), notrel = not released, extra = p95 of"
                    f" (candidate - uncorrected) release ms; false = open holds with any / 100 ms >= {R.GRIP}")
                for fm, lab in candidates():
                    a = agg(cr, fm, lab, hand, finger)
                    stt = a["status"]
                    sk = f" skip {stt.get('skip', 0)}" if stt.get("skip") else ""
                    if a["shallow"]:
                        out(f"      {fm} {lab:9s} intended {a['shallow']}: stable grips {a['shallow_stable']}  "
                            f"level - intent median {med(a['level']):+.3f} worst {max(a['level'], key=abs):+.3f}  "
                            f"rel {f0(med(a['rel']))}/{fmt_ms(max(a['rel'] + ([math.inf] if a['notrel'] else []), default=None))}"
                            f" notrel {a['notrel']} extra p95 {fmt_ms(p95(a['extra']))}{sk}")
                        continue
                    out(f"      {fm} {lab:9s} stable {a['stable']}/{a['evaluated']}"
                        f"{'' if a['evaluated'] == a['trials'] else f' (unevaluated {a['trials'] - a['evaluated']})'}"
                        f"  old reach {a['old_reach']} breaks {a['old_breaks']}  drops {a['drops']} regrips {a['regrips']}"
                        f" longest {f0(min(a['longest'], default=None))}ms ratio {min(a['ratio'], default=0):.2f}"
                        f"  rel {f0(med(a['rel']))}/{fmt_ms(max(a['rel'] + ([math.inf] if a['notrel'] else []), default=None))}"
                        f" first {f0(med(a['first']))} notrel {a['notrel']} rerise {a['rerise']}"
                        f" extra p95 {fmt_ms(p95(a['extra']))}  false {a['false_any']}/{a['false_stable']}"
                        f"  resid {max(a['residual'], default=0):.2f}{sk}")
        for hand in K.HANDS:
            b0 = agg_both(cr, "A", "無補正", hand)
            if not b0["pairs"]:
                continue
            out(f"   {hand:5s} both : trial pairs {b0['pairs']}, with a common hold window {b0['common']}. "
                "stable together (new) / old 02G count:")
            out("      " + "  ".join(f"{fm}{lab.replace(' ', '')} {agg_both(cr, fm, lab, hand)['stable']}/"
                                    f"{agg_both(cr, fm, lab, hand)['old']}" for fm, lab in candidates()))
    return runs


def coverage(data, seeds=None, out=print):
    """REVIEW_OPUS_5_5_02G 3 priority 1-4: evaluable / not evaluated / passed-through per setting. The status does
    not depend on the formula; A is shown."""
    runs = list(rows_of(data["runs"], seeds=seeds))
    out(f"\nCoverage (seeds {sorted({r['seed'] for r in runs})}): frames computed (ok) / passed through (pass: D0 L0,"
        " the sent pose itself) / skipped (skip: uncalibrated or no target -> the candidate is the sent pose);")
    out("new = trials scored by the new scoring (known synthetic frame; every frame measurable, None frames listed);")
    out("old = 02G scoring: trials with no score at all and frames without a curl (they were silently not counted)")
    for case in CASES:
        cr = list(rows_of(runs, case))
        lines = []
        for hand in K.HANDS:
            for finger in K.FINGERS:
                cells = []
                for lab in ("無補正", "D25 L50", "D25 L90"):
                    a = agg(cr, "A", lab, hand, finger)
                    st = a["status"]
                    n = a["trials"] + a["shallow"]
                    cells.append(f"{lab} {st.get('ok', 0)}/{st.get('pass', 0)}/{st.get('skip', 0)} new {a['evaluated'] + a['shallow']}"
                                 f"/{n} (None {a['new_none_frames']}) old-unscored {a['old_unscored']}/{n} "
                                 f"(None {a['old_none_frames']})")
                a = agg(cr, "A", "D25 L50", hand, finger)
                if a["status"].get("skip", 0) or a["old_none_frames"] or a["new_none_frames"]:
                    lines.append(f"   {hand:5s} {finger:5s}: " + "  |  ".join(cells))
        out(f"  {case}: " + ("every finger computed in every frame (no skip, no missing curl)" if not lines else ""))
        for x in lines:
            out(x)


def verdict(data, seeds=None, out=print):
    """REVIEW_OPUS_5_5_02G 4 conditions per candidate, over every case and seed given. Nothing is relaxed."""
    runs = list(rows_of(data["runs"], seeds=seeds))
    out(f"\nConditions per candidate (seeds {sorted({r['seed'] for r in runs})}):")
    out("  G55  stable grips in '両指不足' (55 %), all 4 fingers, and stable together, vs uncorrected")
    out("  REL  no case / finger with more not-released trials than uncorrected (incl. open reference +6 deg)")
    out("  FAL  no case / finger with more false grips (any frame and 100 ms) than uncorrected, incl. still fingers")
    out("  DLY  p95 of the extra release time against the same uncorrected trial <= one input update (11 ms),")
    out("       not-released trials counted as infinite; both over all trials and in the worst single case")
    out("  SHA  intended shallow grip: no more stable grips than uncorrected")
    base = {}
    for case in CASES:
        cr = list(rows_of(runs, case))
        for hand in K.HANDS:
            for finger in K.FINGERS:
                base[(case, hand, finger)] = agg(cr, "A", "無補正", hand, finger)
    res = {}
    for fm, lab in candidates():
        g = sum(agg(list(rows_of(runs, "両指不足")), fm, lab, h, f)["stable"] for h in K.HANDS for f in K.FINGERS)
        gn = sum(agg(list(rows_of(runs, "両指不足")), fm, lab, h, f)["evaluated"] for h in K.HANDS for f in K.FINGERS)
        gb = sum(agg_both(list(rows_of(runs, "両指不足")), fm, lab, h)["stable"] for h in K.HANDS)
        gbn = sum(agg_both(list(rows_of(runs, "両指不足")), fm, lab, h)["common"] for h in K.HANDS)
        rel_bad, fal_bad, sha_bad, extra, worst = [], [], [], [], (None, None)
        for case in CASES:
            cr = list(rows_of(runs, case))
            ce = [x for h in K.HANDS for fi in K.FINGERS for x in agg(cr, fm, lab, h, fi)["extra"]]
            if ce and (worst[0] is None or p95(ce) > worst[0]):
                worst = (p95(ce), case)
            for hand in K.HANDS:
                for finger in K.FINGERS:
                    a, b = agg(cr, fm, lab, hand, finger), base[(case, hand, finger)]
                    if a["notrel"] > b["notrel"]:
                        rel_bad.append(f"{case} {hand} {finger} {a['notrel']}>{b['notrel']}")
                    if any(a[k] > b[k] for k in ("false_any", "false_stable", "still_frames", "still_stable")):
                        fal_bad.append(f"{case} {hand} {finger}")
                    if a["shallow_stable"] > b["shallow_stable"]:
                        sha_bad.append(f"{case} {hand} {finger} {a['shallow_stable']}")
                    extra += a["extra"]
        d95 = p95(extra)
        res[(fm, lab)] = {"G55": (g, gn, gb, gbn), "REL": rel_bad, "FAL": fal_bad, "DLY": d95, "DLYW": worst,
                          "SHA": sha_bad}
    b = res[("A", "無補正")]["G55"]
    for (fm, lab), v in res.items():
        g, gn, gb, gbn = v["G55"]
        ok = {"G55": (g > b[0] and gb >= b[2]) if (fm, lab) != ("A", "無補正") else None,
              "REL": not v["REL"], "FAL": not v["FAL"],
              "DLY": v["DLY"] is not None and v["DLY"] <= UPDATE_MS and v["DLYW"][0] <= UPDATE_MS,
              "SHA": not v["SHA"]}
        mark = lambda k: "-" if ok[k] is None else ("ok" if ok[k] else "NG")
        out(f"  {fm} {lab:9s} G55 {g}/{gn} together {gb}/{gbn} [{mark('G55')}]  REL [{mark('REL')}] "
            f"{len(v['REL'])}  FAL [{mark('FAL')}] {len(v['FAL'])}  DLY p95 {fmt_ms(v['DLY'])} ms, worst case "
            f"{fmt_ms(v['DLYW'][0])} ms [{mark('DLY')}]"
            f"  SHA [{mark('SHA')}]")
        if v["DLYW"][0] is not None and v["DLYW"][0] > UPDATE_MS:
            out(f"        DLY: worst case {v['DLYW'][1]}")
        for k in ("REL", "FAL", "SHA"):
            for x in v[k][:6]:
                out(f"        {k}: {x}")
            if len(v[k]) > 6:
                out(f"        {k}: ... {len(v[k]) - 6} more")
    return res


KEY_CANDIDATES = [("A", "無補正"), ("A", "D25 L50"), ("A", "D25 L75"), ("A", "D25 L90"), ("A", "D25 L100"),
                  ("B", "D25 L75"), ("B", "D25 L90"), ("B", "D25 L100"), ("C", "D25 L90"), ("C", "D25 L100")]


def tables(data, seeds=None, out=print):
    """Compact matrices for the report (sum over both hands and fingers, then per hand)."""
    runs = list(rows_of(data["runs"], seeds=seeds))
    head = "  case" + "".join(f" | {f}{l.replace(' ', '').replace('無補正', '無')}" for f, l in KEY_CANDIDATES)
    sumf = lambda cr, f, l, k: sum(agg(cr, f, l, h, fi)[k] for h in K.HANDS for fi in K.FINGERS)
    blocks = [
        ("T1 stable grips (new) / grips, 4 fingers", lambda cr, f, l: (
            f"{sumf(cr, f, l, 'stable')}/{sumf(cr, f, l, 'trials')}" if sumf(cr, f, l, 'trials') else
            f"sh{sumf(cr, f, l, 'shallow_stable')}/{sumf(cr, f, l, 'shallow')}" if sumf(cr, f, l, 'shallow') else "-")),
        ("T2 02G reach (old) / grips, 4 fingers (same input, same calibration)", lambda cr, f, l: (
            f"{sumf(cr, f, l, 'old_reach')}/{sumf(cr, f, l, 'trials')}" if sumf(cr, f, l, 'trials') else "-")),
        ("T3 stable together (new) / pairs with a common hold window, both hands", lambda cr, f, l: (
            f"{sum(agg_both(cr, f, l, h)['stable'] for h in K.HANDS)}/{sum(agg_both(cr, f, l, h)['common'] for h in K.HANDS)}"
            if sum(agg_both(cr, f, l, h)['pairs'] for h in K.HANDS) else "-")),
        ("T4 not released (no 100 ms stretch <= 0.15 before the next grip) / trials", lambda cr, f, l: (
            f"{sumf(cr, f, l, 'notrel')}/{sumf(cr, f, l, 'trials') + sumf(cr, f, l, 'shallow')}"
            if sumf(cr, f, l, 'trials') + sumf(cr, f, l, 'shallow') else "-")),
        ("T5 extra release time vs the same uncorrected trial, p95 / max ms (inf = not released)", lambda cr, f, l: (
            (lambda e: f"{fmt_ms(p95(e))}/{fmt_ms(max(e, default=None))}")(
                [x for h in K.HANDS for fi in K.FINGERS for x in agg(cr, f, l, h, fi)["extra"]]))),
        ("T6 false grips in open holds, any frame / 100 ms, plus still-finger frames >= 0.85", lambda cr, f, l: (
            f"{sumf(cr, f, l, 'false_any')}/{sumf(cr, f, l, 'false_stable')}+{sumf(cr, f, l, 'still_frames')}")),
    ]
    for title, cell in blocks:
        out(f"\n{title}  (seeds {sorted({r['seed'] for r in runs})})")
        out(head)
        for case in CASES:
            cr = list(rows_of(runs, case))
            out(f"  {case}" + "".join(f" | {cell(cr, f, l)}" for f, l in KEY_CANDIDATES))
    out("\nPer hand and finger, '両指不足' and '開き基準のずれ（+6°）と握りの揺れ': stable / notrel / extra p95 ms")
    for case in ("両指不足", "握り終端付近で揺れる", "開き基準のずれ（+6°）と握りの揺れ"):
        cr = list(rows_of(runs, case))
        for h in K.HANDS:
            for fi in K.FINGERS:
                out(f"  {case} {h} {fi}: " + "  ".join(
                    f"{f}{l.replace(' ', '')} {agg(cr, f, l, h, fi)['stable']}/{agg(cr, f, l, h, fi)['notrel']}/"
                    f"{fmt_ms(p95(agg(cr, f, l, h, fi)['extra']))}" for f, l in KEY_CANDIDATES))


SHIFTS = (0., 3., 6., 9., 12.)


def _shift_job(arg):
    return run_case("開き基準のずれ（+6°）", arg[1], open_shift=arg[0],
                    settings=[s for s in SETTINGS if s[0] in ("無補正", "D25 L75", "D25 L90", "D25 L100")])


def cmd_shift(seeds=(SEED_FIRST,) + SEEDS_MORE, jobs=8):
    """Supplement: how much open-reference drift each formula tolerates (55 % input, 4 grips, both hands)."""
    with ProcessPoolExecutor(max_workers=jobs) as ex:
        res = list(ex.map(_shift_job, [(sh, sd) for sh in SHIFTS for sd in seeds]))
    print("Open-reference drift sweep: the '開き基準のずれ' case with the drift added to every joint of the evaluation")
    print(f"input (calibration without drift). Seeds {list(seeds)}; 4 fingers x 4 grips per seed. Values: not released"
          " / trials, and the worst late-open residual curl. Supplementary, not one of the review's conditions.")
    labels = [("A", "無補正")] + [(f, l) for f in FORMS for l in ("D25 L75", "D25 L90", "D25 L100")]
    print("  drift  " + "  ".join(f"{f}{l.replace(' ', '')}" for f, l in labels))
    for sh in SHIFTS:
        runs = [r for r, (a, _) in zip(res, [(sh2, sd) for sh2 in SHIFTS for sd in seeds]) if a == sh]
        cells = []
        for f, l in labels:
            n = nr = 0
            resid = 0.
            for h in K.HANDS:
                for fi in K.FINGERS:
                    a = agg(runs, f, l, h, fi)
                    n += a["trials"]
                    nr += a["notrel"]
                    resid = max(resid, max(a["residual"], default=0.))
            cells.append(f"{nr}/{n} {resid:.2f}")
        print(f"  {sh:4.0f}°  " + "  ".join(cells))
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) >= 2 and argv[0] == "run":
        seeds = (SEED_FIRST,) + SEEDS_MORE
        jobs = 8
        for i, a in enumerate(argv):
            if a == "--seeds":
                seeds = tuple(int(x) for x in argv[i + 1].split(","))
            if a == "--jobs":
                jobs = int(argv[i + 1])
        return cmd_run(argv[1], seeds, jobs)
    if len(argv) >= 2 and argv[0] == "table":
        data = json.loads(Path(argv[1]).read_text(encoding="utf8"))
        tables(data, seeds=(SEED_FIRST,))
        tables(data)
        return 0
    if argv and argv[0] == "shift":
        return cmd_shift()
    if len(argv) >= 2 and argv[0] == "report":
        data = json.loads(Path(argv[1]).read_text(encoding="utf8"))
        print("# 1. The 02G seed only (seed 3)")
        report(data, seeds=(SEED_FIRST,))
        coverage(data, seeds=(SEED_FIRST,))
        verdict(data, seeds=(SEED_FIRST,))
        print("\n# 2. The untuned seeds fixed before the runs, together with seed 3")
        report(data)
        coverage(data)
        verdict(data)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
