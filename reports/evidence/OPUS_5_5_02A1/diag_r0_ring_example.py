# PINKY_WIP 02A1: reproduce the review's R0 ring counter-example (driver0.raw, row time windows, centre row)
import sys, math
from pathlib import Path
from statistics import median
sys.path.insert(0, ".")
from analyze import load, dist
meta, rows, end, _ = load(Path("runs/record_right_3_50414062.jsonl"))
def window(a, b):
    return [x for x in rows if a <= x["t"] < b and "driver0" in x]
A, B = window(7420, 7920), window(20016, 20516)
ca, cb = A[len(A)//2], B[len(B)//2]
ra, rb = ca["driver0"]["raw"], cb["driver0"]["raw"]
print(f"rows {len(A)} / {len(B)}; centre t {ca['t']} / {cb['t']}")
print(f"wrist {1000*math.dist(ra['1'][:3], rb['1'][:3]):.4f} mm / {dist(ra['1'][3:], rb['1'][3:]):.4f} deg")
print(f"pinky 22-24 max {max(dist(ra[i][3:], rb[i][3:]) for i in ('22','23','24')):.2f} deg, "
      f"ring 17-19 max {max(dist(ra[i][3:], rb[i][3:]) for i in ('17','18','19')):.2f} deg")
cur = lambda W: [median(x["animation"]["curl"][i] for x in W if x["animation"]["curl"]) for i in range(4)]
print(f"Animation curls 0-3 median max diff {max(abs(p-q) for p, q in zip(cur(A), cur(B))):.5f}")
