"""PINKY_WIP 02G: regression tests for the input fixes of REVIEW_OPUS_5_5_02F 1.1 (bend_proto.py).
Abnormal input must be skipped with a reason, never crash and never yield a usable calibration."""
import copy
import json
import math
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import bend_proto as B

IDENT = [1., 0., 0., 0.]


def zero_then_z20():
    """Cycle 1 keeps 22-24 at the identity; only cycle 2 turns them 20 deg about local z (review 1.1)."""
    out = {}
    h = math.radians(10)
    for n, t in enumerate(range(0, 30000, 11)):
        p = B.synth_pose({j: 0. for j in B.JOINTS})
        for j in B.JOINTS:
            p[j] = p[j][:3] + (list((math.cos(h), 0., 0., math.sin(h))) if 12000 <= t < 16000 else list(IDENT))
        out[n + 1] = (p, p, t)
    return out


class InputFixes(unittest.TestCase):
    def test_zero_signal_calibration_does_not_divide_by_zero(self):
        prof = B.calibrate(zero_then_z20(), "right")
        self.assertFalse(prof["ok"])
        for j in B.JOINTS:
            js = prof["joints"][j]
            self.assertEqual(js["C"], 0.)
            self.assertTrue(any(w.startswith("no signal") for w in js["why"]), js["why"])
            self.assertIn("cycle 2 not evaluated (no signal)", js["why"])
            self.assertIsNone(js["leak"]["splay"])
        self.assertEqual(B.candidate(prof, zero_then_z20()[1][1], target="self")["status"], "skip")

    def test_scoring_axes_with_equal_or_missing_endpoints(self):
        axes = B.scoring_axes(zero_then_z20())        # open == close in cycle 1
        self.assertTrue(all(axes[j] is None for j in B.JOINTS))
        p = B.synth_pose({j: 0. for j in B.JOINTS})
        self.assertEqual(B.segment(p, p, axes), "not evaluated")
        self.assertTrue(all(v is None for v in B.scoring_axes({}).values()))

    def test_calibration_source_must_match_hand_op_and_range(self):
        frames = B.synth_frames("linear", B.record_schedule, random.Random(2), 0.)[0]
        wrong = ({"op": "pinky", "hand": "left"}, [], frames, {"problem": None})
        with mock.patch.object(B, "read", return_value=wrong):
            with self.assertRaises(ValueError) as e:
                B.load_profile(Path("."), "right")
        self.assertIn("hand left != requested right", str(e.exception))
        self.assertIn("op pinky != record", str(e.exception))
        empty = ({"op": "record", "hand": "right"}, [], {}, {"problem": None})
        with mock.patch.object(B, "read", return_value=empty):
            with self.assertRaises(ValueError):
                B.load_profile(Path("."), "right")
        ok = ({"op": "record", "hand": "right"}, [], frames, {"problem": None})
        with mock.patch.object(B, "read", return_value=ok):
            prof, _, info = B.load_profile(Path("."), "right")
        self.assertEqual(info["source"]["generation"], "unknown")   # old format: stays unknown

    def test_missing_applied_is_not_assumed_uncorrected(self):
        frames = B.synth_frames("linear", B.eval_schedule, random.Random(3), 0.)[0]
        rows = []
        for s, (raw, sent, t) in list(sorted(frames.items()))[:20]:
            d = {"ms": t, "serial": s, "raw": raw, "sent": sent}
            if s % 2:
                d["applied"] = 0
            rows.append({"t": t, "driver1": d})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "take.jsonl"
            with open(path, "w", encoding="utf8") as f:
                f.write(json.dumps({"op": "pinky", "hand": "right", "mask": 3}) + "\n")
                for r in rows:
                    f.write(json.dumps(r) + "\n")
                f.write(json.dumps({"end": "complete", "t": 30000, "rows": len(rows)}) + "\n")
            _, _, fr, info = B.read(path)
        self.assertEqual(info["applied_unknown"], 10)
        self.assertTrue(all(s % 2 for s in fr))

    def test_targets_are_checked(self):
        prof = B.calibrate(B.synth_frames("none", B.record_schedule, random.Random(1), 0.)[0], "right")
        p = B.synth_pose({j: 30. for j in B.JOINTS})
        good = dict(B.SYN_TRUE)
        for bad in (None, {}, {"22": 60., "23": 75.}, dict(good, **{"23": float("nan")}),
                    dict(good, **{"24": 200.}), dict(good, **{"22": 0.}), dict(good, **{"22": "x"}), "C"):
            c = B.candidate(prof, p, bad)
            self.assertEqual((c["status"], c["why"]), ("skip", "no verified target (unsupported)"), bad)
        self.assertEqual(B.candidate(prof, p, good)["status"], "ok")
        self.assertEqual(B.candidate(prof, p, "self")["status"], "ok")   # explicit T = C exploration only
        rows = B.run_take(prof, "x", {"hand": "right"}, {1: (p, p, 0)}, B.scoring_axes({}))
        self.assertEqual(rows[0]["why"], "no verified target (unsupported)")


if __name__ == "__main__":
    unittest.main()
