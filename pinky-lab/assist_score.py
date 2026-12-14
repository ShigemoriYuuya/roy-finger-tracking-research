"""PINKY_WIP 02H/02I: test-only scoring of grip holding and release (REVIEW_OPUS_5_5_02G 3, REVIEW_OPUS_5_5_02H 2.1).

Pure functions over a series of samples (t ms, curl or None, k). k is the input update number (synthetic: the
stream's serial, one per scheduled update; logs: the driver serial). The thresholds are the 02G test values,
fixed before the runs and NOT VRChat's thresholds; they must never become a product detector or a latch.

02I: continuity is decided by the update number, not by the time between samples. Two samples are consecutive
only if their update numbers differ by exactly 1 and both have a value. A missing update (absent from the list or
given as None) always breaks a run, never counts as held or open time, and is counted apart ("missing breaks" /
"unobservable") from a real drop below the threshold. A 2-tuple (t, v) gets k = round(t / period).

  stable grip   inside the intended hold window [grip start, release): curl >= 0.85 for >= 100 ms (first to last
                sample of an unbroken run), then unbroken until the last update before the release. A touch shorter
                than 100 ms before that does not count either way; a break after the first 100 ms hold fails the
                trial even if the grip comes back. No sample with a value in the window = not evaluated.
  release       grip off: first sample < 0.85 from the intended release start (reported from that start; an input
                that only grips with the correction has no uncorrected counterpart). Open: first sample <= 0.15
                ("first"), start of the first unbroken >= 100 ms stretch <= 0.15 ("stable", the paired comparison),
                and whether it then stayed <= 0.15 until the next grip starts ("kept": True / False = rose again /
                None = missing updates leave it unobservable).
  together      ring and pinky of one hand on the union of their update numbers: min(ring, pinky) where both have a
                value, None where either is missing; scored like one finger over the common hold window
                [later grip start, earlier release). No common window = not scored as simultaneous.

02K (REVIEW_OPUS_5_5_02J 2.2, priority 1): 'stable' above is the FULL-grip measure (held from the first 100 ms
until the release). It must not decide an unintended grip: a 150 ms excursion above 0.85 in the middle of a shallow
hold that then falls back is not 'stable' and was counted as no false grip. excursion() reports three separate
measures for shallow holds and open holds: 'reached' (any sample >= 0.85), 'run100' (at least one unbroken run of
>= 100 ms; runs never cross a missing update) and 'held' (the full-grip 'stable'), with the longest run, the number
of runs and of >= 100 ms runs, and the missing updates.
"""
import math
from statistics import median

GRIP, OPEN = .85, .15
STABLE_MS = 100.
PERIOD = 11.          # synthetic input period; only used to number 2-tuples and to check the last update


def norm(series, period=PERIOD):
    """[(t, v, k)] sorted by k, from (t, v) or (t, v, k) items."""
    out = []
    for x in series:
        if len(x) >= 3:
            out.append((x[0], x[1], x[2]))
        else:
            out.append((x[0], x[1], int(round(x[0] / period))))
    out.sort(key=lambda x: x[2])
    return out


def window(series, a, b, period=PERIOD):
    return [x for x in norm(series, period) if a <= x[0] < b]


def runs(samples, pred, period=PERIOD):
    """Maximal unbroken runs of samples meeting pred. Returns [(t_first, t_last, index_first, index_last)].
    A run ends at a sample that fails pred, a None, or a jump in the update number."""
    samples = norm(samples, period)
    out, cur, prev_k = [], None, None
    for i, (t, v, k) in enumerate(samples):
        ok = v is not None and pred(v)
        if ok and cur is not None and k == prev_k + 1:
            cur[1], cur[3] = t, i
        elif ok:
            if cur is not None:
                out.append(tuple(cur))
            cur = [t, t, i, i]
        else:
            if cur is not None:
                out.append(tuple(cur))
            cur = None
        prev_k = k
    if cur is not None:
        out.append(tuple(cur))
    return out


def missing_in(w):
    """Missing updates inside a window: None samples plus jumps in the update number."""
    gaps = sum(max(0, b[2] - a[2] - 1) for a, b in zip(w, w[1:]))
    return gaps + sum(1 for x in w if x[1] is None)


def _breaks(w, r0, r1):
    """Between two runs: was it a real drop (some sample with a value below the threshold) or only missing?"""
    between = w[r0[3] + 1:r1[2]]
    return "drop" if any(v is not None for _, v, _ in between) else "missing"


def hold(series, a, b, period=PERIOD):
    """Grip holding inside [a, b). Keys: evaluated, stable, t_stable (ms from a), drops (real falls below 0.85
    after the first reach), missing_breaks (runs broken only by missing updates), regrips, longest (ms), ratio
    (held ms / window ms), reached (any sample >= GRIP, the 02G criterion), samples, missing.

    02L1 (REVIEW_OPUS_5_5_02L 2 priority 2): 'stable' False is only reported when no missing update (inside or at
    the window edges) could hide a stable grip, i.e. when even every missing update at >= GRIP would not make it
    stable; otherwise stable is None (cannot be ruled out). With every update present the values are those of 02L."""
    w = window(series, a, b, period)
    out = _hold_w(w, a, b, period)
    if out.get("evaluated") and not out["stable"]:
        g = grid(w, a, b, period)
        if any(v is None for _, v in g):
            filled = [(t, 1. if v is None else v, i) for i, (t, v) in enumerate(g)]
            if _hold_w(filled, a, b, period)["stable"]:
                out["stable"] = None
    return out


def _hold_w(w, a, b, period):
    if not any(v is not None for _, v, _ in w):
        return {"evaluated": False}
    up = runs(w, lambda v: v >= GRIP, period)
    held = sum(r[1] - r[0] for r in up)
    out = {"evaluated": True, "reached": bool(up), "longest": max((r[1] - r[0] for r in up), default=0.),
           "ratio": held / (b - a), "drops": 0, "missing_breaks": 0, "regrips": 0, "stable": False,
           "t_stable": None, "samples": sum(1 for x in w if x[1] is not None), "missing": missing_in(w)}
    if up:
        for r0, r1 in zip(up, up[1:]):
            out["drops" if _breaks(w, r0, r1) == "drop" else "missing_breaks"] += 1
        tail = w[up[-1][3] + 1:]
        if tail:                                       # after the last run: fell, or the samples stopped
            out["drops" if any(v is not None for _, v, _ in tail) else "missing_breaks"] += 1
        elif b - w[-1][0] > period + 1e-6:
            out["missing_breaks"] += 1                 # the last updates before the release never arrived
        out["regrips"] = len(up) - 1
        # the grip counts once it has held for 100 ms; from then on it must not break until the release
        first = next((i for i, r in enumerate(up) if r[1] - r[0] >= STABLE_MS), None)
        last = up[-1]
        ends_at_release = last[3] == len(w) - 1 and b - w[-1][0] <= period + 1e-6
        if first == len(up) - 1 and ends_at_release:
            out["stable"], out["t_stable"] = True, last[0] - a
    return out


def grid(w, a, b, period=PERIOD):
    """02L: the window's samples with every missing update put back as (t, None): missing update numbers inside,
    and updates that would have fallen in [a, b) before the first or after the last sample (the window edges)."""
    if not w:
        return []
    out, m, lead = [], 1, []
    while w[0][0] - m * period >= a - 1e-6:
        lead.append((w[0][0] - m * period, None))
        m += 1
    out += reversed(lead)
    for i, x in enumerate(w):
        if i:
            gap = x[2] - w[i - 1][2] - 1
            for g in range(1, gap + 1):
                out.append((w[i - 1][0] + g * (x[0] - w[i - 1][0]) / (gap + 1), None))
        out.append((x[0], x[1]))
    m = 1
    while w[-1][0] + m * period < b - 1e-6:
        out.append((w[-1][0] + m * period, None))
        m += 1
    return out


def hidden_run(g, ms=STABLE_MS, pred=None):
    """02L: True if missing updates could hide (or complete) an unbroken run of >= ms at or above GRIP: a stretch
    of samples that are each missing or >= GRIP, holding at least one missing update, spanning >= ms. 02L1: `pred`
    another condition (the opening <= OPEN of a release)."""
    pred = pred or (lambda v: v >= GRIP)
    start = None
    has_missing = False
    for i, (t, v) in enumerate(g + [(None, None)]):
        if t is not None and (v is None or pred(v)):
            if start is None:
                start, has_missing = t, False
            has_missing |= v is None
            last = t
            continue
        if start is not None and has_missing and last - start >= ms - 1e-6:
            return True
        start = None
    return False


def excursion(series, a, b, period=PERIOD):
    """02K: grip excursions inside [a, b) (a shallow hold or an open hold). Keys: evaluated, reached, run100, held,
    longest (ms), runs (count of runs >= 0.85), runs100 (count of runs of >= 100 ms), missing. A run is first to
    last sample of an unbroken stretch (update numbers consecutive, every value >= 0.85).

    02L (REVIEW_OPUS_5_5_02K1 3.2): an observed 100 ms run stays True; runs are never joined across missing updates;
    but 'none' (False) is only reported when no missing update at the window start, end or middle could hide a
    100 ms run (else run100 is None = cannot be ruled out). The same for 'reached' (any missing update and no
    observed sample >= 0.85: None) and 'held' (missing and not observed held: None). 'complete' says whether every
    update of the window was observed; 'missing_edges' counts the updates missing before the first / after the
    last sample. With every update present the values are those of 02K."""
    w = window(series, a, b, period)
    if not any(v is not None for _, v, _ in w):
        return {"evaluated": False}
    up = runs(w, lambda v: v >= GRIP, period)
    long_runs = [r for r in up if r[1] - r[0] >= STABLE_MS]
    g = grid(w, a, b, period)
    gaps = sum(1 for _, v in g if v is None)
    edges = gaps - missing_in(w)
    held = bool(hold(w, a, b, period).get("stable"))
    return {"evaluated": True,
            "reached": True if up else (None if gaps else False),
            "run100": True if long_runs else (None if hidden_run(g) else False),
            "held": True if held else (None if gaps else False),
            "longest": max((r[1] - r[0] for r in up), default=0.), "runs": len(up), "runs100": len(long_runs),
            "missing": missing_in(w), "missing_edges": edges, "complete": gaps == 0}


def release(series, r, end, period=PERIOD):
    """Opening after the intended release start r, until end (the next grip's start). Keys: evaluated, grip_off
    (ms to the first sample < GRIP), first (ms to the first sample <= OPEN), stable (ms to the start of the first
    unbroken >= 100 ms stretch <= OPEN; None = not released), kept (True / False / None, see the module text),
    rerise (rises above OPEN after the stable opening), missing (missing updates in the window)."""
    w = window(series, r, end, period)
    if not any(v is not None for _, v, _ in w):
        return {"evaluated": False}
    off = next((t - r for t, v, _ in w if v is not None and v < GRIP), None)
    first = next((t - r for t, v, _ in w if v is not None and v <= OPEN), None)
    st = next((x for x in runs(w, lambda v: v <= OPEN, period) if x[1] - x[0] >= STABLE_MS), None)
    out = {"evaluated": True, "grip_off": off, "first": first, "stable": None if st is None else st[0] - r,
           "rerise": 0, "kept": None, "missing": missing_in(w)}
    # 02L1 (REVIEW_OPUS_5_5_02L 2 priority 2): 'not released' only if no missing update could hide a 100 ms opening
    out["opened"] = True if st is not None else (None if hidden_run(grid(w, r, end, period),
                                                                  pred=lambda v: v <= OPEN) else False)
    if st is not None:
        after = w[st[2]:]
        out["rerise"] = sum(1 for (_, p, _), (_, v, _) in zip(after, after[1:])
                            if p is not None and p <= OPEN and v is not None and v > OPEN)
        rose = any(v is not None and v > OPEN for _, v, _ in after)
        unobserved = missing_in(after) > 0 or end - after[-1][0] > period + 1e-6
        out["kept"] = False if rose else (None if unobserved else True)
    return out


def false_grip(series, a, b, period=PERIOD):
    """Inside an open hold: any sample >= GRIP (02G criterion) and any unbroken >= 100 ms stretch >= GRIP."""
    w = window(series, a, b, period)
    if not any(v is not None for _, v, _ in w):
        return {"evaluated": False}
    up = runs(w, lambda v: v >= GRIP, period)
    return {"evaluated": True, "any": bool(up), "stable": any(x[1] - x[0] >= STABLE_MS for x in up),
            "missing": missing_in(w)}


def residual(series, a, b, period=PERIOD):
    vals = [v for t, v, _ in norm(series, period) if (a + b) / 2 <= t < b and v is not None]
    return median(vals) if vals else None


def combine(ring, pinky, period=PERIOD):
    """min(ring, pinky) on the union of both fingers' update numbers; None where either is missing (02I)."""
    r = {k: (t, v) for t, v, k in norm(ring, period)}
    p = {k: (t, v) for t, v, k in norm(pinky, period)}
    out = []
    for k in sorted(set(r) | set(p)):
        t = (r.get(k) or p.get(k))[0]
        a, b = r.get(k, (t, None))[1], p.get(k, (t, None))[1]
        out.append((t, None if a is None or b is None else min(a, b), k))
    return out


def common(pr, pp):
    """Common intended hold window of one ring trial and one pinky trial, or None."""
    a, b = max(pr["grip"][0], pp["grip"][0]), min(pr["release"], pp["release"])
    return (a, b) if b > a else None


def level(series, a, b, period=PERIOD):
    v = [x for _, x, _ in window(series, a, b, period) if x is not None]
    return median(v) if v else float("nan")


def trial_scores(series, phases, period=PERIOD):
    """Per trial: hold, release, false grip in the preceding open hold, residual late in the next open hold;
    plus 'level' (median curl in the hold) for intentional shallow grips and 'steps' (median curl per loosening
    step, 02I)."""
    out = []
    s = norm(series, period)
    for p in phases:
        g = hold(s, *p["grip"], period=period)
        tr = {"hold": g, "release": release(s, p["release"], p["next_open"][1], period),
              "false": false_grip(s, *p["open"], period=period), "residual": residual(s, *p["next_open"], period=period),
              "over": excursion(s, *p["grip"], period=period), "open_over": excursion(s, *p["open"], period=period),
              "level": level(s, *p["grip"], period=period), "intent": p.get("intent", "grip"),
              "target": p.get("target", 1.), "key": [p["grip"][0], p["grip"][1]]}   # 02L1: the trial's identity
        if p.get("steps"):
            tr["steps"] = [(lv, level(s, x0, x1, period)) for lv, x0, x1 in p["steps"]]
        out.append(tr)
    return out


def together(ring, pinky, pr, pp, period=PERIOD):
    """Both fingers of one hand: per trial pair, the stable grip of min(ring, pinky) in the common window."""
    both = combine(ring, pinky, period)
    out = []
    for a, b in zip(pr, pp):
        cw = common(a, b)
        if cw is None:
            out.append({"common": None})
            continue
        out.append({"common": cw, **hold(both, *cw, period=period), "over": excursion(both, *cw, period=period)})
    return out


def pctl(v, p):
    """Nearest-rank percentile, the rule of bend_proto.pctl (ceil(p n)-th value); None for no values."""
    if not v:
        return None
    s = sorted(v)
    return s[max(0, math.ceil(p * len(s)) - 1)]
