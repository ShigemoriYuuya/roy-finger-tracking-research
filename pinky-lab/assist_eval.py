"""PINKY_WIP 02G: offline evaluation of the ring and pinky assist (REVIEW_OPUS_5_5_02F 3.2 items 3 and 5).

  python -B assist_eval.py table      spec table (CALIBRATION.md 4) through both fingers' full pose path
  python -B assist_eval.py grid       D x L grid: end points, boundaries, extension, input above C, continuity
  python -B assist_eval.py repro      REVIEW 1.2 (right 1506984 serial 847->848) and 1.3 (seed 7 p95 table)
  python -B assist_eval.py calib      the 10 s calibration on every synthetic case and on the old record takes
  python -B assist_eval.py grip       grip / release metrics against the uncorrected input (synthetic)
  python -B assist_eval.py select     OFF / ring only / pinky only / both: bones outside the selection unchanged
  python -B assist_eval.py real       diagnostics on existing logs (exploration T=C only; never a pass)

Test thresholds (fixed before the runs; test-only, NOT VRChat's thresholds or success rates):
  curl = mean over the finger's three joints of clamp(angle / T, 0, 1)
  gripped: curl >= 0.85        open: curl <= 0.15
"""
import math
import random
import sys
from pathlib import Path
from statistics import median

import analyze as A
import assist_calib as C
import assist_core as K
import assist_scenarios as S
import bend_proto as B

LAB = Path(__file__).resolve().parent
GRIP, OPEN = .85, .15
SETTINGS = [("無補正（D0 L0）", 0, 0), ("D0 L50", 0, 50), ("D0 L100", 0, 100), ("初期値 D25 L50", 25, 50), ("D25 L75", 25, 75),
            ("D50 L50", 50, 50), ("D50 L100", 50, 100), ("D100 L100", 100, 100)]


def pctl(v, p):
    return B.pctl(v, p)


# ---------------------------------------------------------------- spec table through both fingers
SPEC = [  # (theta, D, L, F) from CALIBRATION.md 4, C = 40, T = 60
    (20, 0, 0, 20.), (20, 50, 0, 20.), (20, 0, 50, 25.), (20, 50, 50, 25.), (20, 50, 100, 30.),
    (34, 0, 0, 34.), (34, 50, 0, 35.8), (34, 0, 50, 42.5), (34, 50, 50, 44.75), (34, 50, 100, 53.7),
    (36.8, 0, 0, 36.8), (36.8, 50, 0, 40.), (36.8, 0, 50, 46.), (36.8, 50, 50, 50.), (36.8, 50, 100, 60.),
    (40, 0, 0, 40.), (40, 50, 0, 40.), (40, 0, 50, 50.), (40, 50, 50, 50.), (40, 50, 100, 60.),
    (65, 0, 0, 65.), (65, 50, 0, 65.), (65, 0, 50, 65.), (65, 50, 50, 65.), (65, 50, 100, 65.)]


def spec_rows(hand="right"):
    """Each table row through the whole pose path (split, map, rebuild) of both fingers: every joint at theta,
    with a splay of 7 deg that must be kept. Returns rows (finger, theta, D, L, expected, got per joint, swing kept)."""
    out = []
    for finger in K.FINGERS:
        d = C.SYN[hand][finger]
        joints = K.FINGER[finger]["joints"]
        prof = {"o": d["o"], "u": d["u"], "C": {j: 40. for j in joints}, "sigma": {j: .25 for j in joints}}
        tgt = {j: 60. for j in joints}
        for th, D, L, F in SPEC:
            ang = {j: 0. for j in ("17", "18", "19", "22", "23", "24")}
            ang.update({j: th for j in joints})
            pose = C.synth_pose(hand, ang, swing={j: 7. for j in joints})
            r = K.correct_finger(pose, finger, dict(K.DEFAULT_CONTROL, deadZone=D, level=L), prof, tgt)
            if r["status"] == "pass":            # D 0 / L 0: no arithmetic, the joints stay the sent ones
                r = {"joints": {j: tuple(pose[j][3:]) for j in joints}}
            sw = []
            for j in joints:
                rt = K.split(d["o"][j], d["u"][j], r["joints"][j])
                sw.append(A.dist(K.split(d["o"][j], d["u"][j], pose[j][3:])[1], rt[1]))
            got = {j: K.split(d["o"][j], d["u"][j], r["joints"][j])[0] for j in joints}
            out.append((finger, th, D, L, F, got, max(sw)))
    return out


def cmd_table():
    print("CALIBRATION.md 4 table, C = 40, T = 60, sigma = 0.25, through split -> map -> rebuild of every joint")
    print("(splay 7 deg added on each corrected joint; 'swing' = change of the kept splay, deg)")
    worst = 0.
    for finger, th, D, L, F, got, sw in spec_rows():
        err = max(abs(v - F) for v in got.values())
        worst = max(worst, err)
        print(f"  {finger:5s} theta {th:5.1f} D{D:<3d} L{L:<3d} expected {F:6.2f} got "
              + " ".join(f"{j}:{v:6.2f}" for j, v in got.items()) + f"  |err| {err:.1e} swing {sw:.1e}")
    print(f"  max |error| {worst:.2e} deg over {len(SPEC)} rows x 2 fingers x 3 joints")
    return 0


# ---------------------------------------------------------------- D x L grid
def grid(C_=40., T=60., sigma=.25, step=.01):
    """For D, L in {0, 25, 50, 75, 100}: sweep theta from -0.5 C (extension) to 1.5 C (above C).
    Returns rows (D, L, max slope, min slope, max jump, end values, boundary values)."""
    rows = []
    ths = [-.5 * C_ + i * step for i in range(int(2 * C_ / step) + 1)]
    for D in (0, 25, 50, 75, 100):
        for L in (0, 25, 50, 75, 100):
            F = [K.map_angle(t, C_, sigma, T, D, L)[0] for t in ths]
            sl = [(F[i + 1] - F[i]) / step for i in range(len(F) - 1)]
            a, b = K.OPEN_MAX * D / 100 * C_, K.GRIP_MAX * D / 100 * C_
            bnd = {}
            for name, x in (("0", 0.), ("a", a), ("3a", 3 * a), ("C-3b", C_ - 3 * b), ("C-b", C_ - b), ("C", C_)):
                l, r = K.map_angle(x - 1e-6, C_, sigma, T, D, L)[0], K.map_angle(x + 1e-6, C_, sigma, T, D, L)[0]
                bnd[name] = (l, r)
            rows.append({"D": D, "L": L, "max_slope": max(sl), "min_slope": min(sl),
                         "max_jump": max(abs(F[i + 1] - F[i]) for i in range(len(F) - 1)),
                         "F_neg": K.map_angle(-.5 * C_, C_, sigma, T, D, L)[0],
                         "F0": K.map_angle(0., C_, sigma, T, D, L)[0], "FC": K.map_angle(C_, C_, sigma, T, D, L)[0],
                         "F_above": K.map_angle(1.5 * C_, C_, sigma, T, D, L)[0],
                         "bnd_gap": max(abs(r - l) for l, r in bnd.values()),
                         "flat": sum(1 for t, s in zip(ths, sl) if 0 <= t < C_ and s < .05) * step / C_})
    return rows


def cmd_grid():
    for C_, T, label in ((40., 60., "C 40 / T 60 (target above reach)"), (40., 40., "C 40 / T = C (exploration)"),
                         (40., 40.4, "C 40 / T 40.4 (T - C <= 2 sigma: no added bend)")):
        print(f"{label}, sigma 0.25, theta -20 .. 60 deg in 0.01 deg steps")
        print("   D   L  minSlope maxSlope maxJump  F(-20)  F(0)   F(C)   F(60)  boundaryGap  flat share of [0,C)")
        for r in grid(C_, T):
            print(f"  {r['D']:3d} {r['L']:3d}  {r['min_slope']:7.3f} {r['max_slope']:7.3f} {r['max_jump']:7.4f} "
                  f"{r['F_neg']:7.2f} {r['F0']:6.2f} {r['FC']:6.2f} {r['F_above']:6.2f}  {r['bnd_gap']:.2e}"
                  f"      {100 * r['flat']:5.1f}%")
    print("min slope >= 0: no reversal. boundary gap ~0: no jump at 0, a, 3a, C-3b, C-b, C.")
    print("flat share = part of the calibrated range where the output barely moves (slope < 0.05):")
    print("the dead zones (by design) and, at L 100, the plateau where the output already sits at T. The plateau")
    print("ends where the input itself reaches T: above T the output is the input again (F(60) column), so the")
    print("output does not stay at T for every larger input.")
    print("Order of adjustment: the map reads only the final (D, L, openOverride); see test_assist_core.")
    return 0


# ---------------------------------------------------------------- REVIEW 1.2 / 1.3
def repro_12(runs):
    prof, _, _ = B.load_profile(Path(runs), "right")
    _, _, fr, _ = B.read(Path(runs) / "pinky_right_3_1506984.jsonl")
    s7, s8 = fr[847][1], fr[848][1]
    P = {k: {j: prof["joints"][j][k] for j in B.JOINTS} for k in ("o", "u", "C", "sigma")}
    T = {j: prof["joints"][j]["C"] for j in B.JOINTS}          # exploration T = C (the calibration failed)
    out = {"sent": A.dist(s7["30"][3:], s8["30"][3:])}
    for D in (0, 25, 50, 100):
        c = dict(K.DEFAULT_CONTROL, deadZone=D, level=50)
        a, b = K.correct_finger(s7, "pinky", c, P, T), K.correct_finger(s8, "pinky", c, P, T)
        out[D] = A.dist(a["aux"][3:], b["aux"][3:])
    return out, prof["ok"]


REVIEW_13 = {"none": [0.29, 0.29, 0.29, 0.52, 2.86, 2.86, 7.61],
             "linear": [33.76, 16.89, 0.51, 16.88, 16.88, 2.84, 7.64],
             "curved": [33.76, 16.93, 7.05, 16.88, 16.88, 7.05, 7.15]}   # 7.05: corrected in REVIEW_OPUS_5_5_02G 1
COLS_13 = [(0, 0), (0, 50), (0, 100), (25, 50), (50, 50), (50, 100), (100, 100)]


def repro_13(seed=7):
    out = {}
    for kind in ("none", "linear", "curved"):
        rng = random.Random(seed)
        cal, _ = B.synth_frames(kind, B.record_schedule, rng)
        prof = B.calibrate(cal, "right", f"synthetic-{kind}")
        ev, truth = B.synth_frames(kind, B.eval_schedule, rng)
        row, n = [], 0
        for D, L in COLS_13:
            e = []
            for s in sorted(ev):
                pose, y = ev[s][1], truth[s][0]
                for j in B.JOINTS:
                    js = prof["joints"][j]
                    th = B.split(js["o"], js["u"], pose[j][3:])[0]
                    e.append(abs(K.map_angle(th, js["C"], js["sigma"], B.SYN_TRUE[j], D, L)[0] - y * B.SYN_TRUE[j]))
            row.append(pctl(e, .95))
            n = len(e)
        out[kind] = (row, n)
    return out


def cmd_repro(runs):
    print("REVIEW_OPUS_5_5_02F 1.2: right 1506984, serial 847 -> 848, Aux 30 adjacent angle (deg)")
    try:
        r, ok = repro_12(runs)
    except (OSError, ValueError, KeyError) as e:
        print(f"  not run: {e}")
    else:
        print(f"  02F right calibration ok? {ok} (used as exploration, T = C; L has no effect when T = C)")
        exp = {"sent": 19.25, 25: 14.90, 50: 27.04, 100: 33.82}
        for k in ("sent", 0, 25, 50, 100):
            e = exp.get(k)
            print(f"  {('existing sent' if k == 'sent' else f'D = {k}'):14s} {r[k]:6.2f}"
                  + (f"   review {e:.2f}  {'match' if abs(round(r[k], 2) - e) < 1e-9 else 'DIFFERENT'}" if e else ""))
    print("REVIEW_OPUS_5_5_02F 1.3: 02F synthetic input seed 7, known target, calibrated axes; p95 |angle - truth| deg")
    print("  input    n     " + "  ".join(f"D{d}L{l}" for d, l in COLS_13))
    bad = 0
    for kind, (row, n) in repro_13().items():
        marks = []
        for v, e in zip(row, REVIEW_13[kind]):
            same = abs(round(v, 2) - e) < 1e-9
            bad += not same
            marks.append(f"{v:6.2f}{'' if same else '*'}")
        print(f"  {kind:7s} {n:5d}  " + "  ".join(marks))
    print(f"  * = differs from the review table ({bad} of 21). Not adjusted; see the report.")
    return 0


# ---------------------------------------------------------------- calibration runs
def run_cal(fingers, kw=None, hands=K.HANDS, seed=1, axis=None, measure_ms=C.MEASURE_MS, step=33):
    clock = C.Clock(0)
    st = C.SyntheticStream(fingers, seed=seed, **(kw or {}))
    cal = C.Calibrator(hands, axis or C.syn_axis_data(), clock, measure_ms=measure_ms).start()
    while cal.state != "done":
        clock.advance(step)
        cal.feed(st.frames_until(clock.now()))
        cal.tick()
    return cal


def cmd_calib(runs):
    print("10 s calibration, synthetic cases (both hands, ring and pinky measured together; test clock)")
    for name, b in S.CALIBRATION.items():
        fs, kw = b(C.PREP_MS)
        cal = run_cal(fs, kw)
        print(f"- {name}")
        print(f"    {C.summary(cal.results, K.HANDS)}")
        for (h, f, r), v in sorted(cal.results.items()):
            extra = ""
            if v["ok"]:
                q = v["profile"]["quality"]
                extra = (f" C {'/'.join(f'{v['profile']['C'][j]:.1f}' for j in K.FINGER[f]['joints'])} "
                         f"sigma {'/'.join(f'{v['profile']['sigma'][j]:.2f}' for j in K.FINGER[f]['joints'])} "
                         f"repro {q['repro']:.3f} release {q['release']:+.3f} partial {q['partial']}")
            print(f"    {h:5s} {f:5s} R{r} {'OK ' if v['ok'] else 'NG '} cycles {v['cycles']} "
                  f"{','.join(v['why'])}{extra}")
    print("Old record takes (4 s holds: open, close, open, close, splay, extension, slow), R0 and R1 replayed as")
    print("logged, measured from the first row; not stitched, not rearranged. Exploration axes from the first record")
    print("take of each hand, so the axis take itself is included only as a check of the pipeline.")
    axis = C.log_axis_data(runs)
    for name in ("record_left_3_50233093", "record_left_3_50292281", "record_right_3_50359859",
                 "record_right_3_50414062"):
        p = Path(runs) / f"{name}.jsonl"
        if not p.exists():
            print(f"  {name}: missing")
            continue
        for start in (0., 10000., 20000.):
            fsrc = C.FileStream(p, rngs=("0", "1"))
            if not fsrc.frames:
                print(f"  {name}: no usable rows ({fsrc.problem})")
                break
            t0 = fsrc.frames[0].t + start
            clock = C.Clock(t0 - C.PREP_MS)
            cal = C.Calibrator((fsrc.hand,), axis, clock).start()
            while cal.state != "done":
                clock.advance(33)
                cal.feed(fsrc.frames_until(clock.now()))
                cal.tick()
            res = " | ".join(f"{f} R{r} {'OK' if v['ok'] else 'NG ' + ','.join(v['why'])} c{v['cycles']}"
                             for (h, f, r), v in sorted(cal.results.items()))
            used = (f"adopted {(cal.used[0] - fsrc.frames[0].t) / 1000:.2f}-{(cal.used[1] - fsrc.frames[0].t) / 1000:.2f}"
                    " s from the first row" if cal.used else "no sample adopted")
            print(f"  {name} window {start / 1000:4.0f}-{start / 1000 + 10:.0f} s ({used}): {res}")
        c = fsrc.counts
        print(f"    rows {c['rows']} used {c['used']} applied-unknown {c['applied_unknown']} applied {c['applied']} "
              f"duplicate {c['duplicate']} missing-range {c['missing_range']}")
    return 0


# ---------------------------------------------------------------- grip / release metrics
def calibrate_for(calib_sims, seed):
    fs = {}
    for (h, f), sim in calib_sims.items():
        tr = sim.track or S._cyc(C.PREP_MS, phase=(0 if f == "ring" else 170) + (0 if h == "right" else 90))
        fs[(h, f)] = C.FingerSim(track=tr, deficit=sim.deficit, noise=sim.noise, joint_deficit=sim.joint_deficit)
    cal = run_cal(fs, seed=seed)
    return {k: v["profile"] for k, v in cal.results.items() if v["ok"]}, cal


def evaluate(name, settings=SETTINGS, seed=3):
    """Metrics per setting, hand and finger on the same evaluation input."""
    calib_sims, ev_builder = S.evaluation(name)
    profs, cal = calibrate_for(calib_sims, seed)
    t0 = 0.
    ev = ev_builder(t0)
    st = C.SyntheticStream({k: v[0] for k, v in ev.items()}, seed=seed + 100)
    total = max((p[-1]["next_open"][1] for _, p in ev.values() if p), default=8000) + 200
    frames = [f for f in st.frames_until(total) if f.rng == "1"]
    tg = C.syn_targets()
    out = {"calibration": {k[:2]: (v["ok"], v["why"]) for k, v in cal.results.items()}, "rows": {}}
    for label, D, L in settings:
        ctl = {h: {f: dict(K.DEFAULT_CONTROL, deadZone=D, level=L) for f in K.FINGERS} for h in K.HANDS}
        curves = {}
        for fr in frames:
            res = K.correct_hand(fr.sent, fr.hand, "1", ctl, profs, tg)
            for finger in K.FINGERS:
                r = res["fingers"][finger]
                key = (fr.hand, finger)
                T = tg[(fr.hand, finger, "1")]
                th = input_angles(fr.sent, finger, profs.get((fr.hand, finger, "1")))
                raw = K.curl(th, T) if th else None
                if r["status"] == "ok":
                    cu = K.curl(r["F"], T)
                elif r["status"] == "pass":
                    cu = raw                      # the output is the sent pose itself
                else:
                    cu = None
                curves.setdefault(key, []).append((fr.t, cu, raw, r["status"], r.get("why", "")))
        for key, cv in curves.items():
            out["rows"].setdefault(key, {})[label] = metrics(cv, ev[key][1])
        for h in K.HANDS:
            out["rows"].setdefault((h, "both"), {})[label] = together(curves[(h, "ring")], curves[(h, "pinky")],
                                                                      ev[(h, "ring")][1], ev[(h, "pinky")][1])
    return out


def input_angles(pose, finger, prof):
    """Joint angles of the uncorrected sent pose in the calibrated frame (the 'raw' comparison), or None."""
    if prof is None:
        return None
    out = {}
    for j in K.FINGER[finger]["joints"]:
        r = K.split(prof["o"][j], prof["u"][j], pose[j][3:])
        if r is None:
            return None
        out[j] = r[0]
    return out


def _intervals(cv, a, b, use=1):
    """Time intervals inside [a, b) where curl >= GRIP."""
    iv, cur = [], None
    for t, cu, raw, *_ in cv:
        v = cu if use == 1 else raw
        if not a <= t < b:
            continue
        if v is not None and v >= GRIP:
            cur = [t, t] if cur is None else [cur[0], t]
        elif cur is not None:
            iv.append(tuple(cur))
            cur = None
    if cur is not None:
        iv.append(tuple(cur))
    return iv


def metrics(cv, phases):
    """reach: grips reaching curl >= 0.85 between the start of the close and the release
    breaks: drops below 0.85 after reaching, before the release (during the closed hold)
    false: open holds with any frame >= 0.85
    release: ms from the start of the release until curl <= 0.15 (None if not within the next open hold)
    residual: median curl over the second half of each following open hold"""
    skipped = sum(1 for x in cv if x[3] == "skip")
    if not phases:
        fal = sum(1 for _, cu, *_ in cv if cu is not None and cu >= GRIP)
        return {"n": 0, "skipped": skipped, "frames": len(cv), "false_frames": fal}
    m = {"n": len(phases), "skipped": skipped, "frames": len(cv)}
    for use, tag in ((1, ""), (2, "raw_")):
        reach = breaks = false = 0
        rel, resid = [], []
        for p in phases:
            iv = _intervals(cv, p["open"][1], p["release"], use)
            if iv:
                reach += 1
                breaks += len(_intervals(cv, iv[0][0], p["release"], use)) - 1
            if _intervals(cv, *p["open"], use):
                false += 1
            t_rel = None
            for t, cu, raw, *_ in cv:
                v = cu if use == 1 else raw
                if p["release"] <= t < p["next_open"][1] and v is not None and v <= OPEN:
                    t_rel = t - p["release"]
                    break
            rel.append(t_rel)
            a, b = p["next_open"]
            vals = [(cu if use == 1 else raw) for t, cu, raw, *_ in cv if (a + b) / 2 <= t < b]
            vals = [v for v in vals if v is not None]
            if vals:
                resid.append(median(vals))
        m.update({tag + "reach": reach, tag + "breaks": breaks, tag + "false": false,
                  tag + "release": [r for r in rel if r is not None], tag + "not_released": sum(r is None for r in rel),
                  tag + "residual": max(resid) if resid else None})
    return m


def together(ring, pinky, pr, pp):
    """Grips of one hand in which ring and pinky are gripped at overlapping times (same trial)."""
    if not pr or not pp:
        return {"n": 0}
    out = {"n": min(len(pr), len(pp))}
    for use, tag in ((1, ""), (2, "raw_")):
        k = 0
        for a, b in zip(pr, pp):
            lo, hi = min(a["open"][1], b["open"][1]), max(a["release"], b["release"])
            x, y = _intervals(ring, lo, hi, use), _intervals(pinky, lo, hi, use)
            if any(max(i[0], j[0]) <= min(i[1], j[1]) for i in x for j in y):
                k += 1
        out[tag + "both"] = k
    return out


def fmt_v(v):
    return "-" if v is None else f"{v:.2f}"


def fmt_rel(v):
    return f"{median(v):.0f}" if v else "-"


def cmd_grip():
    print(__doc__.split("Test thresholds")[1].strip())
    print("Synthetic only (known truth). Each case: 10 s calibration of both hands (same synthetic person), then 4")
    print("grips per finger on a fresh input; every setting sees exactly the same frames. Values are per finger per")
    print("hand: reach / breaks / false grips out of 4, release = median ms to curl <= 0.15, residual = worst median")
    print("curl late in the following open hold. 'raw' = the same input without correction.")
    for name in S.EVALUATION:
        r = evaluate(name)
        print(f"\n## {name}")
        cal = "  ".join(f"{h[0]}{f[0]}:{'ok' if ok else ','.join(w)}" for (h, f), (ok, w) in sorted(r["calibration"].items()))
        print(f"   calibration: {cal}")
        for key in sorted(r["rows"]):
            rows = r["rows"][key]
            first = next(iter(rows.values()))
            if key[1] == "both":
                if first["n"]:
                    print(f"   {key[0]:5s} both : simultaneous grips raw {first['raw_both']}/{first['n']}  "
                          + "  ".join(f"{lab} {v['both']}" for lab, v in rows.items()))
                continue
            if not first["n"]:
                print(f"   {key[0]:5s} {key[1]:5s}: no grip in this case; false-grip frames "
                      + "  ".join(f"{lab} {v['false_frames']}" for lab, v in rows.items())
                      + f"; skipped frames {first['skipped']}/{first['frames']}")
                continue
            print(f"   {key[0]:5s} {key[1]:5s}: raw reach {first['raw_reach']}/4 breaks {first['raw_breaks']} "
                  f"false {first['raw_false']} release {fmt_rel(first['raw_release'])} ms residual "
                  f"{fmt_v(first['raw_residual'])}" + (f"  (skipped {first['skipped']}/{first['frames']})"
                                                    if first['skipped'] else ""))
            for lab, v in rows.items():
                print(f"        {lab:14s} reach {v['reach']}/4 breaks {v['breaks']} false {v['false']} "
                      f"release {fmt_rel(v['release'])} ms (not released {v['not_released']}) "
                      f"residual {fmt_v(v['residual'])}")
    print()
    print("L = 100 plateau and large-D release delay, reported apart (C 40, T 60, sigma 0.25):")
    for D, L in ((0, 100), (25, 100), (50, 100), (100, 100), (25, 50), (50, 50), (100, 50)):
        r = next(x for x in grid() if x["D"] == D and x["L"] == L)
        b = K.GRIP_MAX * D / 100 * 40
        flat_from = next((t / 100 for t in range(0, 6001) if K.map_angle(t / 100, 40, .25, 60, D, L)[0] >= 60 - 1e-6),
                         None)
        print(f"   D{D} L{L}: output reaches T from input {flat_from if flat_from is not None else '-'} deg "
              f"(plateau from there up to input T = 60, then output = input); flat share of [0, C) {100 * r['flat']:.1f}%; grip-side zone starts at "
              f"{40 - 3 * b:.1f} deg, so after a full grip the output starts to open only once the input falls "
              f"below {40 - b:.1f} deg")
    return 0


# ---------------------------------------------------------------- selection: OFF / ring / pinky / both
def selection(pose, hand, profs, tg):
    out = {}
    for label, on in (("OFF", ()), ("薬指のみ", ("ring",)), ("小指のみ", ("pinky",)), ("両指", K.FINGERS)):
        ctl = {h: {f: dict(K.DEFAULT_CONTROL, enabled=f in on, deadZone=50, level=50) for f in K.FINGERS}
               for h in K.HANDS}
        res = K.correct_hand(pose, hand, "1", ctl, profs, tg)
        allowed = set()
        for f in on:
            allowed |= set(K.FINGER[f]["joints"]) | {K.FINGER[f]["aux"]}
        changed = {b for b in pose if res["virtual"][b] != pose[b]}
        out[label] = (changed, allowed, res["adopted"] is pose)
    return out


def cmd_select(runs):
    fs, kw = S.CALIBRATION["標準: 両手 4 指とも届かない（55%）"](C.PREP_MS)
    cal = run_cal(fs, kw)
    profs = {k: v["profile"] for k, v in cal.results.items() if v["ok"]}
    tg = C.syn_targets()
    st = C.SyntheticStream(fs, seed=9)
    frames = [f for f in st.frames_until(C.PREP_MS + 10000) if f.rng == "1"]
    print(f"Synthetic, all 31 bones, {len(frames)} frames (both hands), D50 L50, verified synthetic target:")
    bad = {}
    seen = {}
    for f in frames:
        for label, (changed, allowed, same) in selection(f.sent, f.hand, profs, tg).items():
            seen.setdefault(label, set()).update(changed)
            if not changed <= allowed or not same:
                bad[label] = bad.get(label, 0) + 1
    for label in ("OFF", "薬指のみ", "小指のみ", "両指"):
        print(f"  {label:6s} bones that changed in the diagnostic pose: {sorted(seen.get(label, set()), key=int)}; "
              f"frames with a bone outside the selection changed: {bad.get(label, 0)}; adopted output = sent: yes")
    print("Independence: one finger's settings or input changed, the other finger's candidate compared bit for bit:")
    worst = 0
    for f in frames[:400]:
        base = K.correct_hand(f.sent, f.hand, "1", {h: {g: dict(K.DEFAULT_CONTROL) for g in K.FINGERS} for h in K.HANDS},
                              profs, tg)
        alt_ctl = {h: {g: dict(K.DEFAULT_CONTROL) for g in K.FINGERS} for h in K.HANDS}
        alt_ctl[f.hand]["ring"] = dict(K.DEFAULT_CONTROL, deadZone=100, level=100, openOverride=0)
        alt = K.correct_hand(f.sent, f.hand, "1", alt_ctl, profs, tg, order=("pinky", "ring"))
        moved = dict(f.sent)
        for j in K.FINGER["ring"]["joints"]:
            moved[j] = list(f.sent[j][:3]) + list(A.unit(A.mul(f.sent[j][3:], K.axis_angle((0, 0, 1), 9.))))
        alt2 = K.correct_hand(moved, f.hand, "1", {h: {g: dict(K.DEFAULT_CONTROL) for g in K.FINGERS} for h in K.HANDS},
                              profs, tg)
        for a in (alt, alt2):
            if a["fingers"]["pinky"] != base["fingers"]["pinky"]:
                worst += 1
    print(f"  pinky candidate differed in {worst} of {2 * min(400, len(frames))} comparisons "
          "(ring set to D100 L100 / open 0, processing order swapped, ring input turned 9 deg)")
    real = Path(runs) / "record_right_3_50414062.jsonl"
    if real.exists():
        r = real_profiles(runs)
        fsrc = C.FileStream(real, rngs=("1",))
        tgx = {k: dict(v["C"]) for k, v in r.items()}
        cnt, bad = 0, {}
        for f in fsrc.frames:
            if not A.whole(f.sent):
                continue
            cnt += 1
            for label, (changed, allowed, same) in selection(f.sent, f.hand, r, tgx).items():
                if not changed <= allowed or not same:
                    bad[label] = bad.get(label, 0) + 1
        print(f"Recorded bones only (0, 1, 16-25, 29, 30), right 50414062 R1, {cnt} frames, exploration T = C: "
              + ", ".join(f"{k} {bad.get(k, 0)}" for k in ("OFF", "薬指のみ", "小指のみ", "両指"))
              + " frames with an unselected bone changed. Thumb, index, middle and triggers are not in these logs,"
                " so their real behaviour is not confirmed here.")
    return 0


# ---------------------------------------------------------------- real logs (diagnostic only)
def real_profiles(runs):
    """Exploration profiles of both fingers from each hand's first record take: open hold 0, close hold 1.
    T = C on use. Never a pass (the 02F gates failed for these takes)."""
    out = {}
    axis = C.log_axis_data(runs)
    for (dev, hand, finger, r), ax in axis.items():
        if r != "1":
            continue
        _, rows, _, _ = A.load(Path(runs) / f"{ax['version'].split(':')[1]}.jsonl")
        h = A.holds(rows, "driver1")
        prof = {"o": {}, "u": {}, "C": {}, "sigma": {}}
        for j, jd in ax["joints"].items():
            ths_o = [K.split(jd["o"], jd["u"], x["driver1"]["raw"][j][3:])[0] for x in h[0]]
            ths_c = [K.split(jd["o"], jd["u"], x["driver1"]["raw"][j][3:])[0] for x in h[1]]
            prof["o"][j], prof["u"][j] = jd["o"], jd["u"]
            prof["C"][j] = median(ths_c) - median(ths_o)
            res = [v - median(ths_o) for v in ths_o] + [v - median(ths_c) for v in ths_c]
            prof["sigma"][j] = max(.25, 1.4826 * median(abs(v) for v in res))
        out[(hand, finger, r)] = prof
    return out


def cmd_real(runs):
    profs = real_profiles(runs)
    print("Exploration profiles (open hold 0 / close hold 1 of the first record take; T = C; NOT a calibration pass):")
    for k, p in sorted(profs.items()):
        print(f"  {k[0]:5s} {k[1]:5s}: C " + "/".join(f"{p['C'][j]:.1f}" for j in K.FINGER[k[1]]["joints"])
              + " sigma " + "/".join(f"{p['sigma'][j]:.2f}" for j in K.FINGER[k[1]]["joints"]))
    tg = {k: dict(v["C"]) for k, v in profs.items()}
    names = sorted({n for v in B.OLD.values() for n in v})
    print("Per take, R1 (driver1), D50 L50 on both fingers; Aux change = diagnostic Aux vs sent Aux (p95 mm / deg);")
    print("adjacent = p95 of the Aux angle between consecutive serials (sent -> diagnostic); not scored against a truth.")
    for name in names:
        p = Path(runs) / f"{name}.jsonl"
        fsrc = C.FileStream(p, rngs=("1",))
        if not fsrc.frames:
            print(f"  {name}: no usable rows ({fsrc.problem})")
            continue
        hand = fsrc.hand
        ctl = {h: {f: dict(K.DEFAULT_CONTROL, deadZone=50, level=50) for f in K.FINGERS} for h in K.HANDS}
        stat = {f: {"ok": 0, "skip": {}, "mm": [], "deg": [], "adj_s": [], "adj_c": []} for f in K.FINGERS}
        prev = None
        gaps = 0
        for f in fsrc.frames:
            res = K.correct_hand(f.sent, hand, "1", ctl, profs, tg)
            for finger in K.FINGERS:
                r, s = res["fingers"][finger], stat[finger]
                if r["status"] != "ok":
                    s["skip"][r["why"]] = s["skip"].get(r["why"], 0) + 1
                    continue
                s["ok"] += 1
                aux = K.FINGER[finger]["aux"]
                mm, deg = K.gap(f.sent[aux], r["aux"])
                s["mm"].append(mm)
                s["deg"].append(deg)
                if prev and prev[0] == f.serial - 1 and prev[1].get(finger):
                    s["adj_s"].append(A.dist(prev[2][aux][3:], f.sent[aux][3:]))
                    s["adj_c"].append(A.dist(prev[1][finger][3:], r["aux"][3:]))
            if prev and f.serial - prev[0] > 1:
                gaps += f.serial - prev[0] - 1
            prev = (f.serial, {g: res["fingers"][g].get("aux") for g in K.FINGERS
                               if res["fingers"][g]["status"] == "ok"}, f.sent)
        c = fsrc.counts
        print(f"  {name} ({hand}): frames {len(fsrc.frames)}, serial gaps {gaps}, applied-unknown "
              f"{c['applied_unknown']}, applied {c['applied']}, duplicate {c['duplicate']}")
        for finger, s in stat.items():
            sk = ", ".join(f"{k} {v}" for k, v in s["skip"].items()) or "none"
            if s["ok"]:
                print(f"     {finger:5s}: computed {s['ok']}; skipped: {sk}; Aux change p95 {pctl(s['mm'], .95):.2f} mm / "
                      f"{pctl(s['deg'], .95):.2f} deg; adjacent p95 {pctl(s['adj_s'], .95):.2f} -> "
                      f"{pctl(s['adj_c'], .95):.2f} deg")
            else:
                print(f"     {finger:5s}: computed 0; skipped: {sk}")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    runs = LAB / "runs"
    cmds = {"table": cmd_table, "grid": cmd_grid, "repro": lambda: cmd_repro(runs), "calib": lambda: cmd_calib(runs),
            "grip": cmd_grip, "select": lambda: cmd_select(runs), "real": lambda: cmd_real(runs)}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    return cmds[argv[0]]()


if __name__ == "__main__":
    sys.exit(main())
