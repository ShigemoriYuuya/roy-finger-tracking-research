import sys, math
from pathlib import Path
sys.path.insert(0, ".")
from analyze import load, whole, dist, compose, mul, inv, unit, center
def fk(b, first, last):
    T=b["1"]
    for i in range(first,last+1): T=compose(T,b[str(i)])
    return T
def axis(q):
    q=unit(q); q=q if q[0]>=0 else tuple(-v for v in q); s=math.hypot(*q[1:])
    return (0,0,0) if s<1e-9 else tuple(round(v/s,3) for v in q[1:]), math.degrees(2*math.atan2(s,q[0]))
for f in sys.argv[1:]:
    meta, rows, end, _ = load(Path(f))
    for r in (0,1):
        seen={}
        for x in rows:
            d=x.get("driver%d"%r)
            if d and whole(d["raw"]): seen.setdefault(d["serial"], d["raw"])
        fr=[seen[k] for k in sorted(seen)]
        for aux, first in ((29,16),(30,21)):
            best=None
            for last in range(first, first+5):
                e=sorted(1000*math.dist(fk(b,first,last)[:3], b[str(aux)][:3]) for b in fr)
                if best is None or e[len(e)//2] < best[1]: best=(last, e[len(e)//2], e[int(.95*len(e))])
            last=best[0]
            rels=[mul(inv(unit(fk(b,first,last)[3:])), unit(b[str(aux)][3:])) for b in fr]
            clusters=[]
            for q in rels:
                for c in clusters:
                    if dist(c[0], q) < 25: c[1]+=1; break
                else: clusters.append([q,1])
            clusters.sort(key=lambda c:-c[1])
            desc="; ".join(f"n={c[1]} axis={axis(c[0])[0]} ang={axis(c[0])[1]:.0f}" for c in clusters[:4])
            print(f"{Path(f).name[:22]} R{r} Aux{aux}: pos best W*{first}..{last} median {best[1]:.1f} mm p95 {best[2]:.1f}; rel-q clusters(25deg) {len(clusters)}: {desc}")
