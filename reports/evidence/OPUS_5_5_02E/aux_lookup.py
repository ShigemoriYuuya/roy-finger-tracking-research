# PINKY_WIP 02E: pose-only Aux estimate by lookup (REVIEW_OPUS_5_5_02D 4.2, "姿勢・動きから Aux を推定する場合").
# aux_predict.py Part 3 showed that in most Range 1 frames the Aux offset to the FK is close to a function of the
# five bones of its finger, while a constant offset (method P there) is not. Here the offset is looked up:
#   Ncal  table = every valid frame of the hand's first record take in the same Range (another take, recorded
#         earlier). That take itself is not scored.
#   Npast table = the frames of the same take with a serial up to s only (built from data already seen).
# Prediction of Aux(s+1) = FK(s+1) * offset of the nearest table frame, nearest by the five finger bones of the
# frame at s+1 (sign-aligned quaternion distance; the chosen neighbour's largest bone angle is then measured).
# A neighbour more than 2 deg away is "rejected" (no similar pose known): no estimate is made for that pair.
# Aux(s+1) is never an input. Same pairs and segments as aux_predict.py Part 1. Exploration data only.
# Usage: python -B aux_lookup.py <pinky-lab dir>
import math
import sys
import numpy as np
import aux_common as C

A = C.setup(sys.argv[1])
NEAR_DEG = 2.0


def key(f, aux):
    v = []
    for i in range(C.CHAIN[aux], C.CHAIN[aux] + 5):
        q = A.unit(f[str(i)][3:])
        v.extend(q if q[0] >= 0 else [-x for x in q])
    return v


def table_of(fr, aux):
    ser = sorted(fr)
    return ser, np.array([key(fr[s]["raw"], aux) for s in ser]), [C.offset(fr[s]["raw"], aux) for s in ser]


def bone_gap(fa, fb, aux):
    return max(A.dist(fa[str(i)][3:], fb[str(i)][3:]) for i in range(C.CHAIN[aux], C.CHAIN[aux] + 5))


stats = {}


def run(group, hand, name, r, ax, cal_fr):
    _, fr = C.frames(name, f"driver{r}")
    ser = sorted(fr)
    for aux in ("29", "30"):
        own_ser, own_keys, own_off = table_of(fr, aux)
        index = {s: i for i, s in enumerate(own_ser)}
        tables = {"Npast": (own_ser, own_keys, own_off, fr)}
        if cal_fr is not None:
            tables["Ncal"] = (*table_of(cal_fr, aux), cal_fr)
        for s in ser:
            if s + 1 not in fr:
                continue
            fa, fb = fr[s]["raw"], fr[s + 1]["raw"]
            if A.dist(fa[aux][3:], fb[aux][3:]) > 90:
                seg = "jump"
            else:
                seg = "still" if abs(C.flex(fa, fb, aux, ax)) < 1 else "normal"
            q = np.array(key(fb, aux))
            fkb = C.chain(fb, aux)
            for m, (tser, tkeys, toff, tfr) in tables.items():
                if m == "Npast":
                    n = index[s] + 1  # frames with serial <= s
                    k = tkeys[:n]
                else:
                    k = tkeys
                st = stats.setdefault((group, hand, r, aux, seg, m), {"n": 0, "rej": 0, "e": []})
                st["n"] += 1
                d = np.minimum(((k - q) ** 2).sum(1), ((k + q) ** 2).sum(1))
                j = int(np.argmin(d))
                if bone_gap(tfr[tser[j]]["raw"], fb, aux) > NEAR_DEG:
                    st["rej"] += 1
                    continue
                p = A.compose(fkb, toff[j])
                st["e"].append((1000 * math.dist(p[:3], fb[aux][:3]), A.dist(p[3:], fb[aux][3:])))


for group, takes in (("old9", C.OLD), ("new1", C.NEW)):
    for hand, names in takes.items():
        for r in (0, 1):
            ax = C.axes(hand, r)
            _, cal = C.frames(C.OLD[hand][0], f"driver{r}")
            for name in names:
                run(group, hand, name, r, ax, None if name == C.OLD[hand][0] else cal)

print("group | hand | R | Aux | segment | method | pairs | rejected (no pose within 2 deg) | mm p95 | mm max | "
      "deg p95 | deg max | over 1mm/2deg among estimated")
for k in sorted(stats):
    g, h, r, aux, seg, m = k
    st = stats[k]
    e = st["e"]
    if e:
        mm, dg = [x[0] for x in e], [x[1] for x in e]
        over = sum(1 for a, b in e if a > 1 or b > 2)
        tail = (f"{C.pctl(mm, .95):.3f} | {max(mm):.3f} | {C.pctl(dg, .95):.2f} | {max(dg):.2f} | {over} "
                f"({100 * over / len(e):.1f}%)")
    else:
        tail = "- | - | - | - | -"
    print(f"{g} | {h} | R{r} | {aux} {C.NAME[aux]} | {seg} | {m} | {st['n']} | {st['rej']} "
          f"({100 * st['rej'] / st['n']:.1f}%) | {tail}")
