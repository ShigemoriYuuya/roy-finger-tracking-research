"""PINKY_WIP 02H tests: full profile validation, isolated prototype path, no write when nothing succeeded
(REVIEW_OPUS_5_5_02G 3 priority 3). Temporary folders only."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import assist_calib as C
import assist_eval as E
import assist_scenarios as S
import assist_store as ST

STD = "標準: 両手 4 指とも届かない（55%）"


def calibrate(name=STD, **kw):
    fs, skw = S.CALIBRATION[name](C.PREP_MS)
    return E.run_cal(fs, skw, **kw).results


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / ST.FILE_NAME

    def open(self):
        return ST.Store(self.path, clock=lambda: 1765600000)

    def saved_state(self):
        s = self.open()
        s.apply_calibration(calibrate())
        s.apply_calibration(calibrate(seed=11))           # every profile now has one previous
        return json.loads(self.path.read_text(encoding="utf8"))


class Validation(Base):
    KEY = f"{C.SYN_DEVICE}|left|pinky|1"

    def broken(self, change):
        d = self.saved_state()
        change(d["profiles"])
        return d

    def test_every_field_checked(self):
        cases = {
            "missing C": lambda p: p[self.KEY].pop("C"),
            "unknown key": lambda p: p[self.KEY].update(extra=1),
            "hand differs from key": lambda p: p[self.KEY].update(hand="right"),
            "finger differs from key": lambda p: p[self.KEY].update(finger="ring"),
            "range differs from key": lambda p: p[self.KEY].update(range="0"),
            "device differs from key": lambda p: p[self.KEY].update(device="other"),
            "bad range in key": lambda p: p.update({f"{C.SYN_DEVICE}|left|pinky|2": p.pop(self.KEY)}),
            "empty device in key": lambda p: p.update({"|left|pinky|1": p.pop(self.KEY)}),
            "unknown method": lambda p: p[self.KEY].update(method="x"),
            "empty dataVersion": lambda p: p[self.KEY].update(dataVersion=""),
            "axisStatus": lambda p: p[self.KEY].update(axisStatus="guess"),
            "generation bool": lambda p: p[self.KEY].update(generation=True),
            "ring joint in pinky": lambda p: p[self.KEY]["C"].update({"17": 30.}),
            "joint missing": lambda p: p[self.KEY]["sigma"].pop("23"),
            "C not finite": lambda p: p[self.KEY]["C"].update({"23": float("nan")}),
            "C zero": lambda p: p[self.KEY]["C"].update({"23": 0}),
            "C bool": lambda p: p[self.KEY]["C"].update({"23": True}),
            "sigma zero": lambda p: p[self.KEY]["sigma"].update({"24": 0.}),
            "o not unit": lambda p: p[self.KEY]["o"].update({"22": [1., 1., 0., 0.]}),
            "o wrong size": lambda p: p[self.KEY]["o"].update({"22": [1., 0., 0.]}),
            "u not unit": lambda p: p[self.KEY]["u"].update({"24": [0., 0., 2.]}),
            "u text": lambda p: p[self.KEY]["u"].update({"24": ["0", "0", "1"]}),
            "quality not object": lambda p: p[self.KEY].update(quality=[]),
            "previous of previous": lambda p: p[self.KEY]["previous"].update(previous=copy.deepcopy(p[self.KEY]["previous"])),
            "bad previous": lambda p: p[self.KEY]["previous"]["C"].update({"23": -4.}),
        }
        for name, change in cases.items():
            with self.subTest(name):
                d = self.broken(change)
                with self.assertRaises(ValueError):
                    ST.check_state(d)
                self.path.write_text(json.dumps(d), encoding="utf8")
                s = self.open()
                self.assertTrue(s.corrupt)                   # nothing of it is drawn, used or restored
                self.assertEqual(s.state["profiles"], {})
                self.assertEqual(s.profiles_for(C.SYN_DEVICE, C.syn_axis_data()), {})
                self.assertEqual(s.stored_profiles(C.SYN_DEVICE), {})
                for p in self.dir.iterdir():
                    if p.name != ST.FILE_NAME:
                        p.unlink()

    def test_valid_file_passes(self):
        d = self.saved_state()
        ST.check_state(d)
        self.assertEqual(len(d["profiles"]), 4)

    def test_02g_method_still_readable(self):
        d = self.saved_state()
        d["profiles"][self.KEY]["method"] = "02G-10s-v1"
        ST.check_state(d)


class Isolation(Base):
    def test_only_the_prototype_file_name(self):
        for name in ("settings.json", "ring_pinky_assist.json", "notes.txt"):
            with self.assertRaises(ValueError):
                ST.Store(self.dir / name)

    def test_other_files_never_moved_or_replaced(self):
        other = self.dir / "settings.json"
        other.write_text("{broken", encoding="utf8")
        s = self.open()
        s.set_control("left", "ring", level=10)
        self.path.write_text("{", encoding="utf8")
        s2 = self.open()
        s2.set_control("left", "ring", level=20)
        self.assertEqual(other.read_text(encoding="utf8"), "{broken")
        self.assertEqual(sorted(p.name for p in self.dir.iterdir() if ".corrupt-" not in p.name),
                         sorted([ST.FILE_NAME, "settings.json"]))


class NothingSaved(Base):
    def test_all_failed_writes_nothing(self):
        s = self.open()
        s.set_control("left", "ring", level=40)
        before = self.path.read_bytes()
        ok, err = s.apply_calibration(calibrate("片手失敗: 左手が動かない", hands=("left",)))
        self.assertEqual((ok, err), (True, None))
        self.assertEqual(self.path.read_bytes(), before)           # no write, revision unchanged
        self.assertIn("書き込みなし", s.notice)
        self.assertIn("revision 1", s.notice)

    def test_first_failure_creates_no_file(self):
        s = self.open()
        s.apply_calibration(calibrate("片手失敗: 左手が動かない", hands=("left",)))
        self.assertFalse(self.path.exists())

    def test_had_profile(self):
        s = self.open()
        self.assertEqual(s.had_profile(C.SYN_DEVICE), set())
        s.apply_calibration(calibrate("動かない指: 右薬指"))
        self.assertEqual(s.had_profile(C.SYN_DEVICE),
                         {("left", "ring", "1"), ("left", "pinky", "1"), ("right", "pinky", "1")})
        self.assertEqual(s.had_profile("other"), set())


if __name__ == "__main__":
    unittest.main()
