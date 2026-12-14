# PINKY_WIP 02C: does Aux 29/30 follow the finger FK through a fixed offset, possibly a few frames late or early?
# (REVIEW_OPUS_5_5_02B 1: estimate rules and validate them on separate takes; keep 1 mm / 2 deg; do not conclude
# that a fixed transform is impossible.) Read-only on pinky-lab/runs. Driver raw frames only, matched by serial.
#
# Model: Aux(s) = FK(wrist * j0 .. jk at serial s+lag) * T, with one fixed T per hand, Range, Aux and chain depth.
# T is fitted on one take (component median of the per-frame offsets) and evaluated unchanged on the other takes.
# Usage: python -B aux_fixed_transform.py <pinky-lab dir>
import math, sys
from pathlib import Path
from statistics import median

LAB = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(LAB))
import analyze as A  # noqa: E402

TAKES = {
    "left": ["record_left_3_50233093", "record_left_3_50292281",
             "pinky_left_3_57238906", "pinky_left_3_57579156", "pinky_left_3_57650046"],
    "right": ["record_right_3_50359859", "record_right_3_50414062",
              "pinky_right_3_57336812", "pinky_right_3_57511125"],
}
CHAIN = {"29": 16, "30": 21}
LAGS = range(-4, 5)
MM, DEG = 1, 2


def inverse(p):
    q = A.inv(A.unit(p[3:]))
    v = A.mul(A.mul(q, (0, *[-c for c in p[:3]])), A.inv(q))
    return tuple(v[1:]) + q


def fk(f, first, depth):
    t = f["1"]
    for i in range(first, first + depth + 1):
        t = A.compose(t, f[str(i)])
    return t


def frames(name, r):
    meta, rows, end, problem = A.load(LAB / "runs" / f"{name}.jsonl")
    out = {}
    for x in rows:
        d = x.get(f"driver{r}")
        if d and "serial" in d and d["serial"] not in out and A.whole(d["raw"]):
            out[d["serial"]] = d["raw"]
    return out


def offsets(fr, aux, depth, lag):
    first = CHAIN[aux]
    return [A.compose(inverse(fk(fr[s + lag], first, depth)), fr[s][aux]) for s in fr if s + lag in fr]


def fit(offs):
    return tuple(median(o[i] for o in offs) for i in range(3)) + A.center([o[3:] for o in offs])


def errors(fr, aux, depth, lag, T):
    first = CHAIN[aux]
    pos, rot = [], []
    for s in fr:
        if s + lag not in fr:
            continue
        pred = A.compose(fk(fr[s + lag], first, depth), T)
        pos.append(1000 * math.dist(pred[:3], fr[s][aux][:3]))
        rot.append(A.dist(pred[3:], fr[s][aux][3:]))
    return pos, rot


for hand, names in TAKES.items():
    for r in (0, 1):
        data = {n: frames(n, r) for n in names}
        for aux in ("29", "30"):
            best = None
            print(f"== {hand} R{r} Aux{aux}: fit on {names[0]}, evaluate on the other {len(names)-1} takes "
                  f"(p95 position mm / rotation deg; pass needs <= {MM} mm and <= {DEG} deg on every take)")
            for depth in range(5):
                for lag in LAGS:
                    T = fit(offsets(data[names[0]], aux, depth, lag))
                    worst_p, worst_q, own = 0, 0, None
                    for n in names:
                        p, q = errors(data[n], aux, depth, lag, T)
                        if n == names[0]:
                            own = (A.p95(p), A.p95(q))
                        else:
                            worst_p, worst_q = max(worst_p, A.p95(p)), max(worst_q, A.p95(q))
                    key = (worst_q, worst_p)
                    if best is None or key < best[0]:
                        best = (key, depth, lag, own)
            (wq, wp), depth, lag, own = best
            chain = f"W*{CHAIN[aux]}..{CHAIN[aux]+depth}"
            verdict = "within" if wp <= MM and wq <= DEG else "outside"
            print(f"  best: {chain} lag {lag:+d} serial(s): fitted take {own[0]:.3f} mm / {own[1]:.3f} deg; "
                  f"worst other take {wp:.3f} mm / {wq:.3f} deg ({verdict} {MM} mm / {DEG} deg)")
            # Show the lag profile at the best depth, so a timing offset is visible even when nothing passes.
            prof = []
            for lg in LAGS:
                T = fit(offsets(data[names[0]], aux, depth, lg))
                q = max(A.p95(errors(data[n], aux, depth, lg, T)[1]) for n in names[1:])
                prof.append(f"{lg:+d}:{q:.1f}")
            print(f"  lag profile at {chain} (worst other take, p95 deg): " + " ".join(prof))
