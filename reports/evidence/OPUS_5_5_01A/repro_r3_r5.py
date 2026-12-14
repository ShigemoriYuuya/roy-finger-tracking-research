# PINKY_WIP: scratch reproduction kept as evidence. Usage: python repro_r3_r5.py <pinky-lab dir>
"""PINKY_WIP scratch: R3 reversed app order, R4 boundary stop, R5 exactly 1% invalid."""
import contextlib, io, json, sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import analyze
from test_analysis import pose, trial

def quiet(fn, *a):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        fn(*a)
    return out.getvalue()

# R3: application poses swapped relative to sent (mask=1)
rows = trial()
for x in rows:
    x["app0"] = pose(0) if x["mode"] == 5 else pose(40)
pairs, err = analyze.compare(rows, 1)
print("R3 reversed app, animation 0.8:", err or analyze.verdict(pairs))
for x in rows:
    x["animation"]["curl"][4] = .5
pairs, err = analyze.compare(rows, 1)
print("R3 reversed app, animation fixed 0.5:", err or analyze.verdict(pairs))

# R4: well-formed file that stops after the 20 windows with one row at 56,510 ms and no release frame
rows = trial()
for i, x in enumerate(rows):
    x["t"] = 14000 + 2000 * x["stage"] + x["age"]
tail = dict(rows[-1], t=56510, stage=-1, age=2510, mode=1)
tail.pop("driver0"); tail.pop("driver1")
with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "trial_left_3_0.jsonl"
    f.write_text("\n".join(json.dumps(r) for r in [dict(op="trial", hand="left", mask=3, parent=[0]*31), *rows, tail]) + "\n")
    print("R4 stopped at a line boundary:", quiet(analyze.analyze, f).strip().splitlines()[-1])

# R5: 600 frames, n invalid
def aux(n_bad, total=600):
    bad = dict(pose()); bad["30"] = None
    rows = [dict(t=t*50, driver0={"raw": bad if t < n_bad else pose()}) for t in range(total)]
    return [l.strip() for l in quiet(analyze.inspect_raw, rows, 0).splitlines() if "W*21..25" in l][0]
for n in (5, 6, 7):
    print(f"R5 600 frames, {n} invalid:", aux(n))
