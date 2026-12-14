# PINKY_WIP 02D: corrections to the 02C Aux tallies (REVIEW_OPUS_5_5_02C 2). Read-only on pinky-lab/runs.
#  1. Stillness around each raw jump > 90 deg: every observed driver sample with ms in [ms(a)-100, ms(b)+100],
#     largest rotation difference over all sample pairs, per bone, then over the Aux's own finger
#     (16-20 for Aux 29, 21-25 for Aux 30). 02C compared only the two ends of that window.
#  2. Rotation axis: smallest |z| of the local axis over all jumps ("mainly about local z").
#  3. Persistence: for a->a+1, whether a+4 was observed and, if so, whether it still differs from a by > 90 deg.
#  4. Twist width: 2.5-97.5 percentile width of the offset twist about local z, per take and Range
#     (same definition as aux_offset_twist.py; 02C quoted a wrong range).
# Usage: python -B aux_recount.py <pinky-lab dir>
import math, sys
from pathlib import Path

LAB = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(LAB))
import analyze as A  # noqa: E402

GROUPS = {
    "record": ["record_left_3_50233093", "record_left_3_50292281", "record_right_3_50359859", "record_right_3_50414062"],
    "pinky": ["pinky_left_3_57238906", "pinky_left_3_57579156", "pinky_left_3_57650046",
              "pinky_right_3_57336812", "pinky_right_3_57511125"],
}
OWN = {"29": [str(i) for i in range(16, 21)], "30": [str(i) for i in range(21, 26)]}
CHAIN = {"29": 16, "30": 21}


def inverse(p):
    q = A.inv(A.unit(p[3:]))
    v = A.mul(A.mul(q, (0, *[-c for c in p[:3]])), A.inv(q))
    return tuple(v[1:]) + q


def local_axis(qa, qb):
    q = A.mul(A.inv(A.unit(qa)), A.unit(qb))
    if q[0] < 0:
        q = tuple(-v for v in q)
    s = math.hypot(*q[1:])
    return tuple(v / s for v in q[1:])


def spread(samples, bones):
    worst = 0.
    for b in bones:
        qs = [f[b][3:] for f in samples]
        for i in range(len(qs)):
            for j in range(i + 1, len(qs)):
                worst = max(worst, A.dist(qs[i], qs[j]))
    return worst


def twist_width(fr, aux):
    offs = []
    for f in fr.values():
        t = f["1"]
        for i in range(CHAIN[aux], CHAIN[aux] + 5):
            t = A.compose(t, f[str(i)])
        offs.append(A.compose(inverse(t), f[aux]))
    ref, tw = offs[0][3:], []
    for o in offs:
        q = A.mul(A.inv(ref), o[3:])
        if q[0] < 0:
            q = tuple(-v for v in q)
        tw.append(math.degrees(2 * math.atan2(q[3], q[0])))
    tw.sort()
    lo, hi = tw[int(.025 * len(tw))], tw[int(.975 * len(tw)) - 1]
    return lo, hi


minz, persist = [], {"observed": 0, "over": 0, "missing": 0}
widths = {}
print("1. jumps > 90 deg (R1 only; R0 has none) with the own finger's spread over all samples in [ms(a)-100, ms(b)+100]")
for group, names in GROUPS.items():
    for name in names:
        meta, rows, end, problem = A.load(LAB / "runs" / f"{name}.jsonl")
        for r in (0, 1):
            fr = {}
            for x in rows:
                d = x.get(f"driver{r}")
                if d and "serial" in d and d["serial"] not in fr and A.whole(d["raw"]):
                    fr[d["serial"]] = d
            raws = {s: d["raw"] for s, d in fr.items()}
            for aux in ("29", "30"):
                widths[(group, name, r, aux)] = twist_width(raws, aux)
                for a in sorted(fr):
                    b = a + 1
                    if b not in fr:
                        continue
                    step = A.dist(raws[a][aux][3:], raws[b][aux][3:])
                    if step <= 90:
                        continue
                    ax = local_axis(raws[a][aux][3:], raws[b][aux][3:])
                    minz.append(abs(ax[2]))
                    lo, hi = fr[a]["ms"] - 100, fr[b]["ms"] + 100
                    win = [d["raw"] for s, d in sorted(fr.items()) if lo <= d["ms"] <= hi]
                    own = spread(win, OWN[aux])
                    pinky = spread([raws[a], raws[b]], OWN["30"])
                    if a + 4 in raws:
                        persist["observed"] += 1
                        persist["over"] += A.dist(raws[a][aux][3:], raws[a + 4][aux][3:]) > 90
                    else:
                        persist["missing"] += 1
                    mark = ""
                    if aux == "30" and pinky <= 5:
                        mark = "  <- review case (21-25 within 5 deg across the pair)"
                    if own <= 5:
                        mark += "  <- own finger within 5 deg over every sample"
                    if mark:
                        print(f"  {name} R{r} Aux{aux} {a}->{b} ms {fr[a]['ms']}->{fr[b]['ms']}: step {step:.2f} deg, "
                              f"{len(win)} samples, own finger ({OWN[aux][0]}-{OWN[aux][-1]}) all-pairs max {own:.2f} deg{mark}")
print(f"\n2. smallest |z| of the local rotation axis over {len(minz)} jumps: {min(minz):.6f}")
print(f"3. a+4 observed for {persist['observed']} jumps, still > 90 deg from a in {persist['over']}; "
      f"a+4 missing for {persist['missing']}")
print("\n4. twist about local z, 2.5-97.5 percentile (deg), width = high - low")
for group in GROUPS:
    for r in (0, 1):
        ws = []
        for (g, name, rr, aux), (lo, hi) in widths.items():
            if g == group and rr == r:
                ws.append(hi - lo)
                print(f"  {group} R{r} {name} Aux{aux}: {lo:+.1f}..{hi:+.1f}, width {hi - lo:.1f}")
        print(f"  => {group} R{r}: widths {min(ws):.1f}..{max(ws):.1f} deg over {len(ws)} take/Aux combinations")
