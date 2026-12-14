"""PINKY_WIP 02L (REVIEW_OPUS_5_5_02K1 3.3): offline study of a closing-axis estimate inside the 10 s calibration,
for an environment without the author's old logs (where assist_calib.log_axis_data has no axis and every
recorded pair is 'no axis'). Read-only; nothing here is used by the calibrator or the screen.

Method (fixed before looking at the results):
  1. open reference o_j: centre of the joint's raw rotations in the first OPEN_MS of the 10 s (the guidance starts
     with an open hand);
  2. provisional segmentation without any axis: s(t) = mean over the consensus joints of the rotation angle of
     o_j^-1 q_j(t); round trips by assist_calib.detect on s (the calibrator's own visit detection);
  3. fit: per joint, u_j = direction of (mean rotation vector of the closed visits - mean of the open visits) of the
     FIRST TWO round trips only; the closing direction is positive by construction;
  4. validation, on the OTHER round trips only (never a fit sample: the closed visit and the open visit after it,
     not the open visit shared with the last fit trip): per trip the same direction, its angle to
     u_j, the sign of its closing along u_j, and the share of the closed rotation that is off the axis (sideways
     spread or twist).

Status per pair: 'fit+validated' (every validation trip within the exploratory limits), 'validation fails'
(names the joint and the reason: sign flip / off axis / axis angle), 'no validation trip' (fewer than 3 round
trips: fitted on 2, nothing left to validate), 'axis unknown' (no round trip or no movement). The limits are
exploratory, set here before the runs, and are not a pass rule of the calibration.

PINKY_WIP 02L1 (REVIEW_OPUS_5_5_02L 4.2): the open visit shared by the two fit trips was counted twice in the fit
(02L); the fit now uses each index once ('fit_dup' keeps the count of the removed duplicates) and the overlap of
the fit and validation indices is checked directly ('overlap', must be 0). Two limits are stated, not fixed:
the provisional segmentation uses quantiles of the WHOLE window (the validation trips shape the thresholds, not the
axis), and if every trip is flipped the same way (e.g. a start that is not open) self-consistency cannot check
the flexion sign: without an external reference ('sign_reference': None) the sign stays exploratory.
"""
import math
from statistics import median

import analyze as A
import assist_calib as C
import assist_core as K

OPEN_MS = 500.
FIT_TRIPS = 2
MAX_AXIS_DEG = 15.        # exploratory: validation trip axis vs fitted axis
MAX_OFF_SHARE = .35       # exploratory: off-axis share of the closed rotation (median over the trip's samples)


def rotvec(o, q):
    """Rotation vector (deg) of o^-1 q, the shorter way round."""
    d = A.mul(A.inv(o), A.unit(q))
    if d[0] < 0:
        d = tuple(-x for x in d)
    n = math.sqrt(sum(x * x for x in d[1:]))
    if n < 1e-12:
        return (0., 0., 0.)
    ang = math.degrees(2 * math.atan2(n, d[0]))
    return tuple(ang * x / n for x in d[1:])


def norm(v):
    return math.sqrt(sum(x * x for x in v))


def angle(a, b):
    na, nb = norm(a), norm(b)
    if na < 1e-12 or nb < 1e-12:
        return None
    return math.degrees(math.acos(max(-1., min(1., sum(x * y for x, y in zip(a, b)) / (na * nb)))))


def _mean(vs):
    n = len(vs)
    return tuple(sum(v[i] for v in vs) / n for i in range(3)) if n else None


def _direction(rv, closed, opened):
    mc, mo = _mean([rv[i] for i in closed]), _mean([rv[i] for i in opened])
    if mc is None or mo is None:
        return None, 0.
    d = tuple(c - o for c, o in zip(mc, mo))
    return d, norm(d)


def estimate(frames, hand, finger, rng):
    """One pair from the frames of one 10 s window (assist_calib.Frame, raw used, sorted by time)."""
    fr = [f for f in frames if f.hand == hand and f.rng == rng and K.common_ok(f.raw) and K.finger_ok(f.raw, finger)]
    out = {"hand": hand, "finger": finger, "range": rng, "samples": len(fr), "joints": {}}
    if len(fr) < C.MIN_SAMPLES:
        return dict(out, status="axis unknown", why="サンプル不足")
    t0 = fr[0].t
    joints = K.FINGER[finger]["joints"]
    head = [f for f in fr if f.t < t0 + OPEN_MS]
    o = {j: A.center([f.raw[j][3:] for f in head]) for j in joints}
    rv = {j: [rotvec(o[j], f.raw[j][3:]) for f in fr] for j in joints}
    cons = K.FINGER[finger]["consensus"]
    ts = [f.t for f in fr]
    s = [sum(norm(rv[j][i]) for j in cons) / len(cons) for i in range(len(fr))]
    seg, prev = [], None
    for t in ts:                                   # a hole of > GAP_MS starts a new segment (as the calibrator)
        seg.append((seg[-1] if seg else 0) + (1 if prev is not None and t - prev > C.GAP_MS else 0))
        prev = t
    visits, cyc, info = C.detect(ts, s, seg)
    out.update(cycles=len(cyc), range_deg=info.get("range"))
    if info.get("range", 0) < C.MIN_C or not cyc:
        return dict(out, status="axis unknown", why="開閉が読み取れない（往復なし・動きが小さい）")
    fit, val = cyc[:FIT_TRIPS], cyc[FIT_TRIPS:]
    if len(fit) < FIT_TRIPS:
        return dict(out, status="axis unknown", why="当てはめ用の往復が 2 回ない")
    worst = []
    out.update(fit_dup=0, overlap=0, sign_reference=None, segmentation="whole-window quantiles")
    for j in joints:
        closed = sorted({i for c in fit for i in C.idx(c[1])})
        raw_open = [i for c in fit for v in (c[0], c[2]) for i in C.idx(v)]
        opened = sorted(set(raw_open))
        out["fit_dup"] = max(out["fit_dup"], len(raw_open) - len(opened))
        used_val = {i for c in val for v in (c[1], c[2]) for i in C.idx(v)}
        out["overlap"] = max(out["overlap"], len(used_val & (set(closed) | set(opened))))
        d, amp = _direction(rv[j], closed, opened)
        if d is None or amp < 1.:
            out["joints"][j] = {"u": None, "amp_fit": amp}
            worst.append(f"{j}: 当てはめの開閉が 1° 未満（軸不明）")
            continue
        u = tuple(x / amp for x in d)
        jr = {"u": u, "o": o[j], "amp_fit": amp, "trips": []}
        for c in val:
            # the open visit before a validation trip closes the last fit trip: only the closed visit and the open
            # visit AFTER it are used, so no sample is in both the fit and the validation
            vc = [i for i in C.idx(c[1])]
            vo = [i for i in C.idx(c[2])]
            dv, av = _direction(rv[j], vc, vo)
            if dv is None or av < 1e-9:
                jr["trips"].append({"axis_deg": None, "sign": 0, "off_share": None, "amp": 0.})
                worst.append(f"{j}: 検証の往復で開閉なし")
                continue
            along = sum(x * y for x, y in zip(dv, u))
            mo = _mean([rv[j][i] for i in vo])
            offs = []
            for i in vc:
                r = tuple(a - b for a, b in zip(rv[j][i], mo))
                a_ = sum(x * y for x, y in zip(r, u))
                off = norm(tuple(x - a_ * y for x, y in zip(r, u)))
                offs.append(off / max(norm(r), 1e-9))
            tr = {"axis_deg": angle(dv, u), "sign": 1 if along > 0 else -1, "off_share": median(offs), "amp": along}
            jr["trips"].append(tr)
            if tr["sign"] < 0:
                worst.append(f"{j}: 検証の往復で閉じ方向が逆（符号反転）")
            elif tr["off_share"] > MAX_OFF_SHARE:
                worst.append(f"{j}: 軸から外れた回転 {tr['off_share']:.2f}（横開き・ねじれの混入）")
            elif tr["axis_deg"] > MAX_AXIS_DEG:
                worst.append(f"{j}: 検証の往復の軸が {tr['axis_deg']:.1f}° ずれる")
        out["joints"][j] = jr
    if not val:
        return dict(out, status="no validation trip", why="往復が 2 回しかなく、別の往復で検証できない",
                    problems=worst)
    if worst:
        return dict(out, status="validation fails", why="; ".join(sorted(set(worst))), problems=worst)
    return dict(out, status="fit+validated", why="", problems=[])


def compare_base(est, base):
    """Angle (deg) between the new estimate and an existing base axis (assist_calib.log_axis_data entry), per
    joint, with the sign: the reproduction of the base axes is reported apart from the new method."""
    out = {}
    for j, jr in est["joints"].items():
        u = jr.get("u")
        bu = base["joints"].get(j, {}).get("u") if base else None
        if u is None or bu is None:
            out[j] = None
            continue
        out[j] = {"deg": angle(u, bu), "same_sign": sum(x * y for x, y in zip(u, bu)) > 0}
    return out
