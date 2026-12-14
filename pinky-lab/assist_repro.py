"""PINKY_WIP 02I (REVIEW_OPUS_5_5_02H 4): reproducibility of the closing endpoints and of Aux 29 / 30 between the
two existing record takes of each hand, Range 1 (driver1, without controller).

For each hand, take X gives the exploration axes and endpoints: per joint the open reference o (stage 0 "Open")
and the closing axis u towards the closed hold (stage 1 "Close"), and the closed angle C_X. Take Y's open and
closed holds (stages 0-3: Open, Close, Open again, Close again) are then measured on X's axes, and X and Y are
swapped. Holds are analyze.holds (1.5-3.75 s of each 4 s stage), raw frames, applied == 0 only.

Reported per hand / finger / joint: Y's open angle on X's axis (0 = same open reference), Y's closed angle minus
C_X, the same inside X (stage 2 / 3 against stage 0 / 1, the within-take baseline), the off-axis swing, the axis
direction and open reference differences. Aux 29 / 30: wrist-relative pose inverse(bone 1) o bone aux, median
position (mm) and centered rotation (deg) per hold, compared between matched holds of X and Y (and inside each
take). Reasons a pair is not comparable are listed. This is a reproducibility study only: the closed endpoint is
the author's own reach, not a verified target T, and Aux here is not the true finger pose.

02J (REVIEW_OPUS_5_5_02I 4): the repeat rate of a hold is the share of its samples whose joint (or Aux) rotation,
the quaternion components rounded to 7 decimals, equals the most common such value. Every take's every hold is
listed with its sample count (the denominator) and the repeat rate of each joint and Aux. A rate above 50 % is only
a suspicion of a pinned input ("張り付きの疑い"); it is never used as the true range of motion. A difference
between takes is a difference of the author's poses between the takes, not an error of any correction.

Usage: python -B assist_repro.py [runs folder]      (reads only; offline)"""
import math
import sys
from pathlib import Path
from statistics import median

import analyze as A
import assist_core as K

TAKES = {"left": ("record_left_3_50233093", "record_left_3_50292281"),
         "right": ("record_right_3_50359859", "record_right_3_50414062")}
KEY = "driver1"
STAGES = {0: "開く", 1: "握る", 2: "再び開く", 3: "再び握る"}
AUX = {"ring": "29", "pinky": "30"}
MIN_SAMPLES = 30
MAX_HOLD_MAD = 2.        # deg: a hold that moves more than this is not a held pose
MAX_SWING = 10.          # deg: a pose this far off the closing axis is not on the explored path
MIN_RANGE = 5.           # deg: closing smaller than this is no closing
MAX_SAT = .5             # share of a hold's samples on one exactly repeated pose: the input is pinned (saturated)


def mad(v):
    m = median(v)
    return median(abs(x - m) for x in v)


def load(runs, name):
    meta, rows, _, problem = A.load(Path(runs) / f"{name}.jsonl")
    if problem or not meta or meta.get("op") != "record":
        raise ValueError(f"{name}: {problem or 'not a record take'}")
    holds = A.holds(rows, KEY)
    return [[x[KEY]["raw"] for x in h if x[KEY].get("applied") == 0] for h in holds[:4]]


def axes(h):
    """Per finger / joint: o, u and the closed angle C from stage 0 (open) and stage 1 (closed)."""
    out = {}
    for finger in K.FINGERS:
        for j in K.FINGER[finger]["joints"]:
            o = A.center([f[j][3:] for f in h[0]])
            c = A.center([f[j][3:] for f in h[1]])
            q = A.mul(A.inv(o), c)
            n = math.hypot(*q[1:])
            u = tuple((1 if q[0] >= 0 else -1) * v / n for v in q[1:]) if n > 1e-9 else None
            out[j] = {"o": o, "u": u, "C": K.split(o, u, c)[0] if u else None}
    return out


def angles(ax, frames, j):
    th, sw = [], []
    for f in frames:
        r = K.split(ax[j]["o"], ax[j]["u"], f[j][3:])
        if r is None:
            continue
        th.append(r[0])
        sw.append(A.dist((1., 0., 0., 0.), r[1]))
    return th, sw


def saturated(frames, j):
    """Share of the hold's samples whose joint rotation repeats one exact value (the most common one)."""
    if not frames:
        return 0.
    cnt = {}
    for f in frames:
        k = tuple(round(v, 7) for v in f[j][3:])
        cnt[k] = cnt.get(k, 0) + 1
    return max(cnt.values()) / len(frames)


def aux_rel(frames, b):
    out = []
    for f in frames:
        rel = A.compose(K.inverse(f["1"]), f[b])
        out.append(rel)
    return out


def aux_summary(rels):
    pos = tuple(1000 * median(p[i] for p in rels) for i in range(3))
    rot = A.center([p[3:] for p in rels])
    spread = median(math.dist([1000 * v for v in p[:3]], pos) for p in rels)
    return pos, rot, spread


def repeat_table(h, out):
    """02J: every hold of every take with its denominator and the repeat rate of each joint and Aux."""
    bones = [j for f in K.FINGERS for j in K.FINGER[f]["joints"]] + list(AUX.values())
    out("   repeat rate per hold (samples = denominator; % = most common rotation rounded to 7 decimals / samples):")
    out("     take | hold | samples | " + " | ".join(bones))
    rates = {}
    for n, holds in h.items():
        for s, frames in enumerate(holds):
            r = {b: saturated(frames, b) for b in bones}
            rates[(n, s)] = r
            out(f"     {n[-8:]} | {STAGES[s]} | {len(frames)} | " + " | ".join(f"{100 * r[b]:.0f}%" for b in bones))
    return rates


def study(runs, out=print):
    out(__doc__.split("Usage:")[0].strip())
    out("")
    summary = {}
    for hand, (n1, n2) in TAKES.items():
        h = {n1: load(runs, n1), n2: load(runs, n2)}
        ax = {n: axes(h[n]) for n in h}
        out(f"## {K.HAND_LABEL[hand]}手  R1  takes {n1} / {n2}")
        out("   hold samples: " + "; ".join(f"{n}: " + "/".join(str(len(x)) for x in h[n]) for n in h))
        summary[(hand, "repeat")] = repeat_table(h, out)
        for finger in K.FINGERS:
            out(f"  {K.FINGER[finger]['label']}  (joints {', '.join(K.FINGER[finger]['joints'])})")
            out("    axis X -> eval Y | joint | C_X | Y open / reopen on X axis | Y close / reclose - C_X | "
                "inside X: reopen / reclose - C_X | swing p50 Y close | axis diff | open ref diff | not comparable")
            for X, Y in ((n1, n2), (n2, n1)):
                for j in K.FINGER[finger]["joints"]:
                    a = ax[X]
                    reasons = []
                    if a[j]["u"] is None or a[j]["C"] is None or a[j]["C"] < MIN_RANGE:
                        reasons.append(f"X の閉じ幅 < {MIN_RANGE:.0f}°")
                    if min(len(x) for x in h[X][:2] + h[Y][:4]) < MIN_SAMPLES:
                        reasons.append("保持のサンプル不足")
                    if reasons and a[j]["u"] is None:
                        out(f"    {X[-8:]} -> {Y[-8:]} | {j} | - | " + "; ".join(reasons))
                        continue
                    med, mads, sws = {}, {}, {}
                    for who, stg in ((Y, 0), (Y, 1), (Y, 2), (Y, 3), (X, 2), (X, 3)):
                        th, sw = angles(a, h[who][stg], j)
                        med[(who, stg)] = median(th) if th else math.nan
                        mads[(who, stg)] = mad(th) if th else math.nan
                        sws[(who, stg)] = median(sw) if sw else math.nan
                    if any(v > MAX_HOLD_MAD for v in mads.values()):
                        reasons.append(f"保持中の動き > {MAX_HOLD_MAD:.0f}°（MAD 最大 "
                                       f"{max(mads.values()):.1f}°）")
                    sat = {(who, stg): saturated(h[who][stg], j) for who in (X, Y) for stg in (1, 3)}
                    pinned = [f"{'X' if who == X else 'Y'}{STAGES[stg]} {100 * v:.0f}%" for (who, stg), v in sat.items()
                              if v > MAX_SAT]
                    if pinned:
                        reasons.append("握りの反復率が高い（張り付きの疑い: " + "、".join(pinned)
                                       + "。入力の上限の可能性があり、可動域の正解には使わない）")
                    if max(sws[(Y, 1)], sws[(Y, 3)]) > MAX_SWING:
                        reasons.append(f"Y の握りが X の軸から {max(sws[(Y, 1)], sws[(Y, 3)]):.0f}° 外れる")
                    ud = math.degrees(math.acos(max(-1., min(1., sum(p * q for p, q in zip(a[j]["u"], ax[Y][j]["u"]))))))\
                        if ax[Y][j]["u"] else math.nan
                    od = A.dist(a[j]["o"], ax[Y][j]["o"])
                    C_ = a[j]["C"]
                    row = (f"    {X[-8:]} -> {Y[-8:]} | {j} | {C_:5.1f} | {med[(Y, 0)]:+5.1f} / {med[(Y, 2)]:+5.1f} | "
                           f"{med[(Y, 1)] - C_:+5.1f} / {med[(Y, 3)] - C_:+5.1f} | "
                           f"{med[(X, 2)]:+5.1f} / {med[(X, 3)] - C_:+5.1f} | {max(sws[(Y, 1)], sws[(Y, 3)]):4.1f} | "
                           f"{ud:4.1f} | {od:4.1f} | {'; '.join(reasons) or '-'}")
                    out(row)
                    s = summary.setdefault((hand, finger), [])
                    s.append({"close": [med[(Y, 1)] - C_, med[(Y, 3)] - C_], "open": [med[(Y, 0)], med[(Y, 2)]],
                              "inside": [med[(X, 2)], med[(X, 3)] - C_], "C": C_, "ok": not reasons})
        out(f"  Aux（手首基準: inverse(骨 1) o 骨 Aux）  matched holds X vs Y and inside each take")
        out("    aux | hold | X pos mm | Y pos mm | pos diff mm | rot diff deg | spread X / Y mm | not comparable")
        for finger, b in AUX.items():
            sm = {n: [aux_summary(aux_rel(h[n][s], b)) if h[n][s] else None for s in range(4)] for n in h}
            for s in range(4):
                x, y = sm[n1][s], sm[n2][s]
                if not x or not y:
                    out(f"    {b} | {STAGES[s]} | 保持なし")
                    continue
                reasons = []
                if min(len(h[n1][s]), len(h[n2][s])) < MIN_SAMPLES:
                    reasons.append("保持のサンプル不足")
                pin = [n[-8:] for n in h if saturated(h[n][s], b) > MAX_SAT]
                if pin:
                    reasons.append("Aux の反復率が高い（張り付きの疑い: " + "、".join(pin) + "）")
                if max(x[2], y[2]) > 3.:
                    reasons.append(f"保持中の Aux の広がり > 3 mm（{max(x[2], y[2]):.1f}）")
                out(f"    {b} | {STAGES[s]} | " + ",".join(f"{v:+6.1f}" for v in x[0]) + " | "
                    + ",".join(f"{v:+6.1f}" for v in y[0]) + f" | {math.dist(x[0], y[0]):5.1f} | "
                    f"{A.dist(x[1], y[1]):5.1f} | {x[2]:.1f} / {y[2]:.1f} | {'; '.join(reasons) or '-'}")
                summary.setdefault((hand, "aux" + b), []).append((math.dist(x[0], y[0]), A.dist(x[1], y[1]),
                                                                   not reasons))
            for n in h:
                for s0, s1 in ((0, 2), (1, 3)):
                    p, q = sm[n][s0], sm[n][s1]
                    if p and q:
                        pin = [STAGES[x] for x in (s0, s1) if saturated(h[n][x], b) > MAX_SAT]
                        out(f"    {b} | inside {n[-8:]} {STAGES[s0]} vs {STAGES[s1]} | pos diff "
                            f"{math.dist(p[0], q[0]):5.1f} mm | rot diff {A.dist(p[1], q[1]):5.1f}°"
                            + (f" | 張り付きの疑い: {'・'.join(pin)}" if pin else ""))
                        summary.setdefault((hand, "aux" + b + "_inside"), []).append(
                            (math.dist(p[0], q[0]), A.dist(p[1], q[1]), not pin))
        out("")
    out("## まとめ（関節角は X の軸で測った Y、度。|差| の最大。記録間の差は本人の姿勢の差で、補正の誤差ではない）")
    for (hand, what), v in summary.items():
        if what == "repeat":
            for f in K.FINGERS:
                for n in TAKES[hand]:
                    hi = [100 * v[(n, s)][j] for s in (1, 3) for j in K.FINGER[f]["joints"]]
                    out(f"  {K.HAND_LABEL[hand]}{K.FINGER[f]['label']} {n[-8:]} 握る・再び握るの反復率 "
                        f"{min(hi):.0f}-{max(hi):.0f}%（関節 {', '.join(K.FINGER[f]['joints'])}）")
            continue
        if what in K.FINGERS:
            cl = [abs(x) for r in v for x in r["close"]]
            op = [abs(x) for r in v for x in r["open"]]
            ins = [abs(x) for r in v for x in r["inside"]]
            n_ok = sum(r["ok"] for r in v)
            okc = [abs(x) for r in v if r["ok"] for x in r["close"]]
            out(f"  {K.HAND_LABEL[hand]}{K.FINGER[what]['label']}: 握りの終端差 max {max(cl):.1f}° median "
                f"{median(cl):.1f}°（比較可能な行だけ: " + (f"max {max(okc):.1f}°" if okc else "なし") +
                f"）、開きの差 max {max(op):.1f}°、同じ記録の中 max {max(ins):.1f}°、"
                f"C_X {min(r['C'] for r in v):.0f}-{max(r['C'] for r in v):.0f}°、比較可能 {n_ok}/{len(v)}")
        elif what.startswith("aux") and not what.endswith("_inside"):
            ins = summary.get((hand, what + "_inside"), [])
            ok = [x for x in v if x[2]]
            oki = [x for x in ins if x[2]]
            fmt = lambda xs: (f"位置差 max {max(x[0] for x in xs):.1f} mm、回転差 max {max(x[1] for x in xs):.1f}°"
                              if xs else "なし")
            each = "、".join(f"{STAGES[i]} {x[0]:.1f} mm" for i, x in enumerate(v))
            out(f"  {K.HAND_LABEL[hand]} Aux {what[3:]}: 記録間 {fmt(v)}（保持ごと: {each}；比較可能 {len(ok)}/{len(v)}:"
                f" {fmt(ok)}）；同じ記録の中 {fmt(ins)}（張り付きの疑いなし {len(oki)}/{len(ins)}: {fmt(oki)}）")
    return summary


if __name__ == "__main__":
    study(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent / "runs")
