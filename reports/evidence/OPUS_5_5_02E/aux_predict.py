# PINKY_WIP 02E: can the Aux a correction must send be estimated without future data? (REVIEW_OPUS_5_5_02D 4.2)
# Exploration data only (the old 9 takes and the 02D take, both already examined); nothing here is an
# independent check, and a good time-series reconstruction does not prove the Aux after a correction is right.
#
# Proxy: a small real change. For consecutive serials s -> s+1 the measured bones at s+1 play the "corrected"
# pose. Each method predicts Aux(s+1) from the bones at s+1 and from data at s or earlier only. Aux(s+1) itself
# and anything later are never inputs; they are used only to score the prediction.
#   H  hold:            Aux(s) unchanged (the "same pose stays" baseline)
#   R  relative keep:   FK(s+1) * inv(FK(s)) * Aux(s)   (the uncorrected Aux carried with the chain)
#   M  relative keep with a twist: as R, plus a turn about the offset's local z of k * flexion(s -> s+1) when the
#                       last moving pair before s (classified from Aux(s-1..s) and earlier) was S. k is the median
#                       of this take's earlier S pairs (needs 5), else the sign of the hand times 0.8. Past-only.
#   P  pose only:       FK(s+1) * a fixed offset: the median offset of the first hold (A) of the hand's first record
#                       take in the same Range. That take itself is not scored for P.
# FK = wrist (1) * the five bones of the Aux's finger. Segments per pair: jump (raw Aux step > 90 deg), still
# (|summed flexion of the finger| < 1 deg), normal (the rest). Pairs whose next serial was never logged cannot
# be scored and are counted as "not evaluable". "Over" = over 1 mm or 2 deg, the existing Aux limit.
# Part 2 (large change): from the middle frame of one hold to the middle frame of the next (A->B, B->A ...).
# Part 3 (is the R1 Aux a function of the pose?): frames whose five finger bones are all within 1 deg of each
# other, compared by their Aux offset to the FK.
# Usage: python -B aux_predict.py <pinky-lab dir>
import math
import sys
from statistics import median
import aux_common as C

A = C.setup(sys.argv[1])
LIM_MM, LIM_DEG = 1.0, 2.0


def err(pred, real):
    return 1000 * math.dist(pred[:3], real[:3]), A.dist(pred[3:], real[3:])


def rot_z(deg):
    h = math.radians(deg) / 2
    return (math.cos(h), 0., 0., math.sin(h))


def twist_offset(off, deg):
    return tuple(off[:3]) + A.unit(A.mul(A.unit(off[3:]), rot_z(deg)))


def median_pose(poses):
    return tuple(median(p[i] for p in poses) for i in range(3)) + A.center([p[3:] for p in poses])


def calib(hand, r, aux):
    key = f"driver{r}"
    _, rec, _, _ = A.load(C.LAB / "runs" / f"{C.OLD[hand][0]}.jsonl")
    h = A.holds(rec, key)[0]
    return median_pose([C.offset(x[key]["raw"], aux) for x in h])


def classify_pair(fa, fb, aux, ax):
    if A.dist(fa[aux][3:], fb[aux][3:]) > 90:
        return "jump", None, None
    fl = C.flex(fa, fb, aux, ax)
    if abs(fl) < 1:
        return "still", fl, None
    k = C.turn(C.offset(fa, aux)[3:], C.offset(fb, aux)[3:], C.Z) / fl
    return ("F" if abs(k) < .2 else "S" if .5 <= abs(k) <= 1.2 else "other"), fl, k


stats = {}   # (group, hand, r, aux, segment, method) -> list of (mm, deg)
noteval = {}  # (group, hand, r) -> pairs not evaluable


def add(key, e):
    stats.setdefault(key, []).append(e)


def small(group, hand, name, r, ax, cal):
    _, fr = C.frames(name, f"driver{r}")
    serials = sorted(fr)
    noteval[(group, hand, r)] = noteval.get((group, hand, r), 0) + sum(1 for s in serials[:-1] if s + 1 not in fr)
    prior = .8 if hand == "left" else -.8
    for aux in ("29", "30"):
        mode, ks = None, []  # last moving class and S ks, both known at s (from pairs ending at s or earlier)
        for s in serials:
            if s + 1 not in fr:
                mode = None  # the class of an unseen pair is unknown; start again
                continue
            fa, fb = fr[s]["raw"], fr[s + 1]["raw"]
            seg, fl, k = classify_pair(fa, fb, aux, ax)
            segment = "jump" if seg == "jump" else "still" if seg == "still" else "normal"
            real = fb[aux]
            fkb = C.chain(fb, aux)
            off = C.offset(fa, aux)
            preds = {"H": tuple(fa[aux]), "R": A.compose(fkb, off)}
            flex_now = fl if fl is not None else C.flex(fa, fb, aux, ax)
            if mode == "S":
                kk = median(ks[-20:]) if len(ks) >= 5 else prior
                preds["M"] = A.compose(fkb, twist_offset(off, kk * flex_now))
            else:
                preds["M"] = preds["R"]
            if cal is not None:
                preds["P"] = A.compose(fkb, cal[aux])
            for m, p in preds.items():
                add((group, hand, r, aux, segment, m), err(p, real))
            # Only now, after scoring, the pair s -> s+1 becomes past for the next prediction.
            if seg in ("F", "S"):
                mode = seg
                if seg == "S":
                    ks.append(k)
            elif seg == "jump":
                mode = None


def large(group, hand, name, r, cal):
    key = f"driver{r}"
    _, rows, _, _ = A.load(C.LAB / "runs" / f"{name}.jsonl")
    mids = []
    for w in A.holds(rows, key):
        mids.append(w[len(w) // 2][key]["raw"] if w else None)
    out = []
    for i in range(6):
        a, b = mids[i], mids[i + 1]
        if a is None or b is None:
            continue
        for aux in ("29", "30"):
            fkb = C.chain(b, aux)
            preds = {"H": tuple(a[aux]), "R": A.compose(fkb, C.offset(a, aux))}
            if cal is not None:
                preds["P"] = A.compose(fkb, cal[aux])
            for m, p in preds.items():
                add((group, hand, r, aux, "hold->hold", m), err(p, b[aux]))
            out.append((i, aux, {m: err(p, b[aux]) for m, p in preds.items()}))
    return out


def same_pose(group, hand, name, r):
    """R1 hysteresis: frames with all five finger bones within 1 deg, compared by Aux offset rotation."""
    _, fr = C.frames(name, f"driver{r}")
    res = {}
    for aux in ("29", "30"):
        bones = [str(i) for i in range(C.CHAIN[aux], C.CHAIN[aux] + 5)]
        items = [(s, [fr[s]["raw"][b][3:] for b in bones], C.offset(fr[s]["raw"], aux)[3:]) for s in sorted(fr)[::3]]
        worst, n, over2, over90 = 0., 0, 0, 0
        for i in range(len(items)):
            si, qi, oi = items[i]
            for j in range(i + 1, len(items)):
                sj, qj, oj = items[j]
                if all(A.dist(x, y) <= 1 for x, y in zip(qi, qj)):
                    d = A.dist(oi, oj)
                    n += 1
                    over2 += d > 2
                    over90 += d > 90
                    worst = max(worst, d)
        res[aux] = (len(items), n, over2, over90, worst)
    return res


def table(title, segs, methods):
    print(f"\n{title}")
    print("group | hand | R | Aux | segment | method | n | mm p95 | mm max | deg p95 | deg max | over 1mm/2deg")
    for key in sorted(stats):
        group, hand, r, aux, seg, m = key
        if seg not in segs or m not in methods:
            continue
        v = stats[key]
        mm, dg = [e[0] for e in v], [e[1] for e in v]
        over = sum(1 for a, b in v if a > LIM_MM or b > LIM_DEG)
        print(f"{group} | {hand} | R{r} | {aux} {C.NAME[aux]} | {seg} | {m} | {len(v)} | {C.pctl(mm, .95):.3f} | "
              f"{max(mm):.3f} | {C.pctl(dg, .95):.2f} | {max(dg):.2f} | {over} ({100 * over / len(v):.1f}%)")


groups = (("old9", C.OLD), ("new1", C.NEW))
detail = []
hyst = []
for group, takes in groups:
    for hand, names in takes.items():
        for r in (0, 1):
            ax = C.axes(hand, r)
            cal = {aux: calib(hand, r, aux) for aux in ("29", "30")}
            for name in names:
                use = None if name == C.OLD[hand][0] else cal
                small(group, hand, name, r, ax, use)
                for i, aux, e in large(group, hand, name, r, use):
                    detail.append((group, name, r, i, aux, e))
                if r == 1:
                    hyst.append((group, name, same_pose(group, hand, name, r)))

print("Part 1: consecutive serials (pairs not evaluable because the next serial was never logged: "
      + ", ".join(f"{g} {h} R{r} {n}" for (g, h, r), n in sorted(noteval.items())) + ")")
table("Part 1a: normal pairs", ("normal",), ("H", "R", "M", "P"))
table("Part 1b: still pairs", ("still",), ("H", "R", "M", "P"))
table("Part 1c: jump pairs", ("jump",), ("H", "R", "M", "P"))
table("Part 2: hold -> next hold (middle frames; a large real change)", ("hold->hold",), ("H", "R", "P"))
print("\nPart 2 detail, relative keep R (mm / deg) per take, Range and hold step (0 = hold 0 -> hold 1)")
for group, name, r, i, aux, e in detail:
    if "R" in e:
        print(f"  {group} {name} R{r} {i}->{i + 1} Aux{aux}: R {e['R'][0]:.3f} mm / {e['R'][1]:.2f} deg; "
              f"H {e['H'][0]:.3f} / {e['H'][1]:.2f}" + (f"; P {e['P'][0]:.3f} / {e['P'][1]:.2f}" if "P" in e else ""))
print("\nPart 3: Range 1, every 3rd valid frame; pairs of frames whose five finger bones are all within 1 deg")
for group, name, res in hyst:
    for aux, (frames_n, n, o2, o90, worst) in res.items():
        print(f"  {group} {name} R1 Aux{aux}: frames {frames_n}, same-pose pairs {n}, Aux offset differs > 2 deg "
              f"in {o2}, > 90 deg in {o90}, largest {worst:.1f} deg")
