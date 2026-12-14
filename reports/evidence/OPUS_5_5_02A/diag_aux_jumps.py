import sys, math
from pathlib import Path
sys.path.insert(0, ".")
from analyze import load, whole, dist
for f in sys.argv[1:]:
    meta, rows, end, problem = load(Path(f))
    for r in (0, 1):
        key = "driver%d" % r
        fr = [(x["t"], x["stage"], x[key]) for x in rows if key in x and whole(x[key]["raw"])]
        # unique serials only (the probe may log the same driver frame twice)
        seen = {}
        for t, st, d in fr:
            seen.setdefault(d["serial"], (t, st, d["raw"]))
        ser = sorted(seen)
        jumps = []; n_adj = 0
        for a, b in zip(ser, ser[1:]):
            if b != a + 1: continue
            n_adj += 1
            ang = dist(seen[a][2]["30"][3:], seen[b][2]["30"][3:])
            if ang > 90: jumps.append((ang, a, b))
        big29 = sum(1 for a, b in zip(ser, ser[1:]) if b == a+1 and dist(seen[a][2]["29"][3:], seen[b][2]["29"][3:]) > 90)
        print(f"{Path(f).name} R{r}: unique serials {len(ser)}, adjacent pairs {n_adj}, Aux30 >90deg {len(jumps)}"
              f" max {max(jumps)[0] if jumps else 0:.1f}" + (f" at {max(jumps)[1]}->{max(jumps)[2]}" if jumps else "") + f"; Aux29 >90deg {big29}")
