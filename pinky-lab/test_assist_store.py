"""PINKY_WIP 02G tests: automatic saving (CALIBRATION.md 5, REVIEW_OPUS_5_5_02F 3.2-4). Temporary folders only."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import assist_calib as C
import assist_core as K
import assist_eval as E
import assist_scenarios as S
import assist_store as ST


def calibrate(name="標準: 両手 4 指とも届かない（55%）", **kw):
    fs, skw = S.CALIBRATION[name](C.PREP_MS)
    return E.run_cal(fs, skw, **kw).results


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / ST.FILE_NAME

    def open(self):
        return ST.Store(self.path, clock=lambda: 1765600000)

    def disk(self):
        return json.loads(self.path.read_text(encoding="utf8"))

    def test_defaults_and_no_file_until_change(self):
        s = self.open()
        self.assertFalse(self.path.exists())
        self.assertEqual(s.control("left", "ring"), K.DEFAULT_CONTROL)
        self.assertEqual(s.state["schemaVersion"], 3)
        self.assertIs(s.state["autoCalibration"], False)

    def test_example_settings_survive_restart_and_recalibration(self):
        s = self.open()
        s.set_control("left", "ring", deadZone=25, level=50)
        s.set_control("left", "pinky", deadZone=50, level=75)
        s.set_control("right", "ring", enabled=False)
        s.set_control("right", "pinky", deadZone=50, level=50)
        ok, _ = s.apply_calibration(calibrate())
        self.assertTrue(ok)
        s2 = self.open()                                          # restart
        c = s2.state["controls"]
        self.assertEqual((c["left"]["ring"]["deadZone"], c["left"]["ring"]["level"]), (25, 50))
        self.assertEqual((c["left"]["pinky"]["deadZone"], c["left"]["pinky"]["level"]), (50, 75))
        self.assertIs(c["right"]["ring"]["enabled"], False)
        self.assertEqual((c["right"]["pinky"]["deadZone"], c["right"]["pinky"]["level"]), (50, 50))
        self.assertEqual(len(s2.state["profiles"]), 4)
        self.assertEqual(set(s2.stored_profiles(C.SYN_DEVICE)), {(h, f, "1") for h in K.HANDS for f in K.FINGERS})
        self.assertEqual(set(s2.profiles_for(C.SYN_DEVICE, C.syn_axis_data())),
                         {(h, f, "1") for h in K.HANDS for f in K.FINGERS})
        ok, _ = s2.apply_calibration(calibrate())                 # recalibration keeps the settings
        s3 = self.open()
        self.assertEqual(s3.state["controls"], c)
        for v in s3.state["profiles"].values():
            self.assertIn("previous", v)
            self.assertNotIn("previous", v["previous"])          # one level of history only

    def test_preview_then_commit(self):
        s = self.open()
        s.set_control("left", "pinky", level=50)
        rev = self.disk()["revision"]
        for v in range(51, 80):                                   # dragging: preview only
            s.preview_control("left", "pinky", level=v)
        self.assertEqual(self.disk()["revision"], rev)
        self.assertEqual(self.disk()["controls"]["left"]["pinky"]["level"], 50)
        self.assertEqual(s.control("left", "pinky")["level"], 79)
        s.commit()                                                # released
        self.assertEqual(self.disk()["revision"], rev + 1)
        self.assertEqual(self.disk()["controls"]["left"]["pinky"]["level"], 79)

    def test_level_changed_during_calibration(self):
        fs, skw = S.CALIBRATION["標準: 両手 4 指とも届かない（55%）"](C.PREP_MS)
        s = self.open()
        clock = C.Clock(0)
        st = C.SyntheticStream(fs, **skw)
        cal = C.Calibrator(K.HANDS, C.syn_axis_data(), clock).start()
        changed = False
        while cal.state != "done":
            clock.advance(33)
            cal.feed(st.frames_until(clock.now()))
            if not changed and clock.now() > 6000:
                s.set_control("right", "pinky", level=90)         # user moves the level mid-calibration
                changed = True
            cal.tick()
        s.apply_calibration(cal.results)
        d = self.disk()
        self.assertEqual(d["controls"]["right"]["pinky"]["level"], 90)
        self.assertEqual(len(d["profiles"]), 4)

    def test_cancel_saves_nothing(self):
        s = self.open()
        s.set_control("left", "ring", level=60)
        before = self.path.read_bytes()
        fs, skw = S.CALIBRATION["標準: 両手 4 指とも届かない（55%）"](C.PREP_MS)
        clock = C.Clock(0)
        cal = C.Calibrator(K.HANDS, C.syn_axis_data(), clock).start()
        clock.advance(4000)
        cal.feed(C.SyntheticStream(fs, **skw).frames_until(clock.now()))
        cal.cancel()
        self.assertIsNone(cal.results)
        self.assertEqual(self.path.read_bytes(), before)

    def test_failed_finger_keeps_previous(self):
        s = self.open()
        s.apply_calibration(calibrate())
        key = ST.profile_key(C.SYN_DEVICE, "right", "ring", "1")
        old = dict(s.state["profiles"][key])
        res = calibrate("動かない指: 右薬指", seed=5)
        s.apply_calibration(res)
        self.assertEqual(s.state["profiles"][key], old)          # the failure kept the last good value
        other = s.state["profiles"][ST.profile_key(C.SYN_DEVICE, "left", "ring", "1")]
        self.assertIn("previous", other)

    def test_write_failure_keeps_previous(self):
        s = self.open()
        s.set_control("left", "ring", level=40)
        good = self.path.read_bytes()
        with mock.patch.object(ST.os, "replace", side_effect=OSError("disk full")):
            ok, err = s.set_control("left", "ring", level=99)
        self.assertFalse(ok)
        self.assertIn("disk full", err)
        self.assertIn("失敗", s.notice)
        self.assertEqual(s.control("left", "ring")["level"], 40)   # in effect: the previous valid value
        self.assertEqual(self.path.read_bytes(), good)
        self.assertEqual([p.name for p in self.dir.iterdir()], [ST.FILE_NAME])   # no temp file left
        with mock.patch.object(ST.os, "replace", side_effect=OSError("disk full")):
            ok, _ = s.apply_calibration(calibrate())
        self.assertFalse(ok)
        self.assertEqual(s.state["profiles"], {})
        ok, _ = s.set_control("left", "ring", level=70)             # the next save works again
        self.assertTrue(ok)
        self.assertEqual(self.disk()["controls"]["left"]["ring"]["level"], 70)

    def test_corrupt_file(self):
        for bad in ("{", "[]", json.dumps({"schemaVersion": 2}), '{"schemaVersion": 3, "schemaVersion": 3}',
                    "x" * (ST.MAX_BYTES + 1)):
            self.path.write_text(bad, encoding="utf8")
            s = self.open()
            self.assertTrue(s.corrupt)
            self.assertIn("壊れ", s.notice)
            self.assertEqual(s.control("left", "pinky"), K.DEFAULT_CONTROL)
            s.set_control("left", "pinky", level=33)
            kept = [p for p in self.dir.iterdir() if ".corrupt-" in p.name]
            self.assertEqual(len(kept), 1)                         # original moved aside, not deleted
            self.assertEqual(kept[0].read_text(encoding="utf8"), bad)
            kept[0].unlink()
            self.path.unlink()
        d = dict(ST.default_state())
        d["controls"]["left"]["ring"]["deadZone"] = 140
        self.path.write_text(json.dumps(d), encoding="utf8")
        self.assertTrue(self.open().corrupt)

    def test_revert_to_previous_calibration(self):
        s = self.open()
        s.apply_calibration(calibrate())
        key = ST.profile_key(C.SYN_DEVICE, "left", "pinky", "1")
        first = {k: v for k, v in s.state["profiles"][key].items()}
        ok, _ = s.revert_profile(key)
        self.assertFalse(ok)                                        # nothing before the first calibration
        s.apply_calibration(calibrate(seed=11))
        second = {k: v for k, v in s.state["profiles"][key].items() if k != "previous"}
        ok, _ = s.revert_profile(key)
        self.assertTrue(ok)
        now = self.open().state["profiles"][key]
        self.assertEqual({k: v for k, v in now.items() if k != "previous"},
                         {k: v for k, v in json.loads(json.dumps(first)).items() if k != "previous"})
        self.assertEqual({k: v for k, v in now["previous"].items()},
                         json.loads(json.dumps(second)))

    def test_refuses_product_location(self):
        appdata = os.environ.get("APPDATA") or str(self.dir)
        with mock.patch.dict(os.environ, {"APPDATA": appdata}):
            for bad in (Path(appdata) / "RoyFingerSmoother" / "proto.json", self.dir / "config.json"):
                with self.assertRaises(ValueError):
                    ST.Store(bad)
        self.assertTrue(str(ST.DEFAULT_DIR).replace("\\", "/").endswith("pinky-lab/out/assist_02g"))

    def test_saved_file_is_valid_and_atomic(self):
        s = self.open()
        s.set_control("right", "ring", openOverride=12)
        ST.check_state(self.disk())
        self.assertEqual(self.disk()["controls"]["right"]["ring"]["openOverride"], 12)
        s.set_control("right", "ring", openOverride=None)
        self.assertIsNone(self.disk()["controls"]["right"]["ring"]["openOverride"])
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [ST.FILE_NAME])


if __name__ == "__main__":
    unittest.main()
