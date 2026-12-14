# PINKY_WIP 02F: why the R1 calibration gates fail. Signed flexion of 22-24 (deg, about the calibration axis of
# the hand's first record take) in each record stage: median and p5/p95 of the hold window (1.5-3.75 s, the
# window the calibration uses), and the median of each second of the stage (cue -> movement lag).
# Usage: python -B calib_stages.py <pinky-lab dir>
import sys
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import bend_proto as B  # noqa: E402

RUNS = Path(sys.argv[1]).resolve() / "runs"
NAMES = ("Open", "Close", "Open again", "Close again", "Splay", "Slight extension", "Slowly open and close")
for hand in ("left", "right"):
    prof, _, _ = B.load_profile(RUNS, hand)
    for name in (B.CALIB[hand], B.EVAL[hand][0]):
        _, _, fr, _ = B.read(RUNS / f"{name}.jsonl")
        print(f"{hand} {name}" + (" (calibration take)" if name == B.CALIB[hand] else " (second record take)"))
        for st in range(7):
            line = []
            for j in B.JOINTS:
                js = prof["joints"][j]
                th = lambda a, b: [B.split(js["o"], js["u"], r[j][3:])[0]
                                   for s, (r, _, t) in sorted(fr.items()) if a <= t < b]
                hold = th(4000 * st + 1500, 4000 * st + 3750)
                secs = [median(v) if v else float("nan") for v in
                        (th(4000 * st + 1000 * k, 4000 * st + 1000 * (k + 1)) for k in range(4 if st < 6 else 6))]
                line.append(f"{j} hold {median(hold):6.1f} [{B.pctl(hold, .05):6.1f},{B.pctl(hold, .95):6.1f}] "
                            f"per s " + " ".join(f"{v:5.1f}" for v in secs))
            print(f"  stage {st} {NAMES[st]}:")
            for l in line:
                print("    " + l)

# Part 2: direction of the exploration candidate (--explore; not a pass). Median per hold window of the pinky
# takes: t, y and the bend change F - theta of 22-24 (deg).
print("\nPart 2: exploration candidate per hold (median of the 1.5-3.75 s window; --explore, never a pass)")
for hand, name in (("left", "pinky_left_3_57238906"), ("right", "pinky_right_3_1506984")):
    prof, axes, _ = B.load_profile(RUNS, hand)
    meta, _, fr, _ = B.read(RUNS / f"{name}.jsonl")
    rows = {r["serial"]: r for r in B.run_take(prof, name, meta, fr, axes, explore=True)}
    for st in range(7):
        rs = [rows[s] for s, (_, _, t) in sorted(fr.items()) if 4000 * st + 1500 <= t < 4000 * st + 3750]
        md = lambda k: median(r[k] for r in rs)
        print(f"  {name} hold {st} ({'A open' if st % 2 == 0 else 'B closed'}): t {md('t'):.3f}, y {md('y'):.3f}, "
              f"change 22 {md('d22'):+.1f}, 23 {md('d23'):+.1f}, 24 {md('d24'):+.1f} deg")
