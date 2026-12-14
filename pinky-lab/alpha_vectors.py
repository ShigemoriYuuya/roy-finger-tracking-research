"""PINKY_WIP Alpha 0.2: reference input / output data for a later C# port (and for regression here).

    python -B alpha_vectors.py write     # regenerate alpha/vectors/*.json (only after an intended algorithm change)
    python -B alpha_vectors.py check     # recompute and compare (also run by test_alpha_vectors)

calibration_v1.json  one finger's ~11.5 s of frames (time, sent and raw quaternions of its 3 joints) plus the standard
                     axis -> the result of the sent-based personal adjustment (alpha_calib.SentCalibrator).
bend_v1.json         the driver's per-joint change bend(theta, C, sigma, target, D, L, open) from the C++ code
                     (alpha/driver.hpp, via alpha_test.exe bend). The real-time output stays in C++.
settings_v1.json     settings file examples and what the session derives from them (output condition).
All inputs are synthetic (no recorded log, profile or identifier).
"""
import json
import math
import subprocess
import sys
from pathlib import Path

import alpha_calib as AC
import alpha_settings as AS
import assist_calib as C
import assist_core as K

ROOT = Path(__file__).resolve().parent
DIR = ROOT / "alpha" / "vectors"
EXE = ROOT / "out/alpha_build/Release/alpha_test.exe"
PERIOD = 22                               # ms between frames (about 45 Hz)
TOL = 1e-9


def r9(v):
    return [round(x, 9) for x in v]


def identity_pose():
    return {str(b): [0., 0., 0., 1., 0., 0., 0.] for b in range(31)}


def case_frames(name, hand, finger, track, deficit="linear", sent_scale=None, inverted=False, seed=7):
    sim = C.FingerSim(track=track, deficit=deficit, inverted=inverted)
    raw = C.SyntheticStream({(hand, finger): sim}, hands=(hand,), period=PERIOD, seed=seed)
    sent = raw
    if sent_scale:
        sent = C.SyntheticStream({(hand, finger): C.FingerSim(track=track, inverted=inverted, joint_deficit={
            j: .55 * sent_scale for j in K.FINGER[finger]["joints"]})}, hands=(hand,), period=PERIOD, seed=seed)
    frames = []
    t = 0
    while t <= C.PREP_MS + C.MEASURE_MS + 100:
        a, b = raw.frame_at(t)[0], sent.frame_at(t)[0]
        frames.append({"t": t, "sent": {j: r9(b.sent[j][3:]) for j in K.FINGER[finger]["joints"]},
                       "raw": {j: r9(a.raw[j][3:]) for j in K.FINGER[finger]["joints"]}})
        t += PERIOD
    d = C.SYN[hand][finger]
    axis = {j: {"o": r9(d["o"][j]), "u": r9(d["u"][j])} for j in K.FINGER[finger]["joints"]}
    return {"name": name, "hand": hand, "finger": finger, "prep_ms": C.PREP_MS, "measure_ms": C.MEASURE_MS,
            "start_t": 0, "axis": axis, "frames": frames}


def run_case(case):
    """Feed the frames one by one (start at start_t) and return the comparable result."""
    hand, finger = case["hand"], case["finger"]
    axes = {(AC.DEVICE, hand, finger, "1"): {"status": "standard", "version": "vector",
                                             "joints": {j: {"o": tuple(v["o"]), "u": tuple(v["u"])}
                                                        for j, v in case["axis"].items()}}}
    clock = C.Clock(case["start_t"])
    cal = AC.SentCalibrator([hand], axes, clock, case["prep_ms"], case["measure_ms"]).start()
    for fr in case["frames"]:
        clock.advance(fr["t"] - clock.now())
        raw, sent = identity_pose(), identity_pose()
        for j in K.FINGER[finger]["joints"]:
            raw[j][3:], sent[j][3:] = fr["raw"][j], fr["sent"][j]
        cal.feed([C.Frame(fr["t"], hand, "1", raw, sent, AC.DEVICE, 1, int(fr["t"]))])
        if cal.tick():
            break
    r = cal.results[(hand, finger, "1")]
    out = {"ok": r["ok"], "why": r["why"], "cycles": r.get("cycles", 0), "used": r.get("used", 0)}
    if "release" in r:
        out["release"] = r["release"]
        out["raw_gap"] = r["raw_gap"]
    if r["ok"]:
        p = r["profile"]
        out.update(o=p["o"], C=p["C"], sigma=p["sigma"], target=AC.target(p))
    return out


def cases():
    start = C.PREP_MS + 200
    grip = C.cycles(start=start, period=2000)
    base = C.cycles(start=start, period=2000)
    odd = lambda t: base(t) * (1.3 if start + 4000 <= t < start + 6000 else 1.)
    return [case_frames("normal_right_pinky", "right", "pinky", grip),
            case_frames("left_ring_sent_gap_outlier", "left", "ring", odd, sent_scale=.8),
            case_frames("no_motion", "right", "ring", C.still()),
            case_frames("inverted_left_pinky", "left", "pinky", grip, inverted=True)]


BEND_THETA = (-5, 0, .5, 1, 2, 5, 10, 20, 30, 40, 45, 50, 55, 58, 59.5, 60, 65)
BEND_SET = [(60, 1, 70, 25, 50, 25), (60, 1, 70, 0, 0, 0), (60, 1, 70, 50, 50, 50), (60, 1, 70, 100, 100, 100),
            (60, 1, 70, 25, 100, 0), (60, 4, 70, 25, 50, 25), (47.8, .25, 57.36, 25, 50, 10), (90, .25, 100, 50, 75, 50)]


def bend_inputs():
    out = []
    for c, sig, tgt, d, lv, op in BEND_SET:
        for th in BEND_THETA:
            out.append([th * c / 60, c, sig, tgt, d, lv, op])
    return out


def bend_cpp(inputs):
    text = "\n".join(" ".join(repr(float(v)) for v in row) for row in inputs) + "\n"
    res = subprocess.run([EXE, "bend"], input=text, capture_output=True, text=True, check=True)
    return [float(x) for x in res.stdout.split()]


def settings_examples():
    """A few settings files and the output each finger gets at the first valid frame (no calibration)."""
    examples = []
    s = AS.default_state()
    examples.append({"name": "first start", "file": s, "active": []})
    s2 = AS.default_state()
    s2["fingers"]["right|pinky"].update(selected=True)
    examples.append({"name": "right pinky checked, clean exit", "file": s2, "active": ["right|pinky"]})
    s3 = json.loads(json.dumps(s2))
    s3["cleanExit"] = False
    examples.append({"name": "same after an abnormal exit", "file": s3, "active": []})
    s4 = json.loads(json.dumps(s2))
    s4["fingers"]["right|pinky"].update(base="personal")
    examples.append({"name": "personal chosen but none stored: the standard is used", "file": s4,
                     "active": ["right|pinky"], "base": {"right|pinky": "standard"}})
    return examples


def build():
    return {"calibration": {"_comment": "PINKY_WIP synthetic input -> SentCalibrator result; see alpha/SPEC_ALPHA_0_2.md",
                            "method": AC.METHOD, "tolerance": TOL,
                            "cases": [dict(c, expected=run_case(c)) for c in cases()]},
            "bend": {"_comment": "PINKY_WIP inputs [theta, C, sigma, target, D, L, open] -> change (deg), from C++",
                     "tolerance": 1e-12, "cases": [{"in": i, "out": o} for i, o in
                                                   zip(bend_inputs(), bend_cpp(bend_inputs()))]},
            "settings": {"_comment": "PINKY_WIP settings file examples -> active fingers with valid input",
                         "schema": AS.SCHEMA, "cases": settings_examples()}}


def close(a, b, tol):
    if isinstance(a, dict):
        return isinstance(b, dict) and set(a) == set(b) and all(close(a[k], b[k], tol) for k in a)
    if isinstance(a, (list, tuple)):
        return isinstance(b, (list, tuple)) and len(a) == len(b) and all(close(x, y, tol) for x, y in zip(a, b))
    if isinstance(a, float) or isinstance(b, float):
        return math.isclose(a, b, rel_tol=0, abs_tol=tol)
    return a == b


def check(out=print):
    bad = 0
    cal = json.loads((DIR / "calibration_v1.json").read_text(encoding="utf8"))
    for c in cal["cases"]:
        got = run_case(c)
        ok = close(c["expected"], got, cal["tolerance"])
        bad += not ok
        out(f"calibration {c['name']}: {'ok' if ok else 'DIFFERS'}")
    bend = json.loads((DIR / "bend_v1.json").read_text(encoding="utf8"))
    if EXE.exists():
        got = bend_cpp([c["in"] for c in bend["cases"]])
        ok = all(abs(g - c["out"]) <= bend["tolerance"] for g, c in zip(got, bend["cases"]))
        bad += not ok
        out(f"bend (C++): {'ok' if ok else 'DIFFERS'} ({len(got)} cases)")
    else:
        out("bend (C++): skipped, alpha_test.exe not built")
    return bad


def main(argv):
    if argv[1:] == ["write"]:
        DIR.mkdir(parents=True, exist_ok=True)
        data = build()
        for name, doc in (("calibration_v1.json", data["calibration"]), ("bend_v1.json", data["bend"]),
                          ("settings_v1.json", data["settings"])):
            (DIR / name).write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf8")
        for c in data["calibration"]["cases"]:
            e = c["expected"]
            print(c["name"], e["ok"], e["why"], e["cycles"], e["used"],
                  {j: round(v, 2) for j, v in e.get("C", {}).items()})
        return 0
    if argv[1:] == ["check"]:
        return 1 if check() else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
