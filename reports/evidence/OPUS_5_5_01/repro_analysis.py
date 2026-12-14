# PINKY_WIP: scratch reproduction kept as evidence. Usage: python repro_analysis.py <pinky-lab dir>
"""Reproduce analysis crashes before the fix (scratch only)."""
import io, json, sys, tempfile, contextlib, traceback
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import analyze
from test_analysis import pose

def run(name, fn):
    try:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            fn()
        print(name, "OK:", out.getvalue().strip().splitlines()[-1:])
    except Exception as e:
        print(name, "CRASH:", type(e).__name__, e)

d = Path(tempfile.mkdtemp())
f = d / "trial_left_3_1.jsonl"
f.write_text(json.dumps({"op":"trial","hand":"left","mask":3,"parent":[0]*31}) + "\n" +
             json.dumps({"t":0,"stage":-4,"age":0,"mode":2}) + "\n" + '{"t":10,"stage":-4,"age":10,"mo', encoding="utf8")
run("truncated-last-line", lambda: analyze.analyze(f))
holds = [pose(a) for a in (0,30,0,30,0,-10)]
rows = [dict(t=t, driver0={"raw": holds[t//4000]}) for t in range(0,24000,50)]
run("record-without-slow-window", lambda: analyze.inspect_raw(rows, 0))
