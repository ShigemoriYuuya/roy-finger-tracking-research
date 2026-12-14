"""PINKY_WIP 02L1 (REVIEW_OPUS_5_5_02L 3): can a shallow grip that the candidate turns into a grip be told apart,
per finger and from past values only, from the dip just before a sway valley that it should keep? Study on the
existing synthetic waveforms only: no new filter, latch, threshold or setting is made or tuned here.

  python -B assist_shallow02l1.py [jobs]

Signal: s(t) = mean over the finger's joints of theta_j / C_j (the input in calibrated range; the same for every
setting). Features at a sample, from this finger's own past only (no future value, no other finger, no truth):
  reach  = max s over the last 2000 ms;  drop = reach - s(t);  since = ms since that maximum;
  slope  = s(t) - s(t - 66 ms).
The truth phases are used ONLY to put a sample into a class:
  V   sway hold: the grip window of a sway case (wanted: the candidate keeps the grip where OFF loses it)
  S   shallow grip: the grip window of a deliberate shallow trial (unwanted)
  Rl  release passing the shallow levels: from the release to the end of the opening + 150 ms (unwanted)
  Lo  a loosened hold: from the start of the loosening to the release (unwanted)
  Ir  a finger released on its own while the other still holds (unwanted)
Decision samples are those where the candidate (B2 D50 L75 or B2 D25 L90) is at or above GRIP while OFF is below
it: only there does a rule have anything to decide.

Fixed before the run: a rule 'keep iff reach >= r and since <= d (and drop <= k)' is searched on a grid; the two
are distinguishable only if some rule keeps >= 90 % of the V decision samples while keeping none of S, Rl, Lo, Ir
(trial level: no unwanted trial with a kept decision sample). Otherwise the result is recorded as unresolved.
"""
import pickle
import sys
from pathlib import Path

import numpy as np
from concurrent.futures import ProcessPoolExecutor

import assist_calib as C
import assist_core as K
import assist_eval as E
import assist_release as RL
import assist_scenarios as S
import assist_score as R

SEEDS = RL.SEEDS
CANDS = {("B2", "D50 L75", 50, 75), ("B2", "D25 L90", 25, 90)}
PAST_MS, SLOPE_MS = 2000., 66.
SWAY = ["揺れ（指ごとの位相、振幅が連続的に立ち上がる）", "開き基準のずれ（+6°）と揺れ（指ごとの位相）", "握り終端付近で揺れる",
        "開き基準のずれ（+6°）と握りの揺れ"]
SHALLOW = S.SHALLOW_SHIFT_55 + [c for c in S.SHIFT_SMALL_02K if "浅握り" in c] + \
    ["片指だけ開き基準のずれ（小指 +6°）と意図的な浅握り（目標の 75%）"]
RELEASE = ["両指不足", "開き基準のずれ（+6°）"] + SWAY[:2]
LOOSEN = ["保持の途中で緩む（戻らない）", "握り切りから少しずつ緩める（100→90→80→70%）"]
ALONE = ["別々に離す（小指が 400 ms 遅れる）", "そろえて握り小指だけ毎回 400 ms 遅く離す"]
CASES = list(dict.fromkeys(SWAY + SHALLOW + RELEASE + LOOSEN + ALONE))
CLASSES = ("V", "S", "Rl", "Lo", "Ir")
LABEL = {"V": "揺れ保持（残したい）", "S": "浅握り", "Rl": "浅い段階を通る開放", "Lo": "緩めた保持", "Ir": "片指だけの開放"}


def windows(case, phases, down):
    """[(class, t0, t1, trial)] for one finger."""
    out = []
    for i, p in enumerate(phases):
        g0, g1 = p["grip"]
        if case in SWAY and p["intent"] == "grip":
            out.append(("V", g0, g1, i))
        if case in SHALLOW and p["intent"] == "shallow":
            out.append(("S", g0, g1, i))
        if case in RELEASE + SWAY[:2] and p["intent"] == "grip":
            out.append(("Rl", p["release"], p["release"] + down + 150, i))
        if case in LOOSEN:
            if p.get("steps"):
                out.append(("Lo", p["steps"][1][1] - 200, g1, i))
            else:
                out.append(("Lo", g0 + .5 * (g1 - g0), g1, i))
        if case in ALONE and p["intent"] == "grip":
            out.append(("Ir", p["release"], p["release"] + down + 150, i))
    return out


def run(arg):
    case, seed = arg
    calib_sims, ev_builder = S.evaluation(case)
    profs, _ = E.calibrate_for(calib_sims, seed)
    ev = ev_builder(0.)
    st = C.SyntheticStream({k: v[0] for k, v in ev.items()}, seed=seed + 100, period=11, start=0.)
    total = max((p[-1]["next_open"][1] for _, p in ev.values() if p), default=8000) + 200
    frames = [f for f in st.frames_until(total) if f.rng == "1"]
    tg = C.syn_targets()
    T = {(h, f): C.SYN[h][f]["T"] for h in K.HANDS for f in K.FINGERS}
    out = []
    for hand in K.HANDS:
        for finger in K.FINGERS:
            key = (hand, finger, "1")
            phases = ev[(hand, finger)][1]
            if not phases or profs.get(key) is None:
                continue
            prof = profs[key]
            down = 250.
            wins = windows(case, phases, down)
            if not wins:
                continue
            sig = []
            for fr in frames:
                if fr.hand != hand:
                    continue
                th = []
                for j in K.FINGER[finger]["joints"]:
                    r = K.split(prof["o"][j], prof["u"][j], fr.sent[j][3:])
                    th.append(None if r is None else r[0] / prof["C"][j])
                s = None if None in th else sum(th) / len(th)
                cur = {}
                for form, label, D, L in [RL.RAW + (0, 0)] + sorted(CANDS):
                    ctl = dict(K.DEFAULT_CONTROL, deadZone=D, level=L)
                    rr = K.correct_finger(fr.sent, finger, ctl, prof, tg.get(key), formula=form, aux=False)
                    sent_j = {j: tuple(fr.sent[j][3:]) for j in K.FINGER[finger]["joints"]}
                    th_out = RL.truth_angles(rr["joints"], hand, finger) if rr["status"] == "ok" else \
                        RL.truth_angles(sent_j, hand, finger)
                    cur[label] = None if th_out is None else K.curl(th_out, T[(hand, finger)])
                sig.append((fr.t, s, cur))
            for i, (t, s, cur) in enumerate(sig):
                if s is None or cur["無補正"] is None:
                    continue
                cls = [w for w in wins if w[1] <= t < w[2]]
                if not cls:
                    continue
                past = [(tt, ss) for tt, ss, _ in sig[max(0, i - 400):i + 1] if ss is not None and tt >= t - PAST_MS]
                tp, reach = max(past, key=lambda x: x[1])
                back = [ss for tt, ss, _ in sig[max(0, i - 20):i] if ss is not None and tt <= t - SLOPE_MS]
                feat = {"reach": reach, "drop": reach - s, "since": t - tp, "slope": s - back[-1] if back else 0.,
                        "s": s}
                for label in sorted(c[1] for c in CANDS):
                    if cur[label] is None:
                        continue
                    if cur[label] >= R.GRIP and cur["無補正"] < R.GRIP:
                        for c, _, _, trial in cls:
                            out.append({"cls": c, "cand": label, "case": case, "seed": seed, "hand": hand,
                                        "finger": finger, "trial": trial, "t": t, **feat})
    return out


def q(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(p * (len(v) - 1) + .5))] if v else None


def search(rows):
    """Best rules: keep iff reach >= r and since <= d and drop <= k."""
    rs = [x / 100 for x in range(50, 141, 2)]
    ds = [50, 100, 150, 200, 300, 400, 600, 800, 1000, 1500, 2000]
    ks = [.05, .1, .15, .2, .3, .4, .6, 1.]
    v = [x for x in rows if x["cls"] == "V"]
    bad = [x for x in rows if x["cls"] != "V"]
    vt = {(x["case"], x["seed"], x["hand"], x["finger"], x["trial"]) for x in v}
    best_clean, best_bal = None, None
    for r in rs:
        for d in ds:
            for k in ks:
                keep = lambda x: x["reach"] >= r and x["since"] <= d and x["drop"] <= k
                tv = sum(1 for x in v if keep(x))
                fb = {c: sum(1 for x in bad if x["cls"] == c and keep(x)) for c in CLASSES[1:]}
                ft = {c: len({(x["case"], x["seed"], x["hand"], x["finger"], x["trial"]) for x in bad
                              if x["cls"] == c and keep(x)}) for c in CLASSES[1:]}
                rec = {"r": r, "d": d, "k": k, "v": tv, "vn": len(v), "bad": fb, "bad_trials": ft,
                       "v_trials": len({(x["case"], x["seed"], x["hand"], x["finger"], x["trial"]) for x in v
                                        if keep(x)}), "vt": len(vt)}
                if sum(fb.values()) == 0 and (best_clean is None or tv > best_clean["v"]):
                    best_clean = rec
                nb = {c: sum(1 for x in bad if x["cls"] == c) for c in CLASSES[1:]}
                fpr = max((fb[c] / nb[c]) for c in nb if nb[c]) if any(nb.values()) else 0.
                score = (tv / len(v) if v else 0.) - fpr
                if best_bal is None or score > best_bal[0]:
                    best_bal = (score, rec, fpr)
    return best_clean, best_bal


def search_np(rows):
    """search() vectorised (same grid, same order, same tie rule: the first rule reaching the best value wins)."""
    rs = [x / 100 for x in range(50, 141, 2)]
    ds = [50, 100, 150, 200, 300, 400, 600, 800, 1000, 1500, 2000]
    ks = [.05, .1, .15, .2, .3, .4, .6, 1.]
    reach = np.array([x["reach"] for x in rows])
    since = np.array([x["since"] for x in rows])
    drop = np.array([x["drop"] for x in rows])
    cls = np.array([x["cls"] for x in rows])
    tkey = [(x["case"], x["seed"], x["hand"], x["finger"], x["trial"]) for x in rows]
    uniq = {k: i for i, k in enumerate(dict.fromkeys(tkey))}
    tid = np.array([uniq[k] for k in tkey])
    isv = cls == "V"
    vn = int(isv.sum())
    vt = len(set(tid[isv].tolist()))
    nb = {c: int((cls == c).sum()) for c in CLASSES[1:]}
    best_clean, best_bal = None, None
    for r in rs:
        m1 = reach >= r
        for d in ds:
            m2 = m1 & (since <= d)
            for k in ks:
                keep = m2 & (drop <= k)
                tv = int((keep & isv).sum())
                fb = {c: int((keep & (cls == c)).sum()) for c in CLASSES[1:]}
                ft = {c: len(set(tid[keep & (cls == c)].tolist())) for c in CLASSES[1:]}
                rec = {"r": r, "d": d, "k": k, "v": tv, "vn": vn, "bad": fb, "bad_trials": ft,
                       "v_trials": len(set(tid[keep & isv].tolist())), "vt": vt}
                if sum(fb.values()) == 0 and (best_clean is None or tv > best_clean["v"]):
                    best_clean = rec
                fpr = max((fb[c] / nb[c]) for c in nb if nb[c]) if any(nb.values()) else 0.
                score = (tv / vn if vn else 0.) - fpr
                if best_bal is None or score > best_bal[0]:
                    best_bal = (score, rec, fpr)
    return best_clean, best_bal


def report(rows, out=print):
    out("02L1 浅握りと揺れの谷の直前の区別（合成波形のみ・過去の値だけ・指ごと・真値は分類にだけ使用）")
    out(f"  条件 {len(CASES)} × seed {len(SEEDS)}、候補 B2 D50 L75 / B2 D25 L90。判断サンプル = 候補が GRIP 以上で OFF が GRIP 未満")
    out("  特徴: reach（過去 2000 ms の最大）・drop（reach − 現在）・since（最大からの ms）・slope（66 ms 前との差）")
    for cand in sorted(c[1] for c in CANDS):
        rs = [x for x in rows if x["cand"] == cand]
        out(f"\n## {cand}")
        for c in CLASSES:
            xs = [x for x in rs if x["cls"] == c]
            trials = {(x["case"], x["seed"], x["hand"], x["finger"], x["trial"]) for x in xs}
            if not xs:
                out(f"  {c} {LABEL[c]}: 判断サンプルなし")
                continue
            out(f"  {c} {LABEL[c]}: サンプル {len(xs)}・試行 {len(trials)}  " + "  ".join(
                f"{k} p5/中央/p95 {q([x[k] for x in xs], .05):.2f}/{q([x[k] for x in xs], .5):.2f}/{q([x[k] for x in xs], .95):.2f}"
                for k in ("s", "reach", "drop", "since", "slope")))
        clean, bal = search_np(rs)
        if clean is None:
            out("  不要な保持を 1 つも残さない規則: なし")
        else:
            out(f"  不要な保持を 1 つも残さない規則のうち V を最も残すもの: reach ≥ {clean['r']:.2f}・since ≤ {clean['d']} ms・"
                f"drop ≤ {clean['k']:.2f} → V {clean['v']}/{clean['vn']} サンプル（試行 {clean['v_trials']}/{clean['vt']}）")
        sc, rec, fpr = bal
        out(f"  V の保持率 − 最悪の不要保持率 が最大の規則: reach ≥ {rec['r']:.2f}・since ≤ {rec['d']} ms・drop ≤ {rec['k']:.2f}"
            f" → V {rec['v']}/{rec['vn']}、不要 " + "、".join(f"{c} {rec['bad'][c]}（試行 {rec['bad_trials'][c]}）"
                                                         for c in CLASSES[1:]) + f"、最悪率 {fpr:.2f}")
        ok = clean is not None and clean["vn"] and clean["v"] >= .9 * clean["vn"]
        out("  判定: " + ("区別できる（事前の基準: 不要な保持 0 で V の 90 % 以上）" if ok else
                         "区別できない → 未解決として記録（常時の新しいフィルター・ラッチ・閾値変更は作らない）"))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    jobs = int(argv[0]) if argv else 6
    cache = Path(argv[1]) if len(argv) > 1 else None      # rows of a finished run are reused, not recomputed
    if cache and cache.is_file():
        rows = pickle.loads(cache.read_bytes())
    else:
        args = [(c, s) for c in CASES for s in SEEDS]
        rows = []
        with ProcessPoolExecutor(jobs) as ex:
            for r in ex.map(run, args):
                rows += r
        if cache:
            cache.write_bytes(pickle.dumps(rows))
    report(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
