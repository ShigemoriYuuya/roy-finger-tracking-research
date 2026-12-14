# PINKY_WIP: R0 search for same-wrist static spans with a pinky difference (driver0.raw only, read-only)
import sys, math
from pathlib import Path
from statistics import median
sys.path.insert(0, ".")
from analyze import load, whole, dist, center
ST={-7:"open",-6:"close",-5:"open2",-4:"close2",-3:"splay",-2:"ext",-1:"slow"}
def same_wrist(a,b): return 1000*math.dist(a[:3],b[:3])<=1 and dist(a[3:],b[3:])<=2
def pinky(a,b): return max(dist(a[i][3:],b[i][3:]) for i in ("22","23","24"))
def others(a,b): return max(dist(a[i][3:],b[i][3:]) for i in ("17","18","19"))
for f in sys.argv[1:]:
    meta, rows, end, _ = load(Path(f))
    fr=[(x["t"],x["stage"],x["age"],x["driver0"]["raw"]) for x in rows if "driver0" in x and whole(x["driver0"]["raw"])]
    # static spans: 250 ms windows where bones 1,22-24 move < 1 deg / 0.3 mm
    spans=[]
    i=0
    while i < len(fr):
        j=i
        while j+1 < len(fr) and fr[j+1][0]-fr[i][0] < 250: j+=1
        seg=[b for t,s,a,b in fr[i:j+1]]
        if len(seg)>=15 and all(pinky(seg[0],b)<1 and 1000*math.dist(seg[0]["1"][:3],b["1"][:3])<0.3 for b in seg):
            spans.append((fr[i][0], ST.get(fr[i][1]), seg[len(seg)//2]))
        i=j+1
    best=None; npairs=0
    for x in range(len(spans)):
        for y in range(x+1,len(spans)):
            A,B=spans[x][2],spans[y][2]
            if same_wrist(A["1"],B["1"]):
                p=pinky(A,B)
                if p>=10:
                    npairs+=1
                    o=others(A,B)
                    if best is None or (o, -p) < (best[0], -best[1]): best=(o,p,spans[x][:2],spans[y][:2])
    print(f"{Path(f).name}: static 250 ms spans {len(spans)}; same-wrist pairs with pinky>=10deg: {npairs}; "
          + (f"least other-finger change: others {best[0]:.1f} deg, pinky {best[1]:.1f} deg, spans {best[2]} vs {best[3]}" if best else "none"))
