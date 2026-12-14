# PINKY_WIP 02D: what changes, and in which order, around an Aux jump (REVIEW_OPUS_5_5_02C 2, next analysis).
# For each driver sample (by serial) within +-WINDOW ms of the jump: the hand's Animation curl of the row that
# logged it (rows are asynchronous: the curl is the row's own SteamVR read, not the driver frame's), the ring
# 17-19 and pinky 22-24 flexion (signed projection on the open->close axis of the first cycle of a record take
# of the same hand, relative to the first sample shown), and the Aux 29 / Aux 30 twist about their own local z
# axis (offset to the FK chain, relative to the first sample shown; "twist") and of the Aux bone's own rotation
# in its parent (root) frame ("own"), both relative to the first sample shown. Read-only. Usage:
# python -B aux_ring_timeline.py <lab> <record take> <take> <range> <window ms> <serial a> [<serial a> ...]
import math, sys
from pathlib import Path

LAB = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(LAB))
import analyze as A  # noqa: E402

RECORD, TAKE, R, WINDOW = sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
JUMPS = [int(v) for v in sys.argv[6:]]
KEY = f"driver{R}"
FLEX = ("17", "18", "19", "22", "23", "24")
CHAIN = {"29": 16, "30": 21}


def inverse(p):
    q = A.inv(A.unit(p[3:]))
    v = A.mul(A.mul(q, (0, *[-c for c in p[:3]])), A.inv(q))
    return tuple(v[1:]) + q


def offset(f, aux):
    t = f["1"]
    for i in range(CHAIN[aux], CHAIN[aux] + 5):
        t = A.compose(t, f[str(i)])
    return A.compose(inverse(t), f[aux])[3:]


def twist(ref, q):
    d = A.mul(A.inv(A.unit(ref)), A.unit(q))
    if d[0] < 0:
        d = tuple(-v for v in d)
    return math.degrees(2 * math.atan2(d[3], d[0]))


def signed(ref, q, u):
    d = A.mul(A.inv(A.unit(ref)), A.unit(q))
    dot = sum(x * y for x, y in zip(u, d[1:]))
    return math.degrees(2 * math.atan2(dot if d[0] >= 0 else -dot, abs(d[0])))


meta, rec, _, _ = A.load(LAB / "runs" / f"{RECORD}.jsonl")
h = [[x[KEY]["raw"] for x in w] for w in A.holds(rec, KEY)]
axes = {}
for j in FLEX:
    a, b = A.center([f[j][3:] for f in h[0]]), A.center([f[j][3:] for f in h[1]])
    q = A.mul(A.inv(a), b)
    n = math.hypot(*q[1:])
    axes[j] = [(1 if q[0] >= 0 else -1) * v / n for v in q[1:]]

meta2, rows, _, _ = A.load(LAB / "runs" / f"{TAKE}.jsonl")
assert meta2["hand"] == meta["hand"], "record and take must be the same hand"
frames = {}
for x in rows:
    d = x.get(KEY)
    if d and "serial" in d and d["serial"] not in frames and A.whole(d["raw"]):
        frames[d["serial"]] = (d, x)
for a in JUMPS:
    centre = frames[a][0]["ms"]
    sel = [s for s in sorted(frames) if abs(frames[s][0]["ms"] - centre) <= WINDOW]
    f0 = frames[sel[0]][0]["raw"]
    o29, o30 = offset(f0, "29"), offset(f0, "30")
    print(f"== {TAKE} R{R} around serial {a}->{a + 1} (ms {centre}); {len(sel)} samples, "
          f"serials {sel[0]}..{sel[-1]} ({sel[-1] - sel[0] + 1 - len(sel)} never logged)")
    print("  serial    ms  row t | Animation curl thumb..pinky | ring 17 18 19 | pinky 22 23 24 | "
          "Aux29 step twist own | Aux30 step twist own")
    prev = None
    for s in sel:
        d, x = frames[s]
        f = d["raw"]
        curl = x.get("animation", {}).get("curl")
        cs = " ".join(f"{c:.3f}" for c in curl) if curl else "  n/a"
        fl = [signed(f0[j][3:], f[j][3:], axes[j]) for j in FLEX]
        st = [A.dist(prev[k][3:], f[k][3:]) if prev and s - 1 == ps else float("nan") for k in ("29", "30")]
        print(f"  {s:6d} {d['ms']:6d} {x['t']:6d} | {cs} | " + " ".join(f"{v:+6.2f}" for v in fl[:3]) + " | "
              + " ".join(f"{v:+6.2f}" for v in fl[3:]) + f" | {st[0]:6.1f} {twist(o29, offset(f, '29')):+7.1f}"
              + f" {twist(f0['29'][3:], f['29'][3:]):+7.1f} | {st[1]:6.1f} {twist(o30, offset(f, '30')):+7.1f}"
              + f" {twist(f0['30'][3:], f['30'][3:]):+7.1f}" + ("   <-" if s in (a, a + 1) else ""))
        prev, ps = f, s
    print()
