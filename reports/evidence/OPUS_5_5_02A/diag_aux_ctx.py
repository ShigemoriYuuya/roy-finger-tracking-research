import sys, math
from pathlib import Path
sys.path.insert(0, ".")
from analyze import load, whole, dist, compose
STAGE = {-7:"open",-6:"close",-5:"open2",-4:"close2",-3:"splay",-2:"ext",-1:"slow"}
def mm(a,b): return 1000*math.dist(a[:3],b[:3])
def fk(b, first, last):
    T=b["1"]
    for i in range(first,last+1): T=compose(T,b[str(i)])
    return T
for f in sys.argv[1:]:
    meta, rows, end, problem = load(Path(f))
    seen={}
    for x in rows:
        d=x.get("driver1")
        if d and whole(d["raw"]): seen.setdefault(d["serial"], (x["t"], x["stage"], d["raw"]))
    ser=sorted(seen)
    print("==", Path(f).name, "R1")
    for aux, first in ((30,21),(29,16)):
        ev=[]
        for a,b in zip(ser,ser[1:]):
            if b!=a+1: continue
            A,B=seen[a][2],seen[b][2]
            ang=dist(A[str(aux)][3:],B[str(aux)][3:])
            if ang>90:
                # does it return within 3 frames?
                back=None
                for k in (b+1,b+2,b+3):
                    if k in seen and dist(A[str(aux)][3:],seen[k][2][str(aux)][3:])<20: back=k-b; break
                chain=max(dist(A[str(i)][3:],B[str(i)][3:]) for i in range(first,first+5))
                ev.append((seen[a][0],STAGE.get(seen[a][1]),round(ang,1),round(mm(A[str(aux)],B[str(aux)]),2),
                           round(chain,1), round(dist(fk(A,first,first+3)[3:],fk(B,first,first+3)[3:]),1), back))
        print(f"  Aux{aux}: t(ms) stage | aux dq deg, aux dp mm | max chain-bone dq | FK(..{first+3}) dq | returns-after")
        for e in ev: print("   ", e)
