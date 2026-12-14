"""PINKY_WIP Alpha 0.2: first end-to-end check on the test-only channel (never the live one), with no runs/, no past
settings and no calibration: start -> check -> non-zero driver response at a grip angle -> uncheck -> zero, for all
four fingers, then global OFF and an open hand. The C++ test program is the real driver code (driver.hpp)."""
import ctypes
import math
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

import alpha_calib as AC
import alpha_ipc
import alpha_settings as AS
from alpha_session import Session, PAIRS, C, K

EXE = Path(__file__).parent / "out/alpha_build/Release/alpha_test.exe"
ORDER = [("left", "ring"), ("left", "pinky"), ("right", "ring"), ("right", "pinky")]


def poses(standard, fraction):
    """Quaternions o * exp(u * theta / 2) with theta = fraction x C per joint, in the test program's order."""
    out = []
    for key in ORDER:
        p = standard[key]
        for j in K.FINGER[key[1]]["joints"]:
            half = math.radians(fraction * p["C"][j]) / 2
            q = AC.A.mul(p["o"][j], (math.cos(half), *(math.sin(half) * v for v in p["u"][j])))
            out += [f"{v:.9f}" for v in q]
    return out


@unittest.skipUnless(EXE.exists(), "build_alpha.py has not been run")
class FirstUse(unittest.TestCase):
    def test_check_only_four_fingers(self):
        standard = AC.load_standard()
        self.assertEqual(set(standard), set(PAIRS))
        ticks = ctypes.windll.kernel32.GetTickCount64
        ticks.restype = ctypes.c_ulonglong
        grip_ms, total_ms = 9000, 11000
        args = [str(EXE), "pose", str(total_ms), str(grip_ms), *poses(standard, .6), *poses(standard, 0.)]
        with patch.object(alpha_ipc, "_NAME", r"Local\RoyPinkyAlphaTest01"), tempfile.TemporaryDirectory() as folder:
            settings = AS.Settings(Path(folder) / AS.FILE_NAME)
            session = Session(clock=C.SourceClock(ticks), settings=settings, standard=standard,
                              factory=alpha_ipc.Client)
            with subprocess.Popen(args) as process:
                start = time.monotonic()

                def wait_for(condition, seconds=1.5):
                    end = time.monotonic() + seconds
                    while True:
                        time.sleep(.02)
                        state = session.tick()
                        if condition(state):
                            return state
                        self.assertIsNone(process.poll(), "test program ended early")
                        if time.monotonic() >= end:
                            self.fail(str({k: (r["text"], r["delta"]) for k, r in state["rows"].items()}))

                def answered(s):
                    return len(session.frames) == 2 and all(
                        f["revision"] == (session.revision if session.command() else 0) for f in session.frames.values())

                def deltas():
                    return {(h, f): session.frames[h]["delta"][f] for h, f in PAIRS}

                try:
                    state = wait_for(lambda s: s["connected"] and len(s["hands"]) == 2)
                    self.assertTrue(all(r["status"] == "off" for r in state["rows"].values()))
                    for key in ORDER:                        # each finger alone: non-zero there, zero elsewhere
                        session.set_selected(*key, True)
                        state = wait_for(lambda s: answered(s) and s["rows"][key]["status"] == "active")
                        d = deltas()
                        self.assertGreater(d[key], 1., d)
                        self.assertTrue(all(v == 0 for k, v in d.items() if k != key), d)
                        self.assertTrue(state["rows"][key]["text"].startswith("補正中 "))
                        session.set_selected(*key, False)
                        wait_for(lambda s: answered(s) and not any(deltas().values()))
                    for key in ORDER:
                        session.set_selected(*key, True)
                    wait_for(lambda s: answered(s) and all(v > 1. for v in deltas().values()))
                    session.all_off()                        # global OFF: zero, unchecked
                    state = wait_for(lambda s: answered(s) and not any(deltas().values()))
                    self.assertFalse(any(r["selected"] for r in state["rows"].values()))
                    for key in ORDER:                        # checking again resumes, still no calibration
                        session.set_selected(*key, True)
                    wait_for(lambda s: answered(s) and all(v > 1. for v in deltas().values()))
                    self.assertLess(time.monotonic() - start, grip_ms / 1000 - .5, "too slow for the grip phase")
                    # open hand: checked, but no added bend
                    state = wait_for(lambda s: answered(s) and all(r["status"] == "nochange" for r in s["rows"].values()),
                                     grip_ms / 1000 + 1)
                    self.assertTrue(all(v < .01 for v in deltas().values()), deltas())
                finally:
                    session.close()
                    if process.poll() is None:
                        process.terminate()


if __name__ == "__main__":
    unittest.main()
