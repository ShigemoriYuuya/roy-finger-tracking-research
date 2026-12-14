"""PINKY_WIP 02L (REVIEW_OPUS_5_5_02K1 3.3): Aux 29 / 30 on the existing record takes, with the quantities 02K mixed
kept apart. Offline, read-only.

For each take, Range and finger, the open-hold reference is the middle open frame (stage 0), as in
assist_readiness.aux_check, and every frame of the closed holds (stages 1 and 3) is compared under the SAME
conditions for two Aux policies, both predicting the closed-hold Aux from the open hold:
  relative-keep  FK(closed joints) x inv(FK(open joints)) x Aux_open   (the current formula)
  no-change      Aux_open                                              (the Aux left as it was)
against the Aux the device recorded in that frame (observation; itself unverified). Match = within the
provisional 1 mm / 2 deg (the relaxed 5 mm / 10 deg is not used).

Steps between consecutive frames of one hold are reported for the OBSERVED Aux and for the PREDICTED Aux apart,
each split by continuity: 'serial' (driver serial +1, no update missing) and 'gap' (serial jumps: a time step
over missing updates, not a jump of the Aux in one update). Every maximum is given with its place (take, Range,
stage, serials, driver.ms).
"""
from pathlib import Path

import analyze as A
import assist_core as K
import assist_readiness as RD

MATCH_MM, MATCH_DEG = 1., 2.


def _q(v, p):
    s = sorted(v)
    return s[min(len(s) - 1, int(p * len(s)))] if s else None


def take_rows(runs, name, rng):
    meta, rows, _, problem = A.load(Path(runs) / f"{name}.jsonl")
    if problem or not meta:
        return None, None
    key = f"driver{rng}"
    h = A.holds(rows, key)
    opn = [x[key] for x in h[0] if x[key].get("applied") == 0]
    cl = [(st, x[key]) for st in (1, 3) for x in h[st] if x[key].get("applied") == 0]
    return opn, cl


def analyse(runs, name, rng, finger):
    opn, cl = take_rows(runs, name, rng)
    if not opn or not cl:
        return None
    o = opn[len(opn) // 2]["raw"]
    ax = K.FINGER[finger]["aux"]
    res = {"take": name, "range": rng, "finger": finger, "aux": ax, "frames": len(cl), "defined": 0,
           "keep": {"mm": [], "deg": [], "match": 0}, "none": {"mm": [], "deg": [], "match": 0},
           "steps": {(w, c): [] for w in ("obs", "pred") for c in ("serial", "gap")}}
    prev = None
    for st, d in cl:
        c = d["raw"]
        if not (K.finite_pose(o.get(ax)) and all(K.finite_pose(c.get(b)) for b in (*K.FINGER[finger]["chain"], ax, "1"))):
            prev = None
            continue
        res["defined"] += 1
        pred = A.compose(A.compose(K.fk(c, finger), K.inverse(K.fk(o, finger))), o[ax])
        for kind, guess in (("keep", pred), ("none", o[ax])):
            mm, deg = K.gap(guess, c[ax])
            res[kind]["mm"].append(mm)
            res[kind]["deg"].append(deg)
            res[kind]["match"] += mm <= MATCH_MM and deg <= MATCH_DEG
        cur = {"stage": st, "serial": d.get("serial"), "ms": d.get("ms"), "obs": c[ax], "pred": pred}
        if prev is not None and prev["stage"] == st:
            cont = "serial" if (isinstance(cur["serial"], int) and isinstance(prev["serial"], int)
                                and cur["serial"] - prev["serial"] == 1) else "gap"
            for w in ("obs", "pred"):
                mm, deg = K.gap(prev[w], cur[w])
                res["steps"][(w, cont)].append({"mm": mm, "deg": deg, "stage": st, "serials": (prev["serial"],
                                                cur["serial"]), "ms": (prev["ms"], cur["ms"])})
        prev = cur
    return res


def _max(steps, key):
    return max(steps, key=lambda x: x[key], default=None)


def report(out=print, runs=RD.RUNS, takes=RD.TAKES):
    out("Aux 29/30（02L）: 予測（相対保持・変化なし）と観測を分け、連続性（serial +1 / 欠けをまたぐ）と最大値の位置を"
        "分けて示す。観測 Aux 自体も未検証。一致 = 1 mm かつ 2° 以内（暫定値のまま）")
    out("take | R | 指 aux | 定義できたフレーム | 相対保持: 位置 mm 中央/p95, 回転° 中央/p95, 一致率 | 変化なし: 同じ |"
        " 観測の段差 最大（serial+1 / 欠けまたぎ） | 予測の段差 最大（serial+1 / 欠けまたぎ）")
    rows = []
    for hand, names in takes.items():
        for name in names:
            for rng in ("0", "1"):
                for finger in K.FINGERS:
                    r = analyse(runs, name, rng, finger)
                    if r is None:
                        out(f"  {name} | R{rng} | {finger}: 未評価（保持区間なし・読めない）")
                        continue
                    rows.append(r)
                    n = max(1, r["defined"])
                    k, z = r["keep"], r["none"]
                    cell = []
                    for w in ("obs", "pred"):
                        parts = []
                        for cont in ("serial", "gap"):
                            m1, m2 = _max(r["steps"][(w, cont)], "mm"), _max(r["steps"][(w, cont)], "deg")
                            if m1 is None:
                                parts.append(f"{cont} なし")
                                continue
                            parts.append(f"{cont} {m1['mm']:.1f} mm@st{m1['stage']} serial {m1['serials'][0]}->"
                                         f"{m1['serials'][1]} ms {m1['ms'][0]}->{m1['ms'][1]} / {m2['deg']:.1f}°"
                                         f"@st{m2['stage']} serial {m2['serials'][0]}->{m2['serials'][1]} ms"
                                         f" {m2['ms'][0]}->{m2['ms'][1]}（{len(r['steps'][(w, cont)])} 段）")
                        cell.append("; ".join(parts))
                    out(f"  {name} | R{rng} | {finger} {r['aux']} | {r['defined']}/{r['frames']} |"
                        f" {_q(k['mm'], .5):.1f}/{_q(k['mm'], .95):.1f} mm, {_q(k['deg'], .5):.1f}/{_q(k['deg'], .95):.1f}°,"
                        f" {100 * k['match'] / n:.0f}% | {_q(z['mm'], .5):.1f}/{_q(z['mm'], .95):.1f} mm,"
                        f" {_q(z['deg'], .5):.1f}/{_q(z['deg'], .95):.1f}°, {100 * z['match'] / n:.0f}% |"
                        f" 観測 {cell[0]} | 予測 {cell[1]}")
    return rows
