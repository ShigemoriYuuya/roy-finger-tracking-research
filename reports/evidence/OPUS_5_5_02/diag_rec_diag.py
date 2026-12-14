# PINKY_WIP: read-only diagnosis used for OPUS_5_5_02. Run from pinky-lab: python <script> runs/<files>
# PINKY_WIP diagnosis of record takes (read-only)
import sys, json, math
sys.path.insert(0, ".")
from analyze import load, whole, dist, compose, mul, inv, unit, center, p95
files = sys.argv[1:]
for f in files:
    from pathlib import Path; meta, rows, end, problem = load(Path(f))
    print("==", f.split("/")[-1], meta["hand"])
    for r in (0, 1):
        key = "driver%d" % r
        fr = [(x["t"], x[key]["raw"]) for x in rows if key in x and whole(x[key]["raw"])]
        w = [b["1"] for t, b in fr]
        first = w[0]
        dp = [1000*math.dist(first[:3], b[:3]) for b in w]
        uniq = sorted(set(round(v, 3) for v in dp))
        med_q = center([b[3:] for b in w]); med_p = [sorted(c)[len(c)//2] for c in zip(*[b[:3] for b in w])]
        dpm = p95([1000*math.dist(med_p, b[:3]) for b in w]); dqm = p95([dist(med_q, b[3:]) for b in w])
        print(f" R{r} wrist: vs first distinct mm values {uniq[:6]}{'...' if len(uniq)>6 else ''} n_far={sum(v>1 for v in dp)}/{len(dp)}; p95 vs median {dpm:.3f} mm {dqm:.2f} deg")
        # aux fixed-offset residual
        for first_b, aux, last in ((16, 29, 19), (21, 30, 24)):
            offs_q, offs_p = [], []
            for t, b in fr:
                T = b["1"]
                for i in range(first_b, last+1):
                    T = compose(T, b[str(i)])
                q = unit(T[3:]); a = b[str(aux)]
                oq = mul(inv(q), unit(a[3:]))
                d = [a[k]-T[k] for k in range(3)]
                lp = mul(mul(inv(q), (0, *d)), q)[1:]
                offs_q.append(oq); offs_p.append(lp)
            cq = center(offs_q); cp = [sorted(c)[len(c)//2] for c in zip(*offs_p)]
            rq = p95([dist(cq, o) for o in offs_q]); rp = p95([1000*math.dist(cp, o) for o in offs_p])
            ang = dist((1,0,0,0), cq)
            print(f"   Aux{aux} vs W*{first_b}..{last}: fixed offset {ang:.1f} deg, {1000*math.hypot(*cp):.2f} mm; residual p95 {rp:.3f} mm / {rq:.2f} deg")
