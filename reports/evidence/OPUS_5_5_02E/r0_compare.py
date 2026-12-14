# PINKY_WIP 02E: right Range 0 capture, the passing take compared with the failing ones (REVIEW_OPUS_5_5_02D 4.3).
# Takes: 57336812 (02B, R0 1/3), 57511125 (02B, R0 3/3), 1506984 (02D, R0 0/3). Nothing is re-judged: the formal
# holds (1.5-3.75 s of each 4 s stage) and limits are those of analyze.py, and no failed pair is taken back.
# Per hold: medians of the hand's Animation curls (thumb, index, middle, ring, pinky), and the signed flexion of
# ring 17-19 and pinky 22-24 (Range 0 raw, each joint projected on the right record 50359859 cycle 1 open->close
# axis, from that record's open hold, summed over the three joints; larger = more closed).
# "Visible at A" = what hold 0 alone shows (it is available before the first close). "Needs B/C" = what only a
# later hold can show. Settle = first row after the stage starts from which ring and pinky stay within 5 deg of
# that hold's representative pose for 250 ms (a description of the movement, not a response time).
# Usage: python -B r0_compare.py <pinky-lab dir>
import sys
from statistics import median
import aux_common as C

A = C.setup(sys.argv[1])
TAKES = [("pinky_right_3_57336812", "02B R0 1/3"), ("pinky_right_3_57511125", "02B R0 3/3"),
         ("pinky_right_3_1506984", "02D R0 0/3")]
RING, PINKY = ("17", "18", "19"), ("22", "23", "24")
KEY = "driver0"

_, rec, _, _ = A.load(C.LAB / "runs" / "record_right_3_50359859.jsonl")
rh = [[x[KEY]["raw"] for x in w] for w in A.holds(rec, KEY)]
ref = {j: A.center([f[j][3:] for f in rh[0]]) for j in RING + PINKY}
ax = {}
for j in RING + PINKY:
    b = A.center([f[j][3:] for f in rh[1]])
    q = A.mul(A.inv(ref[j]), b)
    n = sum(v * v for v in q[1:]) ** .5
    ax[j] = [(1 if q[0] >= 0 else -1) * v / n for v in q[1:]]


def flexion(frame, joints):
    return sum(C.turn(ref[j], frame[j][3:], ax[j]) for j in joints)


def curls(rows):
    c = [x["animation"]["curl"] for x in rows if x.get("animation") and x["animation"].get("curl")]
    return [median(v[i] for v in c) for i in range(5)] if c else [float("nan")] * 5


def settle(rows, k, rep):
    start = 4000 * k
    sel = [x for x in rows if start <= x["t"] < start + 4000 and KEY in x and A.whole(x[KEY]["raw"])]
    ok = [max(A.joint_gap(x[KEY]["raw"], rep, PINKY), A.joint_gap(x[KEY]["raw"], rep, RING)) <= 5 for x in sel]
    for i, x in enumerate(sel):
        if all(ok[j] for j in range(i, len(sel)) if sel[j]["t"] < x["t"] + 250) and ok[i]:
            return x["t"] - start
    return None


print("take | hold | curl thumb/index/middle/ring/pinky | R0 ring flex | R0 pinky flex | R0 ring spread in hold | settle ms")
summary = {}
for name, label in TAKES:
    _, rows, _, _ = A.load(C.LAB / "runs" / f"{name}.jsonl")
    hs = A.holds(rows, KEY)
    per = []
    for k, w in enumerate(hs):
        raw = [x[KEY]["raw"] for x in w]
        rep = A.represent(raw)
        ring = [flexion(f, RING) for f in raw]
        pk = [flexion(f, PINKY) for f in raw]
        cu = curls(w)
        st = settle(rows, k, rep)
        per.append((cu, median(ring), median(pk), max(ring) - min(ring), st))
        print(f"{name.split('_3_')[1]} ({label}) | {k} {'ABABABA'[k]} | " + "/".join(f"{v:.3f}" for v in cu) +
              f" | {median(ring):+.2f} | {median(pk):+.2f} | {max(ring) - min(ring):.2f} | {st if st is not None else 'never'}")
    summary[name] = per

print("\nVisible at A (hold 0 only) vs needs B/C")
for name, label in TAKES:
    per = summary[name]
    a0 = per[0]
    opens, closes = [per[k] for k in (0, 2, 4, 6)], [per[k] for k in (1, 3, 5)]
    ring_follow = max(c[1] for c in closes) - min(o[1] for o in opens)
    print(f"{name.split('_3_')[1]} ({label}): at A0 curl ring {a0[0][3]:.3f}, pinky {a0[0][4]:.3f}, R0 ring flex "
          f"{a0[1]:+.2f}, R0 pinky flex {a0[2]:+.2f} | over the take: ring curl open {min(o[0][3] for o in opens):.3f}.."
          f"{max(o[0][3] for o in opens):.3f} / closed {min(c[0][3] for c in closes):.3f}..{max(c[0][3] for c in closes):.3f}; "
          f"pinky curl open {min(o[0][4] for o in opens):.3f}..{max(o[0][4] for o in opens):.3f} / closed "
          f"{min(c[0][4] for c in closes):.3f}..{max(c[0][4] for c in closes):.3f}; R0 ring flex open "
          f"{min(o[1] for o in opens):+.2f}..{max(o[1] for o in opens):+.2f} / closed {min(c[1] for c in closes):+.2f}.."
          f"{max(c[1] for c in closes):+.2f} (closed max - open min {ring_follow:+.2f})")
