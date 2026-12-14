"""PINKY_WIP: offline analysis of Pinky Lab JSONL. Standard Python 3.10+, no VR API."""
from argparse import ArgumentParser
import json
import math
from pathlib import Path
from statistics import median


def unit(q):
    n = math.hypot(*q)
    if len(q) != 4 or not math.isfinite(n) or n < 1e-8:
        raise ValueError("Invalid quaternion")
    return tuple(x / n for x in q)


def mul(a, b):
    w, x, y, z = a
    r, i, j, k = b
    return (w*r-x*i-y*j-z*k, w*i+x*r+y*k-z*j, w*j-x*k+y*r+z*i, w*k+x*j-y*i+z*r)


def inv(q):
    return (q[0], -q[1], -q[2], -q[3])


def dist(a, b):
    # Quaternion signs encode the same rotation.
    q = mul(inv(unit(a)), unit(b))
    return math.degrees(2*math.atan2(math.hypot(*q[1:]), abs(q[0])))


def compose(a, b):
    q = unit(a[3:])
    v = mul(mul(q, (0, *b[:3])), inv(q))
    return tuple(a[i]+v[i+1] for i in range(3)) + unit(mul(q, unit(b[3:])))


def p95(values):
    values = sorted(values)
    if not values:
        raise ValueError("p95 of an empty sample")
    return values[math.ceil(.95*len(values))-1]


# PINKY_WIP: Aux FK gate from DESIGN.md 4.3 / PHASE0.md 4. One take only; the 2-take rule is manual.
MIN_AUX_FRAMES = 300
MAX_INVALID_PERCENT = 1  # compared as integers: invalid * 100 <= total * 1
# PINKY_WIP R3: application A/B must sit on the sent A/B side. +1 same order, 0 indistinguishable,
# -1 reversed. Provisional threshold, see reports/OPUS_5_5_01A_PHASE0_FIXES.md.
MIN_ORDER = .5
PINKY_JOINTS = ("22", "23", "24")
WHY = {1: "invalid-bone", 2: "not-saved", 4: "wrist-moved", 8: "lapsed"}


def why_text(bits):
    return "|".join(name for bit, name in WHY.items() if bits & bit) or "none"


def center(quats):
    """Sign-aligned component median of unit quaternions, as a representative pose."""
    ref = quats[0]
    aligned = [q if sum(a*b for a, b in zip(ref, q)) >= 0 else [-v for v in q] for q in quats]
    return unit([median(c) for c in zip(*aligned)])


def fits(frames, first, aux):
    errors = {}
    for f in frames:
        for wrist in (False, True):
            t = f["1"] if wrist else (0, 0, 0, 1, 0, 0, 0)
            for i in range(first, first+5):
                t = compose(t, f[str(i)])
                name = ("W*" if wrist else "") + f"{first}..{i}"
                dp, dq = errors.setdefault(name, ([], []))
                dp.append(1000 * math.dist(t[:3], f[str(aux)][:3]))
                dq.append(dist(t[3:], f[str(aux)][3:]))
    return {name: (p95(dp), p95(dq)) for name, (dp, dq) in errors.items()}


def whole(bones):
    return bones and all(bones.get(str(i)) and len(bones[str(i)]) == 7 and
                         all(map(math.isfinite, bones[str(i)])) and
                         .98 < math.hypot(*bones[str(i)][3:]) < 1.02
                         for i in (0, 1, *range(16, 26), 29, 30))


MAX_STEP = 90  # PINKY_WIP 02A: report only; a p95 pass can hide single-frame jumps (REVIEW_OPUS_5_5_02 3.3).


def aux_jumps(rows, key):
    """Count rotation steps above MAX_STEP between driver frames whose serials differ by exactly 1."""
    frames = {}
    for x in rows:
        d = x.get(key)
        if d and "serial" in d and whole(d["raw"]):
            frames.setdefault(d["serial"], d["raw"])
    serials = sorted(frames)
    pairs = [(a, b) for a, b in zip(serials, serials[1:]) if b == a + 1]
    if not pairs:
        print("  Aux steps: no consecutive serials (not evaluated)")
        return
    parts = []
    for aux in ("29", "30"):
        steps = [(dist(frames[a][aux][3:], frames[b][aux][3:]), a, b) for a, b in pairs]
        big = [s for s in steps if s[0] > MAX_STEP]
        worst = max(steps)
        parts.append(f"Aux {aux}: {len(big)} step(s) > {MAX_STEP} deg, max {worst[0]:.1f} at {worst[1]}->{worst[2]}")
    print(f"  Aux steps over {len(pairs)} consecutive serials: " + "; ".join(parts))


def inspect_raw(rows, r):
    key = "driver" + str(r)
    captured = [(x["t"], x[key]["raw"]) for x in rows if key in x]
    good = [(t, f) for t, f in captured if whole(f)]
    print(f"Range {r}: valid raw {len(good)}/{len(captured)}")
    if not good:
        print("  No usable driver frames. Application poses are not raw measurements.")
        return
    frames = [f for t, f in good]
    base = frames[0]
    for i in ("1", "21", "22", "23", "24"):
        q = p95([dist(base[i][3:], f[i][3:]) for f in frames])
        p = p95([math.dist(base[i][:3], f[i][:3])*1000 for f in frames])
        # PINKY_WIP: p95 against the first frame only. A warning to review, never a replay guarantee.
        note = "  WRIST MOVES (p95 vs first frame)" if i == "1" and (p > 1 or q > 2) else ""
        print(f"  {i}: p95 displacement from first {p:.3f} mm, {q:.2f} deg{note}")
    invalid = len(captured) - len(good)
    # PINKY_WIP R5: integer comparison so that exactly 1% passes.
    problems = []
    if len(good) < MIN_AUX_FRAMES:
        problems.append(f"insufficient frames (<{MIN_AUX_FRAMES} valid)")
    if invalid * 100 > len(captured) * MAX_INVALID_PERCENT:
        problems.append(f"invalid rate above {MAX_INVALID_PERCENT}%")
    for first, aux in ((16, 29), (21, 30)):
        print(f"  Aux {aux} p95 by FK candidate (position mm / angle deg), "
              f"{len(good)} valid, invalid {invalid}/{len(captured)} ({100*invalid/len(captured):.2f}%)")
        for name, (mm, deg) in fits(frames, first, aux).items():
            tag = ""
            if mm <= 1 and deg <= 2:
                tag = "  within tolerance, " + ", ".join(problems) if problems else "  candidate"
            print(f"    {name:11s} {mm:8.3f} / {deg:8.3f}{tag}")
    aux_jumps(rows, key)
    windows = [[f for t, f in good if start+1500 <= t < start+3750] for start in range(0, 24000, 4000)]
    if min(map(len, windows)) < 30:
        print("  INCOMPLETE: <30 usable samples in a hold.")
        return
    opened, closed, opened2, closed2, splay, extension = windows
    for i in ("17", "18", "19", "22", "23", "24"):
        a, b = center([f[i][3:] for f in opened]), center([f[i][3:] for f in closed])
        span = dist(a, b)
        if span < .1:
            print(f"  {i}: <0.1 deg span; no usable axis")
            continue
        axis = mul(inv(a), b)
        n = math.hypot(*axis[1:])
        u = [(1 if axis[0] >= 0 else -1) * v/n for v in axis[1:]]

        def project(f):
            q = mul(inv(a), unit(f[i][3:]))
            dot = sum(x*y for x,y in zip(u,q[1:]))
            signed = math.degrees(2*math.atan2(dot if q[0] >= 0 else -dot, abs(q[0])))
            residual = math.degrees(2*math.asin(min(1, math.hypot(*(x-y*dot for x,y in zip(q[1:],u))))))
            return signed, residual

        # Fit only on the first holds. Test on the second holds and negative controls.
        o2, c2 = [[project(f)[0] for f in w] for w in (opened2, closed2)]
        mad = max(.25, *(1.4826*median(abs(v-median(w)) for v in w) for w in (o2,c2)))
        delta = median(c2)-median(o2)
        leak = p95([max(0, project(f)[0]) for f in splay+extension])
        # PINKY_WIP 02A: splay and extension are reported separately (REVIEW_OPUS_5_5_02, consultation 4).
        leak_splay = p95([max(0, project(f)[0]) for f in splay])
        leak_ext = p95([max(0, project(f)[0]) for f in extension])
        slow = [project(f)[1] for t,f in good if t >= 24000]
        # PINKY_WIP: a missing slow segment is unevaluated, never 0 deg.
        off = f"{p95(slow):.2f} deg" if len(slow) >= 30 else "unavailable (<30 slow samples)"
        print(f"  {i}: train={span:.2f} test={delta:.2f} deg SNR={delta/mad:.1f} "
              f"negative-p95={leak/span:.2f} (splay {leak_splay/span:.3f}, extension {leak_ext/span:.3f}) "
              f"off-axis-p95={off}")


# PINKY_WIP 02A: separate no-replay captures (REVIEW_OPUS_5_5_02). They reuse the existing limits only:
# wrist 1 mm / 2 deg, pinky 22-24 at least 10 deg, other Summary curls within .05. No new threshold.
CAPTURES = ("pinky", "splay", "extend")
TRIALS = ("trial", "trialr0")  # PINKY_WIP 02C: trialr0 is the right-hand Range 0 trial (REVIEW_OPUS_5_5_02B 2.3)
WRIST_MM, WRIST_DEG, MIN_PINKY_DEG, MAX_CONTROL = 1, 2, 10, .05
# PINKY_WIP 02A1: provisional, for the pinky precheck only (REVIEW_OPUS_5_5_02A 2). Trial pass/fail is unchanged.
MAX_RING_DEG = 5       # ring 17-19 may move at most this much between A and B (Summary curls miss R0 ring coupling)
MAX_END_GAP_MS = 150   # the end candidate must be observed less than this before the stage ends
# PINKY_WIP 02B: provisional, from REVIEW_OPUS_5_5_02A1 1 (same width as the stillness limit). Precheck only.
MAX_RETURN_DEG = 5     # the return hold C must come back within this of A (pinky 22-24)
MAX_END_CENTRE_DEG = 5 # each end candidate must stay within this of its own hold's representative pose
# PINKY_WIP 02C (REVIEW_OPUS_5_5_02B 2.2): the precheck must also see the direction of the A/B difference.
# Reuses the trial's Summary limit (Animation pinky curl B-A at least .20); no new threshold.
MIN_DIRECTION = .20    # Animation pinky curl: B above A and above C by at least this (per hand, direction only)
RING_JOINTS = ("17", "18", "19")


def holds(rows, key):
    """Valid raw frames of the seven 4 s holds (1.5-3.75 s of each), with the matching rows."""
    out = []
    for start in range(0, 28000, 4000):
        sel = [x for x in rows if start+1500 <= x["t"] < start+3750 and key in x and whole(x[key]["raw"])]
        out.append(sel)
    return out


def last_saved(rows, key, start):
    """The last valid raw frame of a 4 s stage, as a trial would save it."""
    sel = [x[key]["raw"] for x in rows if start <= x["t"] < start+4000 and key in x and whole(x[key]["raw"])]
    return sel[-1] if sel else None


def end_candidate(rows, key, start):
    """PINKY_WIP 02A1: estimate of the pose a trial would save for this stage: the last valid driver frame.

    Only an estimate. The driver updates its saved pose on every frame, including frames the probe never
    logs, so the final judgement must use the pose that was actually sent. Returns (frame, ms, serial, gap, t)
    where gap is the time from that frame to the end of the stage and t the row that first logged it;
    None if there is no valid frame.
    PINKY_WIP 02B (REVIEW_OPUS_5_5_02A1 1): frames are assigned to the stage by driver ms only, and the
    largest valid serial wins. A frame logged in a row of the next stage still belongs to its own stage.
    """
    end = start + 4000
    seen = {}
    for x in rows:
        d = x.get(key)
        if d and start <= d["ms"] < end and whole(d["raw"]):
            seen.setdefault(d["serial"], (d, x["t"]))
    if not seen:
        return None
    d, t = seen[max(seen)]
    return d["raw"], d["ms"], d["serial"], end - d["ms"], t


def same_wrist(a, b):
    return 1000*math.dist(a[:3], b[:3]) <= WRIST_MM and dist(a[3:], b[3:]) <= WRIST_DEG


def joint_gap(a, b, joints):
    """Largest joint rotation difference between two poses (deg)."""
    return max(dist(a[i][3:], b[i][3:]) for i in joints)


def represent(frames):
    """Representative pose of a hold: per bone, the per-component median of sign-aligned quaternions,
    normalized (center)."""
    return {i: [0, 0, 0, *center([f[i][3:] for f in frames])] for i in PINKY_JOINTS + RING_JOINTS}


def pinky_check(rows, r):
    """R0/R1 precheck for a single-range trial with a pinky-only A/B (stages A,B,A,B,A,B,A).

    PINKY_WIP 02A1 (REVIEW_OPUS_5_5_02A 2): a pair counts only if, for both the hold centre and the end
    candidates, pinky 22-24 differs by at least 10 deg and ring 17-19 by at most 5 deg; the end candidates
    were seen less than 150 ms before their stage ended; every sent wrist in the A, B and following A hold
    matches both raw end-candidate wrists within 1 mm / 2 deg (as channel.hpp compares saved raw with sent).
    PINKY_WIP 02B (REVIEW_OPUS_5_5_02A1 1): the following hold C must return to A: pinky 22-24 at least
    10 deg from B and at most 5 deg from A. Ring 17-19 and the other four Animation curl medians are compared
    over every combination of A, B and C (at most 5 deg / .05); a hold with fewer than 30 Animation samples
    makes the pair not measurable. Each end candidate must lie within 5 deg (pinky 22-24 and ring 17-19) of
    its own hold's representative pose, which excludes ends that swapped to the other side.
    PINKY_WIP 02C (REVIEW_OPUS_5_5_02B 2.2 and 3): the bone checks are symmetric, so the direction is checked
    separately: the hand's Animation pinky curl median must be higher in B than in A and in C by at least .20.
    This only confirms which hold is open; a per-hand curl is never read as an R0 effect. Values next to a
    limit are printed unrounded (4 decimals) with the hold pair that exceeds it.
    """
    key = "driver" + str(r)
    h = holds(rows, key)
    if min(map(len, h)) < 30:
        print(f"Range {r}: not measurable (<30 valid raw frames in a hold)")
        return
    met = 0
    for n, (ia, ib, ic) in enumerate(((0, 1, 2), (2, 3, 4), (4, 5, 6)), 1):
        why, unmeasured = [], []
        A, B, C = ([x[key]["raw"] for x in h[k]] for k in (ia, ib, ic))
        ra, rb, rc = represent(A), represent(B), represent(C)
        ea, eb = end_candidate(rows, key, 4000*ia), end_candidate(rows, key, 4000*ib)
        centre_pinky = joint_gap(ra, rb, PINKY_JOINTS)
        rings = {name: joint_gap(p, q, RING_JOINTS) for name, p, q in (("A-B", ra, rb), ("A-C", ra, rc), ("B-C", rb, rc))}
        over = [name for name, v in rings.items() if v > MAX_RING_DEG]
        if centre_pinky < MIN_PINKY_DEG:
            why.append("centre pinky below 10 deg")
        if over:
            why.append("ring moves with the pinky (centre " + ", ".join(over) + ")")
        text = (f"centre pinky {centre_pinky:.2f} / ring " + " / ".join(f"{k} {v:.4f}" for k, v in rings.items()) +
                " deg")
        if ea is None or eb is None:
            why.append("end candidate missing")
            text += ", end candidates missing"
        else:
            (sa, ma, na, ga, ta), (sb, mb, nb, gb, tb) = ea, eb
            end_pinky, end_ring = joint_gap(sa, sb, PINKY_JOINTS), joint_gap(sa, sb, RING_JOINTS)
            own = [max(joint_gap(s_, c_, PINKY_JOINTS), joint_gap(s_, c_, RING_JOINTS))
                   for s_, c_ in ((sa, ra), (sb, rb))]
            text += (f"; end A ms {ma} serial {na} row t {ta} ({ga} ms before stage end), end B ms {mb} "
                     f"serial {nb} row t {tb} ({gb} ms before stage end), end pinky {end_pinky:.2f} / ring "
                     f"{end_ring:.4f} deg, end vs own centre A {own[0]:.4f} / B {own[1]:.4f} deg, "
                     f"end wrist A-B {1000*math.dist(sa['1'][:3], sb['1'][:3]):.3f} mm / "
                     f"{dist(sa['1'][3:], sb['1'][3:]):.2f} deg")
            if max(ga, gb) >= MAX_END_GAP_MS:
                why.append("end not confirmed (no valid frame in the last 150 ms of the stage)")
            if end_pinky < MIN_PINKY_DEG:
                why.append("end pinky below 10 deg")
            if end_ring > MAX_RING_DEG:
                why.append("ring moves with the pinky (end)")
            if max(own) > MAX_END_CENTRE_DEG:
                why.append("end leaves its own hold (more than 5 deg from the representative pose)")
            def matching(k):
                # An invalid sent wrist counts as a mismatch, as the driver refuses such a frame.
                return sum(whole(x[key]["sent"]) and same_wrist(x[key]["sent"]["1"], sa["1"]) and
                           same_wrist(x[key]["sent"]["1"], sb["1"]) for x in h[k])
            hold_rows = len(h[ia]) + len(h[ib])
            both, back = matching(ia) + matching(ib), matching(ic)
            text += f", sent wrist matching both ends: A+B {both}/{hold_rows}, return {back}/{len(h[ic])}"
            if both != hold_rows:
                why.append("sent wrist leaves the saved wrists")
            if back != len(h[ic]):
                why.append("return does not match (wrist)")
        away, home = joint_gap(rc, rb, PINKY_JOINTS), joint_gap(rc, ra, PINKY_JOINTS)
        text += f", return pinky vs B {away:.2f} / vs A {home:.4f} deg"
        if away < MIN_PINKY_DEG:
            why.append("return does not match (pinky stays near B)")
        if home > MAX_RETURN_DEG:
            why.append("return does not match (pinky more than 5 deg from A)")
        curls = {k: [[x["animation"]["curl"][i] for x in h[k] if x["animation"]["curl"] is not None]
                     for i in range(5)] for k in (ia, ib, ic)}
        if all(len(c) >= 30 for k in curls for c in curls[k]):
            med = {k: [median(c) for c in curls[k]] for k in curls}
            controls = max(abs(med[p][i] - med[q][i]) for p, q in ((ia, ib), (ia, ic), (ib, ic)) for i in range(4))
            text += f", other curls {controls:.4f} (over A, B and C)"
            if controls > MAX_CONTROL:
                why.append("other fingers not stable (Summary curls)")
            ba, bc = med[ib][4] - med[ia][4], med[ib][4] - med[ic][4]
            text += f", direction (Animation pinky curl) B-A {ba:.4f} / B-C {bc:.4f}"
            if ba < MIN_DIRECTION or bc < MIN_DIRECTION:
                why.append("direction not confirmed (B must be closed and A, C open by Animation pinky curl .20)")
        else:
            text += ", other curls unavailable"
            unmeasured.append("fewer than 30 Animation samples in a hold")
        met += not why and not unmeasured
        print(f"  pair {n}: {text}")
        if unmeasured:
            status = "not measurable: " + "; ".join(unmeasured) + ("; also excluded: " + "; ".join(why) if why else "")
        else:
            status = "meets precheck" if not why else "excluded: " + "; ".join(why)
        print(f"    {status}")
    print(f"Range {r}: {met}/3 pairs meet the precheck (all three are needed before proposing a single-range "
          f"trial; end candidates are estimates, the final check uses the pose actually sent)")


def isolate_check(rows, r, kind):
    """Separate splay or extension: open, close, open, target, open, target, open."""
    key = "driver" + str(r)
    h = [[x[key]["raw"] for x in w] for w in holds(rows, key)]
    if min(map(len, h)) < 30:
        print(f"Range {r}: not measurable (<30 valid raw frames in a hold)")
        return
    opened, closed, target = h[0], h[1], h[3] + h[5]
    neutral = h[2] + h[4] + h[6]
    print(f"Range {r}: {kind} (confirm that both actions were made; an action not made is not 'no leak'), "
          f"wrist p95 vs open {p95([1000*math.dist(h[0][0]['1'][:3], f['1'][:3]) for f in target]):.3f} mm")
    for i in ("17", "18", "19", "22", "23", "24"):
        a, b = center([f[i][3:] for f in opened]), center([f[i][3:] for f in closed])
        span = dist(a, b)
        if span < .1:
            print(f"  {i}: <0.1 deg span; no usable axis")
            continue
        axis = mul(inv(a), b)
        n = math.hypot(*axis[1:])
        u = [(1 if axis[0] >= 0 else -1) * v/n for v in axis[1:]]

        def signed(f):
            q = mul(inv(a), unit(f[i][3:]))
            dot = sum(x*y for x, y in zip(u, q[1:]))
            return math.degrees(2*math.atan2(dot if q[0] >= 0 else -dot, abs(q[0])))
        base = center([f[i][3:] for f in neutral])
        moved = median(dist(base, f[i][3:]) for f in target)
        leak = p95([max(0, signed(f)) for f in target])
        # PINKY_WIP 02A1: each of the two actions separately (REVIEW_OPUS_5_5_02A 5.3). A small movement is not
        # read as "no leak": whether the action was actually made is confirmed by the author and the recording.
        each = ", ".join(f"action {n} (hold {k+1}) moved {median(dist(base, f[i][3:]) for f in h[k]):.2f} / leak "
                         f"{p95([max(0, signed(f)) for f in h[k]])/span:.3f}" for n, k in ((1, 3), (2, 5)))
        print(f"  {i}: span={span:.2f} deg, {kind} moved {moved:.2f} deg from neutral, positive leak p95 "
              f"{leak/span:.3f} of span; {each}")


def compare(rows, mask):
    if mask not in (1, 2, 3):
        raise ValueError("Invalid mask")
    ranges = [str(r) for r in (0,1) if mask & (1 << r)]
    # PINKY_WIP: a refused replay may never reach the log as its own frame. Any refusal voids the take.
    drivers = [x["driver"+r] for x in rows for r in ranges if "driver"+r in x]
    if any("refused" not in d or "lapses" not in d for d in drivers):
        return [], "driver frames without refusal or lapse counters"
    refused = max((d["refused"] for d in drivers), default=0)
    if refused:
        return [], f"replay refused on {refused} driver frame(s)"
    # PINKY_WIP R1: a session that resumed after its lease lapsed is void.
    lapses = max((d["lapses"] for d in drivers), default=0)
    if lapses:
        return [], f"lease lapsed {lapses} time(s)"
    windows = []
    for stage in range(20):
        mode = 4 if stage % 4 in (0, 3) else 5
        w = [x for x in rows if x["stage"] == stage and x["mode"] == mode and
             500 <= x["age"] < 1900 and x["animation"]["curl"] is not None]
        if len(w) < 30:
            return [], f"stage {stage}: <30 animation samples"
        for r in ranges:
            if sum(1 for x in w if x.get("driver"+r, {}).get("applied") == mode and
                   whole(x["driver"+r]["raw"]) and whole(x["driver"+r]["sent"]) and
                   whole(x["app"+r])) < 20:
                return [], f"stage {stage}, range {r}: <20 matched frames"
        windows.append(w)

    def curl(w, key, i=4):
        values = [x[key]["curl"][i] for x in w if x[key]["curl"] is not None]
        return median(values) if len(values) >= 30 else None

    def poses(w, r, source):
        for x in w:
            driver = x.get("driver"+r)
            if driver and driver["applied"] == x["mode"]:
                pose = driver[source] if source != "app" else x["app"+r]
                if whole(pose):
                    yield pose

    def angles(a, b, r, source):
        A, B = list(poses(a, r, source)), list(poses(b, r, source))
        return max(median(dist(x[i][3:], y[i][3:]) for x,y in zip(A,B)) for i in PINKY_JOINTS)

    def order(a, b, r):
        # PINKY_WIP R3: compare representative app and sent poses of the same range and pair.
        rep = {(w, source): {i: center([p[i][3:] for p in poses(win, r, source)]) for i in PINKY_JOINTS}
               for w, win in (("A", a), ("B", b)) for source in ("sent", "app")}
        sa, sb, aa, ab = rep["A", "sent"], rep["B", "sent"], rep["A", "app"], rep["B", "app"]
        same = sum(dist(aa[i], sa[i]) + dist(ab[i], sb[i]) for i in PINKY_JOINTS)
        cross = sum(dist(aa[i], sb[i]) + dist(ab[i], sa[i]) for i in PINKY_JOINTS)
        span = sum(dist(sa[i], sb[i]) for i in PINKY_JOINTS)
        return (cross - same) / (2 * span) if span > 1e-6 else 0.

    def sides(a, b, r):
        # PINKY_WIP 02A: how much nearer each app pose is to its own sent side (deg, summed over 22-24).
        rep = {(w, source): {i: center([p[i][3:] for p in poses(win, r, source)]) for i in PINKY_JOINTS}
               for w, win in (("A", a), ("B", b)) for source in ("sent", "app")}
        sa, sb, aa, ab = rep["A", "sent"], rep["B", "sent"], rep["A", "app"], rep["B", "app"]
        return (sum(dist(aa[i], sb[i]) - dist(aa[i], sa[i]) for i in PINKY_JOINTS),
                sum(dist(ab[i], sa[i]) - dist(ab[i], sb[i]) for i in PINKY_JOINTS))

    pairs = []
    for n in range(10):
        a, b = windows[2*n:2*n+2]
        if n % 2:
            a, b = b, a
        da, db = curl(a, "device"), curl(b, "device")
        pairs.append(dict(pair=n+1, animation=curl(b,"animation")-curl(a,"animation"),
                          device=None if da is None or db is None else db-da,
                          controls=max(abs(curl(b,"animation",i)-curl(a,"animation",i)) for i in range(4)),
                          raw=max(angles(a,b,r,"raw") for r in ranges),
                          sent=min(angles(a,b,r,"sent") for r in ranges),
                          app=min(angles(a,b,r,"app") for r in ranges),
                          order=min(order(a,b,r) for r in ranges),
                          sideA=min(sides(a,b,r)[0] for r in ranges),
                          sideB=min(sides(a,b,r)[1] for r in ranges)))
    return pairs, None


def r0_control(rows):
    """PINKY_WIP 02C (REVIEW_OPUS_5_5_02B 2.4): Range 1 is not replaced in trialr0; keep its app pose as a control.

    Prints, per pair, the largest 22-24 difference between the representative app1 poses of the A and B
    windows. Summary curls are per hand and the Gesture is judged from the recording, separately.
    """
    print("trialr0: Summary curls are per hand (not Range 0 evidence); judge the Gesture separately from the recording")
    for n in range(10):
        stages = (2*n, 2*n+1) if n % 2 == 0 else (2*n+1, 2*n)
        reps = []
        for stage in stages:
            app = [x["app1"] for x in rows if x["stage"] == stage and 500 <= x["age"] < 1900 and whole(x.get("app1"))]
            reps.append({i: center([p[i][3:] for p in app]) for i in PINKY_JOINTS} if len(app) >= 20 else None)
        if None in reps:
            print(f"  pair {n+1}: app1 control unavailable (<20 valid frames)")
        else:
            gap = max(dist(reps[0][i], reps[1][i]) for i in PINKY_JOINTS)
            print(f"  pair {n+1}: app1 control (Range 1, not replaced) A-B 22-24 max {gap:.4f} deg")


def review_notes(pairs):
    """PINKY_WIP 02A: flag pairs to check in the raw log. Never changes the verdict (REVIEW_OPUS_5_5_01A 2)."""
    notes = []
    for p in pairs:
        why = []
        if abs(p["order"] - MIN_ORDER) < .005:
            why.append(f"order {p['order']!r} is at the {MIN_ORDER} boundary")
        if p.get("sideA", 1) <= 0 or p.get("sideB", 1) <= 0:
            why.append(f"app A/B not nearer its own sent side (sideA {p['sideA']:.3f}, sideB {p['sideB']:.3f} deg)")
        if why:
            notes.append(f"REVIEW pair {p['pair']}: " + "; ".join(why))
    return notes


def verdict(pairs):
    if len(pairs) != 10:
        return "INCOMPLETE"
    replayed = [p for p in pairs if p["controls"] <= .05 and p["raw"] <= 5 and min(p["sent"],p["app"]) >= 10]
    valid = [p for p in replayed if p["order"] >= MIN_ORDER]
    if len(valid) < 9:
        if len(replayed) >= 9:
            return "RETEST: application poses do not follow the sent A/B order (reversed or indistinguishable)"
        return "RETEST: unstable hand or insufficient replay difference"
    passed = sum(p["animation"] >= .20 for p in valid)
    if passed >= 9:
        return "Summary candidate only; verify VRChat and both Aux bones separately"
    if sum(abs(p["animation"]) <= .05 for p in valid) >= 9:
        return "No animation response; repeat before rejecting the approach"
    return "RETEST: inconclusive summary effect"


def load(file):
    """PINKY_WIP: return (meta, rows, end, problem). Only a final end record proves a complete take."""
    meta, rows, end = None, [], None
    with file.open(encoding="utf8") as stream:
        lines = stream.read().split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    for n, line in enumerate(lines, 1):
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            where = "truncated last line" if n == len(lines) else f"malformed line {n}"
            return meta, rows, None, where
        if end is not None:
            return meta, rows, None, f"line {n} after the end record"
        if meta is None:
            meta = value
        elif "end" in value:
            end = value
        else:
            rows.append(value)
    if meta is None:
        return None, [], None, "empty file"
    if end is None:
        return meta, rows, None, "no completion record (stopped at a line boundary)"
    if end.get("rows") != len(rows):
        return meta, rows, end, f"end record counts {end.get('rows')} rows, file has {len(rows)}"
    return meta, rows, end, None


def ended_cleanly(meta, rows, end):
    """PINKY_WIP R4: print why a take with an end record is unusable, or return True."""
    ranges = end.get("ranges", {})
    if end["end"] == "aborted":
        print("ABORTED:", end.get("reason"))
        for r, g in ranges.items():
            print(f"  range {r}: frames={g['frames']} refused={g['refused']} ({why_text(g['why'])}) "
                  f"first refused at {g['firstRefusedMs']} ms, lapses={g['lapses']}, released={g['released']}")
        return False
    if end["end"] != "complete":
        print("INCOMPLETE: unknown end record", end["end"])
        return False
    if meta["op"] in (*TRIALS, "record", *CAPTURES):
        for r in (str(r) for r in (0, 1) if meta["mask"] & (1 << r)):
            g = ranges.get(r)
            if not g or g["refused"] or g["lapses"]:
                print(f"INCOMPLETE: range {r} has no clean end summary")
                return False
            if meta["op"] in TRIALS and not (g["released"] and any(
                    x["stage"] == -1 and x.get("driver"+r, {}).get("applied") == 0 and
                    x["driver"+r]["ms"] >= 54000 for x in rows)):
                print(f"INCOMPLETE: range {r} has no release confirmation after the last window")
                return False
    return True


def analyze(file):
    meta, rows, end, problem = load(file)
    if problem:
        # Never evaluate a partial take, even if the remaining rows look complete.
        print(file.name, "INCOMPLETE:", problem)
        return
    print(file.name, meta["op"], meta["hand"], "mask", meta["mask"], len(rows), "samples")
    print("parents", meta["parent"])
    if meta["op"] == "trialr0" and (meta["hand"] != "right" or meta["mask"] != 1):
        # PINKY_WIP 02C: the dedicated mode exists only for the right hand's Range 0 (REVIEW_OPUS_5_5_02B 2.3).
        print("INVALID: trialr0 must be the right hand with Range 0 only (mask 1)")
        return
    if not ended_cleanly(meta, rows, end):
        return
    if not rows or rows[-1]["t"] < (56500 if meta["op"] in TRIALS else 29500):
        print("INCOMPLETE: truncated capture")
        return
    if meta["op"] in TRIALS:
        pairs, error = compare(rows, meta["mask"])
        if error:
            print("INCOMPLETE:", error)
            return
        for p in pairs:
            print(" ".join(f"{k}={v:.3f}" if isinstance(v, float) else f"{k}={v}" for k,v in p.items()))
        print(verdict(pairs))
        for note in review_notes(pairs):
            print(note)
        if meta["op"] == "trialr0":
            r0_control(rows)
    elif meta["op"] == "record":
        for r in range(2):
            inspect_raw(rows, r)
    elif meta["op"] == "pinky":
        for r in range(2):
            pinky_check(rows, r)
    elif meta["op"] in ("splay", "extend"):
        for r in range(2):
            isolate_check(rows, r, meta["op"])
    else:
        for key in ("animation", "device"):
            values = [x[key]["curl"][4] for x in rows if x[key]["curl"] is not None]
            errors = sorted({x[key]["error"] for x in rows if x[key]["error"] != 0})
            print(key, "pinky min/max", (min(values), max(values)) if values else "unavailable",
                  f"available {len(values)}/{len(rows)}", f"errors {errors}" if errors else "")
        # PINKY_WIP: application bones are SteamVR output, not proof of what the driver sent.
        for r in (0, 1):
            print(f"app{r} complete bones {sum(1 for x in rows if whole(x.get('app'+str(r))))}/{len(rows)}")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    for file in parser.parse_args().files:
        analyze(file)
