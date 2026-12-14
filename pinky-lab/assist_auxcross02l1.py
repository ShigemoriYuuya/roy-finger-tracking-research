"""PINKY_WIP 02L1 (REVIEW_OPUS_5_5_02L 4.2): Aux 29 / 30 against an independent target, a measured pose of ANOTHER
take. Offline, read-only on the stored record takes.

02L compared the closed holds with the open-hold Aux of the same take: its 'no change' column is the open Aux
kept until the closed pose (97.7 / 119.7 there), not the error of keeping the current Aux after a small
correction. Here the source of a correction and its target are separated:

  source  a frame of take A (hand, finger, Range); the correction to apply is decided from the target
  target  a frame of take B != A, same hand, finger and Range, everything wrist-based (the wrist's own pose is
          taken out on both sides)
  correction  each flexion joint of the source turned about its closing axis to the target's flexion angle
          (the swing part, sideways spread and twist, stays the source's), as assist_core.correct_finger does
  chosen  only pairs where the corrected chain matches the target WITHOUT looking at Aux, with tolerances fixed
          here before any pair was chosen: the uncorrected bones (first and tip) and every flexion joint's swing
          within CHAIN_DEG, the corrected fingertip within TIP_MM and TIP_DEG of the target's (wrist-based).
          One pair per source frame: the target frame with the smallest tip error.
  scored  only now the target's observed Aux is read (observation, itself unverified):
          keep      the source's Aux at the same time, unchanged (what 'Aux left as it is' does after a correction)
          relative  chain(corrected) x inv(chain(source)) x Aux(source)   (the current formula)
          a match is within 1 mm and 2 deg (provisional, unchanged; the relaxed 5 mm / 10 deg is not used).
The axes are the exploratory base axes (assist_calib.log_axis_data, the author's older logs). A zero correction
(every joint < ZERO_DEG) is reported apart; the non-zero ones by correction size, with the match count / valid
count (not a rounded percentage), the error quantiles, the step the relative formula makes against keeping the Aux
(the jump at the moment a correction is applied) and the missing data. No target means unevaluated.
"""
import math
import sys
from pathlib import Path

import numpy as np

import analyze as A
import assist_calib as C
import assist_core as K

HERE = Path(__file__).resolve().parent
RUNS = HERE / "runs"
TAKES = {"left": ("record_left_3_49798093", "record_left_3_50233093", "record_left_3_50292281"),
         "right": ("record_right_3_49936109", "record_right_3_50359859", "record_right_3_50414062")}
CHAIN_DEG, TIP_MM, TIP_DEG = 2., 2., 2.            # fixed before choosing pairs
MATCH_MM, MATCH_DEG = 1., 2.                       # provisional, unchanged
ZERO_DEG = 1.
BINS = [(-math.inf, -10.), (-10., -ZERO_DEG), (ZERO_DEG, 5.), (5., 10.), (10., 20.), (20., 40.), (40., math.inf)]


def chain(pose, finger):
    """Wrist-based fingertip: the chain bones only (fk without the wrist)."""
    bs = K.FINGER[finger]["chain"]
    t = pose[bs[0]]
    for b in bs[1:]:
        t = A.compose(t, pose[b])
    return tuple(t)


def frames(take, rng, finger, axis):
    """[(take, serial, ms, decomposition)] of one take; missing frames counted."""
    meta, rows, _, problem = A.load(RUNS / f"{take}.jsonl")
    if problem or not meta:
        return None, {"unreadable": 1}
    key = f"driver{rng}"
    f = K.FINGER[finger]
    bones = ("1", *f["chain"], f["aux"])
    out, miss = [], {"rows": 0, "not_finite": 0, "no_split": 0}
    for r in rows:
        d = r.get(key)
        if not d or d.get("applied") != 0:
            continue
        miss["rows"] += 1
        raw = d["raw"]
        if not all(K.finite_pose(raw.get(b)) for b in bones):
            miss["not_finite"] += 1
            continue
        th, sw = {}, {}
        for j in f["joints"]:
            s = K.split(axis["joints"][j]["o"], axis["joints"][j]["u"], raw[j][3:])
            if s is None:
                break
            th[j], sw[j] = s
        if len(th) != len(f["joints"]):
            miss["no_split"] += 1
            continue
        pose = {b: tuple(raw[b]) for b in bones}
        aux_w = A.compose(K.inverse(pose["1"]), pose[f["aux"]])
        out.append({"take": take, "serial": d.get("serial"), "ms": d.get("ms"), "pose": pose, "th": th, "sw": sw,
                    "tip": chain(pose, finger), "aux": aux_w})
    return out, miss


def _qmul(a, b):
    """Batch Hamilton product, (n, 4) x (n, 4) (either may be (4,))."""
    w1, x1, y1, z1 = np.moveaxis(np.broadcast_to(a, np.broadcast_shapes(np.shape(a), np.shape(b))), -1, 0)
    w2, x2, y2, z2 = np.moveaxis(np.broadcast_to(b, np.broadcast_shapes(np.shape(a), np.shape(b))), -1, 0)
    return np.stack([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2], axis=-1)


def _qrot(q, v):
    """Rotate vectors v (n, 3) by unit quaternions q (n, 4)."""
    p = np.concatenate([np.zeros(np.shape(v)[:-1] + (1,)), v], axis=-1)
    conj = q * np.array([1., -1., -1., -1.])
    return _qmul(_qmul(q, p), conj)[..., 1:]


def _compose(a, b):
    """Batch A.compose: (pos, quat) pairs."""
    return a[0] + _qrot(a[1], b[0]), _qmul(a[1], b[1])


def corrected_tips(src, tgts, finger, axis):
    """Wrist-based fingertip of the source corrected to each target's flexion angles, all targets at once (the same
    arithmetic as corrected() + chain(), vectorised)."""
    f = K.FINGER[finger]
    n = len(tgts)
    t = None
    for b in f["chain"]:
        pos = np.broadcast_to(np.array(src["pose"][b][:3], dtype=float), (n, 3))
        if b in f["joints"]:
            o, u = np.array(axis["joints"][b]["o"], dtype=float), np.array(axis["joints"][b]["u"], dtype=float)
            h = np.radians(np.array([x["th"][b] for x in tgts], dtype=float)) / 2
            tw = np.concatenate([np.cos(h)[:, None], np.sin(h)[:, None] * u], axis=1)
            q = _qmul(_qmul(o, np.array(src["sw"][b], dtype=float)), tw)
            q /= np.linalg.norm(q, axis=1, keepdims=True)
        else:
            q = np.broadcast_to(np.array(A.unit(src["pose"][b][3:]), dtype=float), (n, 4))
        t = (pos, q) if t is None else _compose(t, (pos, q))
    return t


def _arr(fs, get):
    a = np.array([A.unit(get(x)) for x in fs], dtype=float)
    return a


def corrected(src, tgt, finger, axis):
    pose = dict(src["pose"])
    for j in K.FINGER[finger]["joints"]:
        o, u = axis["joints"][j]["o"], axis["joints"][j]["u"]
        q = A.unit(A.mul(A.mul(o, src["sw"][j]), K.axis_angle(u, tgt["th"][j])))
        pose[j] = tuple(pose[j][:3]) + tuple(q)
    return pose


def study(hand, finger, rng, axis):
    f = K.FINGER[finger]
    data, miss = {}, {}
    for take in TAKES[hand]:
        fs, m = frames(take, rng, finger, axis)
        miss[take] = m
        if fs:
            data[take] = fs
    first, tipb = f["chain"][0], f["chain"][-1]
    cosd = math.cos(math.radians(CHAIN_DEG) / 2)
    pairs, no_target = [], 0
    for a, src_frames in data.items():
        tg = [x for b, fs in data.items() if b != a for x in fs]
        if not tg:
            no_target += len(src_frames)
            continue
        arrs = [_arr(tg, lambda x: x["pose"][first][3:]), _arr(tg, lambda x: x["pose"][tipb][3:])] + \
               [_arr(tg, lambda x, j=j: x["sw"][j]) for j in f["joints"]]
        tpos = np.array([x["tip"][:3] for x in tg], dtype=float)
        tq = _arr(tg, lambda x: x["tip"][3:])
        for s in src_frames:
            qs = [A.unit(s["pose"][first][3:]), A.unit(s["pose"][tipb][3:])] + [A.unit(s["sw"][j]) for j in f["joints"]]
            ok = np.ones(len(tg), dtype=bool)
            for arr, q in zip(arrs, qs):
                ok &= np.abs(arr @ np.array(q)) >= cosd
            idx = np.nonzero(ok)[0]
            best = None
            if len(idx):
                cand = [tg[i] for i in idx]
                pos, qq = corrected_tips(s, cand, finger, axis)
                mm = 1000 * np.linalg.norm(pos - tpos[idx], axis=1)
                dot = np.clip(np.abs(np.sum(qq * tq[idx], axis=1)), 0., 1.)
                deg = np.degrees(2 * np.arccos(dot))
                good = np.nonzero((mm <= TIP_MM) & (deg <= TIP_DEG))[0]
                if len(good):
                    k = good[np.argmin(mm[good])]
                    best = (cand[k], k)
            if best is None:
                no_target += 1
                continue
            t, _ = best
            cp = corrected(s, t, finger, axis)
            mm, deg = K.gap(chain(cp, finger), t["tip"])          # the chosen pair, re-scored scalar-wise
            ch_c, ch_s = chain(cp, finger), s["tip"]
            rel = A.compose(A.compose(ch_c, K.inverse(ch_s)), s["aux"])
            dth = {j: t["th"][j] - s["th"][j] for j in f["joints"]}
            pairs.append({"src": (s["take"], s["serial"], s["ms"]), "tgt": (t["take"], t["serial"], t["ms"]),
                          "tip_mm": mm, "tip_deg": deg, "dth": dth, "amount": sum(dth.values()) / len(dth),
                          "keep": K.gap(s["aux"], t["aux"]), "rel": K.gap(rel, t["aux"]), "step": K.gap(rel, s["aux"])})
    return {"pairs": pairs, "no_target": no_target, "missing": miss,
            "sources": sum(len(v) for v in data.values())}


def q(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(p * (len(v) - 1) + .5))] if v else None


def fmt(v, p):
    x = q(v, p)
    return "-" if x is None else f"{x:.1f}"


def report(out=print):
    axes = C.log_axis_data(RUNS)
    out("02L1 Aux の独立目標比較（別テイクの実測姿勢を目標に。補正の元と目標を分け、手首基準）")
    out(f"  事前に固定した選び方: 補正しない骨（先頭・指先）と各屈曲関節の横振れ ≤ {CHAIN_DEG}°、補正後の指先 ≤ {TIP_MM} mm・"
        f"{TIP_DEG}°（Aux は見ない）。採点: 目標の観測 Aux に対し {MATCH_MM} mm かつ {MATCH_DEG}° 以内を一致（暫定値のまま）")
    out("  keep = その時刻の Aux をそのまま、relative = 相対保持（現在の式）。軸は既存の探索用基準軸")
    for hand in TAKES:
        for finger in K.FINGERS:
            for rng in ("0", "1"):
                ax = axes.get((C.LOG_DEVICE, hand, finger, rng))
                head = f"\n## {hand} {K.FINGER[finger]['label']} R{rng}（Aux {K.FINGER[finger]['aux']}）"
                if ax is None:
                    out(head + ": 未評価（軸なし）")
                    continue
                r = study(hand, finger, rng, ax)
                ms = "; ".join(f"{t.split('_')[-1]} 行 {m.get('rows', 0)}・非有限 {m.get('not_finite', 0)}・分解不可 "
                               f"{m.get('no_split', 0)}" + ("・読めない" if m.get("unreadable") else "")
                               for t, m in r["missing"].items())
                out(head + f": 元フレーム {r['sources']}、目標が見つかった {len(r['pairs'])}、目標なし（未評価） {r['no_target']}")
                out(f"  欠け: {ms}")
                groups = [("補正ゼロ（全関節 < 1°）", [p for p in r["pairs"] if max(abs(v) for v in p["dth"].values()) < ZERO_DEG])]
                nz = [p for p in r["pairs"] if max(abs(v) for v in p["dth"].values()) >= ZERO_DEG]
                for lo, hi in BINS:
                    groups.append((f"補正量 {lo:+.0f}～{hi:+.0f}°", [p for p in nz if lo <= p["amount"] < hi]))
                for name, ps in groups:
                    if not ps:
                        out(f"  {name}: 組なし（未評価）")
                        continue
                    n = len(ps)
                    mk = sum(1 for p in ps if p["keep"][0] <= MATCH_MM and p["keep"][1] <= MATCH_DEG)
                    mr = sum(1 for p in ps if p["rel"][0] <= MATCH_MM and p["rel"][1] <= MATCH_DEG)
                    out(f"  {name}: 組 {n}  keep 一致 {mk}/{n}（mm 中央/p95 {fmt([p['keep'][0] for p in ps], .5)}/"
                        f"{fmt([p['keep'][0] for p in ps], .95)}、° {fmt([p['keep'][1] for p in ps], .5)}/"
                        f"{fmt([p['keep'][1] for p in ps], .95)}）  relative 一致 {mr}/{n}（mm "
                        f"{fmt([p['rel'][0] for p in ps], .5)}/{fmt([p['rel'][0] for p in ps], .95)}、° "
                        f"{fmt([p['rel'][1] for p in ps], .5)}/{fmt([p['rel'][1] for p in ps], .95)}）  "
                        f"適用時の段差（relative − keep）mm 中央/最大 {fmt([p['step'][0] for p in ps], .5)}/"
                        f"{fmt([p['step'][0] for p in ps], 1.)}、° {fmt([p['step'][1] for p in ps], .5)}/"
                        f"{fmt([p['step'][1] for p in ps], 1.)}  指先の一致 mm 中央 {fmt([p['tip_mm'] for p in ps], .5)}")
    return 0


if __name__ == "__main__":
    sys.exit(report())
