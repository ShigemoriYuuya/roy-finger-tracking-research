# PINKY_WIP 02A1: (a) R1 frames whose recorded 21-25 q are identical: Aux 30 difference;
# (b) Aux 29/30 jumps > 90 deg: are serials s+2..s+4 all present, and does Aux return within 20 deg of serial s?
import sys
from pathlib import Path
sys.path.insert(0, ".")
from analyze import load, whole, dist
files = sys.argv[1:]
def frames(f, r):
    meta, rows, end, _ = load(Path(f)); seen = {}
    for x in rows:
        d = x.get(f"driver{r}")
        if d and whole(d["raw"]): seen.setdefault(d["serial"], d["raw"])
    return seen
print("# (a) identical recorded q of bones 21-25 (all components), Range 1, within each take")
for f in files:
    fr = frames(f, 1); groups = {}
    for s, b in fr.items():
        groups.setdefault(tuple(v for i in range(21, 26) for v in b[str(i)][3:]), []).append(s)
    multi = [g for g in groups.values() if len(g) > 1]
    worst = max((dist(fr[g[0]]["30"][3:], fr[s]["30"][3:]) for g in multi for s in g[1:]), default=None)
    print(f"{Path(f).name}: {len(fr)} frames, {len(groups)} distinct 21-25 poses, {sum(len(g) for g in multi)} frames in "
          f"{len(multi)} repeated poses, max Aux 30 difference within a repeated pose "
          + (f"{worst:.7f} deg" if worst is not None else "n/a"))
print("\n# (b) jumps > 90 deg between serial s and s+1, Range 1")
total = complete = back = 0
for f in files:
    fr = frames(f, 1)
    for aux in ("29", "30"):
        for s in sorted(fr):
            if s + 1 in fr and dist(fr[s][aux][3:], fr[s+1][aux][3:]) > 90:
                total += 1
                nxt = [s + k for k in (2, 3, 4)]
                ok = all(n in fr for n in nxt)
                complete += ok
                ret = [n for n in nxt if n in fr and dist(fr[s][aux][3:], fr[n][aux][3:]) < 20]
                back += bool(ret)
                if not ok:
                    print(f"  partial: {Path(f).name} Aux {aux} {s}->{s+1}, missing {[n for n in nxt if n not in fr]}")
print(f"jumps {total}; next 3 serials all present {complete}; returned within 20 deg of serial s {back}")
