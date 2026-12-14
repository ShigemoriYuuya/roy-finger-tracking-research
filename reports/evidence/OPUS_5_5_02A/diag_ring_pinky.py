# PINKY_WIP 02A: how strongly ring 17-19 and pinky 22-24 move together in record takes (driver raw)
import sys, math
from pathlib import Path
sys.path.insert(0, ".")
from analyze import load, whole, dist
for f in sys.argv[1:]:
    meta, rows, end, _ = load(Path(f))
    for r in (0, 1):
        fr = [x["driver%d" % r]["raw"] for x in rows if "driver%d" % r in x and whole(x["driver%d" % r]["raw"])]
        ref = fr[0]
        ring = [max(dist(ref[i][3:], b[i][3:]) for i in ("17", "18", "19")) for b in fr]
        pk = [max(dist(ref[i][3:], b[i][3:]) for i in ("22", "23", "24")) for b in fr]
        n = len(fr); mr = sum(ring)/n; mp = sum(pk)/n
        corr = sum((a-mr)*(b-mp) for a, b in zip(ring, pk))/math.sqrt(sum((a-mr)**2 for a in ring)*sum((b-mp)**2 for b in pk))
        d = sorted(abs(a-b) for a, b in zip(ring, pk))
        print(f"{Path(f).name} R{r}: corr(ring,pinky)={corr:.3f} |ring-pinky| p50 {d[n//2]:.1f} p95 {d[int(.95*n)]:.1f} max {d[-1]:.1f} deg; pinky range {max(pk):.1f}")
