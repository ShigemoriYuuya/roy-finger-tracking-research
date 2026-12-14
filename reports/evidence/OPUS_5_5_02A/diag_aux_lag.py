import sys, math
from pathlib import Path
sys.path.insert(0, ".")
from analyze import load, whole, dist, compose, mul, inv, unit, center, p95
def fk(b, first, last):
    T=b["1"]
    for i in range(first,last+1): T=compose(T,b[str(i)])
    return T
LAST={29:19,30:24}
for f in sys.argv[1:]:
    meta, rows, end, _ = load(Path(f))
    for r in (0,1):
        seen={}
        for x in rows:
            d=x.get("driver%d"%r)
            if d and whole(d["raw"]): seen.setdefault(d["serial"], d["raw"])
        for aux in (29,30):
            first=16 if aux==29 else 21
            F={k:fk(b,first,LAST[aux]) for k,b in seen.items()}
            # fixed rotation offset from lag 0 median
            off=center([mul(inv(unit(F[k][3:])),unit(seen[k][str(aux)][3:])) for k in seen])
            res=[]
            for L in range(-8,9):
                ep=[];eq=[]
                for k,b in seen.items():
                    if k+L in F:
                        ep.append(1000*math.dist(F[k+L][:3],b[str(aux)][:3]))
                        eq.append(dist(mul(unit(F[k+L][3:]),off),b[str(aux)][3:]))
                res.append((L,p95(ep),p95(eq),max(ep),max(eq),len(ep)))
            b0=[x for x in res if x[0]==0][0]; bp=min(res,key=lambda x:x[1]); bq=min(res,key=lambda x:x[2])
            print(f"{Path(f).name[:22]} R{r} Aux{aux}: lag0 p95 {b0[1]:.2f}mm/{b0[2]:.2f}deg (max {b0[3]:.1f}/{b0[4]:.1f}); best pos lag {bp[0]:+d} p95 {bp[1]:.2f}mm; best rot lag {bq[0]:+d} p95 {bq[2]:.2f}deg (max {bq[4]:.1f})")
