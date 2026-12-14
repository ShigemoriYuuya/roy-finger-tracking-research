# PINKY_WIP 02F: recount of REVIEW_OPUS_5_5_02E 1.2 over every valid serial (all pairs i < j within a take).
# Near = each of the finger's 5 parent-relative bones (16-20 or 21-25) within 1 deg; then the rotation of
# inv(FK) * Aux (FK includes the wrist) is compared. Raw R1, first valid row per serial. Pairs share frames,
# so the counts are not independent events or probabilities.
# Usage: python -B recount_near_pairs.py <pinky-lab dir>
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
import bend_proto as B  # noqa: E402

RUNS = Path(sys.argv[1]).resolve() / "runs"
NEAR = math.cos(math.radians(.5))     # |dot| >= this  <=>  angle <= 1 deg
FAR = math.cos(math.radians(45))      # |dot| <  this  <=>  angle > 90 deg
total = {"29": [0, 0, {"left": 0, "right": 0}], "30": [0, 0, {"left": 0, "right": 0}]}
for names in B.OLD.values():
    for name in names:
        hand = "left" if "_left_" in name else "right"
        fr = B.first_raw(RUNS / f"{name}.jsonl")
        ser = sorted(fr)
        for aux in ("29", "30"):
            bones = [np.array([fr[s]["raw"][b][3:] for s in ser]) for b in B.FINGER[aux]]
            bones = [q / np.linalg.norm(q, axis=1)[:, None] for q in bones]   # logged quaternions are ~unit
            rel = np.array([B.rel_aux(fr[s]["raw"], aux)[3:] for s in ser])
            near = far = 0
            for i0 in range(0, len(ser), 400):
                sl = slice(i0, i0 + 400)
                ok = np.ones((len(ser[sl]), len(ser)), bool)
                for q in bones:
                    ok &= np.abs(q[sl] @ q.T) >= NEAR
                ok &= np.arange(len(ser))[None, :] > np.arange(i0, i0 + ok.shape[0])[:, None]
                near += int(ok.sum())
                far += int((ok & (np.abs(rel[sl] @ rel.T) < FAR)).sum())
            total[aux][0] += near
            total[aux][1] += far
            total[aux][2][hand] += far
            print(f"{name} Aux {aux}: near pairs {near}, of which Aux offset > 90 deg: {far}")
for aux, (near, far, by) in total.items():
    print(f"TOTAL Aux {aux}: near pairs {near:,}, over 90 deg {far} (left {by['left']}, right {by['right']})")
