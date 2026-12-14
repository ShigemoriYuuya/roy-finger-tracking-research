# PINKY_WIP 02E: re-check of the 02D F/S sorting of Range 1 Aux steps (REVIEW_OPUS_5_5_02D 2.1, 2.2, 4.1).
# Same definitions as 02D aux_mode.py (axes from the hand's first record take, cycle 1; MOVE 1 deg; NEAR 200 ms;
# F |k| < .2, S .5 <= |k| <= 1.2, other otherwise; jump = raw Aux step > 90 deg between consecutive serials).
# k = change of the Aux twist about local z relative to the FK of wrist * finger chain, divided by the summed
# flexion change of the Aux's own finger. It is not a rotation rate of the Aux itself.
# POST-HOC ONLY: k needs the Aux's own value at both ends of each pair, and the class around a jump uses
# samples after it. Nothing here can be computed before the frame it describes.
# New in 02E, per jump: the serials of the pairs that gave its before/after class are checked for
#   - a missing serial anywhere between them ("gap"), and
#   - another jump between them ("double"; the same pair then serves two jumps),
# and a side with no moving pair within NEAR or an "other" class is "unclassified".
# The old 9 takes and the 02D take are reported apart. Usage: python -B aux_classify.py <pinky-lab dir>
import sys
from statistics import median
import aux_common as C

A = C.setup(sys.argv[1])
MOVE, NEAR = 1.0, 200


def classify(fr, aux, ax):
    pairs = []  # (serial, ms, class, k)
    for s in sorted(fr):
        if s + 1 not in fr:
            continue
        fa, fb = fr[s]["raw"], fr[s + 1]["raw"]
        step = A.dist(fa[aux][3:], fb[aux][3:])
        if step > 90:
            pairs.append((s, fr[s]["ms"], "jump", step))
            continue
        fl = C.flex(fa, fb, aux, ax)
        if abs(fl) < MOVE:
            pairs.append((s, fr[s]["ms"], "still", None))
            continue
        k = C.turn(C.offset(fa, aux)[3:], C.offset(fb, aux)[3:], C.Z) / fl
        c = "F" if abs(k) < .2 else "S" if .5 <= abs(k) <= 1.2 else "other"
        pairs.append((s, fr[s]["ms"], c, k))
    return pairs


def study(name, r, aux, ax):
    rows, fr = C.frames(name, f"driver{r}")
    pairs = classify(fr, aux, ax)
    serials = sorted(fr)
    missing = sum(1 for s in serials[:-1] if s + 1 not in fr)
    cnt = {c: sum(1 for p in pairs if p[2] == c) for c in ("F", "S", "other", "still", "jump")}
    seq = [p for p in pairs if p[2] != "still"]
    jumps = []
    for i, (s, ms, c, step) in enumerate(seq):
        if c != "jump":
            continue
        b = next((p for p in reversed(seq[:i]) if p[2] != "jump" and ms - p[1] <= NEAR), None)
        a = next((p for p in seq[i + 1:] if p[2] != "jump" and p[1] - ms <= NEAR), None)
        bc, ac = (b[2] if b else "none"), (a[2] if a else "none")
        lo, hi = (b[0] if b else s), (a[0] + 1 if a else s + 1)
        gap = any(m not in fr for m in range(lo, hi + 1))
        double = any(p[2] == "jump" and p[0] != s and lo <= p[0] < hi for p in seq)
        unclassified = bc not in ("F", "S") or ac not in ("F", "S")
        adjacent = bool(b and a and b[0] == s - 1 and a[0] == s + 1)
        cat = "double" if double else "gap" if gap else "unclassified" if unclassified else "clean"
        jumps.append(dict(s=s, step=step, before=bc, after=ac, cat=cat, adjacent=adjacent,
                          switch=(bc, ac) in (("F", "S"), ("S", "F"))))
    silent, overgap, last = 0, 0, None
    for s, ms, c, _ in seq:
        if c == "jump":
            last = None
            continue
        if c in ("F", "S"):
            if last and last[0] != c:
                if any(m not in fr for m in range(last[1] + 1, s + 1)):
                    overgap += 1
                else:
                    silent += 1
            last = (c, s)
    ks = [p[3] for p in pairs if p[2] == "S"]
    return dict(n=len(serials), missing=missing, cnt=cnt, jumps=jumps, silent=silent, overgap=overgap, ks=ks)


def report(group, takes):
    print(f"===== {group} =====")
    tot = {}
    for hand, names in takes.items():
        for r in (0, 1):
            ax = C.axes(hand, r)
            for name in names:
                for aux in ("29", "30"):
                    o = study(name, r, aux, ax)
                    c = o["cnt"]
                    js = o["jumps"]
                    cats = {k: sum(1 for j in js if j["cat"] == k) for k in ("clean", "gap", "double", "unclassified")}
                    line = (f"{name} R{r} Aux{aux} ({C.NAME[aux]}): serials {o['n']}, missing next serial {o['missing']}; "
                            f"F {c['F']}, S {c['S']}, other {c['other']}, still {c['still']}, jumps {c['jump']}")
                    if js:
                        line += (f"; jumps clean {cats['clean']} (switch {sum(1 for j in js if j['cat']=='clean' and j['switch'])}, "
                                 f"adjacent {sum(1 for j in js if j['cat']=='clean' and j['adjacent'])}), gap {cats['gap']}, "
                                 f"double {cats['double']}, unclassified {cats['unclassified']}")
                    line += f"; F<->S without a jump {o['silent']} (+{o['overgap']} over a gap)"
                    if o["ks"]:
                        line += f"; S k median {median(o['ks']):+.3f} (n {len(o['ks'])})"
                    print(line)
                    for j in js:
                        if j["cat"] != "clean" or group.startswith("02D"):
                            print(f"    jump {j['s']}->{j['s']+1} {j['step']:.2f} deg: {j['before']}->{j['after']} [{j['cat']}"
                                  + (", adjacent" if j["adjacent"] else "") + "]")
                    t = tot.setdefault((r, aux), dict(F=0, S=0, other=0, jump=0, clean=0, switch=0, adjacent=0, gap=0,
                                                      double=0, unclassified=0, silent=0, overgap=0, missing=0, kmed=[]))
                    for k2 in ("F", "S", "other", "jump"):
                        t[k2] += c[k2]
                    for k2 in ("clean", "gap", "double", "unclassified"):
                        t[k2] += cats[k2]
                    t["switch"] += sum(1 for j in js if j["cat"] == "clean" and j["switch"])
                    t["adjacent"] += sum(1 for j in js if j["cat"] == "clean" and j["adjacent"])
                    t["silent"] += o["silent"]
                    t["overgap"] += o["overgap"]
                    t["missing"] += o["missing"]
                    if len(o["ks"]) >= 5:
                        t["kmed"].append((hand, name, median(o["ks"])))
    print(f"--- totals {group}")
    for (r, aux), t in sorted(tot.items()):
        print(f"  R{r} Aux{aux}: F {t['F']}, S {t['S']}, other {t['other']}, jumps {t['jump']} = clean {t['clean']} "
              f"(F<->S switch {t['switch']}, judged by the adjacent pairs {t['adjacent']}) + gap {t['gap']} + double "
              f"{t['double']} + unclassified {t['unclassified']}; F<->S without a jump {t['silent']} (+{t['overgap']} "
              f"over a gap); missing next serial {t['missing']}")
        if t["kmed"]:
            ab = [abs(k) for _, _, k in t["kmed"]]
            print(f"      S k median per take (S pairs >= 5): |k| {min(ab):.3f}..{max(ab):.3f}; "
                  + ", ".join(f"{n.split('_3_')[1]} {k:+.3f}" for _, n, k in t["kmed"]))


report("old 9 takes (02C/02D exploration)", C.OLD)
print()
report("02D take (exploration, applied without change)", C.NEW)
