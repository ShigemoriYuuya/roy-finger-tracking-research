# PINKY_WIP: can Aux be reproduced from the same finger joint pose? Train on one take, test on the other (read-only)
import sys, math
from pathlib import Path
sys.path.insert(0, ".")
from analyze import load, whole, dist, compose, mul, inv, unit, center, p95
def fk(b, first, last):
    T=b["1"]
    for i in range(first,last+1): T=compose(T,b[str(i)])
    return T
def frames(f, r):
    meta, rows, end, _ = load(Path(f)); seen={}
    for x in rows:
        d=x.get("driver%d"%r)
        if d and whole(d["raw"]): seen.setdefault(d["serial"], d["raw"])
    return [seen[k] for k in sorted(seen)]
def feat(b, first):
    v=[]
    for i in range(first, first+5):
        q=unit(b[str(i)][3:]); q=q if q[0]>=0 else tuple(-x for x in q); v+=q
    return v
def local(b, aux, first, last):
    T=fk(b,first,last); q=unit(T[3:])
    d=[b[str(aux)][k]-T[k] for k in range(3)]
    return mul(inv(q),unit(b[str(aux)][3:])), mul(mul(inv(q),(0,*d)),q)[1:]
def run(train, test, aux, first, last, k=5):
    tr=[(feat(b,first), *local(b,aux,first,last)) for b in train]
    ep=[];eq=[];dmin=[]
    for b in test:
        fv=feat(b,first)
        nn=sorted(tr, key=lambda t: sum((x-y)**2 for x,y in zip(t[0],fv)))[:k]
        dmin.append(math.sqrt(sum((x-y)**2 for x,y in zip(nn[0][0],fv))))
        rq=center([t[1] for t in nn]); rp=[sum(t[2][i] for t in nn)/k for i in range(3)]
        T=fk(b,first,last); q=unit(T[3:])
        pq=mul(q,rq); pp=[T[i]+v for i,v in enumerate(mul(mul(q,(0,*rp)),inv(q))[1:])]
        ep.append(1000*math.dist(pp,b[str(aux)][:3])); eq.append(dist(pq,b[str(aux)][3:]))
    far=sum(d>0.2 for d in dmin)
    return p95(ep), max(ep), p95(eq), max(eq), len(test), far
pairs={"left":("runs/record_left_3_50233093.jsonl","runs/record_left_3_50292281.jsonl"),
       "right":("runs/record_right_3_50359859.jsonl","runs/record_right_3_50414062.jsonl")}
for hand,(a,b) in pairs.items():
    for r in (0,1):
        A,B=frames(a,r),frames(b,r)
        A=A[::3]  # thin the training set for speed (every 3rd unique frame)
        Bs=B[::3]
        for aux,first,last in ((29,16,19),(30,21,24)):
            for name,(tr,te) in (("1->2",(A,Bs)),("2->1",(Bs,A))):
                r_=run(tr,te,aux,first,last)
                ok = r_[0] <= 1 and r_[2] <= 2
                print(f"{hand} R{r} Aux{aux} {name}: p95 {r_[0]:.6f} mm / {r_[2]:.6f} deg, max {r_[1]:.4f} mm / {r_[3]:.4f} deg, n={r_[4]}, far {r_[5]}, both p95 within 1 mm / 2 deg (unrounded): {'yes' if ok else 'no'}")
