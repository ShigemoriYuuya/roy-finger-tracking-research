# PINKY_WIP 02E: shared helpers for the offline Aux analyses (REVIEW_OPUS_5_5_02D 4.1-4.2). No VR API.
# Poses are [x, y, z, qw, qx, qy, qz] in the parent's space; Aux 29/30 and the wrist (1) have parent 0.
import math
import sys
from pathlib import Path

LAB = None
A = None


def setup(lab):
    global LAB, A
    LAB = Path(lab).resolve()
    sys.path.insert(0, str(LAB))
    import analyze  # noqa: E402
    A = analyze
    return A


# Old 9 takes (02C/02D exploration) and the one added in 02D. All are exploration data (none is independent).
OLD = {
    "left": ["record_left_3_50233093", "record_left_3_50292281",
             "pinky_left_3_57238906", "pinky_left_3_57579156", "pinky_left_3_57650046"],
    "right": ["record_right_3_50359859", "record_right_3_50414062",
              "pinky_right_3_57336812", "pinky_right_3_57511125"],
}
NEW = {"right": ["pinky_right_3_1506984"]}
FINGER = {"29": ("17", "18", "19"), "30": ("22", "23", "24")}
CHAIN = {"29": 16, "30": 21}
NAME = {"29": "ring", "30": "pinky"}
Z = (0., 0., 1.)


def inverse(p):
    q = A.inv(A.unit(p[3:]))
    v = A.mul(A.mul(q, (0, *[-c for c in p[:3]])), A.inv(q))
    return tuple(v[1:]) + q


def chain(f, aux):
    """FK of wrist * finger chain (5 bones) in root space: the Aux's finger tip frame."""
    t = f["1"]
    for i in range(CHAIN[aux], CHAIN[aux] + 5):
        t = A.compose(t, f[str(i)])
    return t


def offset(f, aux):
    """Full Aux pose in the FK tip frame: inv(FK) * Aux."""
    return A.compose(inverse(chain(f, aux)), f[aux])


def turn(ref, q, u):
    d = A.mul(A.inv(A.unit(ref)), A.unit(q))
    dot = sum(x * y for x, y in zip(u, d[1:]))
    return math.degrees(2 * math.atan2(dot if d[0] >= 0 else -dot, abs(d[0])))


def frames(name, key):
    """serial -> driver record (first valid row that logged it)."""
    meta, rows, _, _ = A.load(LAB / "runs" / f"{name}.jsonl")
    fr = {}
    for x in rows:
        d = x.get(key)
        if d and "serial" in d and d["serial"] not in fr and A.whole(d["raw"]):
            fr[d["serial"]] = d
    return rows, fr


def axes(hand, r):
    """Per-joint open->close axes from the hand's first record take, cycle 1 (as in 02D aux_mode.py)."""
    key = f"driver{r}"
    first = OLD[hand][0]
    _, rec, _, _ = A.load(LAB / "runs" / f"{first}.jsonl")
    h = [[x[key]["raw"] for x in w] for w in A.holds(rec, key)]
    out = {}
    for j in FINGER["29"] + FINGER["30"]:
        a, b = A.center([f[j][3:] for f in h[0]]), A.center([f[j][3:] for f in h[1]])
        q = A.mul(A.inv(a), b)
        n = math.hypot(*q[1:])
        out[j] = [(1 if q[0] >= 0 else -1) * v / n for v in q[1:]]
    return out


def flex(fa, fb, aux, ax):
    return sum(turn(fa[j][3:], fb[j][3:], ax[j]) for j in FINGER[aux])


def pctl(values, p):
    v = sorted(values)
    return v[max(0, math.ceil(p * len(v)) - 1)] if v else float("nan")
