# PINKY_WIP 02A: fixed local transform Aux = FK(1, first..last) * T, fitted on one take, validated on the other.
import sys, math
from pathlib import Path
from statistics import median
sys.path.insert(0, ".")
from analyze import load, whole, dist, compose, mul, inv, unit, center, p95
ST = {-7:"open",-6:"close",-5:"open2",-4:"close2",-3:"splay",-2:"ext",-1:"slow"}
def fk(b, first, last):
    T = b["1"]
    for i in range(first, last+1): T = compose(T, b[str(i)])
    return T
def take(f, r):
    meta, rows, end, _ = load(Path(f)); out = []; total = 0; seen = set()
    for x in rows:
        d = x.get("driver%d" % r)
        if not d or d["serial"] in seen: continue
        seen.add(d["serial"]); total += 1
        if whole(d["raw"]): out.append((x["stage"], d["raw"]))
    return out, total
def local(b, aux, first, last):
    T = fk(b, first, last); q = unit(T[3:]); d = [b[str(aux)][k]-T[k] for k in range(3)]
    return mul(inv(q), unit(b[str(aux)][3:])), mul(mul(inv(q), (0, *d)), q)[1:]
def fit(frames, aux, first, last):
    L = [local(b, aux, first, last) for s, b in frames]
    return center([l[0] for l in L]), [sum(l[1][i] for l in L)/len(L) for i in range(3)]
def check(frames, model, aux, first, last):
    rq, rp = model; ep = []; eq = []; per = {}
    for s, b in frames:
        T = fk(b, first, last); q = unit(T[3:])
        pp = [T[i]+v for i, v in enumerate(mul(mul(q, (0, *rp)), inv(q))[1:])]
        e = (1000*math.dist(pp, b[str(aux)][:3]), dist(mul(q, rq), b[str(aux)][3:]))
        ep.append(e[0]); eq.append(e[1]); per.setdefault(ST[s], []).append(e)
    worst = max(per, key=lambda k: median(e[1] for e in per[k]))
    wp = max(per, key=lambda k: median(e[0] for e in per[k]))
    return p95(ep), max(ep), p95(eq), max(eq), worst, median(e[1] for e in per[worst]), wp, median(e[0] for e in per[wp])
pairs = {"left": ("runs/record_left_3_50233093.jsonl", "runs/record_left_3_50292281.jsonl"),
         "right": ("runs/record_right_3_50359859.jsonl", "runs/record_right_3_50414062.jsonl")}
print("hand range aux direction: n valid/total (invalid rate) | pos p95/max mm | rot p95/max deg | worst rot hold (median) | worst pos hold (median) | within 1 mm/2 deg?")
for hand, (a, b) in pairs.items():
    for r in (0, 1):
        A, na = take(a, r); B, nb = take(b, r)
        for aux, first, last in ((29, 16, 19), (30, 21, 24)):
            for name, tr, te, nt in (("1->2", A, B, nb), ("2->1", B, A, na)):
                m = fit(tr, aux, first, last); c = check(te, m, aux, first, last)
                ok = "yes" if c[0] <= 1 and c[2] <= 2 else "no"
                print(f"{hand} R{r} Aux{aux} {name}: n {len(te)}/{nt} ({100*(1-len(te)/nt):.1f}%) | {c[0]:.2f}/{c[1]:.1f} | "
                      f"{c[2]:.2f}/{c[3]:.1f} | {c[4]} ({c[5]:.1f} deg) | {c[6]} ({c[7]:.1f} mm) | {ok}")
