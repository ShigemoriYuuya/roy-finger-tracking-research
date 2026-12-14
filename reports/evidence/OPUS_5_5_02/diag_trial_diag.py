# PINKY_WIP: read-only diagnosis used for OPUS_5_5_02. Run from pinky-lab: python <script> runs/<files>
# PINKY_WIP: per-pair boundary check requested in REVIEW_OPUS_5_5_01A section 2 (read-only)
import sys
from pathlib import Path
from statistics import median
sys.path.insert(0, ".")
from analyze import load, whole, dist, center, PINKY_JOINTS, compare
for f in sys.argv[1:]:
    meta, rows, end, problem = load(Path(f))
    mask = meta["mask"]; r = "1" if mask == 2 else "0"
    print("==", Path(f).name, "problem:", problem)
    pairs, err = compare(rows, mask)
    if err: print("  compare:", err); continue
    def win(stage):
        mode = 4 if stage % 4 in (0, 3) else 5
        return [x for x in rows if x["stage"] == stage and x["mode"] == mode and 500 <= x["age"] < 1900]
    def rep(w, source):
        P = [(x["driver"+r][source] if source != "app" else x["app"+r]) for x in w
             if x.get("driver"+r, {}).get("applied") == x["mode"]]
        P = [p for p in P if whole(p)]
        return {i: center([p[i][3:] for p in P]) for i in PINKY_JOINTS}
    for n, p in enumerate(pairs):
        a, b = win(2*n), win(2*n+1)
        if n % 2: a, b = b, a
        sa, sb, aa, ab = rep(a,"sent"), rep(b,"sent"), rep(a,"app"), rep(b,"app")
        dA = sum(dist(aa[i], sb[i]) - dist(aa[i], sa[i]) for i in PINKY_JOINTS)  # >0: app A nearer sent A
        dB = sum(dist(ab[i], sa[i]) - dist(ab[i], sb[i]) for i in PINKY_JOINTS)
        off = max(dist(aa[i], sa[i]) for i in PINKY_JOINTS), max(dist(ab[i], sb[i]) for i in PINKY_JOINTS)
        cA = median(x["animation"]["curl"][4] for x in a); cB = median(x["animation"]["curl"][4] for x in b)
        print(f"  pair {p['pair']:2d} order={p['order']!r:<20} A-side margin={dA:7.2f} deg B-side margin={dB:7.2f} deg "
              f"app-vs-sent max A {off[0]:.3f} B {off[1]:.3f} deg  pinky curl A={cA:.3f} B={cB:.3f}")
