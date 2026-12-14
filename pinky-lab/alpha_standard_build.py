"""PINKY_WIP Alpha 0.2: derive the versioned standard reference (development time only) and check it on another take.

  python -B alpha_standard_build.py            # writes alpha/standard_v1.json and prints the check

The shipped Alpha never reads runs/: it reads only the constants written here. Per hand and finger (R1, Roy
frame_controller), from the hand's own record take (never transferred between hands, no synthetic axis):
  o_j     open reference: centre of the joint's raw orientation in the first open hold
  u_j     closing axis: open hold -> first closed hold (the 02F method, assist_calib.log_axis_data)
  C_j     standard range: median theta(sent) of the closed holds - median theta(sent) of the open holds
  sigma_j spread: max(0.25, 1.4826 x MAD) inside the open holds and inside the closed holds, the larger
Check on the OTHER take of the same hand: open holds near 0, closed holds positive (direction), every open hold after
a closed one returns (release), and the Alpha output (D25 L50) is non-zero closed and zero open.
The JSON carries no log content, personal profile, serial or path: only the constants, their version and provenance
text. The source digests stay in this script for the development record.
"""
import hashlib
import json
import math
import sys
from pathlib import Path
from statistics import median

import analyze as A
import assist_calib as C
import assist_core as K

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "runs"
OUT = ROOT / "alpha" / "standard_v1.json"
VERSION = "roy-frame_controller-R1-standard-v1"
SOURCES = {   # hand: (derivation take, check take), SHA-256 of the derivation take pinned as in Alpha 0.1
    "left": (("record_left_3_50233093", "07fdad65e8f557adf6a8cd8f4758d1ea472c840afd3922fe11ee8e47845ea136"),
             "record_left_3_50292281"),
    "right": (("record_right_3_50359859", "a09269b30dd4815f996a614536ee102fdb5a31f93fb004963e0546d116a49630"),
              "record_right_3_50414062"),
}
KEY = "driver1"
OPEN, CLOSED = (0, 2), (1, 3)      # record holds: open, close, open again, close again (then splay, extend)


def stages(name):
    meta, rows, _, problem = A.load(RUNS / f"{name}.jsonl")
    if problem or not meta or meta.get("op") != "record":
        raise ValueError(f"{name}: {problem or 'not a record take'}")
    return meta, [[x[KEY] for x in h if x[KEY].get("applied") == 0] for h in A.holds(rows, KEY)]


def thetas(frames, o, u, j):
    out = []
    for d in frames:
        r = K.split(o, u, d["sent"][j][3:])
        if r is not None:
            out.append(r[0])
    return out


def mad(v):
    m = median(v)
    return median(abs(x - m) for x in v)


def derive():
    std = {}
    for hand, ((name, digest), _) in SOURCES.items():
        if hashlib.sha256((RUNS / f"{name}.jsonl").read_bytes()).hexdigest() != digest:
            raise ValueError(f"{name}: digest differs")
        meta, st = stages(name)
        if meta.get("hand") != hand:
            raise ValueError(f"{name}: hand {meta.get('hand')}")
        axes = C.log_axis_data(RUNS, {hand: name})
        for finger in K.FINGERS:
            ax = axes[(C.LOG_DEVICE, hand, finger, "1")]
            joints = {}
            for j in K.FINGER[finger]["joints"]:
                o, u = ax["joints"][j]["o"], ax["joints"][j]["u"]
                opn = [v for s in OPEN for v in thetas(st[s], o, u, j)]
                cls = [v for s in CLOSED for v in thetas(st[s], o, u, j)]
                c = median(cls) - median(opn)
                sig = max(.25, 1.4826 * max(mad(opn), mad(cls)))
                joints[j] = {"o": [round(x, 9) for x in o], "u": [round(x, 9) for x in u],
                             "C": round(c, 4), "sigma": round(sig, 4)}
            std[f"{hand}|{finger}"] = {"joints": joints}
    return std


def check(std, out=print):
    ok_all = True
    for hand, (_, other) in SOURCES.items():
        meta, st = stages(other)
        out(f"{hand}: 確認用テイク（別テイク）  手 {meta.get('hand')}")
        for finger in K.FINGERS:
            prof = std[f"{hand}|{finger}"]["joints"]
            line, ok = [], True
            for j, p in prof.items():
                med = {s: median(thetas(st[s], p["o"], p["u"], j)) / p["C"] for s in OPEN + CLOSED if st[s]}
                opn = [med[s] for s in OPEN if s in med]
                cls = [med[s] for s in CLOSED if s in med]
                good = all(abs(m) < .25 for m in opn) and all(m > .5 for m in cls)
                ok &= good
                line.append(f"{j}: 開 " + "/".join(f"{m:+.2f}" for m in opn) + " 握 " + "/".join(f"{m:+.2f}" for m in cls)
                            + ("" if good else " ×"))
            # Alpha output (D25 L50, provisional target C + min(0.2 C, 10)): closed non-zero, open zero
            profile = {"o": {j: p["o"] for j, p in prof.items()}, "u": {j: p["u"] for j, p in prof.items()},
                       "C": {j: p["C"] for j, p in prof.items()}, "sigma": {j: p["sigma"] for j, p in prof.items()}}
            tgt = {j: c + min(.2 * c, 10.) for j, c in profile["C"].items()}
            ctl = dict(K.DEFAULT_CONTROL, deadZone=25, level=50)

            def out_max(frames):   # largest added flexion (F - theta > 0); opening-side snaps are not a bend
                m = 0.
                for d in frames:
                    r = K.correct_finger(d["sent"], finger, ctl, profile, tgt, formula="B2", aux=False)
                    if r["status"] == "ok":
                        m = max(m, max(r["F"][j] - r["theta"][j] for j in r["F"]))
                return m
            o_max = max(out_max(st[s]) for s in OPEN)
            c_max = max(out_max(st[s]) for s in CLOSED)
            ok &= c_max > .5 and o_max < .05
            ok_all &= ok
            out(f"  {finger}: {'ok' if ok else 'NG'}  θ/C の中央値 " + "; ".join(line)
                + f"  出力 D25 L50 最大の追加屈曲: 開いた保持 {o_max:.3f}° ・握った保持 {c_max:.2f}°")
    return ok_all


def main():
    std = derive()
    lines = []
    ok = check(std, lines.append)
    print("\n".join(lines))
    if not ok:
        print("確認が通らないため書き出しません")
        return 1
    doc = {"_comment": "PINKY_WIP Alpha 0.2 standard reference. Constants only (no log content, profile or identifier).",
           "version": VERSION, "model": {"left": "Roy_Left", "right": "Roy_Right"}, "type": "frame_controller",
           "range": "R1 (WithoutController)", "space": "bone parent space of the smoothed (sent) pose; quaternion w,x,y,z;"
           " angles in degrees", "provenance": "derived in development from one recorded open/close take per hand "
           "(open hold -> closed hold axis, median closed - open angle), checked on another take of the same hand; "
           "not transferred between hands; not a verified game target",
           "fingers": std}
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf8")
    print(f"written {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
