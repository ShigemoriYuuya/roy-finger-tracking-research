"""PINKY_WIP 02K (REVIEW_OPUS_5_5_02J 3.3): what the real output still lacks, per device, hand, finger, Range and
joint. Offline, read-only on the existing record takes.

  python -B assist_readiness.py [--out <file>]

For the recorded device ('roy-log') the closing axis u and open reference o are exploration values from ONE take
per hand (02F method: open hold -> closed hold, Range by Range). This script recomputes the same axes from the
OTHER take of each hand and prints the angle between the two closing axes, the angle between the two open
references and each take's open -> closed rotation. That is the 'other take' check of the axis, not a validation
of a target: no verified target angle T exists for the recorded device (the synthetic device's T is a test value
and is never shipped). The author's own maximum (C) or another person's maximum is not a target either.
"""
import math
import sys
from pathlib import Path

import analyze as A
import assist_calib as C
import assist_core as K

RUNS = Path(__file__).resolve().parent / "runs"
TAKES = {"left": ("record_left_3_50233093", "record_left_3_50292281"),
         "right": ("record_right_3_50359859", "record_right_3_50414062")}


def qangle(q):
    q = A.unit(q)
    return math.degrees(2 * math.acos(min(1., abs(q[0]))))


def closing(runs, name, rng):
    """Per joint: (u, o, open -> closed angle deg) from one take, the 02F method (same as log_axis_data)."""
    meta, rows, _, problem = A.load(Path(runs) / f"{name}.jsonl")
    if problem or not meta:
        return None
    key = f"driver{rng}"
    h = A.holds(rows, key)
    a = [x[key]["raw"] for x in h[0] if x[key].get("applied") == 0]
    b = [x[key]["raw"] for x in h[1] if x[key].get("applied") == 0]
    if min(len(a), len(b)) < C.MIN_SAMPLES:
        return None
    out = {}
    for finger in K.FINGERS:
        for j in K.FINGER[finger]["joints"]:
            o = A.center([f[j][3:] for f in a])
            q = A.mul(A.inv(o), A.center([f[j][3:] for f in b]))
            n = math.hypot(*q[1:])
            if n < 1e-9:
                out[j] = None
                continue
            out[j] = (tuple((1 if q[0] >= 0 else -1) * v / n for v in q[1:]), o, qangle(q))
    return out


def report(out=print, runs=RUNS):
    out("Readiness inventory (02K). Device 'roy-log' = the author's recorded controller (exploration axes); device"
        " 'synthetic-02G' = test data only. Columns per joint: axis (X = the take that supplies the axis today, Y = the"
        " other take), angle between the closing axes u_X / u_Y, angle between the open references o_X / o_Y, open ->"
        " closed rotation in X / Y (deg), target T.")
    syn = C.syn_axis_data()
    out(f"\nsynthetic-02G: axes {len(syn)} keys (test data), targets {len(C.syn_targets())} keys (test values, never"
        " shipped)")
    rows_out = []
    for hand, (x, y) in TAKES.items():
        for rng in ("0", "1"):
            cx, cy = closing(runs, x, rng), closing(runs, y, rng)
            for finger in K.FINGERS:
                for j in K.FINGER[finger]["joints"]:
                    if cx is None or cx.get(j) is None:
                        cell = "axis 未取得"
                    elif cy is None or cy.get(j) is None:
                        cell = f"axis 取得済み（探索、{x}）; other take 未取得"
                    else:
                        ux, ox, ax_ = cx[j]
                        uy, oy, ay = cy[j]
                        du = math.degrees(math.acos(max(-1., min(1., sum(p * q for p, q in zip(ux, uy))))))
                        do = qangle(A.mul(A.inv(ox), oy))
                        cell = (f"axis 取得済み（探索）  u angle {du:5.1f}°  o angle {do:5.1f}°  open->closed"
                                f" {ax_:5.1f}° / {ay:5.1f}°")
                        rows_out.append((hand, rng, finger, j, du, do, ax_, ay))
                    out(f"  roy-log {hand:5s} R{rng} {finger:5s} {j}: {cell}  T 未取得（検証済みなし）")
    if rows_out:
        du = [r[4] for r in rows_out]
        out(f"\n  closing-axis angle between the two takes: median {sorted(du)[len(du) // 2]:.1f}°, max {max(du):.1f}°"
            f" ({len(du)} joints); verified targets: 0 of {len(rows_out)}")
    return rows_out


def aux_check(out=print, runs=RUNS):
    """Aux 29 / 30 by the current relative-keep formula, without using the target's Aux as input: from the middle
    frame of the open hold (stage 0) of a take, predict the Aux of every frame of the closed holds (stages 1 and 3)
    of the SAME take as FK(closed joints) x inv(FK(open joints)) x Aux_open, and compare with the Aux recorded in
    those frames (position mm / rotation deg, sign-agnostic). Defined = all bones finite. This measures how far the
    formula follows the device's own Aux over a full closing; it is not a ground truth (the device Aux itself is
    unverified, and pinned values are suspected in some holds)."""
    out("\nAux relative-keep check (predict the closed-hold Aux from the open hold of the same take; R0 and R1)")
    out("  take | R | finger aux | frames defined / all | position mm median / p95 | rotation deg median / p95 |"
        " largest step between consecutive predicted frames mm / deg")
    res = []
    for hand, takes in TAKES.items():
        for name in takes:
            meta, rows, _, problem = A.load(Path(runs) / f"{name}.jsonl")
            if problem or not meta:
                out(f"  {name}: not readable")
                continue
            for rng in ("0", "1"):
                key = f"driver{rng}"
                h = A.holds(rows, key)
                opn = [x[key]["raw"] for x in h[0] if x[key].get("applied") == 0]
                cl = [(st, x[key]["raw"]) for st in (1, 3) for x in h[st] if x[key].get("applied") == 0]
                if not opn or not cl:
                    out(f"  {name} R{rng}: 未評価（保持区間なし）")
                    continue
                o = opn[len(opn) // 2]
                for finger in K.FINGERS:
                    ax = K.FINGER[finger]["aux"]
                    pos, rot, steps, prev, ok, stage = [], [], [], None, 0, None
                    for st, c in cl:
                        if st != stage:                    # steps only inside one hold, never across the gap
                            prev, stage = None, st
                        if not (K.finite_pose(o.get(ax)) and all(K.finite_pose(c.get(b)) for b in
                                                                 (*K.FINGER[finger]["chain"], ax, "1"))):
                            prev = None
                            continue
                        ok += 1
                        pred = A.compose(A.compose(K.fk(c, finger), K.inverse(K.fk(o, finger))), o[ax])
                        mm, deg = K.gap(pred, c[ax])
                        pos.append(mm)
                        rot.append(deg)
                        if prev is not None:
                            steps.append(K.gap(prev, pred))
                        prev = pred
                    if not pos:
                        out(f"  {name} R{rng} {finger} {ax}: 未評価（定義できるフレームなし）")
                        continue
                    q = lambda v, p_: sorted(v)[min(len(v) - 1, int(p_ * len(v)))]
                    st_mm = max((x[0] for x in steps), default=0.)
                    st_deg = max((x[1] for x in steps), default=0.)
                    res.append((name, rng, finger, q(pos, .5), q(pos, .95), q(rot, .5), q(rot, .95)))
                    out(f"  {name} | R{rng} | {finger} {ax} | {ok}/{len(cl)} | {q(pos, .5):6.1f} / {q(pos, .95):6.1f} |"
                        f" {q(rot, .5):6.1f} / {q(rot, .95):6.1f} | {st_mm:5.1f} / {st_deg:5.1f}")
    return res


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    lines = []
    report(out=lines.append)
    aux_check(out=lines.append)
    text = "\n".join(lines) + "\n"
    if "--out" in argv:
        Path(argv[argv.index("--out") + 1]).write_text(text, encoding="utf8")
    sys.stdout.buffer.write(text.encode("utf8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
