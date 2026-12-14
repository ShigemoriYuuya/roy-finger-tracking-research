"""PINKY_WIP 02F: offline bend-correction prototype on existing Range 1 logs (REVIEW_OPUS_5_5_02E 3).

File-only. No VR API, no IPC, no settings file, no preset, nothing is sent anywhere. The adopted output of
every frame is the original `sent` pose (`adopted()`); correction candidates live only in diagnostic columns.

Pipeline per frame (DESIGN.md 4.1-4.3, ring follow and latch OFF, delay 0):
  S = driver1.sent (applied=0: the pose just before the existing origFn call)
  theta_j  signed flexion of 22-24 about the calibrated open->close axis (twist/swing split)
  t        = clamp01(sum(w C theta) / sum(w C^2)) over the joints that pass the calibration gates
  y        = remap(t) with lo 0.08, hi 0.10, gamma 1 (DESIGN 4.2 initial values)
  F_j      = y * T_j; T_j is the exploration target (default: this hand's own calibrated close angle C_j)
  C pose   = S with q'_j = o_j * swing_j * axisAngle(u_j, F_j) for 22-24; positions and every other bone kept
  Aux 30   diagnostic only: FK(C) * inv(FK(S)) * S[30], FK = wrist(1) * 21..25. This is the 02E "R" rule that
           already showed errors; it is not an adopted rule and its change is not an error against a truth.
Calibration uses the raw of the hand's first `record` take (REVIEW_OPUS_5_5_02E 3.2); that take is never
scored. Gates are the provisional values of DESIGN 4.1. Nothing here decides Phase 0.
"""
from argparse import ArgumentParser
import csv
import math
import random
import sys
from pathlib import Path
from statistics import median

import analyze as A

KEY = "driver1"
JOINTS = ("22", "23", "24")
CHAIN = ("21", "22", "23", "24", "25")
LOGGED = ("0", "1", *map(str, range(16, 26)), "29", "30")
OPS = ("record", "pinky")

# Exploration takes (02C-02E). The first record take of each hand is calibration only.
CALIB = {"left": "record_left_3_50233093", "right": "record_right_3_50359859"}
EVAL = {"left": ["record_left_3_50292281", "pinky_left_3_57238906", "pinky_left_3_57579156",
                 "pinky_left_3_57650046"],
        "right": ["record_right_3_50414062", "pinky_right_3_57336812", "pinky_right_3_57511125",
                  "pinky_right_3_1506984"]}

LO, HI, GAMMA = .08, .10, 1.0        # DESIGN 4.2 initial values
MIN_C, MIN_SNR, RECAL_SNR = 5., 8., 3.
MAX_AMP, MAX_LEAK, MAX_OFFAXIS = .20, .10, 8.
MIN_SAMPLES = 30
RANGE_MARGIN = 10.                   # PINKY_WIP 02F prototype-only: residual outside calibration +-10 deg
NEAR_PI = 170.
CALC = ("ok", "explore")             # computed statuses; "explore" means gates were ignored (never a pass)
NONZERO = 1e-3                       # deg; candidate bend change below this counts as zero
JUMP, STILL = 90., 1.                # 02E segment definitions (raw), used only when scoring


# ---------------------------------------------------------------- quaternion helpers
def neg(q):
    return tuple(-c for c in q)


def axis_angle(u, deg):
    h = math.radians(deg) / 2
    return (math.cos(h), *(c * math.sin(h) for c in u))


def angle(q):
    q = A.unit(q)
    return math.degrees(2 * math.atan2(math.hypot(*q[1:]), abs(q[0])))


def split(o, u, q):
    """(theta deg, swing) of q against open o and axis u, or None near the singular case (DESIGN 4.1)."""
    d = A.mul(A.inv(o), A.unit(q))
    if d[0] < 0:
        d = neg(d)
    v = sum(a * b for a, b in zip(d[1:], u))
    n = math.hypot(d[0], v)
    if n < 1e-6:
        return None
    twist = (d[0] / n, *(c * v / n for c in u))
    return math.degrees(2 * math.atan2(v, d[0])), A.unit(A.mul(d, A.inv(twist)))


def inverse(p):
    q = A.inv(A.unit(p[3:]))
    v = A.mul(A.mul(q, (0, *[-c for c in p[:3]])), A.inv(q))
    return tuple(v[1:]) + q


def fk(pose):
    t = pose["1"]
    for b in CHAIN:
        t = A.compose(t, pose[b])
    return t


def gap(a, b):
    """(mm, deg) between two poses."""
    return 1000 * math.dist(a[:3], b[:3]), A.dist(a[3:], b[3:])


def pctl(values, p):
    v = sorted(values)
    return v[max(0, math.ceil(p * len(v)) - 1)] if v else float("nan")


def mad(values):
    m = median(values)
    return median(abs(v - m) for v in values)


def remap(t, lo=LO, hi=HI, gamma=GAMMA):
    if not (0 <= lo <= .45 and 0 <= hi <= .45 and 1 - lo - hi >= .20 and .5 <= gamma <= 2):
        raise ValueError("remap parameters out of range")
    x = min(1., max(0., (t - lo) / (1 - lo - hi)))
    return x ** gamma


# ---------------------------------------------------------------- reading a take
def read(file):
    """Frames of one take: serial -> (raw, sent, t), first valid row per serial, plus counts."""
    meta, rows, end, problem = A.load(Path(file))
    info = {"rows": len(rows), "frames": 0, "duplicate": 0, "invalid": 0, "unsupported": 0, "applied_unknown": 0,
            "missing": 0, "gaps": 0, "problem": problem}
    frames = {}
    if problem or meta is None:
        return meta, rows, frames, info
    if meta.get("op") not in OPS or meta.get("hand") not in ("left", "right"):
        info["problem"] = f"unsupported take op={meta.get('op')} hand={meta.get('hand')}"
        return meta, rows, frames, info
    for x in rows:
        d = x.get(KEY)
        if not d:
            info["missing"] += 1
            continue
        s = d.get("serial")
        if not isinstance(s, int):
            info["invalid"] += 1
            continue
        if s in frames:
            info["duplicate"] += 1
            continue
        if "applied" not in d:                 # PINKY_WIP 02G (REVIEW_OPUS_5_5_02F 1.1): not confirmed uncorrected
            info["applied_unknown"] += 1
            continue
        if d["applied"] != 0:
            info["unsupported"] += 1
            continue
        if not (A.whole(d.get("raw")) and A.whole(d.get("sent"))):
            info["invalid"] += 1
            continue
        frames[s] = (d["raw"], d["sent"], x["t"])
    if frames:
        info["frames"] = len(frames)
        info["gaps"] = max(frames) - min(frames) + 1 - len(frames)
    return meta, rows, frames, info


# ---------------------------------------------------------------- calibration (DESIGN 3.2-3.3, 4.1)
STAGES = {"open": 0, "close": 1, "open2": 2, "close2": 3, "splay": 4, "extend": 5}


def stage_raw(frames, stage):
    """Raw frames of a 4 s record stage, 1.5-3.75 s (as analyze.holds), one per serial."""
    a, b = 4000 * stage + 1500, 4000 * stage + 3750
    return [r for s, (r, _, t) in sorted(frames.items()) if a <= t < b]


def calibrate(frames, hand, take=""):
    """Profile from one record take's raw. Joints and the profile carry the reasons they fail."""
    st = {k: stage_raw(frames, v) for k, v in STAGES.items()}
    slow = [r for s, (r, _, t) in sorted(frames.items()) if 24000 <= t < 30000]
    prof = {"hand": hand, "take": take, "joints": {}, "why": []}
    short = [k for k, v in st.items() if len(v) < MIN_SAMPLES]
    if short:
        prof["why"].append("too few samples in " + ",".join(short))
    for j in JOINTS:
        jt = {"why": []}
        prof["joints"][j] = jt
        if len(st["open"]) < MIN_SAMPLES or len(st["close"]) < MIN_SAMPLES:
            jt["why"].append("no open/close")
            jt["recon"] = jt["est"] = False
            continue
        o = A.center([f[j][3:] for f in st["open"]])
        c = A.center([f[j][3:] for f in st["close"]])
        d = A.mul(A.inv(o), c)
        n = math.hypot(*d[1:])
        u = tuple((1 if d[0] >= 0 else -1) * v / n for v in d[1:]) if n > 1e-9 else (0., 0., 1.)
        th = lambda fs: [x[0] for x in (split(o, u, f[j][3:]) for f in fs) if x]
        off = lambda fs: [angle(x[1]) for x in (split(o, u, f[j][3:]) for f in fs) if x]
        sc = split(o, u, c)
        cC = sc[0] if sc and n > 1e-9 else 0.         # PINKY_WIP 02G: no measured axis -> no signal (C = 0)
        to, tc = th(st["open"]), th(st["close"])
        sigma = max(.25, 1.4826 * max(mad(to), mad(tc)))
        jt.update(o=o, u=u, C=cC, sigma=sigma, snr=cC / sigma)
        amp2 = (median(th(st["close2"])) - median(th(st["open2"]))
                if min(len(st["open2"]), len(st["close2"])) >= MIN_SAMPLES else None)
        jt["amp2"] = amp2
        signal = math.isfinite(cC) and cC >= MIN_C    # PINKY_WIP 02G: decide C before any ratio uses it
        leak = {k: (pctl([max(0., v) / cC for v in th(st[k])], .95) if len(st[k]) >= MIN_SAMPLES and signal
                    else None) for k in ("splay", "extend")}
        jt["leak"] = leak
        jt["offaxis"] = pctl(off(slow), .95) if len(slow) >= MIN_SAMPLES else None
        allth = [v for k in st for v in th(st[k])] + th(slow)
        alloff = [v for k in st for v in off(st[k])] + off(slow)
        jt["range"] = (min(allth) - RANGE_MARGIN, max(allth) + RANGE_MARGIN) if allth else (0., 0.)
        jt["swing_max"] = (max(alloff) if alloff else 0.) + RANGE_MARGIN
        if not signal:
            jt["why"].append(f"no signal: C {cC:.2f} < {MIN_C}")
        if amp2 is None:
            jt["why"].append("cycle 2 not evaluated")
        elif not signal:
            jt["why"].append("cycle 2 not evaluated (no signal)")
        elif amp2 <= 0 or abs(amp2 - cC) / cC > MAX_AMP:
            jt["why"].append(f"cycle 2 amplitude {amp2:.2f} vs C {cC:.2f}")
        if jt["offaxis"] is None:
            jt["why"].append("off-axis not evaluated")
        elif jt["offaxis"] > MAX_OFFAXIS:
            jt["why"].append(f"off-axis p95 {jt['offaxis']:.2f} > {MAX_OFFAXIS}")
        jt["recon"] = not jt["why"]
        est = []
        if jt["snr"] < MIN_SNR:
            est.append(f"SNR {jt['snr']:.2f} < {MIN_SNR}" +
                       (" (recalibrate)" if jt["snr"] >= RECAL_SNR else " (no usable signal)"))
        for k, v in leak.items():
            if v is None:
                est.append(f"{k} leak not evaluated")
            elif v > MAX_LEAK:
                est.append(f"{k} leak p95 {v:.3f} > {MAX_LEAK}")
        jt["est_why"] = est
        jt["est"] = jt["recon"] and not est
        jt["w"] = 1 / sigma ** 2 if jt["est"] else 0.
        # PINKY_WIP 02F exploration only: every joint with C >= MIN_C, all other gates ignored (never a pass)
        jt["w_explore"] = 1 / sigma ** 2 if cC >= MIN_C else 0.
    js = prof["joints"]
    if not all(js[j]["recon"] for j in JOINTS):
        prof["why"].append("joint without a measured axis: " +
                           ",".join(j for j in JOINTS if not js[j]["recon"]))
    if not any(js[j]["est"] for j in ("23", "24")):
        prof["why"].append("no PIP/DIP joint passes (MCP alone is not enabled)")
    prof["explorable"] = not short and all("C" in js[j] and js[j]["C"] >= MIN_C for j in JOINTS)
    strict = not prof["why"]
    # composite t: leak inside the low dead band and no opening from small sway at open (DESIGN 4.1).
    # Computed with the strict weights when the joint gates pass, else with the exploration weights (report only).
    if strict or prof["explorable"]:
        for k in ("splay", "extend", "open2"):
            ts = [x["t"] for x in (estimate(prof, f, explore=not strict) for f in st[k]) if x["status"] in CALC]
            prof[f"t_{k}"] = pctl(ts, .95) if ts else None
            if not strict:
                continue
            if prof[f"t_{k}"] is None:
                prof["why"].append(f"t in {k} not evaluated")
            elif prof[f"t_{k}"] > LO:
                prof["why"].append(f"t p95 in {k} {prof[f't_{k}']:.3f} > lo {LO}")
    prof["ok"] = not prof["why"]
    return prof


# ---------------------------------------------------------------- one frame
def estimate(prof, pose, explore=False):
    """t from the pose's 22-24 (DESIGN 4.1), or a skip reason. Pose may be raw or sent.
    explore=True uses the exploration weights (gates ignored); its result is never a pass."""
    js = prof["joints"]
    wk = "w_explore" if explore else "w"
    out = {"status": "skip", "theta": {}, "swing": {}}
    for j in JOINTS:
        r = split(js[j]["o"], js[j]["u"], pose[j][3:])
        if r is None:
            out["why"] = f"singular {j}"
            return out
        th, sw = r
        if abs(th) > NEAR_PI:
            out["why"] = f"near pi {j}"
            return out
        lo, hi = js[j]["range"]
        if not lo <= th <= hi:
            out["why"] = f"flexion out of calibrated range {j}"
            return out
        if angle(sw) > js[j]["swing_max"]:
            out["why"] = f"off-axis residual out of calibrated range {j}"
            return out
        out["theta"][j], out["swing"][j] = th, sw
    est = [j for j in JOINTS if js[j][wk] > 0]
    pos = [j for j in est if out["theta"][j] > 2 * js[j]["sigma"]]
    negs = [j for j in est if out["theta"][j] < -2 * js[j]["sigma"]]
    if pos and negs:
        out["why"] = "joints bend in opposite directions"
        return out
    den = sum(js[j][wk] * js[j]["C"] ** 2 for j in est)
    if den <= 1e-12:
        out["why"] = "denominator too small"
        return out
    out["t_raw"] = sum(js[j][wk] * js[j]["C"] * out["theta"][j] for j in est) / den
    out["t"] = min(1., max(0., out["t_raw"]))
    out["status"] = "explore" if explore else "ok"
    return out


def check_target(target, prof):
    """PINKY_WIP 02G (REVIEW_OPUS_5_5_02F 1.1): a target is a verified angle per joint, or the explicit
    exploration control "self" (T = this calibration's C). Missing, non-finite or out-of-range -> None."""
    if target == "self":
        return {j: prof["joints"][j]["C"] for j in JOINTS}
    if not isinstance(target, dict):
        return None
    try:
        out = {j: float(target[j]) for j in JOINTS}
    except (KeyError, TypeError, ValueError):
        return None
    return out if all(math.isfinite(v) and 0 < v < 180 for v in out.values()) else None


def candidate(prof, pose, target=None, enabled=True, params=(LO, HI, GAMMA), explore=False):
    """Correction candidate for one frame. Never touches `pose`; returns diagnostics and the virtual pose.
    With explore=True a profile that failed its gates is still used, and every result is marked "explore".
    target: verified per-joint angles, or "self" for the explicit T = C exploration control; anything else
    (including None) is unsupported and skipped."""
    if not enabled:
        return {"status": "skip", "why": "off"}
    use_explore = False
    if not prof.get("ok"):
        if not (explore and prof.get("explorable")):
            return {"status": "skip", "why": "calibration: " + "; ".join(prof.get("why", ["missing"]))}
        use_explore = True
    if not A.whole(pose):
        return {"status": "skip", "why": "invalid input"}
    e = estimate(prof, pose, explore=use_explore)
    if e["status"] not in ("ok", "explore"):
        return e
    target = check_target(target, prof)
    if target is None:
        return {"status": "skip", "why": "no verified target (unsupported)"}
    y = remap(e["t"], *params)
    e["y"] = y
    virt = dict(pose)
    e["F"], e["delta"] = {}, {}
    for j in JOINTS:
        th = e["theta"][j]
        f = th if (y == 0 and th < 0) else y * target[j]     # keep extension at y=0 (DESIGN 4.3)
        js = prof["joints"][j]
        q = A.unit(A.mul(A.mul(js["o"], e["swing"][j]), axis_angle(js["u"], f)))
        if sum(a * b for a, b in zip(q, pose[j][3:])) < 0:   # keep the input's hemisphere
            q = neg(q)
        virt[j] = list(pose[j][:3]) + list(q)
        e["F"][j], e["delta"][j] = f, f - th
    e["pose"] = virt
    e["aux"] = aux_diag(pose, virt)
    return e


def aux_diag(s, c):
    """Diagnostic Aux 30 for the virtual pose: FK(C) * inv(FK(S)) * S[30] (02E rule R; not adopted)."""
    return A.compose(A.compose(fk(c), inverse(fk(s))), s["30"])


def adopted(raw, sent):
    """The output this prototype adopts: always the original sent pose (REVIEW_OPUS_5_5_02E 3.5)."""
    return sent


# ---------------------------------------------------------------- scoring helpers (02E raw definitions)
def scoring_axes(frames):
    """02E axes: open->close of the hand's first record take, cycle 1 (aux_common.axes)."""
    a, b = stage_raw(frames, 0), stage_raw(frames, 1)
    out = {}
    for j in JOINTS:
        # PINKY_WIP 02G (REVIEW_OPUS_5_5_02F 1.1): too few endpoints or a zero-length axis -> not evaluated
        if min(len(a), len(b)) < MIN_SAMPLES:
            out[j] = None
            continue
        q = A.mul(A.inv(A.center([f[j][3:] for f in a])), A.center([f[j][3:] for f in b]))
        n = math.hypot(*q[1:])
        out[j] = [(1 if q[0] >= 0 else -1) * v / n for v in q[1:]] if n > 1e-9 else None
    return out


def turn(ref, q, u):
    d = A.mul(A.inv(A.unit(ref)), A.unit(q))
    dot = sum(x * y for x, y in zip(u, d[1:]))
    return math.degrees(2 * math.atan2(dot if d[0] >= 0 else -dot, abs(d[0])))


def segment(prev, cur, axes):
    if prev is None:
        return "no pair"
    if A.dist(prev["30"][3:], cur["30"][3:]) > JUMP:
        return "jump"
    if any(axes.get(j) is None for j in JOINTS):
        return "not evaluated"
    fl = sum(turn(prev[j][3:], cur[j][3:], axes[j]) for j in JOINTS)
    return "still" if abs(fl) < STILL else "normal"


# ---------------------------------------------------------------- one take
COLUMNS = ["take", "hand", "serial", "segment", "status", "why", "t", "y", "d22", "d23", "d24", "bend",
           "aux_mm", "aux_deg", "adj_mm", "adj_deg", "sent_adj_mm", "sent_adj_deg",
           "in_joint_deg", "in_aux_mm", "in_aux_deg", "control_mm", "control_deg", "adopted_is_sent"]


def run_take(prof, name, meta, frames, axes, target=None, enabled=True, explore=False):
    """Diagnostic rows for one take. State (the previous frame) never crosses a gap or a take boundary."""
    if meta is None or meta.get("hand") != prof["hand"]:
        raise ValueError(f"{name}: hand {meta and meta.get('hand')} does not match the profile "
                         f"({prof['hand']}); hands are never mixed")
    out, last = [], None
    for s in sorted(frames):
        raw, sent, _ = frames[s]
        prev = frames.get(s - 1)
        row = {"take": name, "hand": prof["hand"], "serial": s,
               "segment": segment(prev and prev[0], raw, axes)}
        c = candidate(prof, sent, "self" if explore and target is None else target, enabled, explore=explore)
        row["status"], row["why"] = c["status"], c.get("why", "")
        jd = max(A.dist(raw[j][3:], sent[j][3:]) for j in JOINTS)
        row["in_joint_deg"] = jd
        row["in_aux_mm"], row["in_aux_deg"] = gap(raw["30"], sent["30"])
        row["adopted_is_sent"] = adopted(raw, sent) is sent
        if prev is not None:
            row["sent_adj_mm"], row["sent_adj_deg"] = gap(prev[1]["30"], sent["30"])
        if c["status"] in CALC:
            row["t"], row["y"] = c["t"], c["y"]
            for j in JOINTS:
                row["d" + j] = c["delta"][j]
            row["bend"] = max(abs(v) for v in c["delta"].values())
            row["aux_mm"], row["aux_deg"] = gap(sent["30"], c["aux"])
            ctrl = aux_diag(sent, sent)                       # zero-change control: must return S[30]
            row["control_mm"], row["control_deg"] = gap(sent["30"], ctrl)
            if last is not None and last[0] == s - 1:
                row["adj_mm"], row["adj_deg"] = gap(last[1], c["aux"])
            last = (s, c["aux"])
        else:
            last = None
        out.append(row)
    return out


def check_source(meta, frames, hand, op="record"):
    """PINKY_WIP 02G (REVIEW_OPUS_5_5_02F 1.1): the calibration source must be the expected hand, operation and
    Range. Generation is not logged by the old format and stays unknown."""
    problems = []
    if not meta or meta.get("hand") != hand:
        problems.append(f"hand {meta and meta.get('hand')} != requested {hand}")
    if not meta or meta.get("op") != op:
        problems.append(f"op {meta and meta.get('op')} != {op}")
    if not frames:
        problems.append(f"no valid {KEY} (Range 1) frame")
    return problems


def load_profile(runs, hand):
    meta, _, frames, info = read(runs / f"{CALIB[hand]}.jsonl")
    if info["problem"]:
        raise ValueError(f"{CALIB[hand]}: {info['problem']}")
    bad = check_source(meta, frames, hand)
    if bad:
        raise ValueError(f"{CALIB[hand]}: not a {hand} record calibration source: " + "; ".join(bad))
    info["source"] = {"hand": hand, "op": "record", "range": KEY, "generation": meta.get("generation", "unknown")}
    return calibrate(frames, hand, CALIB[hand]), scoring_axes(frames), info


# ---------------------------------------------------------------- reports
def fmt(v, d=3):
    return "-" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.{d}f}"


def print_profile(p):
    print(f"Calibration {p['hand']} ({p['take']}, raw R1, never scored): "
          f"{'usable for exploration' if p['ok'] else 'NOT usable: ' + '; '.join(p['why'])}")
    for j in JOINTS:
        js = p["joints"][j]
        if "C" not in js:
            print(f"  {j}: {'; '.join(js['why'])}")
            continue
        lk = js["leak"]
        print(f"  {j}: C {js['C']:.2f} deg, sigma {js['sigma']:.3f}, SNR {js['snr']:.1f}, cycle 2 "
              f"{fmt(js['amp2'], 2)}, leak splay {fmt(lk['splay'])} extend {fmt(lk['extend'])}, off-axis p95 "
              f"{fmt(js['offaxis'], 2)}, w {js.get('w', 0):.3g}; axis {'ok' if js['recon'] else 'NO'}, "
              f"estimation {'ok' if js['est'] else 'NO'}"
              + ("" if js["recon"] and js["est"] else " (" + "; ".join(js["why"] + js.get("est_why", [])) + ")"))
    if p["ok"] or all(k in p for k in ("t_splay", "t_extend", "t_open2")):
        print(f"  composite t p95: splay {fmt(p.get('t_splay'))}, extend {fmt(p.get('t_extend'))}, "
              f"open (cycle 2) {fmt(p.get('t_open2'))} (each must be <= lo {LO})")


def summarize(rows, label):
    n = len(rows)
    ok = [r for r in rows if r["status"] in CALC]
    nz = [r for r in ok if r["bend"] >= NONZERO]
    skips = {}
    for r in rows:
        if r["status"] not in CALC:
            skips[r["why"]] = skips.get(r["why"], 0) + 1
    kinds = "/".join(sorted({r["status"] for r in ok})) or "-"
    print(f"  {label}: frames {n}, computed {len(ok)} ({kinds}), skipped {n - len(ok)}, non-zero {len(nz)}, "
          f"zero {len(ok) - len(nz)}")
    if ok:
        print(f"    zero-change control FK(S)*inv(FK(S))*S[30] vs S[30]: max {max(r['control_mm'] for r in ok):.1e} mm "
              f"{max(r['control_deg'] for r in ok):.1e} deg; adopted output = sent in {sum(r['adopted_is_sent'] for r in rows)}"
              f"/{n} frames")
    for why, k in sorted(skips.items(), key=lambda x: -x[1]):
        print(f"    skip {k}: {why}")
    for seg in ("still", "normal", "jump", "no pair"):
        s = [r for r in nz if r["segment"] == seg]
        if not s:
            continue
        adj = [r for r in s if "adj_mm" in r]
        q = lambda key, rs: f"{fmt(pctl([r[key] for r in rs], .95), 2)}/{fmt(max((r[key] for r in rs), default=None), 2)}"
        print(f"    {seg:7s} n {len(s):4d}  bend {q('bend', s)} deg | Aux change {q('aux_mm', s)} mm "
              f"{q('aux_deg', s)} deg | adjacent n {len(adj)} cand {q('adj_mm', adj)} mm {q('adj_deg', adj)} deg"
              f", sent {q('sent_adj_mm', adj)} mm {q('sent_adj_deg', adj)} deg")
    for seg in ("still", "normal", "jump", "no pair"):
        s = [r for r in rows if r["segment"] == seg]
        if s:
            q = lambda key: f"{fmt(pctl([r[key] for r in s], .95), 2)}/{fmt(max(r[key] for r in s), 2)}"
            print(f"    input raw-sent {seg:7s} n {len(s):4d}: 22-24 {q('in_joint_deg')} deg, Aux 30 "
                  f"{q('in_aux_mm')} mm {q('in_aux_deg')} deg")


# ---------------------------------------------------------------- synthetic input with a known truth
SYN_U = tuple(v / math.sqrt(1.0125) for v in (.1, -.05, 1.))      # flexion axis of 22-24 (local)
SYN_O = {"22": A.unit((.97, -.10, -.05, .22)), "23": A.unit((.99, .01, 0., -.12)),
         "24": A.unit((.96, -.04, -.07, .25))}
SYN_POS = {"21": (.0025, -.019, .015), "22": (-.063, -.003, 0.), "23": (-.031, 0., 0.),
           "24": (-.019, 0., 0.), "25": (-.018, 0., 0.)}
SYN_TRUE = {"22": 60., "23": 75., "24": 55.}                         # the known "intended" full bend
SYN_SWING = tuple(v / math.sqrt(1.01) for v in (1., 0., -.1))      # splay axis, orthogonal to SYN_U


def synth_pose(angles, swing=None, hand_sign=1.):
    """A whole logged pose (bones 0, 1, 16-25, 29, 30) with 22-24 at `angles` about SYN_U.
    swing: {joint: deg} sideways rotation (splay) applied before the flexion."""
    swing = swing or {}
    p = {b: [0., 0., 0., 1., 0., 0., 0.] for b in LOGGED}
    p["1"] = [.04, .04, .16, *A.unit((-.08, -.09, .91 * hand_sign, -.40))]
    for i, b in enumerate(map(str, range(16, 21))):
        p[b] = [-.03 if i else 0., 0., 0., *A.unit((.95, 0., 0., .3 if i else 0.))]
    p["21"] = [*SYN_POS["21"], *A.unit((.46, -.47, .38, .65))]
    for j in JOINTS:
        q = A.mul(A.mul(SYN_O[j], axis_angle(SYN_SWING, swing.get(j, 0.))), axis_angle(SYN_U, angles[j]))
        p[j] = [*SYN_POS[j], *A.unit(q)]
    p["25"] = [*SYN_POS["25"], 1., 0., 0., 0.]
    ring = p["1"]
    for b in map(str, range(16, 21)):
        ring = A.compose(ring, p[b])
    p["29"] = list(A.compose(ring, (.01, .0, .02, *A.unit((.1, .9, .3, .2)))))
    p["30"] = list(A.compose(fk(p), (.005, .01, .02, *A.unit((.2, -.9, -.4, -.1)))))
    return p


def deficit(y, kind):
    """Observed fraction of the true bend: the user/sensor reaches only part of it (known by construction)."""
    return {"none": y, "linear": .55 * y, "curved": .55 * y ** 1.3}[kind]


def synth_frames(kind, schedule, rng, noise=.15, start_serial=1):
    """Frames {serial: (raw, sent, t)} from schedule(t_ms) -> (y_true, swing, extension_deg)."""
    out, truth = {}, {}
    for n, t in enumerate(range(0, 30000, 11)):
        y, sw, ext = schedule(t)
        obs = {j: SYN_TRUE[j] * deficit(y, kind) + ext + rng.gauss(0, noise) for j in JOINTS}
        pose = synth_pose(obs, sw)
        out[start_serial + n] = (pose, pose, t)
        truth[start_serial + n] = (y, sw, ext)
    return out, truth


def record_schedule(t):
    """The record take's stages: open, close, open, close, splay, slight extension, slow open-close."""
    st = t // 4000 if t < 24000 else 6
    if st in (0, 2):
        return 0., None, 0.
    if st in (1, 3):
        return 1., None, 0.
    if st == 4:
        return 0., {"22": 15., "23": 4., "24": 2.}, 0.
    if st == 5:
        return 0., None, -6.
    return .5 - .5 * math.cos(2 * math.pi * (t - 24000) / 3000), None, 0.


def eval_schedule(t):
    """Known truth for scoring: ramps, partial holds and a held splay on 22."""
    ph = (t % 6000) / 6000
    y = min(1., max(0., 1.6 * math.sin(math.pi * ph) - .3)) if t < 24000 else .5
    return y, {"22": 6.}, 0.


def synthetic(seed=7):
    """Bend-only check against a known truth (not an Aux check: the Aux has no truth here)."""
    print("Synthetic input (known truth). The corrected angle is scored against y_true * T; the Aux is NOT "
          "scored (the same formula would create its 'truth').")
    for kind in ("none", "linear", "curved"):
        rng = random.Random(seed)
        cal, _ = synth_frames(kind, record_schedule, rng)
        prof = calibrate(cal, "right", f"synthetic-{kind}")
        ev, truth = synth_frames(kind, eval_schedule, rng)
        target = dict(SYN_TRUE)
        errs = {"uncorrected": [], "corrected": [], "lo=hi=0": []}
        swing_kept, skipped = [], 0
        for s in sorted(ev):
            pose = ev[s][1]
            c = candidate(prof, pose, target)
            if c["status"] != "ok":
                skipped += 1
                continue
            y = truth[s][0]
            c0 = candidate(prof, pose, target, params=(0., 0., 1.))     # remap without dead bands, same input
            for j in JOINTS:
                errs["uncorrected"].append(abs(c["theta"][j] - y * SYN_TRUE[j]))
                errs["corrected"].append(abs(c["F"][j] - y * SYN_TRUE[j]))
                errs["lo=hi=0"].append(abs(c0["F"][j] - y * SYN_TRUE[j]))
                js = prof["joints"][j]
                sw_in = split(js["o"], js["u"], pose[j][3:])[1]
                sw_out = split(js["o"], js["u"], c["pose"][j][3:])[1]
                swing_kept.append(A.dist(sw_in, sw_out))
        print(f"  deficit {kind}: calibration {'ok' if prof['ok'] else 'NOT ok: ' + '; '.join(prof['why'])}; "
              f"C = " + ", ".join(f"{j} {prof['joints'][j]['C']:.1f}" for j in JOINTS) +
              f"; frames {len(ev)}, skipped {skipped}")
        for k, v in errs.items():
            if v:
                print(f"    {k:11s} |angle - truth| per joint: p95 {pctl(v, .95):.2f} max {max(v):.2f} deg "
                      f"(n {len(v)})")
        if swing_kept:
            print(f"    splay (swing) kept: max change {max(swing_kept):.2e} deg")
    return 0


# ---------------------------------------------------------------- fixed checkpoints (REVIEW_OPUS_5_5_02E 1.1-1.3)
OLD = {"old left": ["record_left_3_50233093", "record_left_3_50292281", "pinky_left_3_57238906",
                    "pinky_left_3_57579156", "pinky_left_3_57650046"],
       "old right": ["record_right_3_50359859", "record_right_3_50414062", "pinky_right_3_57336812",
                     "pinky_right_3_57511125"],
       "right 1506984": ["pinky_right_3_1506984"]}
EXPECT_11 = {"old left": (13507, 31, 28, 0, 0, 9.90, 18.95), "old right": (10822, 25, 36, 0, 0, 10.20, 19.60),
             "right 1506984": (2712, 0, 5, 0, 0, None, 17.54)}
EXPECT_12 = [("29", "record_left_3_50292281", 1559, 1935, .1965, 105.98),
             ("30", "record_left_3_50292281", 437, 438, .4042, 99.95),
             ("30", "pinky_left_3_57579156", 530, 1609, .3915, 107.49),
             ("30", "record_right_3_50359859", 1135, 2582, .6668, 104.71)]
EXPECT_13 = ("pinky_right_3_1506984", 1222, ((550, 2.0315), (1221, 1.9003)))
FINGER = {"29": tuple(map(str, range(16, 21))), "30": CHAIN}


def first_raw(file):
    """serial -> driver1 record, first row whose raw is valid (02E aux_common.frames)."""
    _, rows, _, _ = A.load(file)
    fr = {}
    for x in rows:
        d = x.get(KEY)
        if d and "serial" in d and d["serial"] not in fr and A.whole(d["raw"]):
            fr[d["serial"]] = d
    return fr


def chain_of(pose, aux):
    t = pose["1"]
    for b in FINGER[aux]:
        t = A.compose(t, pose[b])
    return t


def rel_aux(pose, aux):
    return A.compose(inverse(chain_of(pose, aux)), pose[aux])


def check(runs):
    print("Fixed checkpoints from REVIEW_OPUS_5_5_02E 1.1-1.3 (recomputed from the logs; 'match' = equal at the "
          "review's printed precision).")
    bad = 0
    print("1.1 raw vs sent steps over 90 deg (consecutive serials, first valid raw row per serial):")
    jumps = []
    for g, names in OLD.items():
        pairs, rb, sb, smax, applied = 0, {"29": 0, "30": 0}, {"29": 0, "30": 0}, {"29": None, "30": None}, set()
        for name in names:
            fr = first_raw(runs / f"{name}.jsonl")
            applied |= {d.get("applied") for d in fr.values()}
            for s in sorted(fr):
                if s + 1 not in fr:
                    continue
                pairs += 1
                a, b = fr[s], fr[s + 1]
                for aux in ("29", "30"):
                    r = A.dist(a["raw"][aux][3:], b["raw"][aux][3:])
                    se = A.dist(a["sent"][aux][3:], b["sent"][aux][3:])
                    sb[aux] += se > JUMP
                    if r > JUMP:
                        rb[aux] += 1
                        smax[aux] = se if smax[aux] is None else max(smax[aux], se)
                        if aux == "30":
                            jumps.append((name, s + 1))
        got = (pairs, rb["29"], rb["30"], sb["29"], sb["30"],
               None if smax["29"] is None else round(smax["29"], 2),
               None if smax["30"] is None else round(smax["30"], 2))
        ok = got == EXPECT_11[g] and applied == {0}
        bad += not ok
        print(f"  {g}: pairs {got[0]}, raw >90 29/30 {got[1]}/{got[2]}, sent >90 {got[3]}/{got[4]}, sent max at raw "
              f"steps {fmt(got[5], 2)}/{fmt(got[6], 2)} deg, applied {sorted(applied)}: "
              f"{'match' if ok else 'DIFFERS from ' + str(EXPECT_11[g])}")
    print("1.2 near poses (each of the finger's 5 bones within the stated angle) with a large Aux offset change:")
    for aux, name, s1, s2, bone, rot in EXPECT_12:
        fr = first_raw(runs / f"{name}.jsonl")
        a, b = fr[s1]["raw"], fr[s2]["raw"]
        g1 = max(A.dist(a[x][3:], b[x][3:]) for x in FINGER[aux])
        g2 = A.dist(rel_aux(a, aux)[3:], rel_aux(b, aux)[3:])
        ok = round(g1, 4) == bone and round(g2, 2) == rot
        bad += not ok
        print(f"  Aux {aux} {name} {s1}/{s2}: bones max {g1:.4f} deg, inv(FK)*Aux {g2:.2f} deg: "
              f"{'match' if ok else f'DIFFERS from {bone}/{rot}'}")
    name, s, refs = EXPECT_13
    fr = first_raw(runs / f"{name}.jsonl")
    print("1.3 Npast rejection example (max bone difference over 21-25):")
    for r, v in refs:
        g = max(A.dist(fr[s]["raw"][x][3:], fr[r]["raw"][x][3:]) for x in CHAIN)
        ok = round(g, 4) == v
        bad += not ok
        print(f"  {name} {s} vs {r}: {g:.4f} deg: {'match' if ok else f'DIFFERS from {v}'}")
    print(f"Checkpoint values: {'all match' if not bad else f'{bad} differ'}")

    print("Prototype output at the checkpoint frames (R1, --explore; the calibration take is never scored):")
    points = [(n, s) for n, s in jumps] + [(n, x) for _, n, s1, s2, _, _ in EXPECT_12 for x in (s1, s2)]
    points += [(name, s), (name, refs[0][0]), (name, refs[1][0])]
    cache = {}
    for n, s in points:
        hand = "left" if "_left_" in n else "right"
        if n == CALIB[hand]:
            print(f"  {n} {s}: calibration take, not scored")
            continue
        if hand not in cache:
            cache[hand] = load_profile(runs, hand)
        prof, axes, _ = cache[hand]
        if (n, hand) not in cache:
            meta, _, frames, _ = read(runs / f"{n}.jsonl")
            cache[(n, hand)] = {r["serial"]: r for r in run_take(prof, n, meta, frames, axes, explore=True)}
        r = cache[(n, hand)].get(s)
        if r is None:
            print(f"  {n} {s}: not in the usable frames")
            continue
        print(f"  {n} {s}: {r['segment']}, {r['status']}, t {fmt(r.get('t'))}, y {fmt(r.get('y'))}, bend "
              f"{fmt(r.get('bend'), 2)} deg, Aux change {fmt(r.get('aux_mm'), 2)} mm {fmt(r.get('aux_deg'), 2)} deg, "
              f"adjacent cand {fmt(r.get('adj_mm'), 2)} mm {fmt(r.get('adj_deg'), 2)} deg / sent "
              f"{fmt(r.get('sent_adj_mm'), 2)} mm {fmt(r.get('sent_adj_deg'), 2)} deg, raw-sent 22-24 "
              f"{fmt(r['in_joint_deg'], 2)} deg Aux {fmt(r['in_aux_mm'], 2)} mm {fmt(r['in_aux_deg'], 2)} deg")

    # future frames must not change past outputs (real take, explore mode)
    prof, axes, _ = cache.get("right") or load_profile(runs, "right")
    meta, _, frames, _ = read(runs / f"{name}.jsonl")
    base = run_take(prof, name, meta, frames, axes, explore=True)
    cut = sorted(frames)[len(frames) // 2]
    alt = {s: (v if s <= cut else frames[min(frames)]) for s, v in frames.items()}
    alt = {s: v for s, v in alt.items() if s <= cut or s % 3}
    after = run_take(prof, name, meta, alt, axes, explore=True)
    same = [a == b for a, b in zip(base, after) if a["serial"] <= cut]
    print(f"Future change test on {name}: frames after serial {cut} replaced/removed; "
          f"{sum(same)}/{len(same)} earlier rows identical")
    return 1 if bad or not all(same) else 0


def main(argv=None):
    ap = ArgumentParser(description="PINKY_WIP 02F offline bend-correction prototype (R1, file only)")
    ap.add_argument("mode", nargs="?", choices=("run", "check", "synthetic"), default="run")
    ap.add_argument("--runs", type=Path, default=Path(__file__).resolve().parent / "runs")
    ap.add_argument("--hand", choices=("left", "right", "both"), default="both")
    ap.add_argument("--off", action="store_true", help="correction OFF: no candidate is computed")
    ap.add_argument("--explore", action="store_true",
                    help="exploration only: use a calibration that failed its gates; rows are marked 'explore'")
    ap.add_argument("--frames", type=Path, help="write the per-frame diagnostic columns as CSV here")
    a = ap.parse_args(argv)
    if a.mode == "synthetic":
        return synthetic()
    if a.mode == "check":
        return check(a.runs)
    print("PINKY_WIP 02F prototype. Adopted output = original sent for every frame; candidates are "
          "diagnostics. Values are p95/max over non-zero candidates" + (" (EXPLORE: calibration gates ignored, "
          "nothing here is a pass)." if a.explore else "."))
    allrows = []
    for hand in (("left", "right") if a.hand == "both" else (a.hand,)):
        prof, axes, cinfo = load_profile(a.runs, hand)
        print_profile(prof)
        for name in EVAL[hand]:
            meta, _, frames, info = read(a.runs / f"{name}.jsonl")
            print(f"{hand} {name}: rows {info['rows']}, frames {info['frames']}, duplicate rows "
                  f"{info['duplicate']}, invalid {info['invalid']}, unsupported {info['unsupported']}, "
                  f"applied unknown {info['applied_unknown']}, "
                  f"missing range {info['missing']}, missing serials {info['gaps']}"
                  + (f", NOT USED: {info['problem']}" if info["problem"] else ""))
            if info["problem"]:
                continue
            rows = run_take(prof, name, meta, frames, axes, enabled=not a.off, explore=a.explore)
            assert all(r["adopted_is_sent"] for r in rows)
            summarize(rows, "R1")
            allrows += rows
    if a.frames:
        with a.frames.open("w", newline="", encoding="utf8") as f:
            w = csv.DictWriter(f, COLUMNS)
            w.writeheader()
            for r in allrows:
                w.writerow({k: (f"{v:.6f}" if isinstance(v, float) else v) for k, v in r.items()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
