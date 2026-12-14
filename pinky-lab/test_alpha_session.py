"""PINKY_WIP Alpha 0.2: session tests with synthetic poses, a temporary settings file and a fake driver link (no IPC).

The synthetic hand has its own axes, so the 'standard' here is built from the synthetic axes (test data only). The
shipped standard reference is checked separately (TestStandard)."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import alpha_calib as AC
import alpha_settings as AS
from alpha_session import Session, PAIRS
import assist_calib as C
import assist_core as K

RP, RR, LP, LR = ("right", "pinky"), ("right", "ring"), ("left", "pinky"), ("left", "ring")


def syn_standard(scale=.55):
    out = {}
    for h, f in PAIRS:
        d = C.SYN[h][f]
        js = K.FINGER[f]["joints"]
        out[h, f] = {"version": "test-standard", "o": {j: tuple(d["o"][j]) for j in js},
                     "u": {j: tuple(d["u"][j]) for j in js}, "C": {j: scale * d["T"][j] for j in js},
                     "sigma": {j: 1. for j in js}}
    return out


class FakeDriver:
    """Echoes like the Alpha driver: revision of the command, 3 deg on every commanded finger of that hand."""
    def __init__(self):
        self.frames, self.log = [], []
        self.enabled, self.revision, self.fingers = False, 0, {}
        self.closed = self.fail_read = False

    def read(self):
        if self.fail_read:
            raise OSError("gone")
        return self.frames

    def publish(self, enabled, revision, fingers):
        self.enabled, self.revision, self.fingers = enabled, revision if enabled else 0, dict(fingers)
        self.log.append(("publish", enabled, sorted(fingers)))

    def close(self):
        self.closed = True


class SpySettings(AS.Settings):
    def __init__(self, path, log):
        self.log = log
        super().__init__(path)

    def save(self, clean):
        self.log.append(("save", clean))
        return super().save(clean)


class Base(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.path = self.dir / AS.FILE_NAME
        self.clock = C.Clock(1000)
        self.stream = C.SyntheticStream({})
        self.sent_stream = None
        self.gen = {"left": 1, "right": 1}
        self.connect()

    def connect(self):
        self.client = FakeDriver()
        self.settings = SpySettings(self.path, self.client.log)
        self.session = Session(clock=self.clock, settings=self.settings, standard=syn_standard(),
                               factory=lambda: self.client)
        return self.advance()

    def advance(self, ms=25, hands=("left", "right")):
        t = int(self.clock.advance(ms))
        raw = self.stream.frame_at(t)
        sent = self.sent_stream.frame_at(t) if self.sent_stream else raw
        frames = []
        for a, b in zip(raw, sent):
            if a.hand not in hands:
                continue
            on = self.client.enabled
            frames.append(dict(hand=a.hand, t=t, gen=self.gen[a.hand], serial=a.serial, raw=a.raw, sent=b.sent,
                               revision=self.client.revision if on else 0,
                               delta={f: 3. if on and (a.hand, f) in self.client.fingers and not K.no_effect(
                                   self.client.fingers[a.hand, f]["control"]) else 0. for f in K.FINGERS}))
        self.client.frames = frames
        return self.session.tick()

    def run_ms(self, ms, **kw):
        for _ in range(ms // 25):
            state = self.advance(**kw)
        return state

    def active(self):
        return set(self.session.command())


class TestCheckbox(Base):
    def test_first_start_all_unchecked(self):
        state = self.advance()
        self.assertTrue(all(not r["selected"] and r["status"] == "off" for r in state["rows"].values()))
        self.assertFalse(self.client.enabled)

    def test_check_only_right_pinky_no_calibration(self):
        self.advance()
        self.session.set_selected(*RP, True)
        self.assertEqual(self.active(), {RP})
        self.assertTrue(self.client.enabled)                 # sent at once, no extra button or pass
        self.assertEqual(self.client.fingers[RP]["profile"]["version"], "test-standard")
        state = self.advance()
        self.assertEqual(state["rows"][RP]["text"], "補正中 3.0°")
        self.assertEqual({k for k, r in state["rows"].items() if r["status"] == "active"}, {RP})
        self.session.set_selected(*RP, False)
        state = self.advance()
        self.assertFalse(self.client.enabled)
        self.assertEqual(state["rows"][RP]["status"], "off")
        self.assertTrue(all(v == 0 for fr in self.client.frames for v in fr["delta"].values()))

    def test_four_fingers_independent(self):
        self.advance()
        on = set()
        for key in (RP, RR, LP, LR):
            self.session.set_selected(*key, True)
            on.add(key)
            state = self.advance()
            self.assertEqual(self.active(), on)
            self.assertEqual({k for k, r in state["rows"].items() if r["status"] == "active"}, on)
        for key in (RR, LP):
            self.session.set_selected(*key, False)
            on.discard(key)
            self.advance()
            self.assertEqual(set(self.client.fingers), on)

    def test_selected_before_input_waits(self):
        self.client.frames = []
        self.session.frames.clear()
        self.session.set_selected(*LR, True)
        state = self.session.tick()
        self.assertEqual(state["rows"][LR]["status"], "waiting")
        self.assertFalse(self.client.enabled)
        self.advance()
        self.assertEqual(self.active(), {LR})

    def test_zero_settings_pass_through(self):
        self.advance()
        self.session.set_control(*RP, deadZone=0, level=0)
        self.session.set_selected(*RP, True)
        self.assertTrue(K.no_effect(self.client.fingers[RP]["control"]))
        state = self.advance()
        self.assertTrue(state["rows"][RP]["text"].startswith("補正オン・変化なし"), state["rows"][RP])

    def test_global_off_sends_before_saving_and_rechecks(self):
        self.advance()
        for key in PAIRS:
            self.session.set_selected(*key, True)
        self.advance()
        self.client.log.clear()
        self.session.all_off()
        self.assertEqual(self.client.log[0], ("publish", False, []))
        self.assertEqual(self.client.log[1], ("save", False))
        self.assertFalse(self.client.enabled)
        state = self.advance()
        self.assertTrue(all(not r["selected"] for r in state["rows"].values()))
        self.assertEqual(self.active(), set())
        self.session.set_selected(*LP, True)
        self.advance()
        self.assertEqual(self.active(), {LP})

    def test_hand_loss_unchecks_that_hand_only(self):
        self.advance()
        self.session.set_selected(*RP, True)
        self.session.set_selected(*LP, True)
        self.advance()
        state = self.run_ms(500, hands=("left",))
        self.assertFalse(state["rows"][RP]["selected"])
        self.assertTrue(state["rows"][LP]["selected"])
        self.assertEqual(self.active(), {LP})
        self.run_ms(100)                                     # right is back: no old ON is resent
        self.assertEqual(self.active(), {LP})
        self.session.set_selected(*RP, True)
        self.assertEqual(self.active(), {LP, RP})

    def test_generation_change_unchecks(self):
        self.advance()
        self.session.set_selected(*RR, True)
        self.advance()
        self.gen["right"] = 2
        state = self.advance()
        self.assertFalse(state["rows"][RR]["selected"])
        self.assertNotIn(RR, self.client.fingers)

    def test_link_loss_unchecks_all_and_reconnect(self):
        self.advance()
        self.session.set_selected(*RP, True)
        self.advance()
        self.client.fail_read = True
        state = self.advance()
        self.assertFalse(state["linked"])
        self.assertFalse(any(r["selected"] for r in state["rows"].values()))
        self.client = FakeDriver()
        self.session.factory = lambda: self.client
        state = self.run_ms(600)
        self.assertTrue(state["connected"])
        self.assertFalse(self.client.enabled)
        self.session.set_selected(*RP, True)
        self.assertEqual(self.active(), {RP})

    def test_screen_stall_expires(self):
        self.advance()
        self.session.set_selected(*RP, True)
        self.advance()
        self.clock.advance(450)                              # the screen did not run for 450 ms
        state = self.advance()
        self.assertFalse(state["rows"][RP]["selected"])

    def test_save_failure_stops(self):
        self.advance()
        self.session.set_selected(*RP, True)
        self.settings.save = lambda clean: (False, "denied")
        state = self.run_ms(400)
        self.assertTrue(state["save_error"])
        self.assertFalse(self.client.enabled)
        self.session.set_selected(*RP, True)
        self.assertEqual(self.active(), set())


class TestSaving(Base):
    def test_restore_after_normal_exit(self):
        self.advance()
        self.session.set_control(*RP, deadZone=50, level=50, openOverride=10)
        self.session.set_selected(*RP, True)
        self.session.close()
        self.assertTrue(self.client.closed)
        self.assertFalse(self.client.enabled)
        self.assertTrue(json.loads(self.path.read_text(encoding="utf8"))["cleanExit"])
        self.connect()
        c = self.session.control(*RP)
        self.assertEqual((c["deadZone"], c["level"], c["openOverride"], c["selected"]), (50, 50, 10, True))
        self.assertFalse(json.loads(self.path.read_text(encoding="utf8"))["cleanExit"])
        self.advance()
        self.assertEqual(self.active(), {RP})

    def test_crash_restarts_unchecked(self):
        self.advance()
        self.session.set_control(*LR, deadZone=50, level=50)
        self.session.set_selected(*LR, True)
        self.run_ms(400)                                     # saved while running (cleanExit false), never closed
        self.connect()
        c = self.session.control(*LR)
        self.assertEqual((c["deadZone"], c["level"], c["selected"]), (50, 50, False))
        self.assertIn("正常に終了しなかった", self.session.message)

    def test_migration_from_alpha_01_never_checks(self):
        legacy = {"controls": {h: {f: {"enabled": True, "deadZone": 40, "level": 70, "openOverride": None}
                                   for f in K.FINGERS} for h in K.HANDS}}
        folder = self.dir / "m"
        folder.mkdir()
        (folder / AS.LEGACY).write_text(json.dumps(legacy), encoding="utf8")
        s = AS.Settings(folder / AS.FILE_NAME)
        for key in PAIRS:
            self.assertEqual((s.finger(*key)["deadZone"], s.finger(*key)["level"], s.finger(*key)["selected"]),
                             (40, 70, False))
        self.assertIn("引き継いでいません", s.notice)

    def test_broken_file_starts_default(self):
        self.path.write_text("{bad", encoding="utf8")
        s = AS.Settings(self.path)
        self.assertFalse(any(s.finger(*k)["selected"] for k in PAIRS))
        self.assertTrue(self.path.with_suffix(".bad").exists())

    def test_product_folder_refused(self):
        with self.assertRaises(ValueError):
            AS.Settings(self.dir / "RoyFingerSmoother" / AS.FILE_NAME)


def grip_track(start, period=2000, odd=None, depth=1.3):
    base = C.cycles(start=start, period=period)
    if odd is None:
        return base
    a, b = start + odd * period, start + (odd + 1) * period
    return lambda t: base(t) * (depth if a <= t < b else 1.)


class TestCalibration(Base):
    def measure(self, hands=("right",), fingers=(RP, RR), track=None, sent_scale=None):
        start = self.clock.now() + C.PREP_MS + 200
        sims = {k: C.FingerSim(track=track or grip_track(start), deficit="linear") for k in fingers}
        self.stream.fingers = sims
        if sent_scale:
            self.sent_stream = C.SyntheticStream({k: C.FingerSim(track=s.track, joint_deficit={
                j: .55 * sent_scale for j in K.FINGER[k[1]]["joints"]}) for k, s in sims.items()})
            self.sent_stream.rand.setstate(self.stream.rand.getstate())
        self.session.start(list(hands))
        states = [self.advance() for _ in range((C.PREP_MS + C.MEASURE_MS) // 25 + 3)]
        self.assertEqual(states[-1]["phase"], "idle")
        return states

    def test_paused_while_measuring_then_follows_check(self):
        self.advance()
        self.session.set_selected(*RP, True)
        self.session.set_selected(*LP, True)
        self.advance()
        start = self.clock.now() + C.PREP_MS + 200
        self.stream.fingers = {RP: C.FingerSim(track=grip_track(start)), RR: C.FingerSim(track=grip_track(start))}
        self.session.start(["right"])
        state = self.advance()
        self.assertEqual(state["rows"][RP]["status"], "paused")
        self.assertEqual(self.active(), {LP})
        for _ in range((C.PREP_MS + C.MEASURE_MS) // 25 + 3):
            state = self.advance()
        self.assertEqual(state["phase"], "idle")
        self.assertEqual(self.active(), {LP, RP})            # follows the latest checkbox
        self.assertEqual(state["rows"][RP]["base"], "standard")     # nothing changes until chosen
        self.assertTrue(state["rows"][RP]["result"]["ok"], state["rows"][RP]["result"])
        self.assertIn("握り幅", state["rows"][RP]["result"]["text"])
        self.assertIn("（D25）", state["rows"][RP]["result"]["text"])

    def test_global_off_during_measuring_is_kept(self):
        self.advance()
        self.session.set_selected(*RP, True)
        start = self.clock.now() + C.PREP_MS + 200
        self.stream.fingers = {RP: C.FingerSim(track=grip_track(start))}
        self.session.start(["right"])
        self.run_ms(3000)
        self.session.all_off()
        state = self.run_ms(C.PREP_MS + C.MEASURE_MS)
        self.assertEqual(state["phase"], "idle")
        self.assertEqual(self.active(), set())
        self.assertFalse(state["rows"][RP]["selected"])

    def test_choices(self):
        self.advance()
        self.measure()
        old = self.session.base_of(*RP)[1]
        self.session.choose(*RP, "update")
        base, prof = self.session.base_of(*RP)
        self.assertEqual(base, "personal")
        self.assertEqual(prof["method"], AC.METHOD)
        self.assertNotEqual(prof["C"], old["C"])
        self.session.choose(*RR, "keep")
        self.assertEqual(self.session.base_of(*RR)[0], "standard")
        self.session.set_selected(*RP, True)
        self.advance()
        self.assertEqual(self.client.fingers[RP]["profile"]["method"], AC.METHOD)
        self.session.set_base(*RP, "standard")              # 標準に戻す
        self.assertEqual(self.client.fingers[RP]["profile"]["version"], "test-standard")
        self.session.set_base(*RP, "personal")
        self.assertEqual(self.session.base_of(*RP)[0], "personal")
        self.session.close()
        self.connect()                                       # personal kept apart from the standard, restored
        self.assertEqual(self.session.base_of(*RP)[0], "personal")
        self.measure()
        self.session.choose(*RP, "standard")
        self.assertEqual(self.session.base_of(*RP)[0], "standard")
        self.assertTrue(self.session.settings.personal(*RP, "test-standard"))

    def test_manual_d_l_not_overwritten(self):
        self.advance()
        self.session.set_control(*RP, deadZone=50, level=50)
        self.measure()
        self.session.choose(*RP, "update")
        c = self.session.control(*RP)
        self.assertEqual((c["deadZone"], c["level"]), (50, 50))

    def test_no_motion_keeps_setting_and_output(self):
        self.advance()
        self.session.set_selected(*RR, True)
        states = self.measure(fingers=(), track=C.still())
        row = states[-1]["rows"][RR]
        self.assertFalse(row["result"]["ok"])
        self.assertIn("見送り", row["result"]["text"])
        self.assertEqual(self.active(), {RR})
        self.assertEqual(row["base"], "standard")

    def test_cancel(self):
        self.advance()
        self.session.set_selected(*RP, True)
        self.stream.fingers = {RP: C.FingerSim(track=grip_track(self.clock.now() + 1700))}
        self.session.start(["right"])
        self.run_ms(3000)
        self.session.cancel()
        state = self.advance()
        self.assertEqual(state["phase"], "idle")
        self.assertIsNone(state["rows"][RP]["result"])
        self.assertEqual(self.active(), {RP})

    def test_left_ring_endpoint_gap_and_outlier_trip(self):
        """Synthetic reproduction (no real data of that trial is kept): sent reaches only 80 % of raw at the closed
        end and one trip of five is squeezed 30 % deeper. The 0.1 (raw based) calibrator rejects such input; 0.2 measures on
        sent, drops the outlier trip and offers an update."""
        self.advance()
        start = self.clock.now() + C.PREP_MS + 200
        states = self.measure(hands=("left",), fingers=(LR,), track=grip_track(start, odd=2), sent_scale=.8)
        res = states[-1]["rows"][LR]["result"]
        self.assertTrue(res["ok"], res)
        self.assertGreaterEqual(res["cycles"] - res["used"], 1)
        self.session.choose(*LR, "update")
        prof = self.session.base_of(*LR)[1]
        for j in K.FINGER["ring"]["joints"]:
            want = .55 * .8 * C.SYN["left"]["ring"]["T"][j]
            self.assertAlmostEqual(prof["C"][j], want, delta=.08 * want)
        clock = C.Clock(0)
        track = grip_track(C.PREP_MS + 200)
        raw = C.SyntheticStream({LR: C.FingerSim(track=track, deficit="linear")})
        sent = C.SyntheticStream({LR: C.FingerSim(track=track, joint_deficit={j: .44 for j in ("17", "18", "19")})})
        old = C.Calibrator(["left"], C.syn_axis_data(), clock).start()
        while old.state in ("prep", "measuring"):
            t = clock.advance(11)
            old.feed([C.Frame(x.t, x.hand, x.rng, x.raw, y.sent, x.device, x.gen, x.serial)
                      for x, y in zip(raw.frame_at(t), sent.frame_at(t))])
            old.tick()
        self.assertIn("sent", old.results[("left", "ring", "1")]["why"])


class TestPersonalPersistence(Base):
    """Alpha 0.2A: the left ring personal adjustment survives every exit path (review 23660de, item 2).
    Each stage records (personal keys, left ring base, cleanExit, selected) read from the file itself."""
    measure = TestCalibration.measure

    def stage(self, label):
        s = json.loads(self.path.read_text(encoding="utf8"))
        row = (label, sorted(s["personal"]), s["fingers"]["left|ring"]["base"], s["cleanExit"],
               s["fingers"]["left|ring"]["selected"])
        self.stages.append(row)
        return row

    def updated(self):
        self.stages = []
        self.advance()
        self.session.set_control(*LR, deadZone=40, level=70)
        self.session.set_selected(*LR, True)
        self.measure(hands=("left",), fingers=(LR, LP))
        self.session.choose(*LR, "update")
        self.assertIn("左薬指の自分の設定を保存しました", self.session.message)
        self.assertEqual(self.stage("update saved (no wait)"), ("update saved (no wait)", ["left|ring"], "personal",
                                                                 False, True))
        return self.session.base_of(*LR)[1]

    def restarted(self):
        self.connect()
        self.stage("restart")
        c = self.session.control(*LR)
        self.assertEqual((c["deadZone"], c["level"]), (40, 70))
        self.assertTrue(self.session.settings.personal(*LR, "test-standard"))

    def test_a_update_then_close(self):
        prof = self.updated()
        self.session.close()
        self.assertEqual(self.stage("close")[1:], (["left|ring"], "personal", True, True))
        self.restarted()
        self.assertEqual(self.session.base_of(*LR), ("personal", prof))
        self.assertTrue(self.session.control(*LR)["selected"])
        self.advance()
        self.assertEqual(self.client.fingers[LR]["profile"]["C"], prof["C"])      # output uses the personal one
        self.assertEqual(self.stages[-1][1:], (["left|ring"], "personal", False, True))
        self.print_stages("a")

    def test_b_update_standard_esc_close(self):
        prof = self.updated()
        self.session.set_base(*LR, "standard")
        self.run_ms(400)
        self.assertEqual(self.stage("back to standard")[1:], (["left|ring"], "standard", False, True))
        self.session.all_off()
        self.assertEqual(self.stage("Esc")[1:], (["left|ring"], "standard", False, False))
        self.session.close()
        self.assertEqual(self.stage("close")[1:], (["left|ring"], "standard", True, False))
        self.restarted()
        self.assertEqual(self.session.base_of(*LR)[0], "standard")
        self.assertTrue(self.advance()["rows"][LR]["has_personal"])
        self.session.set_base(*LR, "personal")                   # no new measurement needed
        self.assertEqual(self.session.base_of(*LR), ("personal", prof))
        self.print_stages("b")

    def test_abnormal_exit_keeps_personal_unchecked(self):
        prof = self.updated()
        self.run_ms(400)                                         # never closed
        self.restarted()
        self.assertEqual(self.session.base_of(*LR), ("personal", prof))
        self.assertFalse(self.session.control(*LR)["selected"])
        self.assertIn("正常に終了しなかった", self.session.message)
        self.print_stages("abnormal")

    def test_final_save_failure_reported_and_off(self):
        self.updated()
        self.advance()
        self.assertTrue(self.client.enabled)
        self.settings.save = lambda clean: (False, "PermissionError: test")
        self.assertEqual(self.session.close(), (False, "PermissionError: test"))
        self.assertFalse(self.client.enabled)
        self.assertTrue(self.client.closed)

    def print_stages(self, name):
        import os
        if os.environ.get("ALPHA_PRINT_STAGES"):
            for row in self.stages:
                print(f"{name:<9} {row[0]:<24} personal {row[1]}  base {row[2]:<8} cleanExit {row[3]!s:<5} "
                      f"selected {row[4]}")


class TestStandard(unittest.TestCase):
    def test_shipped_standard_loads_all_four(self):
        std = AC.load_standard()
        self.assertEqual(set(std), set(PAIRS))
        self.assertEqual({p["version"] for p in std.values()}, {"roy-frame_controller-R1-standard-v1"})
        text = AC.resource("standard_v1.json").read_text(encoding="utf8")
        for bad in ("Users", "record_", "jsonl", "serial", ":\\\\"):
            self.assertNotIn(bad, text)

    def test_missing_standard_means_no_base(self):
        self.assertEqual(AC.load_standard(Path("no_such_file.json")), {})


if __name__ == "__main__":
    unittest.main()
