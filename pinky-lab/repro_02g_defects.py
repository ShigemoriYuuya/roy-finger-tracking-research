"""PINKY_WIP 02H: reproduce the REVIEW_OPUS_5_5_02G section 3 defects on a module set (02G code or the current).

  python -B repro_02g_defects.py <folder with assist_*.py>     e.g. a copy of commit 63e87a7's pinky-lab files

Prints one line per defect: "present" or "fixed". Reads nothing outside the given folder and this lab; writes only
temporary files. Used as evidence that the 02H tests target real 02G behaviour.
"""
import importlib
import json
import math
import sys
import tempfile
from pathlib import Path
from statistics import median


def load(folder):
    sys.path.insert(0, str(folder))
    for m in ("assist_core", "assist_calib", "assist_scenarios", "assist_store", "assist_eval"):
        sys.modules.pop(m, None)
    return [importlib.import_module(m) for m in ("assist_core", "assist_calib", "assist_scenarios", "assist_store",
                                                  "assist_eval")]


def main(folder):
    K, C, S, ST, E = load(folder)
    out = []
    std = "標準: 両手 4 指とも届かない（55%）"
    fs, kw = S.CALIBRATION[std](C.PREP_MS)

    # 1. a late batch: samples before the start of the 10 s are used
    clock = C.Clock(0)
    st = C.SyntheticStream(fs, **kw)
    cal = C.Calibrator(K.HANDS, C.syn_axis_data(), clock).start()
    clock.advance(3000)
    cal.feed(st.frames_until(clock.now()))
    early = sum(1 for b in cal.data.values() for t in b["t"] if t < C.PREP_MS)
    out.append(("samples before the measurement start used from a late batch", early > 0, f"{early} samples"))

    # 2. the shallow trip inside a merged open visit counted as endpoint samples
    cal = E.run_cal(*S.CALIBRATION["浅い 1 往復を含む"](C.PREP_MS))
    v = next(iter(cal.results.values()))
    sig = v["profile"]["sigma"] if v["ok"] else {}
    out.append(("shallow trip inflates sigma (sigma > 0.3 deg on a 0.15 deg noise input)",
                any(x > .3 for x in sig.values()), f"sigma {', '.join(f'{x:.2f}' for x in sig.values())}"))

    # 3. sigma pooled over both ends: the shaking closed end is hidden by a long quiet open end
    tr = C.cycles(period=2500, start=C.PREP_MS + 200, shape=(.55, .1, .2, .1))
    cal = E.run_cal({(h, f): C.FingerSim(track=tr, deficit="linear", jitter=.012) for h in K.HANDS for f in K.FINGERS})
    k = ("right", "pinky", "1")
    b, prof = cal.data[k], cal.results[k].get("profile")
    if prof:
        j = "23"
        vis, cyc, _ = C.detect(b["t"], b["s"], b["seg_of"])
        idx = lambda v: (C.idx(v) if hasattr(C, "idx") else range(v[1], v[2] + 1))
        th = lambda i: K.split(prof["o"][j], prof["u"][j], b["q"][i][j])[0]
        closed = [th(i) - median(th(x) for x in idx(c[1])) for c in cyc for i in idx(c[1])]
        want = max(.25, 1.4826 * median(abs(x) for x in closed))
        out.append(("sigma smaller than the closed end's own MAD", prof["sigma"][j] < want - 1e-9,
                    f"sigma {prof['sigma'][j]:.2f} vs closed end {want:.2f}"))

    # 4. release judged on + only
    base = C.cycles(period=2500, start=C.PREP_MS + 200, phase=-350)      # last open rest: the final 400 ms
    trn = lambda t: base(t) - .3 * (t >= C.PREP_MS + 9500)
    cal = E.run_cal({(h, f): C.FingerSim(track=trn, deficit="none") for h in K.HANDS for f in K.FINGERS})
    r = cal.results[("left", "ring", "1")]
    out.append(("last open end 30 % further open is accepted", r["ok"], f"release {r.get('release', math.nan):+.2f}"))

    # 5. no input: the result has no 'cycles' (the end screen reads it)
    clock = C.Clock(0)
    cal = C.Calibrator(K.HANDS, C.syn_axis_data(), clock).start()
    clock.advance(C.PREP_MS + C.MEASURE_MS)
    cal.tick()
    out.append(("no-input result lacks 'cycles'", any("cycles" not in x for x in cal.results.values()), ""))

    # 6. first failure reported as 'kept the previous value'
    msg = C.summary(E.run_cal(*S.CALIBRATION["動かない指: 右薬指"](C.PREP_MS)).results, K.HANDS)
    out.append(("first failure says the previous value was kept", "前回の値を維持" in msg, msg[-40:]))

    # 7. a profile whose hand differs from its key, or with C = NaN, passes the store check
    s = ST.default_state()
    cal = E.run_cal(fs, kw)
    p = dict(cal.results[("left", "pinky", "1")]["profile"])
    bad = dict(p, hand="right")
    s["profiles"][f"{C.SYN_DEVICE}|left|pinky|1"] = bad
    try:
        ST.check_state(s)
        accepted = True
    except ValueError:
        accepted = False
    out.append(("profile with a hand different from its key accepted", accepted, ""))
    s["profiles"][f"{C.SYN_DEVICE}|left|pinky|1"] = dict(p, C={j: float("nan") for j in p["C"]})
    try:
        ST.check_state(s)
        accepted = True
    except ValueError:
        accepted = False
    out.append(("profile with C = NaN accepted", accepted, ""))

    # 8. any file name accepted as the prototype file (a foreign file could be moved aside)
    d = Path(tempfile.mkdtemp())
    try:
        ST.Store(d / "settings.json")
        named = True
    except ValueError:
        named = False
    out.append(("any file name accepted as the prototype file", named, ""))

    # 9. time reversal in a file hidden by the sort (no break)
    p = d / "record_right_3_1.jsonl"
    st = C.SyntheticStream(S.CALIBRATION[std](0)[0], hands=("right",))
    with open(p, "w", encoding="utf8") as f:
        f.write(json.dumps({"op": "record", "hand": "right", "mask": 1, "parent": C.PARENT}) + "\n")
        fr = st.frames_until(12000)
        for i, x in enumerate(fr):
            t = x.t - (1000 if x.t >= 6000 else 0)
            f.write(json.dumps({"t": t, "stage": 0, "driver1": {"ms": t, "serial": i, "raw": x.raw, "sent": x.sent,
                                                                "why": 0, "applied": 0}}) + "\n")
        f.write(json.dumps({"end": "complete", "rows": len(fr)}) + "\n")
    fsrc = C.FileStream(p)
    out.append(("time reversal in file order not reported", "reversed" not in fsrc.counts,
                f"counts {sorted(fsrc.counts)}"))

    # 10. 02G scoring: a grip that drops once and never comes back is a success with 0 breaks
    ser = [(t, .95 if 500 <= t < 1200 else .7 if t < 2000 else 0., None, "ok", "") for t in range(0, 4000, 11)]
    ph = {"open": (0, 500), "grip": (500, 2000), "release": 2000, "next_open": (2500, 4000)}
    m = E.metrics([(t, v if t >= 500 else 0., v, s_, w) for t, v, _, s_, w in ser], [ph])
    out.append(("02G scoring (kept as 'old' for comparison): dropped and never back = reach 1, breaks 0",
                (m["reach"], m["breaks"]) == (1, 0), f"reach {m['reach']} breaks {m['breaks']}"))
    try:
        R = importlib.import_module("assist_score") if (Path(folder) / "assist_score.py").exists() else None
    except ImportError:
        R = None
    if R is None:
        out.append(("no stable-grip scoring in this code", True, "assist_score.py absent"))
    else:
        h = R.hold([(t, v) for t, v, *_ in ser], 500, 2000)
        out.append(("new scoring counts the dropped grip as a success", h["stable"], f"stable {h['stable']}"))
    for name, present, info in out:
        print(f"  {'present' if present else 'fixed  '}  {name}" + (f"  ({info})" if info else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).resolve()))
