# PINKY_WIP 02D: do the two behaviours seen around the left 57238906 ring cases separate jumps from non-jumps in
# other takes? (REVIEW_OPUS_5_5_02C 2, next analysis; diagnostic only, no rule is adopted.)
# Behaviours seen in aux_ring_timeline.txt, per consecutive serial pair while the Aux's own finger moves:
#   F  the Aux offset to the FK chain keeps its twist about local z (the Aux turns with the finger, as in R0);
#   S  the offset twist changes with the finger (about 0.7-1.05 deg per deg of 17-19 or 22-24 flexion summed;
#      positive on the left hand, negative on the right, which is mirrored).
# Per pair with |sum of flexion change| >= MOVE deg (signed projection on the open->close axes of the same hand's
# first record take, cycle 1): k = offset twist change / flexion change. F if |k| < .2, S if .5 <= |k| <= 1.2,
# otherwise other. These bands only sort pairs for this diagnosis; they are not pass/fail limits. Jumps (> 90 deg raw Aux step) are counted separately and never classified.
# For every jump: the class of the nearest moving pair before and after it (within NEAR ms). For non-jump
# stretches: how often the class changes F<->S between consecutive moving pairs without a jump in between.
# Usage: python -B aux_mode.py <pinky-lab dir>
import math, sys
from pathlib import Path
from statistics import median

LAB = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(LAB))
import analyze as A  # noqa: E402

TAKES = {
    "left": ["record_left_3_50233093", "record_left_3_50292281",
             "pinky_left_3_57238906", "pinky_left_3_57579156", "pinky_left_3_57650046"],
    "right": ["record_right_3_50359859", "record_right_3_50414062",
              "pinky_right_3_57336812", "pinky_right_3_57511125"],
}
FINGER = {"29": ("17", "18", "19"), "30": ("22", "23", "24")}
CHAIN = {"29": 16, "30": 21}
MOVE, NEAR = 1.0, 200


def inverse(p):
    q = A.inv(A.unit(p[3:]))
    v = A.mul(A.mul(q, (0, *[-c for c in p[:3]])), A.inv(q))
    return tuple(v[1:]) + q


def offset(f, aux):
    t = f["1"]
    for i in range(CHAIN[aux], CHAIN[aux] + 5):
        t = A.compose(t, f[str(i)])
    return A.compose(inverse(t), f[aux])[3:]


def turn(ref, q, u):
    d = A.mul(A.inv(A.unit(ref)), A.unit(q))
    dot = sum(x * y for x, y in zip(u, d[1:]))
    return math.degrees(2 * math.atan2(dot if d[0] >= 0 else -dot, abs(d[0])))


Z = (0., 0., 1.)
grand = {}
for hand, names in TAKES.items():
    for r in (0, 1):
        key = f"driver{r}"
        meta, rec, _, _ = A.load(LAB / "runs" / f"{names[0]}.jsonl")
        h = [[x[key]["raw"] for x in w] for w in A.holds(rec, key)]
        axes = {}
        for j in FINGER["29"] + FINGER["30"]:
            a, b = A.center([f[j][3:] for f in h[0]]), A.center([f[j][3:] for f in h[1]])
            q = A.mul(A.inv(a), b)
            n = math.hypot(*q[1:])
            axes[j] = [(1 if q[0] >= 0 else -1) * v / n for v in q[1:]]
        for name in names:
            meta, rows, _, _ = A.load(LAB / "runs" / f"{name}.jsonl")
            fr = {}
            for x in rows:
                d = x.get(key)
                if d and "serial" in d and d["serial"] not in fr and A.whole(d["raw"]):
                    fr[d["serial"]] = d
            for aux in ("29", "30"):
                seq = []  # (ms, class) for moving pairs and jumps, in serial order
                counts = {"F": 0, "S": 0, "other": 0, "jump": 0, "still": 0}
                ks = []
                for s in sorted(fr):
                    if s + 1 not in fr:
                        continue
                    fa, fb = fr[s]["raw"], fr[s + 1]["raw"]
                    if A.dist(fa[aux][3:], fb[aux][3:]) > 90:
                        counts["jump"] += 1
                        seq.append((fr[s]["ms"], "jump", s))
                        continue
                    flex = sum(turn(fa[j][3:], fb[j][3:], axes[j]) for j in FINGER[aux])
                    if abs(flex) < MOVE:
                        counts["still"] += 1
                        continue
                    k = turn(offset(fa, aux), offset(fb, aux), Z) / flex
                    c = "F" if abs(k) < .2 else "S" if .5 <= abs(k) <= 1.2 else "other"
                    if c == "other":
                        ks.append(k)
                    counts[c] += 1
                    seq.append((fr[s]["ms"], c, s))
                # Jumps: class of the nearest moving pair before and after.
                around = {}
                for i, (ms, c, _) in enumerate(seq):
                    if c != "jump":
                        continue
                    before = next((cc for m, cc, _ in reversed(seq[:i]) if cc != "jump" and ms - m <= NEAR), "none")
                    after = next((cc for m, cc, _ in seq[i + 1:] if cc != "jump" and m - ms <= NEAR), "none")
                    around[f"{before}->{after}"] = around.get(f"{before}->{after}", 0) + 1
                # Class changes between consecutive moving pairs (both F or S) with no jump in between.
                # A change across serials the probe never logged may hide a jump: counted apart ("over a gap").
                silent, gap = 0, 0
                last = None
                for ms, c, s in seq:
                    if c == "jump":
                        last = None
                        continue
                    if c in ("F", "S"):
                        if last and last[0] != c:
                            if any(m not in fr for m in range(last[1] + 1, s + 1)):
                                gap += 1
                            else:
                                silent += 1
                        last = (c, s)
                moving = counts["F"] + counts["S"] + counts["other"]
                print(f"{name} R{r} Aux{aux}: moving pairs {moving} (F {counts['F']}, S {counts['S']}, other "
                      f"{counts['other']}), still {counts['still']}, jumps {counts['jump']}; around jumps "
                      f"{dict(sorted(around.items()))}; F<->S changes without a jump {silent} (+{gap} over a gap)"
                      + (f"; other k median {median(ks):+.2f} (quartiles {sorted(ks)[len(ks)//4]:+.2f}.."
                         f"{sorted(ks)[3*len(ks)//4]:+.2f})" if len(ks) >= 4 else ""))
                g = grand.setdefault((r, aux), {"F": 0, "S": 0, "other": 0, "jump": 0, "silent": 0, "gap": 0,
                                                "around": {}})
                for k2 in ("F", "S", "other", "jump"):
                    g[k2] += counts[k2]
                g["silent"] += silent
                g["gap"] += gap
                for k2, v in around.items():
                    g["around"][k2] = g["around"].get(k2, 0) + v
print("\ntotals over all takes")
for (r, aux), g in sorted(grand.items()):
    print(f"  R{r} Aux{aux}: F {g['F']}, S {g['S']}, other {g['other']}, jumps {g['jump']} "
          f"(before->after {dict(sorted(g['around'].items()))}); F<->S changes without a jump {g['silent']} "
          f"(+{g['gap']} over a gap of unlogged serials)")
