import sys, math
from pathlib import Path
from statistics import median
sys.path.insert(0, ".")
from analyze import load, whole, dist, compose, mul, inv, unit, center
def fk(b, first, last):
    T=b["1"]
    for i in range(first,last+1): T=compose(T,b[str(i)])
    return T
ST={-7:"open",-6:"close",-5:"open2",-4:"close2",-3:"splay",-2:"ext",-1:"slow"}
for f in sys.argv[1:]:
    meta, rows, end, _ = load(Path(f))
    for r in (0,1):
        out=[]
        for aux,first,last in ((29,16,19),(30,21,24)):
            frames=[(x["stage"],x["age"],x["driver%d"%r]["raw"]) for x in rows if "driver%d"%r in x and whole(x["driver%d"%r]["raw"])]
            off=center([mul(inv(unit(fk(b,first,last)[3:])),unit(b[str(aux)][3:])) for s,a,b in frames])
            parts=[]
            for st in (-7,-6,-5,-4,-3,-2):
                sel=[b for s,a,b in frames if s==st and 1500<=a<3750]
                ep=median(1000*math.dist(fk(b,first,last)[:3],b[str(aux)][:3]) for b in sel)
                eq=median(dist(mul(unit(fk(b,first,last)[3:]),off),b[str(aux)][3:]) for b in sel)
                parts.append(f"{ST[st]} {ep:.1f}/{eq:.1f}")
            out.append(f"Aux{aux}: "+", ".join(parts))
        print(f"{Path(f).name[:22]} R{r} median mm/deg per hold | "+" || ".join(out))
