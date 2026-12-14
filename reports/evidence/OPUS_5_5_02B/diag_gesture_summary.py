# PINKY_WIP 02B: summarize gesture_raw.json with the prototype -> digit mapping read from gesture_protos.png.
import json, sys, statistics
DIGIT = {0: 2, 1: 0, 2: 1, 3: 0, 4: 3, 5: 3, 6: 5, 7: 6, 8: 2, 9: 5, 10: 2, -1: None}
d = json.load(open(sys.argv[1]))
print(f"video fps {d['fps']} duration {d['duration']:.3f} s; prototypes {len(d['protos'])} (frames per id {d['protos']})")
letter = lambda w: "A" if w % 4 in (0, 3) else "B"
for name, t in d["takes"].items():
    fist = name.endswith(("56767421", "56891921"))
    want = {"A": 0 if fist else 5, "B": 1 if fist else 3}
    print(f"\n{name} ({t['hand']}{', fist take' if fist else ''}) sync offset {t['offset_s']:.3f} s in the recording")
    ok = {"A": 0, "B": 0}; seen = {"A": {}, "B": {}}
    for label, ids, bad in t["windows"]:
        dig = {}
        for k, n in ids.items(): dig[DIGIT[int(k)]] = dig.get(DIGIT[int(k)], 0) + n
        line = f"  {label}: digits {dict(sorted(dig.items(), key=lambda x: str(x[0])))} indeterminate {bad}"
        if label.startswith("window"):
            w = int(label.split()[1]); L = letter(w); total = sum(dig.values())
            main = max(dig, key=dig.get)
            seen[L][main] = seen[L].get(main, 0) + 1
            good = dig.get(want[L], 0) == total and bad == 0
            ok[L] += good
            line += f" -> {L} {'= ' + str(want[L]) if good else 'NOT all ' + str(want[L])}"
        print(line)
    print(f"  windows with every frame equal to the expected value: A {ok['A']}/10 (value {want['A']}), "
          f"B {ok['B']}/10 (value {want['B']}); majority values A {seen['A']} B {seen['B']}")
    # replay boundaries where the letter changes: compare with the first frame showing the new value
    trace = [(tt, DIGIT[k]) for tt, k in t["trace"]]
    lags = []
    for w in range(1, 20):
        if letter(w) == letter(w - 1): continue
        b = 14 + 2 * w; target = want[letter(w)]
        after = [tt for tt, v in trace if b - .5 <= tt <= b + .9 and v == target]
        if after: lags.append(round(after[0] - b, 4))
    lags_all = lags
    print(f"  replay switch lag (first frame of the new value minus the nominal boundary), {len(lags)} switches: "
          f"median {statistics.median(lags):.3f} s, min {min(lags):.3f}, max {max(lags):.3f}")
