import sys, math
from pathlib import Path
from statistics import median
sys.path.insert(0, ".")
from analyze import load, whole, dist, compose, mul, inv, unit, center
def fk(b, first, last):
    T=b["1"]
    for i in range(first,last+1): T=compose(T,b[str(i)])
    return T
def zang(q):
    q=unit(q); q=q if q[0]>=0 else tuple(-v for v in q)
    return math.degrees(2*math.atan2(q[3],q[0]))  # signed about local z (approx when axis ~z)
for f in sys.argv[1:]:
    meta, rows, end, _ = load(Path(f))
    for r in (1,):
        frames=[x["driver%d"%r]["raw"] for x in rows if "driver%d"%r in x and whole(x["driver%d"%r]["raw"])]
        opens=[b for x,b in zip(rows,frames)]  # placeholder
        # reference offset from open holds only
        fr=[(x["stage"],x["age"],x["driver1"]["raw"]) for x in rows if "driver1" in x and whole(x["driver1"]["raw"])]
        op=[b for s,a,b in fr if s in (-7,-5) and 1500<=a<3750]
        off=center([mul(inv(unit(fk(b,21,24)[3:])),unit(b["30"][3:])) for b in op])
        cl=[b for s,a,b in fr if s in (-6,-4) and 1500<=a<3750]
        rel=[mul(inv(mul(unit(fk(b,21,24)[3:]),off)),unit(b["30"][3:])) for b in cl]
        rz=[zang(q) for q in rel]
        flex={i:[zang(unit(b[str(i)][3:]))-zang(unit(center([o[str(i)][3:] for o in op]))) for b in cl] for i in ("22","23","24","25")}
        print(f"{Path(f).name[:22]} R1 closed holds: residual about z median {median(rz):.1f} deg; joint flex change median " +
              ", ".join(f"{i}:{median(v):.1f}" for i,v in flex.items()))
