# PINKY_WIP 02C: context of Aux 29/30 rotation jumps above 90 deg (REVIEW_OPUS_5_5_02B 1, next priority).
# Read-only on pinky-lab/runs. Driver frames are matched by serial, never by row: the probe logs a driver frame
# in whichever row polled it, and the application bones in a row come from a separate SteamVR call.
# Usage: python -B aux_jump_context.py <pinky-lab dir>
import math, sys
from pathlib import Path
from statistics import median

LAB = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(LAB))
import analyze as A  # noqa: E402

GROUPS = {
    "record": ["record_left_3_50233093", "record_left_3_50292281", "record_right_3_50359859", "record_right_3_50414062"],
    "pinky": ["pinky_left_3_57238906", "pinky_left_3_57579156", "pinky_left_3_57650046",
              "pinky_right_3_57336812", "pinky_right_3_57511125"],  # 57433828 had no finger input (void)
}
JUMP = 90       # same report limit as analyze.MAX_STEP
STILL = 5       # own finger: every joint within 5 deg across the pair and over +-100 ms counts as still
FINGER = {"29": [str(i) for i in range(16, 21)], "30": [str(i) for i in range(21, 26)]}  # ring for 29, pinky for 30


def rot_axis(qa, qb):
    """Angle (deg) and unit axis of qa^-1 * qb, i.e. the step in qa's own frame; sign-invariant."""
    q = A.mul(A.inv(A.unit(qa)), A.unit(qb))
    if q[0] < 0:
        q = tuple(-v for v in q)
    s = math.hypot(*q[1:])
    return math.degrees(2 * math.atan2(s, q[0])), (tuple(v / s for v in q[1:]) if s > 1e-12 else (0., 0., 0.))


def frames_of(rows, key):
    """serial -> (driver frame, first row t, row index)."""
    out = {}
    for n, x in enumerate(rows):
        d = x.get(key)
        if d and "serial" in d and d["serial"] not in out:
            out[d["serial"]] = (d, x["t"], n)
    return out


def finger_gap(a, b, aux="30"):
    return max(A.dist(a[i][3:], b[i][3:]) for i in FINGER[aux])


def near(frames, serials, ms, side):
    """The valid frame nearest to ms on the given side (-1 before, +1 after), by driver ms."""
    pick = None
    for s in serials:
        d = frames[s][0]
        if not A.whole(d["raw"]):
            continue
        if side < 0 and d["ms"] <= ms and (pick is None or d["ms"] >= frames[pick][0]["ms"]):
            pick = s
        if side > 0 and d["ms"] >= ms and (pick is None or d["ms"] < frames[pick][0]["ms"]):
            pick = s
    return pick


def app_step(rows, n_a, n_b, key, aux):
    """Application Aux before the row that logged serial a and after the row that logged serial b (async)."""
    before = [x for x in rows[max(0, n_a - 3):n_a + 1] if A.whole(x.get(key))]
    after = [x for x in rows[n_b:n_b + 6] if A.whole(x.get(key))]
    if not before or not after:
        return None
    worst = max(A.dist(before[-1][key][aux][3:], y[key][aux][3:]) for y in after)
    return worst, before[-1]["t"], after[-1]["t"]


summary = []
for group, names in GROUPS.items():
    print(f"===== {group}")
    for name in names:
        meta, rows, end, problem = A.load(LAB / "runs" / f"{name}.jsonl")
        for r in (0, 1):
            key, app = f"driver{r}", f"app{r}"
            frames = frames_of(rows, key)
            serials = sorted(frames)
            valid = [s for s in serials if A.whole(frames[s][0]["raw"])]
            span = serials[-1] - serials[0] + 1 if serials else 0
            pairs = [(a, a + 1) for a in valid if a + 1 in frames and A.whole(frames[a + 1][0]["raw"])]
            counts = {}
            events = []
            for aux in ("29", "30"):
                big = 0
                for a, b in pairs:
                    fa, fb = frames[a][0], frames[b][0]
                    step = A.dist(fa["raw"][aux][3:], fb["raw"][aux][3:])
                    if step <= JUMP:
                        continue
                    big += 1
                    events.append((aux, a, b, step))
                counts[aux] = big
                sent_big = sum(1 for a, b in pairs if A.whole(frames[a][0]["sent"]) and A.whole(frames[b][0]["sent"])
                               and A.dist(frames[a][0]["sent"][aux][3:], frames[b][0]["sent"][aux][3:]) > JUMP)
                counts["sent" + aux] = sent_big
            print(f"{name} R{r}: serials {serials[0]}-{serials[-1]} ({len(serials)} logged of {span}, "
                  f"{span - len(serials)} never logged, {len(serials) - len(valid)} invalid raw), "
                  f"consecutive valid pairs {len(pairs)}; raw jumps > {JUMP}: Aux29 {counts['29']}, Aux30 {counts['30']}; "
                  f"sent jumps: Aux29 {counts['sent29']}, Aux30 {counts['sent30']}")
            for aux, a, b, step in events:
                (fa, ta, na), (fb, tb, nb) = frames[a], frames[b]
                ra, rb = fa["raw"], fb["raw"]
                ang, ax = rot_axis(ra[aux][3:], rb[aux][3:])
                fing = finger_gap(ra, rb, aux)
                pinky = finger_gap(ra, rb, "30")
                pa, pb = near(frames, valid, fa["ms"] - 100, -1), near(frames, valid, fb["ms"] + 100, +1)
                around = finger_gap(frames[pa][0]["raw"], frames[pb][0]["raw"], aux) if pa and pb else None
                still = fing <= STILL and around is not None and around <= STILL
                wrist_mm = 1000 * math.dist(ra["1"][:3], rb["1"][:3])
                wrist_deg = A.dist(ra["1"][3:], rb["1"][3:])
                aux_mm = 1000 * math.dist(ra[aux][:3], rb[aux][:3])
                other = "30" if aux == "29" else "29"
                other_step = A.dist(ra[other][3:], rb[other][3:])
                back = []
                for k in (2, 3, 4):
                    f = frames.get(a + k)
                    back.append(None if not f or not A.whole(f[0]["raw"]) else A.dist(ra[aux][3:], f[0]["raw"][aux][3:]))
                sent = (A.dist(fa["sent"][aux][3:], fb["sent"][aux][3:])
                        if A.whole(fa["sent"]) and A.whole(fb["sent"]) else None)
                appst = app_step(rows, na, nb, app, aux)
                stage = next((x["stage"] for x in rows if x["t"] >= fb["ms"]), None)
                summary.append(dict(group=group, name=name, r=r, aux=aux, still=still, fing=fing, step=step,
                                    pinky=pinky))
                print(f"  Aux{aux} {a}->{b} ms {fa['ms']}->{fb['ms']} (rows t {ta}/{tb}, stage {stage}): step {step:.3f} deg, "
                      f"axis (local) {ax[0]:+.3f} {ax[1]:+.3f} {ax[2]:+.3f}, Aux pos {aux_mm:.3f} mm; "
                      f"Aux{other} {other_step:.3f} deg; {'16-20' if aux == '29' else '21-25'} pair {fing:.3f} / +-100 ms "
                      f"{'n/a' if around is None else f'{around:.3f}'} deg ({'still' if still else 'moving'}); "
                      f"wrist {wrist_mm:.3f} mm / {wrist_deg:.3f} deg; sent step "
                      f"{'n/a' if sent is None else f'{sent:.3f}'}; app step "
                      f"{'n/a' if appst is None else f'{appst[0]:.3f} (rows t {appst[1]}..{appst[2]})'}; "
                      f"vs serial a at +2/+3/+4: " + " / ".join('missing' if v is None else f'{v:.1f}' for v in back))

print("\n===== totals (raw, consecutive serials)")
for group in GROUPS:
    for r in (0, 1):
        for aux in ("29", "30"):
            ev = [e for e in summary if e["group"] == group and e["r"] == r and e["aux"] == aux]
            st = [e for e in ev if e["still"]]
            pair = [e for e in ev if e["pinky"] <= STILL]
            own = "16-20" if aux == "29" else "21-25"
            print(f"{group} R{r} Aux{aux}: {len(ev)} jump(s); 21-25 <= {STILL} deg across the pair {len(pair)}; "
                  f"own finger {own} still (pair and +-100 ms <= {STILL} deg) {len(st)}"
                  + (f", step median {median(e['step'] for e in ev):.1f} deg" if ev else ""))
