# PINKY_WIP 02C: distribution of the Aux offset's twist about the Aux bone's own z axis (diagnostic only).
# offset(s) = FK(wrist * chain at serial s)^-1 * Aux(s), chain 16..20 for Aux29 and 21..25 for Aux30, raw frames.
# The twist is the signed angle about local z of offset(s) relative to the take's first offset. A fixed transform
# keeps it in one bin; a two-state switch would give two narrow bins. Usage: python -B aux_offset_twist.py <lab>
import math, sys
from pathlib import Path

LAB = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(LAB))
import analyze as A  # noqa: E402

TAKES = ["record_left_3_50233093", "record_left_3_50292281", "pinky_left_3_57238906", "pinky_left_3_57579156",
         "pinky_left_3_57650046", "record_right_3_50359859", "record_right_3_50414062",
         "pinky_right_3_57336812", "pinky_right_3_57511125"]
CHAIN = {"29": 16, "30": 21}


def inverse(p):
    q = A.inv(A.unit(p[3:]))
    v = A.mul(A.mul(q, (0, *[-c for c in p[:3]])), A.inv(q))
    return tuple(v[1:]) + q


for name in TAKES:
    meta, rows, end, problem = A.load(LAB / "runs" / f"{name}.jsonl")
    for r in (0, 1):
        fr = {}
        for x in rows:
            d = x.get(f"driver{r}")
            if d and "serial" in d and d["serial"] not in fr and A.whole(d["raw"]):
                fr[d["serial"]] = d["raw"]
        for aux in ("29", "30"):
            offs = []
            for f in fr.values():
                t = f["1"]
                for i in range(CHAIN[aux], CHAIN[aux] + 5):
                    t = A.compose(t, f[str(i)])
                offs.append(A.compose(inverse(t), f[aux]))
            ref, twist, off_axis = offs[0][3:], [], []
            for o in offs:
                q = A.mul(A.inv(ref), o[3:])
                if q[0] < 0:
                    q = tuple(-v for v in q)
                twist.append(math.degrees(2 * math.atan2(q[3], q[0])))
                off_axis.append(math.degrees(2 * math.atan2(math.hypot(q[1], q[2]), math.hypot(q[0], q[3]))))
            bins = {}
            for a in twist:
                b = int(math.floor(a / 10) * 10)
                bins[b] = bins.get(b, 0) + 1
            spread = sorted(twist)
            lo, hi = spread[int(.025 * len(spread))], spread[int(.975 * len(spread)) - 1]
            print(f"{name} R{r} Aux{aux}: {len(offs)} frames, twist about local z 2.5-97.5% {lo:+.1f}..{hi:+.1f} deg, "
                  f"tilt off z p95 {A.p95(off_axis):.2f} deg; 10-deg bins with >=1%: "
                  + " ".join(f"{b:+d}:{n}" for b, n in sorted(bins.items()) if n * 100 >= len(offs)))
