"""PINKY_WIP 02I: offline release and natural-tracking comparison (REVIEW_OPUS_5_5_02H 2). Synthetic only.

  python -B assist_release.py run <out.json> [--jobs N]          base runs: every case x seed x candidate
  python -B assist_release.py variants <out.json> [--jobs N]     opening 500 ms, input period 8 ms, half-period phase
  python -B assist_release.py report <out.json> <dir>            text report + coverage.csv + verdict (matched pairs)
  python -B assist_release.py vreport <variants.json>            delay per case / hand / finger in updates and ms
  python -B assist_release.py curves                             static curve metrics (slope, loosening, levels)
  python -B assist_release.py shallow <out.json> [--jobs N]      02J: opening shift x intended shallow grip grid
  python -B assist_release.py sreport <shallow.json>             02J: unintended grips of that grid, per finger
  python -B assist_release.py kgrid <out.json> [--jobs N]        02K: B2 dead zone / level comparison grid
  python -B assist_release.py kreport <kgrid.json> <dir>         02K: paired worsening, selection table, coverage
  python -B assist_release.py lgrid <out.json> [--jobs N]        02L: B2 L75 x D0/25/50/60 and D25 L50/90/100
  python -B assist_release.py lreport <lgrid.json> <dir>         02L: completeness-aware selection, side by side

02K (REVIEW_OPUS_5_5_02J 2.2): every comparison is checked against a plan fixed in this file (PLANS: cases, seeds,
variants, settings), never against what the result file happens to contain; a whole seed, a whole case, a missing
row group or a missing both-fingers row is a problem and makes the condition unevaluated. Unintended shallow grips
are judged on 'run100' (an unbroken >= 100 ms run >= 0.85 anywhere in the hold), with 'reached' and 'held' shown
apart. The kept comparison is unevaluated whenever either side's 'kept' is unobservable (unless a known worsening
already makes it NG). Still fingers must have their row.

Each case: the 02H 10 s calibration of both hands from the same synthetic person (11 ms input), then 4 trials per
finger on a fresh input. Every candidate sees exactly the same frames. The scoring (assist_score, 02I) measures the
candidate pose in the synthetic device's KNOWN frame; continuity is by the stream's update number (serial).
Nothing here has the existing smoothing: the synthetic input goes straight to the formula.
Test thresholds (fixed before the runs; NOT VRChat's): grip 0.85, open 0.15, 100 ms. The delay limit is one
input update of the run's own period (11 ms, or 8 ms in the 8 ms variant).
"""
import csv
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

# (formula, label, D, L): REVIEW_OPUS_5_5_02H 2.2 focus list, A D25 L100 as the 02H reference
SETTINGS = [("A", "無補正", 0, 0), ("A", "D25 L100", 25, 100)]
for _f in ("B", "B2"):
    SETTINGS += [(_f, "D25 L90", 25, 90), (_f, "D25 L100", 25, 100), (_f, "D0 L100", 0, 100), (_f, "D25 L0", 25, 0),
                 (_f, "D50 L50", 50, 50), (_f, "D100 L100", 100, 100)]
SETTINGS += [("C", "D25 L100", 25, 100), ("C2", "D25 L100", 25, 100)]
RAW = ("A", "無補正")
SEEDS = (3, 101, 202, 303, 404, 505)            # the 02H seeds: 3 = 02G, the rest fixed before 02H, never tuned
CASES = S.EVALUATION + S.EVALUATION_02H + S.EVALUATION_02I
POPULATION = [c for c in CASES if c not in S.LIMIT_ONLY]
VARIANTS = {"基準（開放 250 ms・11 ms・位相 0）": {}, "開放動作 500 ms": {"release_ms": 500},
            "入力周期 8 ms": {"period": 8}, "開始位相を半周期ずらす（5.5 ms）": {"start": 5.5}}
VARIANT_CASES = ["両指不足", "揺れ（指ごとの位相、振幅が連続的に立ち上がる）", "開き基準のずれ（+6°）", "開き基準のずれ（+9°）",
                 "狭い入力域（40%）", "狭い入力域（40%）と開き基準のずれ（+6°）"]
VARIANT_SETTINGS = [s for s in SETTINGS if (s[0], s[1]) in
                    {RAW, ("B", "D25 L100"), ("B2", "D25 L100"), ("B", "D0 L100"), ("B2", "D0 L100"),
                     ("C", "D25 L100"), ("C2", "D25 L100")}]
CUES = {"grip"}                                 # intents whose hold is a full grip to score (loosening: per step)
# 02J (REVIEW_OPUS_5_5_02I 4): the shift x shallow grid, on the reference candidates and the 40 % C2 control
SHALLOW_SETTINGS = [s for s in SETTINGS if (s[0], s[1]) in
                    {RAW, ("B", "D25 L100"), ("B2", "D25 L100"), ("B2", "D0 L100"), ("C2", "D25 L100")}]
SHALLOW_CASES = S.SHALLOW_SHIFT_55 + S.SHALLOW_SHIFT_40
STATE_OK, STATE_NG, STATE_NA = "ok", "NG", "未評価"
# 02K (REVIEW_OPUS_5_5_02J 3.1): B2 dead zone / level grid. OFF, the default D25 L50 and the high levels; D50 L0 and
# D0 L50 separate the two sliders. B and C2 only as the earlier references. Saved settings / defaults unchanged.
K_SETTINGS = [RAW] + [("B2", f"D{d} L{l}", d, l) for d, l in ((25, 50), (50, 50), (25, 75), (25, 90), (25, 100),
                                                               (0, 100), (50, 0), (0, 50))]
K_SETTINGS = [s for s in SETTINGS if (s[0], s[1]) == RAW] + K_SETTINGS[1:] + \
    [s for s in SETTINGS if (s[0], s[1]) in {("B", "D25 L100"), ("C2", "D25 L100")}]
K_BASE = ["正常（不足なし）", "片指だけ不足（小指 55%、薬指は届く）", "両指不足", "狭い入力域（40%）",
          "揺れ（指ごとの位相、振幅が連続的に立ち上がる）", "通常の連続開閉（保持なし）",
          "握り切りから少しずつ緩める（100→90→80→70%）", "開放時に残る（12%）", "片指が無反応（小指が動かない）",
          "意図的な浅握り（目標の 25%）", "開き基準のずれ（+6°）", "開き基準のずれ（+9°）", "狭い入力域（40%）と開き基準のずれ（+6°）"]
K_CASES = K_BASE + SHALLOW_CASES + S.SHIFT_SMALL_02K + S.SHIFT_ONE_02K
# 02L (REVIEW_OPUS_5_5_02K1 3.2.3): B2 L75 fixed with the dead zone D0 / D25 / D50 / D60, and the existing D25 at
# L50 / L90 / L100 as controls; the same OFF, cases, inputs and seeds as 02K. No other grid, no threshold change.
L_SETTINGS = [s for s in SETTINGS if (s[0], s[1]) == RAW] + \
    [("B2", f"D{d} L75", d, 75) for d in (0, 25, 50, 60)] + [("B2", f"D25 L{l}", 25, l) for l in (50, 90, 100)]
# 02K: the plans every report checks against (cases x seeds x variants x settings), fixed here, not read from a file
PLANS = {
    "main": {"cases": CASES, "seeds": SEEDS, "variants": ("",), "settings": SETTINGS},
    "main-seed3": {"cases": CASES, "seeds": (3,), "variants": ("",), "settings": SETTINGS},
    "shallow": {"cases": SHALLOW_CASES, "seeds": SEEDS, "variants": ("",), "settings": SHALLOW_SETTINGS},
    "variants": {"cases": VARIANT_CASES, "seeds": SEEDS, "variants": tuple(VARIANTS), "settings": VARIANT_SETTINGS},
    "02k": {"cases": K_CASES, "seeds": SEEDS, "variants": ("",), "settings": K_SETTINGS},
    "02k-seed3": {"cases": K_CASES, "seeds": (3,), "variants": ("",), "settings": K_SETTINGS},
    "02l": {"cases": K_CASES, "seeds": SEEDS, "variants": ("",), "settings": L_SETTINGS},
}


def cand_key(s):
    return f"{s[0]}|{s[1]}"


def truth_angles(joints, hand, finger):
    d = C.SYN[hand][finger]
    out = {}
    for j in K.FINGER[finger]["joints"]:
        r = K.split(d["o"][j], d["u"][j], joints[j])
        if r is None:
            return None
        out[j] = r[0]
    return out


def mad(v):
    if not v:
        return None
    m = median(v)
    return median(abs(x - m) for x in v)


def run_case(name, seed, variant=None, settings=None):
    vkw = VARIANTS.get(variant or "", {}) if variant else {}
    period, start = vkw.get("period", 11), vkw.get("start", 0.)
    settings = settings or SETTINGS
    calib_sims, ev_builder = S.evaluation(name)
    profs, cal = E.calibrate_for(calib_sims, seed)          # the same 11 ms calibration for every variant
    ev = ev_builder(0., release_ms=vkw.get("release_ms"))
    st = C.SyntheticStream({k: v[0] for k, v in ev.items()}, seed=seed + 100, period=period, start=start)
    total = max((p[-1]["next_open"][1] for _, p in ev.values() if p), default=8000) + 200
    frames = [f for f in st.frames_until(total) if f.rng == "1"]
    tg = C.syn_targets()
    T = {(h, f): C.SYN[h][f]["T"] for h in K.HANDS for f in K.FINGERS}
    series, errs, angs, status = {}, {}, {}, {}
    serials = {h: set() for h in K.HANDS}
    for fr in frames:
        serials[fr.hand].add(fr.serial)
        for finger in K.FINGERS:
            key = (fr.hand, finger, "1")
            sent_j = {j: tuple(fr.sent[j][3:]) for j in K.FINGER[finger]["joints"]}
            th_in = truth_angles(sent_j, fr.hand, finger)
            y = fr.truth.get(finger, 0.)
            for form, label, D, L in settings:
                ctl = dict(K.DEFAULT_CONTROL, deadZone=D, level=L)
                r = K.correct_finger(fr.sent, finger, ctl, profs.get(key), tg.get(key), formula=form, aux=False)
                ck = (form, label, fr.hand, finger)
                cnt = status.setdefault(ck, {})
                cnt[r["status"]] = cnt.get(r["status"], 0) + 1
                th_out = truth_angles(r["joints"], fr.hand, finger) if r["status"] == "ok" else th_in
                cu = None if th_out is None else K.curl(th_out, T[(fr.hand, finger)])
                series.setdefault(ck, []).append((fr.t, cu, fr.serial))
                if th_out is not None and th_in is not None:
                    tj = T[(fr.hand, finger)]
                    errs.setdefault(ck, []).append((fr.t, [th_out[j] - y * tj[j] for j in th_out]))
                    angs.setdefault(ck, []).append((fr.t, [th_in[j] for j in th_in], [th_out[j] for j in th_out]))
    # missing updates of a hand become explicit None samples on the scheduled grid
    for ck, s in series.items():
        have = {k for _, _, k in s}
        ks = serials[ck[2]]
        if ks:
            for k in range(min(ks), max(ks) + 1):
                if k not in have:
                    s.append((start + (k - 1) * period, None, k))
        s.sort(key=lambda x: x[2])
    out = {"case": name, "seed": seed, "variant": variant or "", "period": period, "frames": len(frames),
           "calibration": {f"{h}|{fi}": {"ok": v["ok"], "why": v["why"]} for (h, fi, _), v in cal.results.items()},
           "used": cal.used, "rows": {}}
    for ck, s in series.items():
        form, label, hand, finger = ck
        ph = ev[(hand, finger)][1]
        trials = R.trial_scores(s, ph, period=period) if ph else []
        for tr, p in zip(trials, ph):
            win = p["grip"] if tr["intent"] != "track" else (p["open"][0], p["next_open"][1])
            e = [abs(x) for t, v in errs.get(ck, []) if win[0] <= t < win[1] for x in v]
            sg = [x for t, v in errs.get(ck, []) if win[0] <= t < win[1] for x in v]
            tr["err_p95"] = R.pctl(e, .95)
            tr["err_med"] = median(sg) if sg else None
            a = [(i, o) for t, i, o in angs.get(ck, []) if win[0] + 200 <= t < win[1]]
            gains = []
            for jn in range(3):
                mi, mo = mad([x[0][jn] for x in a]), mad([x[1][jn] for x in a])
                if mi and mo is not None and mi > 1e-9:
                    gains.append(mo / mi)
            tr["gain"] = median(gains) if gains else None
        row = {"status": status[ck], "trials": trials, "still": None,
               "missing": sum(1 for x in s if x[1] is None)}
        if not ph:
            up = R.runs(s, lambda v: v >= R.GRIP, period)
            row["still"] = {"frames": sum(1 for x in s if x[1] is not None and x[1] >= R.GRIP),
                            "stable": sum(1 for x in up if x[1] - x[0] >= R.STABLE_MS)}
        out["rows"][f"{form}|{label}|{hand}|{finger}"] = row
    for form, label, _, _ in settings:
        for hand in K.HANDS:
            pr, pp = ev[(hand, "ring")][1], ev[(hand, "pinky")][1]
            if not pr or not pp:
                continue
            out["rows"][f"{form}|{label}|{hand}|both"] = {
                "new": R.together(series[(form, label, hand, "ring")], series[(form, label, hand, "pinky")], pr, pp,
                                  period)}
    return out


def _job(arg):
    return run_case(*arg)


def _write(path, obj):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=True), encoding="utf8")


def cmd_run(path, jobs):
    tasks = [(c, s) for s in SEEDS for c in CASES]
    with ProcessPoolExecutor(max_workers=jobs) as ex:
        res = list(ex.map(_job, tasks, chunksize=1))
    _write(path, {"seeds": list(SEEDS), "settings": SETTINGS, "runs": res})
    print(f"{len(res)} runs written")
    return 0


def cmd_shallow(path, jobs):
    tasks = [(c, s, None, SHALLOW_SETTINGS) for s in SEEDS for c in SHALLOW_CASES]
    with ProcessPoolExecutor(max_workers=jobs) as ex:
        res = list(ex.map(_job, tasks, chunksize=1))
    _write(path, {"seeds": list(SEEDS), "settings": SHALLOW_SETTINGS, "runs": res})
    print(f"{len(res)} shallow runs written")
    return 0


def cmd_kgrid(path, jobs):
    plan = PLANS["02k"]
    tasks = [(c, s, None, plan["settings"]) for s in plan["seeds"] for c in plan["cases"]]
    with ProcessPoolExecutor(max_workers=jobs) as ex:
        res = list(ex.map(_job, tasks, chunksize=1))
    _write(path, {"plan": "02k", "seeds": list(plan["seeds"]), "settings": plan["settings"], "runs": res})
    print(f"{len(res)} 02K runs written")
    return 0


def cmd_lgrid(path, jobs):
    plan = PLANS["02l"]
    tasks = [(c, s, None, plan["settings"]) for s in plan["seeds"] for c in plan["cases"]]
    with ProcessPoolExecutor(max_workers=jobs) as ex:
        res = list(ex.map(_job, tasks, chunksize=1))
    _write(path, {"plan": "02l", "seeds": list(plan["seeds"]), "settings": plan["settings"], "runs": res})
    print(f"{len(res)} 02L runs written")
    return 0


def cmd_variants(path, jobs):
    tasks = [(c, s, v, VARIANT_SETTINGS) for v in VARIANTS for s in SEEDS for c in VARIANT_CASES]
    with ProcessPoolExecutor(max_workers=jobs) as ex:
        res = list(ex.map(_job, tasks, chunksize=1))
    _write(path, {"seeds": list(SEEDS), "settings": VARIANT_SETTINGS, "runs": res})
    print(f"{len(res)} variant runs written")
    return 0


# ---------------------------------------------------------------- matched comparison
_EXPECTED = {}


def expected(case):
    """Planned trials per (hand, finger) of one case, from the scenario itself (02J, REVIEW_OPUS_5_5_02I 4)."""
    if case not in _EXPECTED:
        _, evb = S.evaluation(case)
        _EXPECTED[case] = {k: len(v[1]) for k, v in evb(0.).items()}
    return _EXPECTED[case]


def _runs_checked(runs, cases, problems, plan):
    """Runs of the cases, once per (case, seed, variant) of the fixed plan (02K: the plan's seeds and variants,
    never the ones found in `runs`). A duplicate, a run outside the plan or a planned run that is absent is a
    problem, never silently skipped. `cases` None = every case of the plan."""
    cases = set(plan["cases"]) if cases is None else set(cases)
    outside = cases - set(plan["cases"])
    for c in sorted(outside):
        problems.append(f"予定外のケース: {c}")
    seeds, variants = set(plan["seeds"]), set(plan["variants"])
    seen = set()
    for r in runs:
        if r["case"] not in cases:
            continue
        key = (r["case"], r["seed"], r.get("variant", ""))
        if r["seed"] not in seeds or key[2] not in variants:
            problems.append(f"予定外: {key[0]} seed {key[1]} {key[2]}".rstrip())
            continue
        if key in seen:
            problems.append(f"重複: {key[0]} seed {key[1]} {key[2]}".rstrip())
            continue
        seen.add(key)
        yield r
    for c in sorted(cases - outside):
        for sd in sorted(seeds):
            for v in sorted(variants):
                if (c, sd, v) not in seen:
                    problems.append(f"欠落: {c} seed {sd} {v}".rstrip())


def pairs(runs, cand, cases=None, problems=None, plan=None):
    """Yield (case, seed, variant, hand, finger, i, cand_trial, raw_trial, period) for every planned trial, matched
    by index. 02J: a missing row, a trial count that differs from the plan or between the two, a duplicate or an
    absent run is appended to `problems` (the caller marks the metric unevaluated), never dropped silently."""
    if plan is None:
        raise ValueError("pairs needs the fixed plan (02K): the planned runs are never taken from the results")
    problems = [] if problems is None else problems
    for r in _runs_checked(runs, cases, problems, plan):
        exp = expected(r["case"])
        for h in K.HANDS:
            for f in K.FINGERS:
                a = r["rows"].get(f"{cand[0]}|{cand[1]}|{h}|{f}")
                b = r["rows"].get(f"{RAW[0]}|{RAW[1]}|{h}|{f}")
                where = f"{r['case']} seed {r['seed']} {h} {f}"
                if a is None or b is None:
                    problems.append(f"行なし: {where}")
                    continue
                n = exp.get((h, f), 0)
                if n == 0 and (a.get("still") is None or b.get("still") is None):
                    problems.append(f"静止の比較欄なし: {where}")      # 02K: a still finger's row must be complete
                    continue
                if len(a["trials"]) != n or len(b["trials"]) != n:
                    problems.append(f"試行数 {len(a['trials'])}/{len(b['trials'])}（予定 {n}）: {where}")
                    continue
                for i, (x, y) in enumerate(zip(a["trials"], b["trials"])):
                    yield r["case"], r["seed"], r.get("variant", ""), h, f, i, x, y, r["period"]


def both_pairs(runs, cand, cases, problems=None, plan=None, ident=False):
    """Both-finger pairs (candidate, OFF). 02L1: ident=True yields (case, seed, variant, hand, index, x, y)."""
    if plan is None:
        raise ValueError("both_pairs needs the fixed plan (02K)")
    problems = [] if problems is None else problems
    for r in _runs_checked(runs, cases, problems, plan):
        exp = expected(r["case"])
        for h in K.HANDS:
            nr, npk = exp.get((h, "ring"), 0), exp.get((h, "pinky"), 0)
            n = min(nr, npk) if nr and npk else 0
            a = r["rows"].get(f"{cand[0]}|{cand[1]}|{h}|both")
            b = r["rows"].get(f"{RAW[0]}|{RAW[1]}|{h}|both")
            where = f"{r['case']} seed {r['seed']} {h} both"
            if not n:
                continue
            if a is None or b is None:
                problems.append(f"行なし: {where}")
                continue
            if len(a["new"]) != n or len(b["new"]) != n:
                problems.append(f"組数 {len(a['new'])}/{len(b['new'])}（予定 {n}）: {where}")
                continue
            for i, (x, y) in enumerate(zip(a["new"], b["new"])):
                yield (r["case"], r["seed"], r.get("variant", ""), h, i, x, y) if ident else (x, y)


def delays(runs, cand, cases, problems=None, plan=None):
    """Per (case, hand, finger): extra opening time (ms) against the same uncorrected trial; inf = the candidate
    never opened where the uncorrected one did. Trials whose uncorrected input never opened are counted apart."""
    out, na = {}, {}
    for case, seed, var, h, f, i, x, y, per in pairs(runs, cand, cases, problems, plan):
        ry = y["release"].get("stable") if y["release"].get("evaluated") else None
        rx = x["release"].get("stable") if x["release"].get("evaluated") else None
        k = (case, h, f)
        if ry is None:
            na[k] = na.get(k, 0) + 1
            continue
        out.setdefault(k, []).append((math.inf if rx is None else rx - ry, per))
    return out, na


def open_side(rel):
    """02K: one side of a release comparison: 'unevaluated', 'not_opened', 'kept', 'rose' or 'unobservable'
    (opened, then missing updates hide whether it stayed open)."""
    if not rel.get("evaluated"):
        return "unevaluated"
    if rel.get("stable") is None:
        # 02L1: missing updates could hide a 100 ms opening ('opened' None): not known to stay closed
        return "hidden" if "opened" in rel and rel["opened"] is None else "not_opened"
    return {True: "kept", False: "rose", None: "unobservable"}[rel.get("kept")]


def compare_open(x, y):
    """02K: (verdict, note) of a candidate release x against the same uncorrected trial y. verdict is 'rel' (the
    uncorrected opened, the candidate did not), 'kept' (the uncorrected stayed open, the candidate rose again),
    'na' (a side is unobservable or unevaluated and no known worsening) or None (no worsening)."""
    xs, ys = open_side(x), open_side(y)
    if "unevaluated" in (xs, ys):
        return "na", f"{ys}/{xs}"
    # 02L1 (REVIEW_OPUS_5_5_02L 2 priority 2): a side whose opening may be hidden by missing updates. OFF stayed
    # closed: nothing can get worse. The candidate opened and stayed open: no worsening whatever OFF did.
    # Anything else cannot be decided.
    if "hidden" in (xs, ys):
        if ys == "not_opened" or xs == "kept":
            return None, f"{ys}/{xs}"
        return "na", f"{ys}/{xs}"
    if ys != "not_opened" and xs == "not_opened":
        return "rel", f"{ys}/{xs}"
    if ys == "kept" and xs == "rose":
        return "kept", f"{ys}/{xs}"
    if ys == "not_opened":
        return None, f"{ys}/{xs}"                      # nothing to keep on the uncorrected side
    if "unobservable" in (xs, ys) and not (xs == "rose" and ys == "rose"):
        return "na", f"{ys}/{xs}"
    return None, f"{ys}/{xs}"


def over_new(x, y, key="run100"):
    """02K: unintended grip measure of a candidate hold x against the same uncorrected hold y: True (x has it, y
    not), False, or None (either side unevaluated or without the 02K measure)."""
    if not (x and y and x.get("evaluated") and y.get("evaluated")):
        return None
    # 02L: None = cannot be ruled out (missing updates, assist_score.excursion). The candidate has none: no new one;
    # the candidate has one and OFF may have had it too: unevaluated.
    xv, yv = x.get(key), y.get(key)
    if xv is None:
        return None
    if not xv:
        return False
    return None if yv is None else not yv


def state(ng, unevaluated):
    """02J: NG if any trial fails; otherwise unevaluated if any planned comparison is missing, one-sided or empty;
    otherwise ok. Only ok passes."""
    return STATE_NG if ng else (STATE_NA if unevaluated else STATE_OK)


def verdict(runs, out=print, plan=None):
    """REVIEW_OPUS_5_5_02H 2.1-2: every condition on matched pairs (same case, seed, trial, hand, finger); an
    improvement elsewhere never offsets a worse trial. 02J (REVIEW_OPUS_5_5_02I 4): each condition is ok, NG or
    unevaluated; missing / duplicate / short rows, an unobservable 'kept', a false-grip window unevaluated on
    either side, an unevaluated shallow hold or an empty condition make it unevaluated, never ok. 02K: the plan is
    fixed (PLANS); SHA uses the >= 100 ms run anywhere in the shallow hold; the kept comparison is unevaluated if
    either side is unobservable; a still finger's missing row is a problem."""
    if plan is None:
        raise ValueError("verdict needs the fixed plan (02K): PLANS['main'] or PLANS['main-seed3']")
    res = {}
    out("Conditions (matched pairs; the +12° case is a recorded limit, outside the population). Each is ok, NG or"
        " 未評価 (unevaluated: a planned comparison is missing, one-sided or empty); only ok passes:")
    out("  G55  '両指不足': single-finger stable grips AND stable together both above uncorrected, every target"
        " evaluated (targets / evaluable / missing updates / success, uncorrected success)")
    out("  REL  no trial where the uncorrected input opened (100 ms <= 0.15) and the candidate did not; no trial kept"
        " open uncorrected that the candidate re-closed; a kept comparison with either side unobservable is"
        " unevaluated (02K); no unevaluated pair")
    out("  FAL  no open hold with a grip sample / 100 ms grip where the uncorrected had none (both sides evaluated);"
        " still fingers no more frames or 100 ms episodes >= 0.85 than uncorrected in the same run")
    out("  SHA  02K: no intended shallow hold with an unbroken >= 100 ms run >= 0.85 where the uncorrected one had"
        " none (both holds evaluated); 'reached' and 'held to the release' shown apart")
    out("  DLY  extra opening time vs the same uncorrected trial: p95 over all pairs and the worst case's p95 <= one"
        " input update; pairs whose uncorrected input never opened are listed (unevaluated)")
    pop = set(POPULATION) & set(plan["cases"])
    for s in plan["settings"]:
        cand = (s[0], s[1])
        if cand == RAW:
            continue
        p55 = []
        g = {"n": 0, "ev": 0, "miss": 0, "ok": 0, "raw": 0}
        for case, seed, var, h, f, i, x, y, per in pairs(runs, cand, {"両指不足"}, p55, plan):
            if x["intent"] not in CUES:
                continue
            g["n"] += 1
            if x["hold"].get("evaluated") and y["hold"].get("evaluated"):
                g["ev"] += 1
                g["ok"] += x["hold"]["stable"]
                g["raw"] += y["hold"]["stable"]
                g["miss"] += x["hold"].get("missing", 0)
        gb = {"n": 0, "ev": 0, "ok": 0, "raw": 0}
        for x, y in both_pairs(runs, cand, {"両指不足"}, p55, plan):
            if x["common"] is None:
                continue
            gb["n"] += 1
            if x.get("evaluated") and y.get("evaluated"):
                gb["ev"] += 1
                gb["ok"] += x["stable"]
                gb["raw"] += y["stable"]
        g_na = bool(p55) or not g["n"] or g["ev"] != g["n"] or not gb["n"] or gb["ev"] != gb["n"]
        g_ng = not g_na and not (g["ok"] > g["raw"] and gb["ok"] > gb["raw"])
        probs = []
        rel, kept, fal, sha = [], [], [], []
        unev = {"REL": 0, "KEPT": 0, "FAL": 0, "SHA": 0}
        n_rel = n_fal = n_sha = 0
        sh_seen = {"reached": 0, "run100": 0, "held": 0}
        for case, seed, var, h, f, i, x, y, per in pairs(runs, cand, pop, probs, plan):
            xr, yr = x["release"], y["release"]
            v, _ = compare_open(xr, yr)
            if not (xr.get("evaluated") and yr.get("evaluated")):
                unev["REL"] += 1
            else:
                n_rel += 1
                if v == "rel":
                    rel.append(f"{case} {h} {f} seed {seed} #{i}")
                elif v == "kept":
                    kept.append(f"{case} {h} {f} seed {seed} #{i}")
                elif v == "na":
                    unev["KEPT"] += 1
            xf, yf = x["false"], y["false"]
            if xf.get("evaluated") and yf.get("evaluated"):
                n_fal += 1
                if (xf["any"] and not yf["any"]) or (xf["stable"] and not yf["stable"]):
                    fal.append(f"{case} {h} {f} seed {seed} #{i}")
            else:
                unev["FAL"] += 1
            if x["intent"] == "shallow":
                new = over_new(x.get("over"), y.get("over"))
                if new is None:
                    unev["SHA"] += 1
                else:
                    n_sha += 1
                    for k in sh_seen:
                        sh_seen[k] += bool(x["over"][k])
                    if new:
                        sha.append(f"{case} {h} {f} seed {seed} #{i}")
        for r in _runs_checked(runs, pop, [], plan):
            for h in K.HANDS:
                for f in K.FINGERS:
                    if expected(r["case"]).get((h, f), 0):
                        continue
                    a, b = r["rows"].get(f"{cand[0]}|{cand[1]}|{h}|{f}"), r["rows"].get(f"{RAW[0]}|{RAW[1]}|{h}|{f}")
                    if a and b and a.get("still") is not None and b.get("still") is not None:
                        if a["still"]["frames"] > b["still"]["frames"] or a["still"]["stable"] > b["still"]["stable"]:
                            fal.append(f"{r['case']} {h} {f} seed {r['seed']} (still)")
        dl, na = delays(runs, cand, pop, [], plan)
        allx = [e / per for v in dl.values() for e, per in v]
        p_all = R.pctl(allx, .95)
        worst = max(((R.pctl([e / per for e, per in v], .95), k) for k, v in dl.items()), default=(None, None),
                    key=lambda z: -1 if z[0] is None else z[0])
        d_ng = p_all is not None and (p_all > 1 + 1e-9 or worst[0] > 1 + 1e-9)
        st = {"G55": state(g_ng, g_na),
              "REL": state(rel or kept, probs or unev["REL"] or unev["KEPT"] or not n_rel),
              "FAL": state(fal, probs or unev["FAL"] or not n_fal),
              "SHA": state(sha, probs or unev["SHA"] or not n_sha),
              "DLY": state(d_ng, probs or p_all is None or bool(na))}
        ok = {k: v == STATE_OK for k, v in st.items()}
        res[cand] = {"ok": ok, "state": st, "G55": (g, gb), "REL": rel, "KEPT": kept, "FAL": fal, "SHA": sha,
                     "UNEV": unev, "PROBLEMS": p55 + probs, "DLY": (p_all, worst), "NA": na, "SH_SEEN": sh_seen}
        mark = lambda k: st[k]
        fu = lambda v: "-" if v is None else ("inf" if v == math.inf else f"{v:.2f}")
        out(f"  {cand[0]:2s} {cand[1]:9s} G55 [{mark('G55')}] single {g['ok']}/{g['n']} (evaluable {g['ev']}, missing"
            f" {g['miss']}, uncorrected {g['raw']}) together {gb['ok']}/{gb['n']} (evaluable {gb['ev']}, uncorrected"
            f" {gb['raw']})  REL [{mark('REL')}] not opened {len(rel)} re-closed {len(kept)} unevaluated"
            f" {unev['REL']}/{n_rel + unev['REL']} kept unobservable {unev['KEPT']}  FAL [{mark('FAL')}] {len(fal)}"
            f" (unevaluated {unev['FAL']})  SHA [{mark('SHA')}] {len(sha)}/{n_sha} (unevaluated {unev['SHA']}; reached"
            f" {sh_seen['reached']}, 100 ms {sh_seen['run100']}, held {sh_seen['held']})"
            f"  DLY [{mark('DLY')}] p95 {fu(p_all)} upd, worst case {fu(worst[0])} upd"
            f" ({worst[1][0] if worst[1] else '-'})"
            + (f", uncorrected never opened {sum(na.values())}" if na else "")
            + (f"  planned-key problems {len(p55) + len(probs)}" if p55 or probs else ""))
        for k in ("REL", "KEPT", "FAL", "SHA", "PROBLEMS"):
            for x in res[cand][k][:4]:
                out(f"        {k}: {x}")
            if len(res[cand][k]) > 4:
                out(f"        {k}: ... {len(res[cand][k]) - 4} more")
    return res


# ---------------------------------------------------------------- aggregation for tables
def agg(runs, cand, case, hand=None, finger=None):
    t = {"n": 0, "ev": 0, "stable": 0, "shallow": 0, "shallow_stable": 0, "notrel": 0, "rel_n": 0, "kept_false": 0,
         "kept_none": 0, "rerise": 0, "false_any": 0, "false_stable": 0, "level": [], "err": [], "gain": [],
         "off": [], "open": [], "steps": {}, "drops": 0, "missing_breaks": 0, "missing": 0, "status": {},
         "still_frames": 0, "track": 0, "loosen": 0, "off_held": [], "off_unheld": [],
         "sh_ev": 0, "sh_reached": 0, "sh_run100": 0, "sh_held": 0, "sh_runs": 0, "sh_runs100": 0, "sh_longest": [],
         "open_ev": 0, "open_run100": 0}
    for r in runs:
        if r["case"] != case:
            continue
        for h in K.HANDS:
            for f in K.FINGERS:
                if (hand and h != hand) or (finger and f != finger):
                    continue
                row = r["rows"].get(f"{cand[0]}|{cand[1]}|{h}|{f}")
                if row is None:
                    continue
                for k, v in row["status"].items():
                    t["status"][k] = t["status"].get(k, 0) + v
                t["missing"] += row.get("missing", 0)
                if row["still"]:
                    t["still_frames"] += row["still"]["frames"]
                for tr in row["trials"]:
                    hd, rl, fg = tr["hold"], tr["release"], tr["false"]
                    if tr["intent"] in CUES:
                        t["n"] += 1
                        if hd.get("evaluated"):
                            t["ev"] += 1
                            t["stable"] += hd["stable"]
                            t["drops"] += hd["drops"]
                            t["missing_breaks"] += hd["missing_breaks"]
                    elif tr["intent"] == "shallow":
                        t["shallow"] += 1
                        t["shallow_stable"] += bool(hd.get("stable"))
                        t["level"].append(tr["level"] - tr["target"])
                        ov = tr.get("over") or {}
                        if ov.get("evaluated"):                 # 02K: three measures, never one for the other
                            t["sh_ev"] += 1
                            for k in ("reached", "run100", "held"):
                                t[f"sh_{k}"] += bool(ov[k])
                            t["sh_runs"] += ov["runs"]
                            t["sh_runs100"] += ov["runs100"]
                            t["sh_longest"].append(ov["longest"])
                    elif tr["intent"] == "loosen":
                        t["loosen"] += 1
                    else:
                        t["track"] += 1
                    if tr.get("err_p95") is not None:
                        t["err"].append(tr["err_p95"])
                    if tr.get("gain") is not None:
                        t["gain"].append(tr["gain"])
                    for lv, got in tr.get("steps") or []:
                        t["steps"].setdefault(lv, []).append(got)
                    if rl.get("evaluated"):
                        t["rel_n"] += 1
                        t["notrel"] += rl["stable"] is None
                        t["kept_false"] += rl.get("kept") is False
                        t["kept_none"] += rl["stable"] is not None and rl.get("kept") is None
                        t["rerise"] += rl["rerise"]
                        if rl.get("grip_off") is not None:
                            t["off"].append(rl["grip_off"])
                            # 02J: a trial not holding a grip before the release has no grip to let go of; its
                            # grip_off is just the first observation, not a release time
                            t["off_held" if hd.get("stable") else "off_unheld"].append(rl["grip_off"])
                        if rl["stable"] is not None:
                            t["open"].append(rl["stable"])
                    if fg.get("evaluated"):
                        t["false_any"] += fg["any"]
                        t["false_stable"] += fg["stable"]
                    oo = tr.get("open_over") or {}
                    if oo.get("evaluated"):
                        t["open_ev"] += 1
                        t["open_run100"] += bool(oo["run100"])
    return t


def agg_both(runs, cand, case):
    t = {"pairs": 0, "common": 0, "ev": 0, "stable": 0, "ov_ev": 0, "reached": 0, "run100": 0, "held": 0,
         "longest": []}
    for r in runs:
        if r["case"] != case:
            continue
        for h in K.HANDS:
            row = r["rows"].get(f"{cand[0]}|{cand[1]}|{h}|both")
            for x in (row or {}).get("new", []):
                t["pairs"] += 1
                if x["common"] is None:
                    continue
                t["common"] += 1
                if x.get("evaluated"):
                    t["ev"] += 1
                    t["stable"] += x["stable"]
                ov = x.get("over") or {}
                if ov.get("evaluated"):
                    t["ov_ev"] += 1
                    for k in ("reached", "run100", "held"):
                        t[k] += bool(ov[k])
                    t["longest"].append(ov["longest"])
    return t


def f1(v, d=0):
    return "-" if v is None else ("inf" if v == math.inf else f"{v:.{d}f}")


def tables(runs, out=print):
    cands = [(s[0], s[1]) for s in SETTINGS]
    short = lambda c: f"{c[0]}{c[1].replace(' ', '').replace('無補正', '無')}"
    head = "  case" + "".join(f" | {short(c)}" for c in cands)
    blocks = [
        ("T1 stable grips / full-grip trials (4 fingers); sh = intended shallow; loosening and continuous: '-'",
         lambda a, b: f"{a['stable']}/{a['n']}" if a["n"] else (f"sh{a['shallow_stable']}/{a['shallow']}" if a["shallow"] else "-")),
        ("T2 stable together / pairs with a common window (both hands)",
         lambda a, b: f"{b['stable']}/{b['common']}" if b["pairs"] else "-"),
        ("T3 not opened (no 100 ms <= 0.15 before the next grip) / trials",
         lambda a, b: f"{a['notrel']}/{a['rel_n']}" if a["rel_n"] else "-"),
        ("T4 opened but re-closed above 0.15 before the next grip (kept = False) / opened",
         lambda a, b: f"{a['kept_false']}/{a['rel_n'] - a['notrel']}" if a["rel_n"] else "-"),
        ("T5 grip off: median ms from the intended release start to the first sample < 0.85 (unpaired), 02J split:"
         " trials holding a stable grip before the release (n) / trials not holding one (n; their value is only the"
         " first observation, not a release time)",
         lambda a, b: (f"{f1(median(a['off_held'])) if a['off_held'] else '-'}({len(a['off_held'])})/"
                       f"{f1(median(a['off_unheld'])) if a['off_unheld'] else '-'}({len(a['off_unheld'])})")
         if a["off"] else "-"),
        ("T6 false grips in open holds: any / 100 ms, plus still-finger frames >= 0.85",
         lambda a, b: f"{a['false_any']}/{a['false_stable']}+{a['still_frames']}"),
        ("T7 joint angle error p95 in the scored window (deg, vs intent y x T; worst trial)",
         lambda a, b: f1(max(a["err"]), 1) if a["err"] else "-"),
        ("T8 jitter gain in holds: output MAD / input MAD (median of trials)",
         lambda a, b: f1(median(a["gain"]), 2) if a["gain"] else "-"),
    ]
    for title, cell in blocks:
        out(f"\n{title}  (seeds {sorted({r['seed'] for r in runs})})")
        out(head)
        for case in CASES:
            if not any(r["case"] == case for r in runs):
                continue
            out(f"  {case}" + "".join(f" | {cell(agg(runs, c, case), agg_both(runs, c, case))}" for c in cands))


def natural(runs, out=print):
    """Shallow intents, loosening steps, continuous movement (REVIEW_OPUS_5_5_02H 2.2, third point)."""
    cands = [(s[0], s[1]) for s in SETTINGS]
    out("\nIntended shallow grips: stable grips / trials, level - intent (median curl), joint error p95 (deg)")
    for case in [c for c in CASES if "意図的な浅握り" in c] + ["浅く握る（届く範囲の 80%）"]:
        out(f"  {case}")
        for c in cands:
            a = agg(runs, c, case)
            if a["shallow"]:
                out(f"    {c[0]:2s} {c[1]:9s} stable {a['shallow_stable']}/{a['shallow']}  level-intent "
                    f"{median(a['level']):+.3f}  error p95 {f1(max(a['err']), 1)}  gain {f1(median(a['gain']), 2)}")
            else:
                lv = [x for r in runs if r["case"] == case for h in K.HANDS for f in K.FINGERS
                      for x in [tr["level"] for tr in r["rows"][f"{c[0]}|{c[1]}|{h}|{f}"]["trials"]]]
                out(f"    {c[0]:2s} {c[1]:9s} stable {a['stable']}/{a['n']} (intent: full grip)  level "
                    f"{median(lv):.3f}  error p95 {f1(max(a['err']), 1)}")
    out("\nLoosening from a full grip: median output curl at each step (intended level in brackets), per finger kind")
    for case in [c for c in CASES if "緩める" in c]:
        out(f"  {case}")
        for fi in K.FINGERS:
            for c in cands:
                a = agg(runs, c, case, finger=fi)
                if not a["steps"]:
                    continue
                cells = "  ".join(f"[{lv:.2f}] {median(v):.3f}" for lv, v in sorted(a["steps"].items(), reverse=True))
                st = sorted(a["steps"].items(), reverse=True)
                moved = median(st[0][1]) - median(st[-1][1])
                out(f"    {fi:5s} {c[0]:2s} {c[1]:9s} {cells}   output change 100->70 % {moved:+.3f} (intent +0.300)")
    out("\nContinuous open / close without holds: joint error p95 (deg) and opening (100 ms <= 0.15) per trial."
        " 'Without holds' still has 100 ms open and 100 ms closed at each end of every cycle (open 100, rise 900,"
        " hold 100, fall 900 ms)")
    case = "通常の連続開閉（保持なし）"
    for c in cands:
        a = agg(runs, c, case)
        out(f"    {c[0]:2s} {c[1]:9s} error p95 worst {f1(max(a['err']), 1)} median {f1(median(a['err']), 1)}  "
            f"not opened {a['notrel']}/{a['rel_n']}  re-closed {a['kept_false']}")


def coverage_csv(runs, path, plan=None):
    """Machine-readable counts for every candidate, case, hand and finger (REVIEW_OPUS_5_5_02H 2.1-2)."""
    with open(path, "w", encoding="utf8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["case", "in_population", "formula", "setting", "hand", "finger", "frames_ok", "frames_pass",
                    "frames_skip", "missing_updates", "grip_targets", "grip_evaluable", "grip_stable",
                    "shallow_targets", "shallow_evaluable", "shallow_stable", "track_trials", "loosen_trials", "release_trials",
                    "release_evaluable", "not_opened", "reclosed", "kept_unobservable", "false_any", "false_100ms",
                    "still_frames_ge_085", "extra_p95_updates", "extra_max_updates", "uncorrected_never_opened"])
        for case in CASES:
            cr = [r for r in runs if r["case"] == case]
            if not cr:
                continue
            for s in SETTINGS:
                c = (s[0], s[1])
                dl, na = delays(cr, c, {case}, [], plan or PLANS["main"])
                for h in K.HANDS:
                    for f in K.FINGERS:
                        a = agg(cr, c, case, h, f)
                        sh_ev = sum(1 for r in cr for tr in r["rows"][f"{c[0]}|{c[1]}|{h}|{f}"]["trials"]
                                    if tr["intent"] == "shallow" and tr["hold"].get("evaluated"))
                        rel_trials = sum(len(r["rows"][f"{c[0]}|{c[1]}|{h}|{f}"]["trials"]) for r in cr)
                        e = [x / p for x, p in dl.get((case, h, f), [])]
                        w.writerow([case, case in POPULATION, c[0], c[1], h, f, a["status"].get("ok", 0),
                                    a["status"].get("pass", 0), a["status"].get("skip", 0), a["missing"], a["n"],
                                    a["ev"], a["stable"], a["shallow"], sh_ev, a["shallow_stable"], a["track"], a["loosen"],
                                    rel_trials, a["rel_n"], a["notrel"], a["kept_false"], a["kept_none"],
                                    a["false_any"], a["false_stable"], a["still_frames"],
                                    f1(R.pctl(e, .95), 2) if e else "", f1(max(e), 2) if e else "",
                                    na.get((case, h, f), 0)])


def vreport(data, out=print):
    """Delay per variant, case, hand and finger: p95 / max of the extra opening time, in updates and ms."""
    runs = data["runs"]
    cands = [(s[0], s[1]) for s in data["settings"] if (s[0], s[1]) != RAW]
    out("Extra opening time vs the same uncorrected trial (matched): p95 / max, in input updates (ms). inf = not"
        " opened where the uncorrected input opened. Synthetic input without the existing smoothing.")
    for var in VARIANTS:
        vr = [r for r in runs if r["variant"] == var]
        per = vr[0]["period"] if vr else 11
        out(f"\n## {var} (one update = {per} ms)")
        for case in VARIANT_CASES:
            out(f"  {case}")
            for c in cands:
                dl, na = delays(vr, c, {case}, [], dict(PLANS["variants"], variants=(var,)))
                cells = []
                for h in K.HANDS:
                    for f in K.FINGERS:
                        e = [x for x, _ in dl.get((case, h, f), [])]
                        if not e:
                            cells.append(f"{h[0]}{f[0]} -")
                            continue
                        p, m = R.pctl(e, .95), max(e)
                        cells.append(f"{h[0]}{f[0]} {f1(p / per, 1)}/{f1(m / per, 1)} ({f1(p)}/{f1(m)})")
                nr = sum(1 for case_, s_, v_, h_, f_, i_, x, y, p_ in pairs(vr, c, {case}, [],
                                                                         dict(PLANS["variants"], variants=(var,)))
                         if x["release"].get("stable") is None)
                g = agg(vr, c, case)
                out(f"    {c[0]:2s} {c[1]:9s} " + "  ".join(cells) + f"   not opened {nr}  stable grips {g['stable']}/{g['n']}"
                    + (f"  uncorrected never opened {sum(na.values())}" if na else ""))


# ---------------------------------------------------------------- 02J: shift x shallow grid
def predict(case, cand, hand="right", finger="pinky", seed=3):
    """Design prediction without noise (not a measurement): the output F/T of each joint for the case's intended
    level and shift, at the seed-3 calibration of that synthetic person. Returns ({joint: F/T}, curl)."""
    calib_sims, evb = S.evaluation(case)
    profs, _ = E.calibrate_for(calib_sims, seed)
    sim, ph = evb(0.)[(hand, finger)]
    p = profs.get((hand, finger, "1"))
    if p is None or not ph:
        return None, None
    y = ph[0]["target"]
    Tj = C.SYN[hand][finger]["T"]
    form, label = cand
    D, L = next((x[2], x[3]) for x in SETTINGS + K_SETTINGS if (x[0], x[1]) == cand)
    out = {}
    for j in K.FINGER[finger]["joints"]:
        th = C.DEFICITS[sim.deficit](y) * Tj[j] + sim.open_shift
        F = th if (D == 0 and L == 0) else K.map_angle(th, p["C"][j], p["sigma"][j], Tj[j], D, L, None, form)[0]
        out[j] = F / Tj[j]
    return out, K.curl({j: v * Tj[j] for j, v in out.items()}, Tj)


def planned_trials(case, plan, finger=None):
    """02K: planned shallow / grip trials of one case over the plan's seeds and variants (both hands)."""
    exp = expected(case)
    n = sum(v for (h, f), v in exp.items() if finger is None or f == finger)
    return n * len(plan["seeds"]) * len(plan["variants"])


def shallow_cells(runs, c, case, plan, probs):
    """02K: per finger kind and together: planned / evaluated / unknown and the three unintended-grip measures."""
    cells = []
    got = [r for r in _runs_checked(runs, {case}, probs, plan)]
    for fi in K.FINGERS:
        a = agg(got, c, case, finger=fi)
        n = planned_trials(case, plan, fi)
        mx = max(a["sh_longest"], default=None)
        cells.append(f"{fi} 予定{n} 評価{a['sh_ev']} 不明{n - a['sh_ev']}: 到達 {a['sh_reached']} / 100ms {a['sh_run100']}"
                     f" / 保持 {a['sh_held']} (最長 {f1(mx)} ms, 回数 {a['sh_runs']}/{a['sh_runs100']})")
    b = agg_both(got, c, case)
    nb = (min(expected(case).get(("left", "ring"), 0), expected(case).get(("left", "pinky"), 0)) * len(K.HANDS)
          * len(plan["seeds"]) * len(plan["variants"]))
    cells.append(f"両指 予定{nb} 評価{b['ov_ev']} 不明{nb - b['ov_ev']}: 到達 {b['reached']} / 100ms {b['run100']}"
                 f" / 保持 {b['held']} (最長 {f1(max(b['longest'], default=None))} ms)")
    return cells, agg(got, c, case)


def sreport(data, out=print, plan=None):
    """Unintended grips of intended shallow grips with an opening shift (REVIEW_OPUS_5_5_02I 4): per finger kind
    (both hands pooled) and both fingers together; plus opening and the median level - intent. 02K: against the
    fixed plan; an absent case is printed as unevaluated, never skipped; three measures apart."""
    plan = plan or PLANS["shallow"]
    runs = data["runs"]
    cands = [(s[0], s[1]) for s in plan["settings"]]
    out("Intended shallow grips with an opening shift. Synthetic, planned 6 seeds x 4 trials x 2 hands per finger kind"
        " (48 per cell), together = both fingers of a hand in the common hold (48 pairs). Each cell: planned /"
        " evaluated / unknown, then unintended grips as three measures: reached (any sample >= 0.85), 100ms (an"
        " unbroken >= 100 ms run anywhere in the hold), held (from 100 ms to the release); longest run and run counts"
        " (all / >= 100 ms). level = median output curl - intent; REL = not opened / re-closed of all trials."
        " Thresholds are the test values (not VRChat's).")
    probs = []
    for case in plan["cases"]:
        out(f"\n  {case}")
        for c in cands:
            cp = []
            cells, a = shallow_cells(runs, c, case, plan, cp)
            n_pairs = sum(1 for _ in pairs(runs, c, {case}, cp, plan)) if c != RAW else None
            probs += sorted(set(cp))
            lv = f"{median(a['level']):+.3f}" if a["level"] else "未評価"
            out(f"    {c[0]:2s} {c[1]:9s} " + " | ".join(cells) + f"  level {lv}"
                f"  REL {a['notrel']}/{a['kept_false']} of {a['rel_n']}"
                + (f"  (matched pairs {n_pairs})" if n_pairs is not None else ""))
    probs = sorted(set(probs))
    out(f"\n  planned-key problems: {len(probs)}" + ("" if not probs else " — " + "; ".join(probs[:5])))
    out("\nDesign prediction without noise (seed-3 calibration of the synthetic person; NOT a measurement): right"
        " pinky output F/T per joint 22/23/24 and curl (mean). The review's example: 55 % person, intent 75 %, +6°,"
        " B2 D25 L100 about 0.958 / 0.903 / 0.983, mean about 0.948.")
    for case in plan["cases"]:
        if "75%" not in case or "40%" in case or case not in SHALLOW_CASES:
            continue
        for c in [x for x in cands if x[0] in ("A", "B2")]:
            f, cu = predict(case, c)
            if f is None:
                continue
            meas = agg(runs, c, case, hand="right", finger="pinky")
            lv = median(meas["level"]) + .75 if meas["level"] else None
            out(f"  {case}  {c[0]:2s} {c[1]:9s} predicted " + "/".join(f"{v:.3f}" for v in f.values())
                + f"  curl {cu:.3f}   measured median curl (right pinky, with noise) {f1(lv, 3)}"
                + f"  unintended grips (100 ms) {meas['sh_run100']}/{meas['sh_ev']}")
    return 0


# ---------------------------------------------------------------- 02K: B2 dead zone / level comparison
K_GROUPS = [
    ("55% 両指（握り）", ["両指不足"]),
    ("片指不足（小指 55%）", ["片指だけ不足（小指 55%、薬指は届く）"]),
    ("40%（握り）", ["狭い入力域（40%）"]),
    ("正常", ["正常（不足なし）"]),
    ("揺れ（指ごとの位相）", ["揺れ（指ごとの位相、振幅が連続的に立ち上がる）"]),
    ("開放時に残る（12%）", ["開放時に残る（12%）"]),
    ("片指が無反応", ["片指が無反応（小指が動かない）"]),
    ("連続開閉", ["通常の連続開閉（保持なし）"]),
    ("少しずつ緩める", ["握り切りから少しずつ緩める（100→90→80→70%）"]),
    ("浅握り（ずれなし）", ["意図的な浅握り（目標の 25%）"] + [c for c in SHALLOW_CASES if "ずれ" not in c]),
    ("ずれ ±3°（握り）", [c for c in S.SHIFT_SMALL_02K if "浅握り" not in c]),
    ("ずれ ±3°（浅握り）", [c for c in S.SHIFT_SMALL_02K if "浅握り" in c]),
    ("ずれ +6°/+9°（握り）", ["開き基準のずれ（+6°）", "開き基準のずれ（+9°）", "狭い入力域（40%）と開き基準のずれ（+6°）"]),
    ("ずれ +6°/+9°（浅握り）", [c for c in SHALLOW_CASES if "ずれ" in c]),
    ("片指だけのずれ（+6°）", list(S.SHIFT_ONE_02K)),
]
_INTENT = {}


def intent_of(case):
    if case not in _INTENT:
        _, evb = S.evaluation(case)
        ph = [p for _, v in sorted(evb(0.).items()) for p in v[1]]
        _INTENT[case] = ph[0].get("intent", "grip") if ph else "still"
    return _INTENT[case]


def kcount(runs, cand, cases, plan):
    """02K: paired counts of one candidate against OFF (the same trial), per finger kind and both fingers."""
    probs = []
    res = {k: {} for k in ("ring", "pinky", "both")}

    def add(d, k, v=1):
        d[k] = d.get(k, 0) + v
    for case, seed, var, h, f, i, x, y, per in pairs(runs, cand, cases, probs, plan):
        c = res[f]
        if x["intent"] in CUES:
            if x["hold"].get("evaluated") and y["hold"].get("evaluated"):
                add(c, "grip_n")
                add(c, "grip_x", bool(x["hold"]["stable"]))
                add(c, "grip_y", bool(y["hold"]["stable"]))
                add(c, "grip_worse", bool(y["hold"]["stable"] and not x["hold"]["stable"]))
                add(c, "grip_better", bool(x["hold"]["stable"] and not y["hold"]["stable"]))
            else:
                add(c, "grip_na")
        if x["intent"] == "shallow":
            new = over_new(x.get("over"), y.get("over"))
            if new is None:
                add(c, "sh_na")
            else:
                add(c, "sh_n")
                for k in ("reached", "run100", "held"):
                    add(c, f"sh_x_{k}", bool(x["over"][k]))
                    add(c, f"sh_new_{k}", bool(over_new(x["over"], y["over"], k)))
        new = over_new(x.get("open_over"), y.get("open_over"))
        if new is None:
            add(c, "op_na")
        else:
            add(c, "op_n")
            add(c, "op_new100", bool(new))
        v, _ = compare_open(x["release"], y["release"])
        add(c, "rel_n")
        if v:
            add(c, f"rel_{v}")
    for case in cases:
        sh = intent_of(case) == "shallow"
        for x, y in both_pairs(runs, cand, {case}, probs, plan):
            c = res["both"]
            if x.get("common") is None:
                continue
            if sh:
                new = over_new(x.get("over"), y.get("over"))
                if new is None:
                    add(c, "sh_na")
                else:
                    add(c, "sh_n")
                    for k in ("reached", "run100", "held"):
                        add(c, f"sh_x_{k}", bool(x["over"][k]))
                        add(c, f"sh_new_{k}", bool(over_new(x["over"], y["over"], k)))
            elif x.get("evaluated") and y.get("evaluated"):
                add(c, "grip_n")
                add(c, "grip_x", bool(x["stable"]))
                add(c, "grip_y", bool(y["stable"]))
                add(c, "grip_worse", bool(y["stable"] and not x["stable"]))
                add(c, "grip_better", bool(x["stable"] and not y["stable"]))
            else:
                add(c, "grip_na")
    for r in _runs_checked(runs, cases, [], plan):
        for h in K.HANDS:
            for f in K.FINGERS:
                if expected(r["case"]).get((h, f), 0):
                    continue
                a, b = r["rows"].get(f"{cand[0]}|{cand[1]}|{h}|{f}"), r["rows"].get(f"{RAW[0]}|{RAW[1]}|{h}|{f}")
                if a and b and a.get("still") and b.get("still"):
                    add(res[f], "still_n")
                    add(res[f], "still_worse", bool(a["still"]["stable"] > b["still"]["stable"]
                                                    or a["still"]["frames"] > b["still"]["frames"]))
    return res, sorted(set(probs))


def kcell(c, kind):
    g = lambda k: c.get(k, 0)
    if kind == "grip":
        if not g("grip_n") and not g("grip_na"):
            return "-"
        return (f"{g('grip_x')}/{g('grip_n')} (OFF {g('grip_y')}, 悪化 {g('grip_worse')}"
                + (f", 未評価 {g('grip_na')}" if g("grip_na") else "") + ")")
    if kind == "shallow":
        if not g("sh_n") and not g("sh_na"):
            return "-"
        return (f"新規 100ms {g('sh_new_run100')}/{g('sh_n')} (到達 {g('sh_new_reached')}, 保持 {g('sh_new_held')}"
                + (f", 未評価 {g('sh_na')}" if g("sh_na") else "") + ")")
    if kind == "open":
        return (f"開き保持中の新規 100ms {g('op_new100')}/{g('op_n')}" + (f" 未評価 {g('op_na')}" if g("op_na") else "")
                + (f"  静止 {g('still_worse')}/{g('still_n')}" if g("still_n") else ""))
    if kind == "release":
        return (f"未開放 {g('rel_rel')} 再上昇 {g('rel_kept')} 未評価 {g('rel_na')} / {g('rel_n')}")
    return "-"


def kreport(data, out=print, plan=None):
    """02K (REVIEW_OPUS_5_5_02J 3.1): every setting against OFF on the same trials, by group, finger kind and both
    fingers; continuous error / jitter; delays; then the selection table. Synthetic, NOT VRChat thresholds."""
    plan = plan or PLANS["02k"]
    runs = data["runs"]
    cands = [(s[0], s[1]) for s in plan["settings"] if (s[0], s[1]) != RAW]
    all_probs = []
    _, missing = [], []
    list(_runs_checked(runs, None, missing, plan))
    out("02K B2 dead zone / level comparison (synthetic R1, 6 fixed seeds x 4 trials x 2 hands; paired with OFF on the"
        " same trial). grip = stable full grip / trials; shallow = new unintended grips where OFF had none (100 ms run"
        " anywhere in the hold; reached and held apart); open = new 100 ms runs in the open holds; release = not opened"
        " where OFF opened / rose where OFF stayed open / unevaluated. Evaluation truth and future samples never reach"
        " the formula. Thresholds are test values, not VRChat's.")
    out(f"plan 02k: {len(plan['cases'])} cases x {len(plan['seeds'])} seeds x {len(plan['settings'])} settings;"
        f" run-level problems {len(missing)}" + ("" if not missing else " — " + "; ".join(missing[:5])))
    table = {}
    for gname, cases in K_GROUPS:
        out(f"\n## {gname}: " + "、".join(cases))
        for c in cands:
            res, probs = kcount(runs, c, cases, plan)
            all_probs += probs
            table[(gname, c)] = res
            kinds = ["grip", "shallow", "open", "release"]
            cells = []
            for fi in ("ring", "pinky", "both"):
                parts = [kcell(res[fi], k) for k in kinds if fi != "both" or k in ("grip", "shallow")]
                parts = [x for x in parts if x != "-"]
                cells.append(f"{fi}: " + "; ".join(parts))
            out(f"  {c[0]:2s} {c[1]:9s} " + " | ".join(cells) + (f"  [未評価の原因 {len(probs)}]" if probs else ""))
    out("\n## 連続開閉（保持なし）の角度誤差 p95 と揺れの増幅（保持中の出力 MAD / 入力 MAD）、開放の追加遅れ")
    off_err = agg(runs, RAW, "通常の連続開閉（保持なし）")
    out(f"  OFF        誤差 p95 最悪 {f1(max(off_err['err'], default=None), 1)}°")
    delay = {}
    for c in cands:
        a = agg(runs, c, "通常の連続開閉（保持なし）")
        j = agg(runs, c, "揺れ（指ごとの位相、振幅が連続的に立ち上がる）")
        dl, na = delays(runs, c, set(K_BASE) - {"通常の連続開閉（保持なし）"}, [], plan)
        e = [x / per for v in dl.values() for x, per in v]
        delay[c] = R.pctl(e, .95)
        out(f"  {c[0]:2s} {c[1]:9s} 誤差 p95 最悪 {f1(max(a['err'], default=None), 1)}° 中央 {f1(median(a['err']) if a['err'] else None, 1)}°"
            f"  揺れ増幅 中央 {f1(median(j['gain']) if j['gain'] else None, 2)}"
            f"  開放の追加遅れ p95 {f1(delay[c], 2)} 更新（基本ケース、OFF が開かない {sum(na.values())} 試行は除外）")
    out("\n## 選定表（REVIEW_OPUS_5_5_02J 3.1.3）")
    out("  A 55% の握りが OFF より改善（両指不足: 単指・両指同時とも安定握り > OFF、悪化 0）")
    out("  B 正常入力で新たな誤握り・未開放・再上昇・握りの悪化がない")
    out("  C ずれなしの浅握りで 100 ms の誤握りを新たに生まない")
    out("  D 開放の悪化（未開放・再上昇）が、ずれ +6°/+9° 以外のケースにない")
    out("  E ±3° / +6°/+9° / 片指ずれの浅握りで新たに生む 100 ms の誤握り（適用限界の目安）")
    out("  F 40% の握り（参考）")
    tot = lambda res, k: sum(res[fi].get(k, 0) for fi in ("ring", "pinky"))
    for c in cands:
        g55 = table[("55% 両指（握り）", c)]
        a_ok = (tot(g55, "grip_x") > tot(g55, "grip_y") and g55["both"].get("grip_x", 0) > g55["both"].get("grip_y", 0)
                and tot(g55, "grip_worse") == 0 and not tot(g55, "grip_na"))
        nm = table[("正常", c)]
        b_ok = (tot(nm, "op_new100") == 0 and tot(nm, "rel_rel") == 0 and tot(nm, "rel_kept") == 0
                and tot(nm, "grip_worse") == 0 and nm["both"].get("grip_worse", 0) == 0 and not tot(nm, "rel_na"))
        shl = table[("浅握り（ずれなし）", c)]
        c_new = tot(shl, "sh_new_run100") + shl["both"].get("sh_new_run100", 0)
        d_bad = sum(tot(table[(gn, c)], "rel_rel") + tot(table[(gn, c)], "rel_kept") for gn, _ in K_GROUPS
                    if "+6°/+9°" not in gn)
        e = [f"{gn.split('（')[0]} {tot(table[(gn, c)], 'sh_new_run100')}/{tot(table[(gn, c)], 'sh_n')}"
             for gn in ("ずれ ±3°（浅握り）", "ずれ +6°/+9°（浅握り）", "片指だけのずれ（+6°）")]
        f40 = table[("40%（握り）", c)]
        out(f"  {c[0]:2s} {c[1]:9s} A {'ok' if a_ok else 'NG'} ({tot(g55, 'grip_x')}/{tot(g55, 'grip_n')}, 両指"
            f" {g55['both'].get('grip_x', 0)}/{g55['both'].get('grip_n', 0)})  B {'ok' if b_ok else 'NG'}"
            f"  C {'ok' if c_new == 0 else 'NG'} ({c_new})  D {'ok' if d_bad == 0 else 'NG'} ({d_bad})"
            f"  E " + ", ".join(e) + f"  F {tot(f40, 'grip_x')}/{tot(f40, 'grip_n')}")
    all_probs = sorted(set(all_probs))
    out(f"\n  planned-key problems: {len(all_probs)}" + ("" if not all_probs else " — " + "; ".join(all_probs[:8])))
    return table


# ---------------------------------------------------------------- 02L: completeness reaches the verdict
# REVIEW_OPUS_5_5_02K1 3.2: in the 02K selection each check summed what was found, so a check could pass on data
# that were never evaluated (C passed with the default 0 when every shallow row was missing). From 02L each check
# knows, from the scenarios and the fixed plan alone, how many comparisons it needs: a confirmed worsening fails
# (the unevaluated count shown with it); no worsening but an incomplete comparison is 'unevaluated'; only a
# complete comparison passes. An unknown overall target (plan, settings or a condition outside the plan) stops the
# selection.
L_GROUPS = [
    ("正常", ["正常（不足なし）"]),
    ("揺れ（指ごとの位相）", ["揺れ（指ごとの位相、振幅が連続的に立ち上がる）"]),
    ("ずれ −3°（握り）", ["開き基準のずれ（−3°）"]),
    ("ずれ +3°（握り）", ["開き基準のずれ（+3°）"]),
    ("連続開閉（通常入力）", ["通常の連続開閉（保持なし）"]),
    ("少しずつ緩める", ["握り切りから少しずつ緩める（100→90→80→70%）"]),
    ("浅握り（ずれなし）", ["意図的な浅握り（目標の 25%）"] + [c for c in SHALLOW_CASES if "ずれ" not in c]),
    ("浅握り ±3°", [c for c in S.SHIFT_SMALL_02K if "浅握り" in c]),
    ("浅握り +6°/+9°（55%）", [c for c in S.SHALLOW_SHIFT_55 if "ずれ" in c]),
    ("浅握り +6°/+9°（40%）", [c for c in S.SHALLOW_SHIFT_40 if "ずれ" in c]),
    ("片指だけのずれ（+6°）", list(S.SHIFT_ONE_02K)),
    ("ずれ +6°/+9°（握り）", ["開き基準のずれ（+6°）", "開き基準のずれ（+9°）", "狭い入力域（40%）と開き基準のずれ（+6°）"]),
    ("開放時に残る（12%）", ["開放時に残る（12%）"]),
    ("片指が無反応", ["片指が無反応（小指が動かない）"]),
    ("55% 両指（握り）", ["両指不足"]),
    ("片指不足（小指 55%）", ["片指だけ不足（小指 55%、薬指は届く）"]),
    ("40%（握り）", ["狭い入力域（40%）"]),
]
KINDS = ("ring", "pinky", "both")


def _add(d, k, v=1):
    d[k] = d.get(k, 0) + v


def lneed(cases, plan):
    """02L: the comparisons each measure needs, from the scenarios and the plan only (never from the results).
    Per finger kind: grip (full-grip trials), sh (shallow trials), op (open holds), rel (releases), still (still
    finger rows); both: grip / sh (trial pairs with a common hold window)."""
    need = {k: {} for k in KINDS}
    n_runs = len(plan["seeds"]) * len(plan["variants"])
    for case in cases:
        _, evb = S.evaluation(case)
        ev = evb(0.)
        for h in K.HANDS:
            for f in K.FINGERS:
                ph = ev[(h, f)][1]
                if not ph:
                    _add(need[f], "still", n_runs)
                for x in ph:
                    it = x.get("intent", "grip")
                    _add(need[f], "grip", n_runs * (it in CUES))
                    _add(need[f], "sh", n_runs * (it == "shallow"))
                    _add(need[f], "op", n_runs)
                    _add(need[f], "rel", n_runs)
            pr, pp = ev[(h, "ring")][1], ev[(h, "pinky")][1]
            if pr and pp:
                n = sum(1 for a, b in zip(pr, pp) if R.common(a, b) is not None)
                _add(need["both"], "sh" if intent_of(case) == "shallow" else "grip", n_runs * n)
    return need


def lcount(runs, cand, cases, plan):
    """02L: like kcount (paired with OFF on the same trial), plus the mid-hold breaks of the full grips and a check
    that the candidate, OFF and the plan agree on each trial's intent. Returns (counts, problems)."""
    probs = []
    res = {k: {} for k in KINDS}
    for case, seed, var, h, f, i, x, y, per in pairs(runs, cand, cases, probs, plan):
        c = res[f]
        want = planned_trials(case, var)[(h, f)]
        # 02L1 (REVIEW_OPUS_5_5_02L 2 priority 2): each trial is matched by its identity (planned intent and hold
        # window), so a duplicated trial put in place of another of the same count is caught, never counted
        key = lambda z: None if z.get("key") is None else [float(v) for v in z["key"]]
        if i >= len(want) or not (x.get("intent") == y.get("intent") == want[i][0]
                                  and key(x) == key(y) == want[i][1]):
            probs.append(f"試行の不一致: {case} seed {seed} {h} {f} 試行 {i}")
            _add(c, "mismatch")
            continue
        if x["intent"] in CUES:
            if (x["hold"].get("evaluated") and y["hold"].get("evaluated")
                    and x["hold"].get("stable") is not None and y["hold"].get("stable") is not None):
                _add(c, "grip_n")
                _add(c, "grip_x", bool(x["hold"]["stable"]))
                _add(c, "grip_y", bool(y["hold"]["stable"]))
                _add(c, "grip_worse", bool(y["hold"]["stable"] and not x["hold"]["stable"]))
                _add(c, "grip_better", bool(x["hold"]["stable"] and not y["hold"]["stable"]))
                _add(c, "drops_x", x["hold"].get("drops", 0))
                _add(c, "drops_y", y["hold"].get("drops", 0))
            else:
                _add(c, "grip_na")
        if x["intent"] == "shallow":
            new = over_new(x.get("over"), y.get("over"))
            if new is None:
                _add(c, "sh_na")
            else:
                _add(c, "sh_n")
                _add(c, "sh_new_run100", bool(new))
                _add(c, "sh_x_run100", bool(x["over"]["run100"]))
        new = over_new(x.get("open_over"), y.get("open_over"))
        if new is None:
            _add(c, "op_na")
        else:
            _add(c, "op_n")
            _add(c, "op_new100", bool(new))
        v, _ = compare_open(x["release"], y["release"])
        if v == "na":
            _add(c, "rel_na")
        else:
            _add(c, "rel_n")
            if v:
                _add(c, f"rel_{v}")
    for case in cases:
        sh = intent_of(case) == "shallow"
        for _, seed, var, h, i, x, y in both_pairs(runs, cand, {case}, probs, plan, ident=True):
            c = res["both"]
            want = planned_trials(case, var)[(h, "both")]
            cw = lambda z: None if z.get("common") is None else [float(v) for v in z["common"]]   # tuple or list
            if i >= len(want) or not (cw(x) == cw(y) == want[i]):
                probs.append(f"両指の組の不一致: {case} seed {seed} {h} 組 {i}")
                _add(c, "mismatch")
                continue
            if x.get("common") is None or y.get("common") is None:
                continue                                   # no common window: not a planned comparison
            if not sh and (x.get("stable") is None or y.get("stable") is None):
                _add(c, "grip_na")
                continue
            if sh:
                new = over_new(x.get("over"), y.get("over"))
                if new is None:
                    _add(c, "sh_na")
                else:
                    _add(c, "sh_n")
                    _add(c, "sh_new_run100", bool(new))
            elif x.get("evaluated") and y.get("evaluated"):
                _add(c, "grip_n")
                _add(c, "grip_x", bool(x["stable"]))
                _add(c, "grip_y", bool(y["stable"]))
                _add(c, "grip_worse", bool(y["stable"] and not x["stable"]))
                _add(c, "drops_x", x.get("drops", 0))
                _add(c, "drops_y", y.get("drops", 0))
            else:
                _add(c, "grip_na")
    for r in _runs_checked(runs, cases, [], plan):
        for h in K.HANDS:
            for f in K.FINGERS:
                if expected(r["case"]).get((h, f), 0):
                    continue
                a, b = r["rows"].get(f"{cand[0]}|{cand[1]}|{h}|{f}"), r["rows"].get(f"{RAW[0]}|{RAW[1]}|{h}|{f}")
                if a and b and a.get("still") and b.get("still"):
                    _add(res[f], "still_n")
                    _add(res[f], "still_worse", bool(a["still"]["stable"] > b["still"]["stable"]
                                                     or a["still"]["frames"] > b["still"]["frames"]))
    return res, sorted(set(probs))


_PLANNED = {}


def planned_trials(case, variant=""):
    """02L1: the identity of every planned trial of one case: {(hand, finger): [(intent, [grip start, end])],
    (hand, 'both'): [common window or None]}, from the scenario alone (the same builder call as run_case)."""
    k = (case, variant or "")
    if k not in _PLANNED:
        _, evb = S.evaluation(case)
        vkw = VARIANTS.get(variant, {}) if variant else {}
        ev = evb(0., release_ms=vkw.get("release_ms"))
        out = {hf: [(x.get("intent", "grip"), [float(x["grip"][0]), float(x["grip"][1])]) for x in v[1]]
               for hf, v in ev.items()}
        for h in K.HANDS:
            pr, pp = ev[(h, "ring")][1], ev[(h, "pinky")][1]
            out[(h, "both")] = [None if R.common(a, b) is None else [float(v) for v in R.common(a, b)]
                                for a, b in zip(pr, pp)] if pr and pp else []
        _PLANNED[k] = out
    return _PLANNED[k]


def lmissing(res, need, kinds, measures):
    """Unevaluated comparisons (planned minus evaluated) of the given finger kinds and measures, and the extras
    (evaluated beyond the plan, which make the comparison unknown as well)."""
    miss = extra = 0
    for k in kinds:
        for m in measures:
            got = res[k].get(f"{m}_n", 0)
            want = need[k].get(m, 0)
            miss += max(0, want - got)
            extra += max(0, got - want)
    return miss, extra


def lstate(worse, miss, extra, ok_if_complete=True):
    """(state, text): NG on a confirmed worsening (with the unevaluated count), unevaluated when incomplete,
    otherwise ok if the check's own condition holds."""
    na = miss + extra
    if worse:
        return STATE_NG, f"NG（悪化 {worse}" + (f"、未評価 {na}" if na else "") + "）"
    if na:
        return STATE_NA, f"未評価（未評価 {miss}" + (f"、予定外 {extra}" if extra else "") + "）"
    return (STATE_OK, "ok") if ok_if_complete else (STATE_NG, "NG（改善なし）")


def ltarget(data, plan, plan_name):
    """None if the overall target is known, else why the selection stops."""
    why = []
    if data.get("plan") != plan_name:
        why.append(f"計画名 {data.get('plan')!r}（予定 {plan_name!r}）")
    st = [tuple(x) for x in data.get("settings") or []]
    if st != [tuple(x) for x in plan["settings"]]:
        why.append("設定の一覧が計画と違う")
    known = set(plan["cases"])
    unknown = sorted({r.get("case") for r in data.get("runs", []) if r.get("case") not in known}, key=str)
    if unknown:
        why.append("計画にない条件: " + "、".join(map(str, unknown[:3])))
    rows = {k.rsplit("|", 2)[0] for r in data.get("runs", []) for k in r.get("rows", {})}
    bad = sorted(rows - {f"{s[0]}|{s[1]}" for s in plan["settings"]})
    if bad:
        why.append("計画にない設定の行: " + "、".join(bad[:3]))
    # 02L1 (REVIEW_OPUS_5_5_02L 2 priority 2): an unknown hand / finger key, a run outside the plan (seed, variant)
    # or a duplicated run is not a warning: what was compared is unknown, so the selection stops
    keys = sorted({k.rsplit("|", 2)[1] + "|" + k.rsplit("|", 2)[2] for r in data.get("runs", [])
                   for k in r.get("rows", {})} - {f"{h}|{f}" for h in K.HANDS for f in K.FINGERS + ("both",)})
    if keys:
        why.append("不明な手・指の行: " + "、".join(keys[:3]))
    probs = []
    list(_runs_checked(data.get("runs", []), [c for c in plan["cases"]], probs, plan))
    hard = [x for x in probs if x.startswith(("予定外", "重複"))]
    if hard:
        why.append("実行の重複・予定外: " + "、".join(hard[:3]) + (f" ほか {len(hard) - 3}" if len(hard) > 3 else ""))
    return "; ".join(why) or None


def lcheck(table, need, cand, groups=None):
    """02L selection A-D with completeness. table[(group, cand)] = counts, need[group] = lneed."""
    t = lambda g: table[(g, cand)]
    sm = lambda g, key, kinds=KINDS: sum(t(g)[k].get(key, 0) for k in kinds)
    out = {}
    g = "55% 両指（握り）"
    miss, extra = lmissing(t(g), need[g], KINDS, ["grip"])
    better = (sm(g, "grip_x", ("ring", "pinky")) > sm(g, "grip_y", ("ring", "pinky"))
              and t(g)["both"].get("grip_x", 0) > t(g)["both"].get("grip_y", 0))
    out["A"] = lstate(sm(g, "grip_worse"), miss, extra, better)
    g = "正常"
    m1 = lmissing(t(g), need[g], KINDS, ["grip"])
    m2 = lmissing(t(g), need[g], ("ring", "pinky"), ["op", "rel"])
    worse = sm(g, "op_new100") + sm(g, "rel_rel") + sm(g, "rel_kept") + sm(g, "grip_worse")
    out["B"] = lstate(worse, m1[0] + m2[0], m1[1] + m2[1])
    g = "浅握り（ずれなし）"
    miss, extra = lmissing(t(g), need[g], KINDS, ["sh"])
    out["C"] = lstate(sm(g, "sh_new_run100"), miss, extra)
    worse = miss = extra = 0
    for gn, _ in (groups or L_GROUPS):
        if "+6°/+9°" in gn:
            continue
        worse += sm(gn, "rel_rel") + sm(gn, "rel_kept")
        m = lmissing(t(gn), need[gn], ("ring", "pinky"), ["rel"])
        miss, extra = miss + m[0], extra + m[1]
    out["D"] = lstate(worse, miss, extra)
    return out


FINGER_KINDS = ("ring", "pinky")


def lhold(t, need_g):
    """02L1: a hold improvement check of one group: every kind (ring, pinky, both at once) complete, no confirmed
    worsening, and each kind on its own better than OFF."""
    worse = sum(t[k].get("grip_worse", 0) for k in KINDS)
    miss, extra = lmissing(t, need_g, KINDS, ["grip"])
    flat = [k for k in KINDS if not t[k].get("grip_x", 0) > t[k].get("grip_y", 0)]
    st = lstate(worse, miss, extra, not flat)
    if st[0] == STATE_NG and not worse:
        st = (STATE_NG, "NG（改善なし: " + "・".join(KIND_LABEL[k] for k in flat) + "）")
    return st


KIND_LABEL = {"ring": "薬指", "pinky": "小指", "both": "両指同時"}


def lfinal(table, need, cand, groups=None, sel=None):
    """02L1 (REVIEW_OPUS_5_5_02L 2 priority 2): the final verdict. 'standard candidate' only if A-D, the hold
    improvements (55 % both short, and swaying; ring, pinky and both at once each on its own) and every required
    comparison (shallow without / with ±3° / one-finger shift, open holds, releases outside +6/+9, still fingers)
    are complete and without a new worsening. A confirmed worsening rejects; only missing comparisons leave it
    unevaluated. A missing comparison can never improve the verdict."""
    groups = groups or L_GROUPS
    t = lambda g: table[(g, cand)]
    lim = [gn for gn, _ in groups if "+6°/+9°" in gn]
    checks = dict(sel or lcheck(table, need, cand, groups))
    checks["H55"] = lhold(t("55% 両指（握り）"), need["55% 両指（握り）"])
    checks["Hsway"] = lhold(t("揺れ（指ごとの位相）"), need["揺れ（指ごとの位相）"])
    worse = miss = extra = 0
    for gn in ("浅握り（ずれなし）", "浅握り ±3°", "片指だけのずれ（+6°）"):
        worse += sum(t(gn)[k].get("sh_new_run100", 0) for k in KINDS)
        m = lmissing(t(gn), need[gn], KINDS, ["sh"])
        miss, extra = miss + m[0], extra + m[1]
    checks["SH"] = lstate(worse, miss, extra)
    worse = miss = extra = 0
    for gn, _ in groups:                          # every full grip outside the known limits: complete, not worse
        if gn in lim:
            continue
        worse += sum(t(gn)[k].get("grip_worse", 0) for k in KINDS)
        m = lmissing(t(gn), need[gn], KINDS, ["grip"])
        miss, extra = miss + m[0], extra + m[1]
    checks["GRIP"] = lstate(worse, miss, extra)
    worse = miss = extra = 0
    for gn, _ in groups:
        worse += sum(t(gn)[k].get("op_new100", 0) for k in FINGER_KINDS)
        m = lmissing(t(gn), need[gn], FINGER_KINDS, ["op"])
        miss, extra = miss + m[0], extra + m[1]
    checks["OP"] = lstate(worse, miss, extra)
    worse = miss = extra = 0
    for gn, _ in groups:
        if gn in lim:
            continue
        worse += sum(t(gn)[k].get("rel_rel", 0) + t(gn)[k].get("rel_kept", 0) for k in FINGER_KINDS)
        m = lmissing(t(gn), need[gn], FINGER_KINDS, ["rel"])
        miss, extra = miss + m[0], extra + m[1]
    checks["REL"] = lstate(worse, miss, extra)
    worse = miss = extra = 0
    for gn, _ in groups:
        worse += sum(t(gn)[k].get("still_worse", 0) for k in FINGER_KINDS)
        m = lmissing(t(gn), need[gn], FINGER_KINDS, ["still"])
        miss, extra = miss + m[0], extra + m[1]
    checks["STILL"] = lstate(worse, miss, extra)
    states = [v[0] for v in checks.values()]
    verdict = "不合格" if STATE_NG in states else "未評価" if STATE_NA in states else "標準候補"
    return {"checks": checks, "verdict": verdict}


def standard_02l(sel, pair_02l):
    """The 02L final rule, kept only to show the defect (REVIEW_OPUS_5_5_02L 2 priority 2): it looked at the
    single-finger net sway gain and at false-grip counts, never at whether those comparisons were complete."""
    return (all(v[0] == STATE_OK for v in sel.values()) and pair_02l["gain"] > 0
            and not any(pair_02l[k] for k in ("false_noshift", "false_3", "false_one", "false_open", "release")))


def lcell(c, n, kind):
    g = lambda k: c.get(k, 0)
    if kind == "grip":
        if not n.get("grip"):
            return None
        return (f"握り {g('grip_x')}/{n['grip']}（OFF {g('grip_y')}、悪化 {g('grip_worse')}、途中切れ {g('drops_x')}"
                f"〔OFF {g('drops_y')}〕" + (f"、未評価 {n['grip'] - g('grip_n')}" if n['grip'] - g('grip_n') else "") + "）")
    if kind == "sh":
        if not n.get("sh"):
            return None
        return (f"浅握りの新規誤握り {g('sh_new_run100')}/{n['sh']}"
                + (f"（未評価 {n['sh'] - g('sh_n')}）" if n['sh'] - g('sh_n') else ""))
    if kind == "op":
        if not n.get("op"):
            return None
        return (f"開き保持の新規誤握り {g('op_new100')}/{n['op']}"
                + (f"（未評価 {n['op'] - g('op_n')}）" if n['op'] - g('op_n') else ""))
    if kind == "rel":
        if not n.get("rel"):
            return None
        return (f"未開放 {g('rel_rel')}・再上昇 {g('rel_kept')} /{n['rel']}"
                + (f"（未評価 {n['rel'] - g('rel_n')}）" if n['rel'] - g('rel_n') else ""))
    return None


def lreport(data, out=print, plan_name="02l", groups=None):
    """02L (REVIEW_OPUS_5_5_02K1 3.2): side-by-side table of B2 L75 x D0/D25/D50/D60 with D25 L50/L90/L100 as
    controls, per group, finger kind and both fingers, with every denominator and the unevaluated counts; the
    selection with completeness; and the sway-hold gain paired with the false-grip and release worsening."""
    plan = PLANS[plan_name]
    groups = groups or L_GROUPS
    stop = ltarget(data, plan, plan_name)
    out("02L 比較（合成 R1、OFF と同じ試行で対にする。分母は計画から。閾値は試験値で VRChat の値ではない）")
    if stop:
        out(f"選定停止: 対象全体が不明（{stop}）")
        return None
    runs = data["runs"]
    cands = [(s[0], s[1]) for s in plan["settings"] if (s[0], s[1]) != RAW]
    run_probs = []
    list(_runs_checked(runs, None, run_probs, plan))
    out(f"計画 {plan_name}: {len(plan['cases'])} ケース x {len(plan['seeds'])} seed x {len(plan['settings'])} 設定;"
        f" 実行単位の問題 {len(run_probs)}" + ("" if not run_probs else " — " + "; ".join(run_probs[:5])))
    need = {gn: lneed(cases, plan) for gn, cases in groups}
    table, probs_all = {}, []
    for gn, cases in groups:
        out(f"\n## {gn}: " + "、".join(cases))
        for c in cands:
            res, probs = lcount(runs, c, cases, plan)
            table[(gn, c)] = res
            probs_all += probs
            cells = []
            for k in KINDS:
                parts = [lcell(res[k], need[gn][k], m) for m in ("grip", "sh", "op", "rel")
                         if k != "both" or m in ("grip", "sh")]
                parts = [x for x in parts if x]
                if need[gn][k].get("still"):
                    parts.append(f"静止 悪化 {res[k].get('still_worse', 0)}/{need[gn][k]['still']}")
                if parts:
                    cells.append(f"{k}: " + "; ".join(parts))
            out(f"  {c[0]:2s} {c[1]:9s} " + " | ".join(cells))
    out("\n## 選定表（02L: 必要な比較がそろったときだけ ok。確定した悪化は NG、未評価数を併記）")
    out("  A 55% の握りが OFF より改善（単指・両指同時、悪化 0）  B 正常入力で誤握り・未開放・再上昇・握りの悪化なし")
    out("  C ずれなしの浅握りで新規の 100 ms 誤握りなし  D 開放の悪化が +6°/+9° 以外にない")
    sel = {}
    for c in cands:
        sel[c] = lcheck(table, need, c, groups)
        out(f"  {c[0]:2s} {c[1]:9s} " + "  ".join(f"{k} {v[1]}" for k, v in sel[c].items()))
    out("\n## 揺れ保持・浅握り・開放の対（同じ設定。数は指別、両指同時は別欄で、足し合わせない。+6°/+9° は適用限界）")
    pair = {}
    lim = [gn for gn, _ in groups if "+6°/+9°" in gn]
    for c in cands:
        t = lambda gn: table[(gn, c)]
        n = lambda gn, k, m: need[gn][k].get(m, 0)
        sw = "揺れ（指ごとの位相）"
        d = {"sway": {k: (t(sw)[k].get("grip_x", 0), t(sw)[k].get("grip_y", 0), n(sw, k, "grip")) for k in KINDS},
             "breaks": {k: (t(sw)[k].get("drops_x", 0), t(sw)[k].get("drops_y", 0)) for k in KINDS},
             "shallow": {gn: {k: (t(gn)[k].get("sh_new_run100", 0), n(gn, k, "sh"), n(gn, k, "sh") - t(gn)[k].get("sh_n", 0))
                              for k in KINDS}
                         for gn in ("浅握り（ずれなし）", "浅握り ±3°", "片指だけのずれ（+6°）") + tuple(lim)},
             "open": {k: sum(t(gn)[k].get("op_new100", 0) for gn, _ in groups) for k in FINGER_KINDS},
             "release": {k: sum(t(gn)[k].get("rel_rel", 0) + t(gn)[k].get("rel_kept", 0)
                                for gn, _ in groups if gn not in lim) for k in FINGER_KINDS},
             "release_limit": {k: sum(t(gn)[k].get("rel_rel", 0) + t(gn)[k].get("rel_kept", 0) for gn in lim)
                               for k in FINGER_KINDS}}
        pair[c] = d
        out(f"  {c[0]:2s} {c[1]:9s} 揺れ保持 " + " / ".join(f"{d['sway'][k][0]}/{d['sway'][k][2]}（OFF {d['sway'][k][1]}）"
                                                         for k in KINDS)
            + "  途中切れ " + " / ".join(f"{d['breaks'][k][0]}（OFF {d['breaks'][k][1]}）" for k in KINDS))
        for gn, v in d["shallow"].items():
            if not any(v[k][1] for k in KINDS):
                continue
            out(f"  {'':12s} 浅握りの新規誤握り {gn}: " + " / ".join(
                f"{v[k][0]}/{v[k][1]}" + (f"（未評価 {v[k][2]}）" if v[k][2] else "") for k in KINDS))
        out(f"  {'':12s} 開き保持の新規誤握り {d['open']['ring']} / {d['open']['pinky']}"
            f"  開放の悪化 {d['release']['ring']} / {d['release']['pinky']}"
            f"〔+6°/+9° {d['release_limit']['ring']} / {d['release_limit']['pinky']}〕（各欄 薬指 / 小指 / 両指同時の順）")
    out("\n## 最終選定（02L1: 標準は次の全項目が ok の場合だけ。確定した悪化は不合格、比較の不足だけなら未評価）")
    out("  H55 両指 55% の握り / Hsway 揺れながらの握り: 薬指・小指・両指同時が個別に OFF より改善し悪化なし")
    out("  SH ずれなし・±3°・片指ずれの浅握り / GRIP 握りの保持（+6°/+9° 以外） / OP 開き保持 / REL 開放（+6°/+9° 以外） / "
        "STILL 静止の指: 比較がそろい新規の悪化 0")
    final = {}
    for c in cands:
        f = lfinal(table, need, c, groups, sel[c])
        final[c] = f
        out(f"  {c[0]:2s} {c[1]:9s} {f['verdict']}: " + "  ".join(f"{k} {v[1]}" for k, v in f["checks"].items()))
    std = [c for c in cands if final[c]["verdict"] == "標準候補"]
    out("\n## 結論: " + ("標準候補 " + "、".join(f"{c[0]} {c[1]}" for c in std) if std else "標準候補なし")
        + "（" + "、".join(f"{c[0]} {c[1]} {final[c]['verdict']}" for c in cands) + "）")
    probs_all = sorted(set(probs_all))
    out(f"\n  計画キーの問題: {len(probs_all)}" + ("" if not probs_all else " — " + "; ".join(probs_all[:8])))
    return {"selection": sel, "pairs": pair, "standard": std, "table": table, "need": need, "final": final}


# ---------------------------------------------------------------- static curves
def curves(out=print):
    """Static map metrics at the synthetic person's own calibration (seed 3): steepest slope, output at intended
    shares of the own range, and how far the input must loosen from C before the output moves 5 % of T."""
    out("Static curves at the seed-3 calibration of each person (DIP joint of each finger shown; every joint checked"
        " for the maximum slope). F/T at input = 25/50/75/80/100 % of the own range C; loosen = input decrease from C"
        " (as % of C) before the output falls by 5 % of T; slope = max dF/dtheta over [0, 1.2 C].")
    for case in ("両指不足", "狭い入力域（40%）", "関節ごとに不足量が違う（近位 70→遠位 40%）"):
        calib_sims, _ = S.evaluation(case)
        profs, _ = E.calibrate_for(calib_sims, 3)
        out(f"\n## {case}")
        for form, label, D, L in SETTINGS:
            cells = []
            for finger in K.FINGERS:
                p = profs.get(("right", finger, "1"))
                if p is None:
                    cells.append(f"{finger} uncalibrated")
                    continue
                Tj = C.SYN["right"][finger]["T"]
                slope = 0.
                for j in K.FINGER[finger]["joints"]:
                    Cj, sg = p["C"][j], p["sigma"][j]
                    F = lambda th: th if (D == 0 and L == 0) else K.map_angle(th, Cj, sg, Tj[j], D, L, None, form)[0]
                    xs = [1.2 * Cj * i / 2400 for i in range(2401)]
                    fs = [F(x) for x in xs]
                    slope = max(slope, max((b - a) / (xs[1] - xs[0]) for a, b in zip(fs, fs[1:])))
                j = REP_J[finger]
                Cj, sg, tj = p["C"][j], p["sigma"][j], Tj[j]
                F = lambda th: th if (D == 0 and L == 0) else K.map_angle(th, Cj, sg, tj, D, L, None, form)[0]
                lv = "/".join(f"{F(q * Cj) / tj:.2f}" for q in (.25, .5, .75, .8, 1.))
                top = F(Cj)
                th = Cj
                while th > 0 and F(th) > top - .05 * tj:
                    th -= Cj / 2000
                out_l = 100 * (Cj - th) / Cj
                cells.append(f"{finger} F/T {lv}  loosen {out_l:.1f}%  slope {slope:.2f}")
            out(f"  {form:2s} {label:9s} " + "   ".join(cells))
    return 0


REP_J = {"ring": "19", "pinky": "24"}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    jobs = 16
    if "--jobs" in argv:
        jobs = int(argv[argv.index("--jobs") + 1])
    if len(argv) >= 2 and argv[0] == "run":
        return cmd_run(argv[1], jobs)
    if len(argv) >= 2 and argv[0] == "variants":
        return cmd_variants(argv[1], jobs)
    if len(argv) >= 2 and argv[0] == "shallow":
        return cmd_shallow(argv[1], jobs)
    if len(argv) >= 2 and argv[0] == "sreport":
        return sreport(json.loads(Path(argv[1]).read_text(encoding="utf8")))
    if len(argv) >= 2 and argv[0] == "kgrid":
        return cmd_kgrid(argv[1], jobs)
    if len(argv) >= 2 and argv[0] == "lgrid":
        return cmd_lgrid(argv[1], jobs)
    if len(argv) >= 3 and argv[0] == "lreport":
        data = json.loads(Path(argv[1]).read_text(encoding="utf8"))
        lines = []
        lreport(data, out=lines.append)
        d = Path(argv[2])
        d.mkdir(parents=True, exist_ok=True)
        (d / "lgrid_report.txt").write_text("\n".join(lines) + "\n", encoding="utf8")
        print(f"written {d / 'lgrid_report.txt'} ({len(lines)} lines)")
        return 0
    if len(argv) >= 3 and argv[0] == "kreport":
        data = json.loads(Path(argv[1]).read_text(encoding="utf8"))
        d = Path(argv[2])
        d.mkdir(parents=True, exist_ok=True)
        lines = []
        kreport(data, out=lines.append)
        sreport(data, out=lines.append, plan=dict(PLANS["02k"], cases=SHALLOW_CASES + [
            c for c in S.SHIFT_SMALL_02K + S.SHIFT_ONE_02K if "浅握り" in c]))
        (d / "kgrid_report.txt").write_text("\n".join(lines) + "\n", encoding="utf8")
        print(f"written {d / 'kgrid_report.txt'} ({len(lines)} lines)")
        return 0
    if len(argv) >= 3 and argv[0] == "report":
        data = json.loads(Path(argv[1]).read_text(encoding="utf8"))
        d = Path(argv[2])
        d.mkdir(parents=True, exist_ok=True)
        runs = data["runs"]
        coverage_csv(runs, d / "coverage.csv", PLANS["main"])
        lines = []
        add = lines.append
        add("# 1. The 02G seed only (seed 3; plan main-seed3)")
        verdict([r for r in runs if r["seed"] == 3], out=add, plan=PLANS["main-seed3"])
        add("\n# 2. All six seeds (3 and the five fixed before 02H; plan main)")
        verdict(runs, out=add, plan=PLANS["main"])
        tables(runs, out=add)
        natural(runs, out=add)
        (d / "release_report.txt").write_text("\n".join(lines) + "\n", encoding="utf8")
        print("\n".join(lines))
        return 0
    if len(argv) >= 2 and argv[0] == "vreport":
        data = json.loads(Path(argv[1]).read_text(encoding="utf8"))
        vreport(data)
        return 0
    if argv and argv[0] == "curves":
        return curves()
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
