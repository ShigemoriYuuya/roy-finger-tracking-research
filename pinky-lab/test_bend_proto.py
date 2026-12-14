"""PINKY_WIP 02F: tests of the offline bend-correction prototype. Synthetic poses only; no generated
sample or target is a runtime preset."""
import copy
import json
import math
import random
import tempfile
import unittest
from pathlib import Path

import analyze as A
import bend_proto as B


def calib_frames(kind="none", noise=0., schedule=B.record_schedule, seed=1):
    return B.synth_frames(kind, schedule, random.Random(seed), noise)[0]


def pose_at(y, swing=None, kind="none", ext=0.):
    return B.synth_pose({j: B.SYN_TRUE[j] * B.deficit(y, kind) + ext for j in B.JOINTS}, swing)


def write_take(path, frames, op="pinky", hand="right", extra=()):
    rows = [{"t": t, "driver1": {"ms": t, "serial": s, "applied": 0, "raw": raw, "sent": sent}}
            for s, (raw, sent, t) in sorted(frames.items())]
    rows += list(extra)
    with open(path, "w", encoding="utf8") as f:
        f.write(json.dumps({"op": op, "hand": hand, "mask": 3}) + "\n")
        for r in rows:
            f.write(json.dumps(r) + "\n")
        f.write(json.dumps({"end": "complete", "t": 30000, "rows": len(rows)}) + "\n")


class Prototype(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.prof = B.calibrate(calib_frames(), "right", "synthetic")
        cls.axes = B.scoring_axes(calib_frames())

    def test_calibration_passes_on_clean_synthetic_record(self):
        self.assertTrue(self.prof["ok"], self.prof["why"])
        for j in B.JOINTS:
            self.assertAlmostEqual(self.prof["joints"][j]["C"], B.SYN_TRUE[j], places=6)

    def test_adopted_output_is_always_sent(self):
        p = pose_at(.5)
        raw = pose_at(.4)
        self.assertIs(B.adopted(raw, p), p)

    def test_off_computes_nothing(self):
        c = B.candidate(self.prof, pose_at(.6), enabled=False)
        self.assertEqual((c["status"], c["why"]), ("skip", "off"))
        self.assertNotIn("pose", c)

    def test_zero_correction_returns_the_input(self):
        p = pose_at(.37)
        c = B.candidate(self.prof, p, params=(0., 0., 1.), target="self")
        self.assertEqual(c["status"], "ok")
        self.assertAlmostEqual(c["t"], .37, places=9)
        for j in B.JOINTS:
            self.assertLess(abs(c["delta"][j]), 1e-9)
            self.assertLess(A.dist(c["pose"][j][3:], p[j][3:]), 1e-6)
        mm, deg = B.gap(p["30"], c["aux"])
        self.assertLess(mm, 1e-9)
        self.assertLess(deg, 1e-6)
        self.assertLess(max(B.gap(p["30"], B.aux_diag(p, p))), 1e-6)   # zero-change control

    def test_only_22_24_rotations_change_and_input_is_not_mutated(self):
        p = pose_at(.5, kind="linear")
        before = copy.deepcopy(p)
        c = B.candidate(self.prof, p, target="self")
        self.assertEqual(p, before)
        for b in B.LOGGED:
            if b in B.JOINTS:
                self.assertEqual(c["pose"][b][:3], p[b][:3])          # local positions kept
                self.assertGreater(A.dist(c["pose"][b][3:], p[b][3:]), 1)
            else:
                self.assertEqual(c["pose"][b], p[b])                  # wrist, 21, 25, 29, 30, other fingers

    def test_extension_is_kept_at_y_zero(self):
        p = pose_at(0, ext=-6.)
        c = B.candidate(self.prof, p, target="self")
        self.assertEqual((c["status"], c["y"]), ("ok", 0.))
        for j in B.JOINTS:
            self.assertAlmostEqual(c["F"][j], c["theta"][j], places=9)
            self.assertLess(c["theta"][j], 0)
            self.assertLess(A.dist(c["pose"][j][3:], p[j][3:]), 1e-6)

    def test_small_flexion_inside_the_low_band_goes_to_open(self):
        c = B.candidate(self.prof, pose_at(.04), target="self")
        self.assertEqual(c["y"], 0.)
        for j in B.JOINTS:
            self.assertEqual(c["F"][j], 0.)

    def test_splay_does_not_count_and_is_kept(self):
        sw = {"22": 12., "23": 3., "24": 1.}
        self.assertLess(B.candidate(self.prof, pose_at(0, sw), target="self")["t"], 1e-9)
        p = pose_at(.5, sw, kind="linear")
        c = B.candidate(self.prof, p, target="self")
        for j in B.JOINTS:
            js = self.prof["joints"][j]
            self.assertLess(A.dist(B.split(js["o"], js["u"], p[j][3:])[1],
                                   B.split(js["o"], js["u"], c["pose"][j][3:])[1]), 1e-6)

    def test_quaternion_sign_flip_gives_the_same_result(self):
        p = pose_at(.6, {"22": 5.}, kind="linear")
        q = copy.deepcopy(p)
        for b in B.LOGGED:
            q[b] = q[b][:3] + [-v for v in q[b][3:]]
        a, b = B.candidate(self.prof, p, target="self"), B.candidate(self.prof, q, target="self")
        self.assertAlmostEqual(a["t"], b["t"], places=9)
        for j in B.JOINTS:
            self.assertLess(A.dist(a["pose"][j][3:], b["pose"][j][3:]), 1e-6)
            self.assertGreater(sum(x * y for x, y in zip(b["pose"][j][3:], q[j][3:])), 0)   # input hemisphere
        self.assertLess(max(B.gap(a["aux"], b["aux"])), 1e-6)

    def test_invalid_inputs_are_skipped(self):
        p = pose_at(.5)
        bad = copy.deepcopy(p)
        bad["23"][4] = float("nan")
        self.assertEqual(B.candidate(self.prof, bad, target="self")["why"], "invalid input")
        bad = copy.deepcopy(p)
        del bad["24"]
        self.assertEqual(B.candidate(self.prof, bad, target="self")["why"], "invalid input")
        bad = copy.deepcopy(p)
        bad["22"] = bad["22"][:3] + [2 * v for v in bad["22"][3:]]
        self.assertEqual(B.candidate(self.prof, bad, target="self")["why"], "invalid input")

    def test_out_of_range_and_opposite_joints_are_skipped(self):
        p = B.synth_pose({"22": 10., "23": 175., "24": 10.})
        self.assertEqual(B.candidate(self.prof, p, target="self")["status"], "skip")
        p = B.synth_pose({"22": 40., "23": -9., "24": 40.})
        self.assertEqual(B.candidate(self.prof, p, target="self")["why"], "joints bend in opposite directions")

    def test_remap_parameters_are_checked(self):
        with self.assertRaises(ValueError):
            B.remap(.5, .5, .1)
        with self.assertRaises(ValueError):
            B.remap(.5, .4, .4)
        self.assertEqual(B.remap(.05), 0.)
        self.assertEqual(B.remap(.95), 1.)

    def test_calibration_with_flexion_in_the_splay_stage_fails(self):
        def leaky(t):
            y, sw, ext = B.record_schedule(t)
            return (.7, sw, ext) if 16000 <= t < 20000 else (y, sw, ext)
        prof = B.calibrate(calib_frames(schedule=leaky), "right")
        self.assertFalse(prof["ok"])
        self.assertIn("no PIP/DIP joint passes (MCP alone is not enabled)", prof["why"])
        self.assertEqual(B.candidate(prof, pose_at(.5), target="self")["status"], "skip")
        self.assertEqual(B.candidate(prof, pose_at(.5), explore=True, target="self")["status"], "explore")

    def test_missing_splay_stage_is_not_a_pass(self):
        frames = {s: v for s, v in calib_frames().items() if not 16000 <= v[2] < 20000}
        prof = B.calibrate(frames, "right")
        self.assertFalse(prof["ok"])
        self.assertTrue(any("splay" in w for w in prof["why"]))
        self.assertTrue(all("splay leak not evaluated" in prof["joints"][j]["est_why"] for j in B.JOINTS))

    def test_mcp_alone_is_not_enabled(self):
        frames = calib_frames()
        for s, (raw, sent, t) in frames.items():
            if 16000 <= t < 20000:                       # splay stage: 23 and 24 flex, 22 stays open
                p = B.synth_pose({"22": 0., "23": 50., "24": 40.})
                frames[s] = (p, p, t)
        prof = B.calibrate(frames, "right")
        self.assertTrue(prof["joints"]["22"]["est"])
        self.assertFalse(prof["joints"]["23"]["est"] or prof["joints"]["24"]["est"])
        self.assertFalse(prof["ok"])
        self.assertIn("no PIP/DIP joint passes (MCP alone is not enabled)", prof["why"])

    def test_hands_are_never_mixed(self):
        frames = B.synth_frames("linear", B.eval_schedule, random.Random(3), 0.)[0]
        with self.assertRaises(ValueError):
            B.run_take(self.prof, "x", {"op": "pinky", "hand": "left"}, frames, self.axes)

    def test_gap_breaks_the_adjacent_columns(self):
        frames = B.synth_frames("linear", B.eval_schedule, random.Random(3), 0.)[0]
        cut = sorted(frames)[100]
        del frames[cut]
        rows = {r["serial"]: r for r in B.run_take(self.prof, "x", {"hand": "right"}, frames, self.axes, target="self")}
        self.assertEqual(rows[cut + 1]["segment"], "no pair")
        self.assertNotIn("adj_mm", rows[cut + 1])
        self.assertNotIn("sent_adj_mm", rows[cut + 1])
        self.assertIn("adj_mm", rows[cut + 2])
        self.assertTrue(all(r["adopted_is_sent"] for r in rows.values()))

    def test_future_frames_do_not_change_past_rows(self):
        frames = B.synth_frames("curved", B.eval_schedule, random.Random(3), .2)[0]
        meta = {"hand": "right"}
        base = B.run_take(self.prof, "x", meta, frames, self.axes, target="self")
        cut = sorted(frames)[1000]
        alt = {s: (v if s <= cut else frames[min(frames)]) for s, v in frames.items() if s <= cut or s % 2}
        after = B.run_take(self.prof, "x", meta, alt, self.axes, target="self")
        self.assertEqual([r for r in base if r["serial"] <= cut], [r for r in after if r["serial"] <= cut])

    def test_known_deficit_is_reduced(self):
        rng = random.Random(5)
        prof = B.calibrate(B.synth_frames("linear", B.record_schedule, rng, .1)[0], "right")
        ev, truth = B.synth_frames("linear", B.eval_schedule, rng, .1)
        unc, cor = [], []
        for s in sorted(ev)[::5]:
            c = B.candidate(prof, ev[s][1], dict(B.SYN_TRUE))
            y = truth[s][0]
            for j in B.JOINTS:
                unc.append(abs(c["theta"][j] - y * B.SYN_TRUE[j]))
                cor.append(abs(c["F"][j] - y * B.SYN_TRUE[j]))
        self.assertLess(B.pctl(cor, .95), B.pctl(unc, .95) / 3)


class Reading(unittest.TestCase):
    def test_counts_and_refusals(self):
        frames = B.synth_frames("linear", B.eval_schedule, random.Random(3), 0.)[0]
        frames = {s: v for s, v in list(frames.items())[:50]}
        del frames[10]
        bad = copy.deepcopy(frames[20][0])
        bad["30"][3] = float("nan")
        extra = [{"t": 1, "driver1": {"ms": 1, "serial": 5, "applied": 0, "raw": frames[5][0], "sent": frames[5][1]}},
                 {"t": 2},
                 {"t": 3, "driver1": {"ms": 3, "serial": 90, "applied": 2, "raw": frames[5][0], "sent": frames[5][1]}},
                 {"t": 4, "driver1": {"ms": 4, "serial": 91, "applied": 0, "raw": bad, "sent": bad}}]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "take.jsonl"
            write_take(path, frames, extra=extra)
            meta, _, fr, info = B.read(path)
            self.assertEqual((info["duplicate"], info["missing"], info["unsupported"], info["invalid"]), (1, 1, 1, 1))
            self.assertEqual(info["frames"], 49)
            self.assertEqual(info["gaps"], 1)
            self.assertNotIn(90, fr)
            write_take(path, frames, op="trial")
            self.assertIn("unsupported take", B.read(path)[3]["problem"])
            path.write_text(path.read_text(encoding="utf8").rsplit("\n", 2)[0] + "\n", encoding="utf8")
            self.assertIsNotNone(B.read(path)[3]["problem"])


if __name__ == "__main__":
    unittest.main()
