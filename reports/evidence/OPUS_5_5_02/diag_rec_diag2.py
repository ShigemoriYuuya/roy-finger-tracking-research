# PINKY_WIP: read-only diagnosis used for OPUS_5_5_02. Run from pinky-lab: python <script> runs/<files>
import sys, math
from pathlib import Path
sys.path.insert(0, ".")
from analyze import load, whole, dist, compose, mul, inv, unit, center, p95
for f in sys.argv[1:]:
    meta, rows, end, problem = load(Path(f))
    print("==", Path(f).name)
    fr = [(x["t"], x["driver0"]["raw"]) for x in rows if "driver0" in x and whole(x["driver0"]["raw"])]
    w0 = fr[0][1]["1"]
    # wrist displacement per 4 s hold window (centre 1.5-3.75 s)
    names = ["open","close","open2","close2","splay","ext"]
    out=[]
    for k,s in enumerate(range(0,24000,4000)):
        seg=[b for t,b in fr if s+1500<=t<s+3750]
        out.append(f"{names[k]}={sum(1000*math.dist(w0[:3],b['1'][:3]) for b in seg)/len(seg):.1f}")
    print("  R0 wrist mm vs first, by hold:", " ".join(out))
    # aux30 against other chains with a fixed offset, Range 1
    for r in (0,1):
        fr1 = [b for t,b in ((x["t"], x["driver%d"%r]["raw"]) for x in rows if "driver%d"%r in x) if whole(b)]
        best=[]
        for first in (16,21):
            for last in range(first, first+5):
                oq=[];op=[]
                for b in fr1:
                    T=b["1"]
                    for i in range(first,last+1): T=compose(T,b[str(i)])
                    q=unit(T[3:]); a=b["30"]
                    oq.append(mul(inv(q),unit(a[3:])))
                    op.append(mul(mul(inv(q),(0,*[a[k]-T[k] for k in range(3)])),q)[1:])
                cq=center(oq); cp=[sorted(c)[len(c)//2] for c in zip(*op)]
                best.append((p95([dist(cq,o) for o in oq]), p95([1000*math.dist(cp,o) for o in op]), f"W*{first}..{last}"))
        best.sort()
        print(f"  R{r} Aux30 best fixed-offset chains:", ", ".join(f"{n} {mm:.1f}mm/{d:.1f}deg" for d,mm,n in best[:3]))
