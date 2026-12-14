"""PINKY_WIP 02K1: tests of the offline follow-up of the 02J device takes (assist_followup.py)."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import assist_capture as CP
import assist_followup as F
import assist_opencheck as OC

HERE = Path(__file__).resolve().parent


class Mock02K1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = Path(tempfile.mkdtemp())
        cls.take, cls.cue = CP.mock_take(cls.d / "ok", hand="left")
        res = CP.analyze_take(cls.take, cue_log=cls.cue)
        cls.json = cls.d / "committed.json"
        cls.json.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def test_fixed_finds_no_difference_and_reports_a_changed_verdict(self):
        _, diffs = F.fixed(self.take, self.cue, self.json)
        self.assertEqual(diffs, [])
        old = json.loads(self.json.read_text(encoding="utf-8"))
        k = sorted(old["results"])[0]
        old["results"][k]["ok"] = not old["results"][k]["ok"]
        old["status"] = "changed"
        other = self.d / "changed.json"
        other.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        _, diffs = F.fixed(self.take, self.cue, other)
        self.assertTrue(any(d.startswith(f"{k}.ok") for d in diffs))
        self.assertTrue(any(d.startswith("status") for d in diffs))

    def test_rebuild_reproduces_the_calibrator_for_every_pair(self):
        hand, frames, cal = OC.calibrate_take(self.take)
        seen = 0
        for key in CP.keys(hand):
            rb = F.rebuild(cal, key)                    # raises AssertionError on any mismatch
            if rb is None:
                continue
            seen += 1
            v = cal.results[key]
            jv = v.get("joints") or v["profile"]["quality"]["joints"]
            for j, x in rb["joints"].items():
                self.assertAlmostEqual(x["snr"], jv[j]["snr"], places=9)
                self.assertAlmostEqual(x["sigma"], max(x["sigma_open"], x["sigma_closed"]), places=12)
                self.assertEqual("snr" in x["fails"], x["snr"] < 8)
                self.assertEqual("sent" in x["fails"], x["sent_gap"] > x["sent_limit"])
                self.assertTrue(x["sent_gap_at"].split()[0] in ("open", "closed"))
            # every visit's parts lie inside the calibration window
            for vis in rb["visits"]:
                for p in vis["parts"]:
                    self.assertTrue(CP.WINDOW[0] <= p["t0"] <= p["t1"] < CP.WINDOW[1])
        self.assertEqual(seen, 4)

    def test_reference_lists_all_pairs_and_marks_pairs_without_calibration(self):
        out = F.reference(self.take, self.cue)
        self.assertTrue(out["valid"])
        for name, w in out["windows"].items():
            self.assertEqual(len(w["pairs"]), 4)
            for k, p in w["pairs"].items():
                if k in out["pairs_with_calibration"]:
                    self.assertIn(p["status"].split("（")[0], ("ok", "未評価"))
                else:
                    self.assertTrue(p["status"].startswith("未評価（この組の校正基準なし"))
                    self.assertNotIn("joints", p)
        self.assertEqual(set(out["post_minus_prep"]), set(out["pairs_with_calibration"]))
        for k, v in out["post_minus_prep"].items():
            if v["status"] == "ok":
                for j, x in v["joints"].items():
                    a = out["windows"][OC.REF_WINDOWS[0][0]]["pairs"][k]["joints"][j]["dev_deg"]
                    b = out["windows"][OC.REF_WINDOWS[1][0]]["pairs"][k]["joints"][j]["dev_deg"]
                    self.assertAlmostEqual(x["post_minus_prep_deg"], b - a, places=12)

    def test_reference_of_an_invalid_take_is_unevaluated(self):
        bad, cue = CP.mock_take(self.d / "bad", hand="left", cue={"drop": ("start",)})
        out = F.reference(bad, cue)
        self.assertFalse(out["valid"])
        self.assertEqual(out["windows"], {})
        self.assertIn("未評価", out["note"])


class Units02K1(unittest.TestCase):
    def part(self, n1=10, n2=10, drift=0., first=0., second=0., end=0., cur=None):
        return {"n_first": n1, "n_second": n2, "joints": {"22": {
            "raw_drift_second_half": drift, "sametime_first_half": first, "sametime_second_half": second,
            "sametime_end": end, "current_gap_second_half": second if cur is None else cur}}}

    def test_classes(self):
        self.assertEqual(F.classify(self.part(n2=4), "22", 5.), "SHORT")
        self.assertEqual(F.classify(self.part(drift=-2.), "22", 5.), "MOVING")
        self.assertEqual(F.classify(self.part(drift=1.9, first=12., second=6.), "22", 5.), "PERSISTS")
        self.assertEqual(F.classify(self.part(first=12., second=3.), "22", 5.), "SHRINKS")
        self.assertEqual(F.classify(self.part(first=4., second=1.), "22", 5.), "WITHIN")
        # the end of a visit (which already contains leaving the end) does not decide the class
        self.assertEqual(F.classify(self.part(first=1., second=1., end=20.), "22", 5.), "WITHIN")

    def test_window_rows_separate_same_ms_and_missing_serials(self):
        rows = [{"t": 0, "driver0": {"ms": 1500, "serial": 10}}, {"t": 1, "driver0": {"ms": 1500, "serial": 11}},
                {"t": 2, "driver0": {"ms": 1516, "serial": 14}}, {"t": 3, "driver0": {"ms": 1516, "serial": 14}},
                {"t": 4, "driver0": {"ms": 2900, "serial": 20}}, {"t": 5}]
        c = F._window_rows(rows, "0", 1500, 2800)
        self.assertEqual(c, {"received": 3, "same_ms": 1, "missing_serials": 2})

    def test_cue_detect_keeps_the_printed_value_and_the_tick_apart(self):
        d = Path(tempfile.mkdtemp())
        try:
            p = d / "cue.log"
            p.write_text("2026-12-13T21:29:04.909 tick=1000016 run file created (record_left_3_1000000.jsonl) "
                         "start=1000000 created=x\n2026-12-13T21:29:04.910 tick=1000032 run file detected +16 ms "
                         "after the probe start\n", encoding="utf-8")
            self.assertEqual(F.cue_detect(p, "record_left_3_1000000.jsonl"),
                             {"detect_read_ms": 16, "detect_tick_ms": 32})
            self.assertEqual(F.cue_detect(p, "record_left_3_9.jsonl"), {"detect_read_ms": None, "detect_tick_ms": None})
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_mode_share(self):
        self.assertEqual(F._mode_share([1., 1., 1.0000001, 2.]), .75)
        self.assertIsNone(F._mode_share([]))


@unittest.skipUnless(all((HERE / t[1]).exists() for t in F.TAKES), "02J device takes not present")
class Device02K1(unittest.TestCase):
    """The two 02J takes (raw files stay outside Git): the verdicts are unchanged and the facts the report
    relies on hold."""
    @classmethod
    def setUpClass(cls):
        cls.out = {}
        for hand, rec, cue, js in F.TAKES:
            res, diffs = F.fixed(HERE / rec, HERE / cue, F.EVID / js)
            _, _, cal = OC.calibrate_take(HERE / rec)
            cls.out[hand] = (res, diffs, {"|".join(k): F.rebuild(cal, k) for k in CP.keys(hand)})

    def test_verdicts_unchanged(self):
        self.assertEqual(self.out["left"][1], [])
        self.assertEqual(self.out["right"][1], [])
        self.assertEqual(self.out["left"][0]["partial"], ["left|ring|1"])
        self.assertTrue(self.out["right"][0]["complete4"])

    def test_left_pinky_r1_fails_on_joint_22_closed_side_only(self):
        rb = self.out["left"][2]["left|pinky|1"]
        bad = {j: v for j, v in rb["joints"].items() if v["fails"]}
        self.assertEqual(set(bad), {"22"})
        self.assertEqual(bad["22"]["fails"], ["snr"])
        self.assertEqual(bad["22"]["sigma_side"], "closed")
        self.assertLess(bad["22"]["snr"], 8)


if __name__ == "__main__":
    unittest.main()
