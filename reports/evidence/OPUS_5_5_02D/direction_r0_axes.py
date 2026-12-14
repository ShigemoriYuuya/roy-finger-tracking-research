# PINKY_WIP 02D: direction of the pinky A/B difference in the bones themselves (REVIEW_OPUS_5_5_02C 1.1).
# The hand-level Animation curl (analyze.py direction check) cannot show the direction of the Range's own bones.
# Reference axes: for each joint 22-24, the open->close axis of each of the two cycles (holds 0->1 and 2->3) of
# the given record takes (driver raw, 1.5-3.75 s representative rotation of each hold). Then, for each pinky
# pair (A, B, C), the shortest rotation from the reference pose to B is projected, signed, on every axis.
# Positive = flexion (the closing direction of the record takes). Report only; no verdict is changed.
# Usage: python -B direction_r0_axes.py <pinky-lab dir> <range 0|1> <record take> [<record take>] -- <pinky take>...
import math, sys
from pathlib import Path

LAB = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(LAB))
import analyze as A  # noqa: E402

R = int(sys.argv[2])
split = sys.argv.index("--")
RECORDS, PINKIES = sys.argv[3:split], sys.argv[split + 1:]
KEY = f"driver{R}"
JOINTS = ("22", "23", "24")


def rows_of(name):
    meta, rows, end, problem = A.load(LAB / "runs" / f"{name}.jsonl")
    return meta, rows


def centre(frames, j):
    return A.center([f[j][3:] for f in frames])


def axis_of(a, b):
    q = A.mul(A.inv(A.unit(a)), A.unit(b))
    n = math.hypot(*q[1:])
    s = 1 if q[0] >= 0 else -1
    return [s * v / n for v in q[1:]], math.degrees(2 * math.atan2(n, abs(q[0])))


def signed(ref, pose, u):
    q = A.mul(A.inv(A.unit(ref)), A.unit(pose))
    dot = sum(x * y for x, y in zip(u, q[1:]))
    return math.degrees(2 * math.atan2(dot if q[0] >= 0 else -dot, abs(q[0])))


axes = {j: [] for j in JOINTS}
HAND = None
for name in RECORDS:
    meta, rows = rows_of(name)
    if HAND not in (None, meta["hand"]):
        sys.exit("record takes of different hands")
    HAND = meta["hand"]
    h = [[x[KEY]["raw"] for x in w] for w in A.holds(rows, KEY)]
    for cyc, (o, c) in enumerate(((0, 1), (2, 3))):
        for j in JOINTS:
            u, span = axis_of(centre(h[o], j), centre(h[c], j))
            axes[j].append((f"{name[-8:]} cycle {cyc + 1}", u, span))
print(f"Range {R}: reference axes from {len(RECORDS)} record take(s) x 2 cycles (open->close span per joint):")
for j in JOINTS:
    print(f"  {j}: " + ", ".join(f"{lab} {span:.2f} deg ({u[0]:+.3f} {u[1]:+.3f} {u[2]:+.3f})" for lab, u, span in axes[j]))

for name in PINKIES:
    meta, rows = rows_of(name)
    if meta["hand"] != HAND:
        print(f"\n{name}: hand {meta['hand']} differs from the record takes; skipped")
        continue
    h = [[x[KEY]["raw"] for x in w] for w in A.holds(rows, KEY)]
    print(f"\n{name} Range {R} (valid raw per hold: {', '.join(str(len(w)) for w in h)})")
    if min(map(len, h)) < 30:
        print("  not measurable (<30 valid raw frames in a hold)")
        continue
    ends = [A.end_candidate(rows, KEY, 4000 * k) for k in range(7)]
    worst = {}
    for n, (ia, ib, ic) in enumerate(((0, 1, 2), (2, 3, 4), (4, 5, 6))):
        print(f"  pair {n + 1} (holds {ia}, {ib}, {ic}):")
        pair_vals = []
        for j in JOINTS:
            ca, cb, cc = centre(h[ia], j), centre(h[ib], j), centre(h[ic], j)
            cols = {"centre B-A": [signed(ca, cb, u) for _, u, _ in axes[j]],
                    "centre B-C": [signed(cc, cb, u) for _, u, _ in axes[j]]}
            if ends[ia] and ends[ib]:
                cols["end B-A"] = [signed(ends[ia][0][j][3:], ends[ib][0][j][3:], u) for _, u, _ in axes[j]]
            if ends[ic] and ends[ib]:
                cols["end B-C"] = [signed(ends[ic][0][j][3:], ends[ib][0][j][3:], u) for _, u, _ in axes[j]]
            for k, v in cols.items():
                worst.setdefault((j, k), []).extend(v)
            pair_vals.extend(x for v in cols.values() for x in v)
            print(f"    {j}: " + "; ".join(f"{k} {min(v):+.2f}..{max(v):+.2f}" for k, v in cols.items()))
        # Report only: a pair whose 22-24 values are not all positive on every axis is reversed or indeterminate.
        print(f"    pair {n + 1}: " + ("flexion on every joint and axis" if pair_vals and min(pair_vals) > 0
                                       else f"REVERSED OR INDETERMINATE (lowest {min(pair_vals):+.2f} deg)"))
    print("  over the 3 pairs x all reference axes (deg, positive = flexion):")
    for j in JOINTS:
        parts = []
        for k in ("centre B-A", "centre B-C", "end B-A", "end B-C"):
            v = worst.get((j, k))
            if v:
                parts.append(f"{k} {min(v):+.2f}..{max(v):+.2f}")
        flag = "all positive" if all(x > 0 for k in ("centre B-A", "centre B-C", "end B-A", "end B-C")
                                    for x in worst.get((j, k), [])) else "NOT all positive"
        print(f"    {j}: " + "; ".join(parts) + f" -> {flag}")
