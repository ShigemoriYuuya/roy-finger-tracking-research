"""PINKY_WIP 02I tests (REVIEW_OPUS_5_5_02H): formulas B2 / C2, per hand / Range loss by sample time, the store
checks and compatibility, the screen's remaining fixes, and one small run of the release comparison.
Temporary folders and synthetic data only; nothing outside the dev repository is read or written."""
import copy
import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

import assist_calib as C
import assist_core as K
import assist_eval as E
import assist_gui as G
import assist_release as RL
import assist_scenarios as S
import assist_store as ST

STD = "標準: 両手 4 指とも届かない（55%）"


# ---------------------------------------------------------------- formulas
class Formula02I(unittest.TestCase):
    def F(self, x, C_, T, form, D=0, L=100):
        return K.map_angle(x, C_, .5, T, D, L, None, form)

    def test_limit_values_from_the_review(self):
        # C = .55 T: p = min(.4 C, .2 T) = .2 T = 20; at x = 30 the added bend is at most 2.5 * 10 = 25
        F, x, d = self.F(30., 55., 100., "B2")
        self.assertAlmostEqual(d, min(self.F(30., 55., 100., "B")[2], 25.), places=9)
        self.assertLessEqual(d, 25. + 1e-9)
        # at or below p nothing is added
        self.assertEqual(self.F(20., 55., 100., "B2")[2], 0.)
        self.assertEqual(self.F(15., 55., 100., "C2")[2], 0.)
        # C = .4 T: p = .4 C = 16 < .2 T = 20
        self.assertEqual(self.F(16., 40., 100., "C2")[2], 0.)
        self.assertGreater(self.F(17., 40., 100., "C2")[2], 0.)
        # at x = C the limit does not cut: C2 L100 reaches .9 T like C (g capped at 1.25)
        self.assertAlmostEqual(self.F(40., 40., 100., "C2")[0], 90., places=6)
        self.assertAlmostEqual(self.F(40., 40., 100., "C")[0], 90., places=6)
        self.assertAlmostEqual(self.F(55., 55., 100., "B2")[0], 100., places=6)

    def test_never_more_than_b_or_c_and_level_scales_delta(self):
        for C_, T in ((55., 100.), (40., 100.), (70., 90.), (30., 100.)):
            for D in (0, 25, 50, 100):
                for i in range(0, 1001):
                    th = C_ * i / 1000 * 1.1
                    for base, clip in (("B", "B2"), ("C", "C2")):
                        Fb, xb, db = self.F(th, C_, T, base, D)
                        Fc, xc, dc = self.F(th, C_, T, clip, D)
                        self.assertEqual(xb, xc)
                        self.assertLessEqual(dc, db + 1e-12)
                        p = min(K.CLIP_C * C_, K.CLIP_T * T)
                        self.assertLessEqual(dc, K.CLIP_SLOPE * max(0., xc - p) + 1e-9)
                        F90 = K.map_angle(th, C_, .5, T, D, 90, None, clip)[0]
                        self.assertAlmostEqual(F90, xc + .9 * dc, places=9)

    def test_monotonic_and_continuous(self):
        for form in ("B2", "C2"):
            for C_, T in ((55., 100.), (40., 100.), (25., 100.)):
                for D in (0, 25, 50, 100):
                    for L in (50, 90, 100):
                        prev = None
                        n = 4000
                        for i in range(n + 1):
                            th = C_ * 1.05 * i / n
                            F = K.map_angle(th, C_, .5, T, D, L, None, form)[0]
                            if prev is not None:
                                self.assertGreaterEqual(F, prev - 1e-9, (form, C_, D, L, th))
                                # no jump: slope bounded by the dead zone 1.5 times (1 + 2.5 + smoothstep part)
                                self.assertLess(F - prev, 12 * C_ * 1.05 / n, (form, C_, D, L, th))
                            prev = F

    def test_level_zero_is_the_dead_zone_stage_only(self):
        for form in ("B2", "C2"):
            F, x, _ = K.map_angle(20., 55., .5, 100., 25, 0, None, form)
            self.assertEqual(F, x)

    def test_screen_uses_b_and_new_wording(self):
        self.assertEqual(K.SCREEN_FORMULA, "B2")                         # 02J: B2 (02I: B)
        self.assertEqual(G.FORMULA, "B2")                                # 02J (REVIEW_OPUS_5_5_02I 4)
        text = " ".join(K.describe("pinky", dict(K.DEFAULT_CONTROL)))
        self.assertIn("最大の補正量を調整します", text)
        self.assertIn("開き付近では補正を弱めます", text)
        self.assertNotIn("届かない分のうち", text)


# ---------------------------------------------------------------- calibration: loss by sample time
def calibrate(drop=(), step=33, rng=("0", "1"), hands=K.HANDS, batch_all=False):
    fs, kw = S.CALIBRATION[STD](C.PREP_MS)
    kw = dict(kw, rng=rng, drop=drop)
    clock = C.Clock(0)
    st = C.SyntheticStream(fs, **kw)
    cal = C.Calibrator(hands, C.syn_axis_data(), clock).start()
    if batch_all:                                   # every frame arrives in one late batch
        clock.advance(C.PREP_MS + C.MEASURE_MS + 300)
        cal.feed(st.frames_until(clock.now()))
        cal.tick()
        return cal
    while cal.state != "done":
        clock.advance(step)
        cal.feed(st.frames_until(clock.now()))
        cal.tick()
    return cal


def oks(cal):
    return {k: v["ok"] for k, v in cal.results.items()}


class Loss02I(unittest.TestCase):
    T0 = C.PREP_MS

    def test_r1_dropped_r0_continues(self):
        cal = calibrate(drop=[("left", self.T0 + 3000, self.T0 + 4000, "1")])
        r = cal.results
        for f in K.FINGERS:
            self.assertTrue(r[("left", f, "0")]["ok"])
            self.assertFalse(r[("left", f, "1")]["ok"])
            self.assertIn("disconnect", r[("left", f, "1")]["why"])
            self.assertTrue(r[("right", f, "1")]["ok"])
            self.assertTrue(r[("right", f, "0")]["ok"])
        self.assertEqual(cal.lost, {("left", "1")})

    def test_reverse_r0_dropped_r1_continues(self):
        cal = calibrate(drop=[("right", self.T0 + 5000, self.T0 + 5600, "0")])
        for f in K.FINGERS:
            self.assertFalse(cal.results[("right", f, "0")]["ok"])
            self.assertTrue(cal.results[("right", f, "1")]["ok"])
        self.assertEqual(cal.lost, {("right", "0")})

    def test_short_hole_is_not_a_loss(self):
        cal = calibrate(drop=[("left", self.T0 + 3000, self.T0 + 3400, "1")])
        self.assertEqual(cal.lost, set())
        # not a loss; a round trip across the hole is still not counted (02H rule), so a finger may fail on cycles
        for k, v in cal.results.items():
            self.assertNotIn("disconnect", v["why"], k)
            if k[0] != "left" or k[2] != "1":
                self.assertTrue(v["ok"], k)

    def test_same_result_whatever_the_batching(self):
        drop = [("left", self.T0 + 3000, self.T0 + 4000, "1")]
        ref = None
        for step in (33, 220, 1000):
            cal = calibrate(drop=drop, step=step)
            got = (oks(cal), cal.lost)
            ref = ref or got
            self.assertEqual(got, ref, step)
        cal = calibrate(drop=drop, batch_all=True)       # the recovered frames arrive with the rest in one batch
        self.assertEqual((oks(cal), cal.lost), ref)
        cal = calibrate(drop=[("left", self.T0 + 3000, self.T0 + 3400, "1")], batch_all=True)
        self.assertEqual(cal.lost, set())

    def test_late_join_and_tail_loss(self):
        cal = calibrate(drop=[("right", 0, self.T0 + 3000)])           # right starts 3 s into the 10 s
        self.assertIn(("right", "0"), cal.lost)
        self.assertIn(("right", "1"), cal.lost)
        self.assertFalse(any(v for (h, _, _), v in oks(cal).items() if h == "right"))
        self.assertTrue(all(v for (h, _, _), v in oks(cal).items() if h == "left"))
        cal = calibrate(drop=[("left", self.T0 + 9000, 1e9, "1")])      # the last second missing
        self.assertEqual(cal.lost, {("left", "1")})
        self.assertFalse(cal.results[("left", "ring", "1")]["ok"])

    def test_seen_in_preparation_then_silent(self):
        cal = calibrate(drop=[("left", self.T0 - 300, 1e9, "1")])
        self.assertIn(("left", "1"), cal.lost)
        for f in K.FINGERS:
            self.assertEqual(cal.results[("left", f, "1")]["why"], ["disconnect"])
            self.assertTrue(cal.results[("left", f, "0")]["ok"])

    def test_live_gauge_goes_stale(self):
        fs, kw = S.CALIBRATION[STD](C.PREP_MS)
        clock = C.Clock(0)
        st = C.SyntheticStream(fs, **kw)
        cal = C.Calibrator(K.HANDS, C.syn_axis_data(), clock).start()
        while clock.now() < C.PREP_MS + 4000:
            clock.advance(33)
            cal.feed(st.frames_until(clock.now()))
            cal.tick()
        d = cal.live()[("left", "pinky", "1")]
        self.assertTrue(d["received"])
        self.assertIsNotNone(d["gauge"])
        self.assertFalse(d["lost"])
        clock.advance(C.LOST_MS + 50)                     # no frames: the last value is not shown any more
        cal.tick()
        d = cal.live()[("left", "pinky", "1")]
        self.assertFalse(d["received"])
        self.assertIsNone(d["gauge"])
        self.assertTrue(d["lost"])


# ---------------------------------------------------------------- store
class Store02I(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / ST.FILE_NAME

    def open(self):
        return ST.Store(self.path, clock=lambda: 1765600000)

    def saved(self):
        s = self.open()
        fs, kw = S.CALIBRATION[STD](C.PREP_MS)
        s.apply_calibration(E.run_cal(fs, kw).results)
        return json.loads(self.path.read_text(encoding="utf8"))

    def refused(self, d):
        with self.assertRaises(ValueError):
            ST.check_state(d)

    def test_top_level_and_revision(self):
        d = self.saved()
        ST.check_state(d)
        for change in (lambda x: x.update(extra=1), lambda x: x.pop("prototype"), lambda x: x.update(revision=-1),
                       lambda x: x.update(revision=True), lambda x: x.update(revision=1.0),
                       lambda x: x.update(prototype=3)):
            e = copy.deepcopy(d)
            change(e)
            self.refused(e)

    def test_quality_internals(self):
        d = self.saved()
        key = next(iter(d["profiles"]))
        j = next(iter(d["profiles"][key]["C"]))
        for change in (lambda q: q.update(unknown=1), lambda q: q.update(cycles=-1), lambda q: q.update(cycles=True),
                       lambda q: q.update(repro="x"), lambda q: q["joints"].update({"99": {}}),
                       lambda q: q["joints"][j].update(other=1.), lambda q: q["joints"][j].update(C=float("nan"))):
            e = copy.deepcopy(d)
            change(e["profiles"][key]["quality"])
            self.refused(e)

    def test_data_version(self):
        d = self.saved()
        key = next(iter(d["profiles"]))
        e = copy.deepcopy(d)
        e["profiles"][key]["dataVersion"] = ""
        self.refused(e)
        e["profiles"][key]["dataVersion"] = "future-axes-9"           # well formed, unknown version: kept
        ST.check_state(e)
        self.path.write_text(json.dumps(e), encoding="utf8")
        s = self.open()
        self.assertFalse(s.corrupt)
        k = tuple(key.split("|")[1:])
        self.assertIn(k, s.unusable_for(C.SYN_DEVICE, C.syn_axis_data()))
        self.assertNotIn(k, s.profiles_for(C.SYN_DEVICE, C.syn_axis_data()))
        self.assertEqual(len(s.profiles_for(C.SYN_DEVICE, C.syn_axis_data())), 3)
        s.set_control("left", "ring", level=70)                         # another save keeps it in the file
        self.assertEqual(json.loads(self.path.read_text(encoding="utf8"))["profiles"][key]["dataVersion"],
                         "future-axes-9")

    def test_02g_method_kept_not_used(self):
        d = self.saved()
        key = next(iter(d["profiles"]))
        d["profiles"][key]["method"] = "02G-10s-v1"
        self.path.write_text(json.dumps(d), encoding="utf8")
        s = self.open()
        k = tuple(key.split("|")[1:])
        self.assertIn("再校正", s.unusable_for(C.SYN_DEVICE, C.syn_axis_data())[k])
        self.assertNotIn(k, s.profiles_for(C.SYN_DEVICE, C.syn_axis_data()))
        self.assertIn(k, s.stored_profiles(C.SYN_DEVICE))               # 02J: the saved view (not for computation)
        self.assertIsNone(ST.compatibility(d["profiles"][next(k2 for k2 in d["profiles"] if k2 != key)],
                                           C.syn_axis_data()))
        self.assertIn("軸データがない", ST.compatibility(dict(d["profiles"][key], method="02H-10s-v2", range="0"),
                                                       {}))

    def test_calibration_keeps_d_and_l(self):
        s = self.open()
        s.set_control("left", "pinky", deadZone=40, level=80)
        fs, kw = S.CALIBRATION[STD](C.PREP_MS)
        s.apply_calibration(E.run_cal(fs, kw).results)
        self.assertEqual((s.control("left", "pinky")["deadZone"], s.control("left", "pinky")["level"]), (40, 80))
        self.assertEqual(s.control("right", "ring"), K.DEFAULT_CONTROL)


# ---------------------------------------------------------------- screen
class Gui02I(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / ST.FILE_NAME
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(str(e))
        self.root.withdraw()
        self.clock = C.Clock(0)
        self.app = G.App(self.root, ST.Store(self.path), clock=self.clock, tick_ms=0)

    def tearDown(self):
        if getattr(self, "root", None):
            try:
                self.root.destroy()
            except tk.TclError:
                pass

    def step(self, ms, every=33):
        for _ in range(int(ms / every)):
            self.clock.advance(every)
            self.app.tick(schedule=False)

    def text(self, w):
        return w.cget("text")

    def calibrate(self):
        self.step(300)
        self.app.start_cal()
        self.step(C.PREP_MS + C.MEASURE_MS + 300)
        self.assertEqual(self.app.cal.state, "done")

    def gauge_texts(self, hand, finger):
        c = self.app.gauges[(hand, finger)][0]
        return [c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text"]

    def test_input_switch_resets_progress_and_notice(self):
        self.calibrate()
        self.assertGreater(float(self.app.prog["value"]), 99)
        self.assertTrue(self.text(self.app.save_lbl).startswith("自動保存しました"))
        other = next(n for n in self.app.sources if n != self.app.src_name)
        self.app.connect(other)
        self.step(100)
        self.assertEqual(float(self.app.prog["value"]), 0)
        self.assertEqual(self.text(self.app.prog_lbl), "経過 0.0 / 10 秒")
        self.assertFalse(self.text(self.app.save_lbl).startswith("自動保存しました"))
        self.assertIn("この入力ではまだ保存していません", self.text(self.app.save_lbl))
        self.assertEqual(self.text(self.app.result_lbl), "")

    def test_refused_start_resets_progress(self):
        self.calibrate()
        self.app.toggle_pause()
        self.step(G.LOST_MS + 200)
        self.app.start_cal()
        self.assertIn("接続できた手がありません", self.text(self.app.result_lbl))
        self.assertEqual(float(self.app.prog["value"]), 0)
        self.assertIn("この入力ではまだ保存していません", self.text(self.app.save_lbl))

    def test_one_hand_lost_during_calibration(self):
        self.step(300)
        self.app.start_cal()
        t = self.app.stream_time()
        self.app.stream.drop = [("right", t + C.PREP_MS + 2000, 1e12)]
        self.step(C.PREP_MS + 3500)
        self.assertEqual(self.gauge_texts("right", "pinky"), ["切断（この手は保存しません）"])
        self.assertNotIn("切断（この手は保存しません）", self.gauge_texts("left", "pinky"))
        self.step(C.MEASURE_MS)
        self.assertEqual(self.app.cal.state, "done")
        saved = json.loads(self.path.read_text(encoding="utf8"))["profiles"]
        self.assertTrue(any("|left|" in k for k in saved))
        self.assertFalse(any("|right|" in k for k in saved))

    def two_ranges(self, with_prev):
        """left ring R0 and R1 saved; only the Ranges in with_prev have a previous calibration."""
        self.calibrate()
        self.calibrate()
        st = self.app.store
        k1 = ST.profile_key(C.SYN_DEVICE, "left", "ring", "1")
        cur = copy.deepcopy(st.state["profiles"][k1])
        for r in ("0", "1"):
            p = copy.deepcopy(cur)
            p["range"] = r
            if "previous" in p:
                p["previous"]["range"] = r
            if r not in with_prev:
                p.pop("previous", None)
            st.state["profiles"][ST.profile_key(C.SYN_DEVICE, "left", "ring", r)] = p
        st.pending = True
        self.assertTrue(st.commit()[0])
        self.app.hand_var.set("left")
        self.app.load_controls()
        self.app.describe("ring")

    def test_revert_with_only_r0_history(self):
        self.two_ranges({"0"})
        self.assertEqual(str(self.app.rows["ring"]["revert"].cget("state")), "normal")
        self.app.revert("ring")
        t = self.text(self.app.result_lbl)
        self.assertIn("R0 は前回の校正に戻しました", t)
        self.assertIn("R1 は戻せません", t)

    def test_revert_with_only_r1_history(self):
        self.two_ranges({"1"})
        self.assertEqual(str(self.app.rows["ring"]["revert"].cget("state")), "normal")
        self.app.revert("ring")
        t = self.text(self.app.result_lbl)
        self.assertIn("R1 は前回の校正に戻しました", t)
        self.assertIn("R0 は戻せません", t)

    def test_revert_disabled_without_history(self):
        self.two_ranges(set())
        self.assertEqual(str(self.app.rows["ring"]["revert"].cget("state")), "disabled")

    def test_master_write_failure_reverts_display(self):
        """02L1 (REVIEW_OPUS_5_5_02L 2 priority 1): unticking is an explicit OFF and holds even if the write fails
        (the failure and the unsaved OFF are shown); a failed explicit ON still shows the saved state again."""
        self.app.store.set_control("left", "ring", level=60)          # a file exists
        self.assertTrue(self.app.master_var.get())
        with mock.patch.object(self.app.store, "_write", side_effect=OSError("disk full")):
            self.app.master_var.set(False)
            self.app.on_master()
        self.assertFalse(self.app.master_var.get())
        self.assertFalse(self.app.store.state["enabled"])
        self.assertIn("失敗", self.text(self.app.save_lbl))
        self.assertIn("全体 OFF を保存できていません", self.text(self.app.save_lbl))
        self.app.store.commit()                                       # written now (OFF on disk)
        with mock.patch.object(self.app.store, "_write", side_effect=OSError("disk full")):
            self.app.master_var.set(True)
            self.app.on_master()
        self.assertFalse(self.app.master_var.get())
        self.assertFalse(self.app.store.state["enabled"])
        self.assertIn("失敗", self.text(self.app.save_lbl))

    def test_close_save_failure_is_shown(self):
        self.app.store.preview_control("left", "ring", level=65)
        with mock.patch.object(self.app.store, "_write", side_effect=OSError("disk full")):
            self.assertFalse(self.app.close())
            self.assertIn("終了時の保存に失敗しました", self.text(self.app.result_lbl))
            self.assertTrue(self.app.close())
        self.root = None

    def test_preview_uses_formula_b(self):
        self.calibrate()
        seen = []
        real = K.map_angle

        def spy(*a, **kw):
            seen.append(a[7] if len(a) > 7 else kw.get("formula", "A"))
            return real(*a, **kw)
        with mock.patch.object(K, "map_angle", spy):
            self.step(100)
        self.assertTrue(seen)
        self.assertEqual(set(seen), {"B2"})                              # 02J: the preview follows B2

    def test_recalibration_and_input_switch_keep_d_and_l(self):
        self.app.store.set_control("left", "pinky", deadZone=35, level=85)
        self.calibrate()
        other = next(n for n in self.app.sources if n != self.app.src_name)
        self.app.connect(other)
        self.step(300)
        c = self.app.store.control("left", "pinky")
        self.assertEqual((c["deadZone"], c["level"]), (35, 85))
        c = json.loads(self.path.read_text(encoding="utf8"))["controls"]["left"]["pinky"]
        self.assertEqual((c["deadZone"], c["level"]), (35, 85))


# ---------------------------------------------------------------- the release comparison, one small run
class Release02I(unittest.TestCase):
    def test_b2_opens_where_b_stays_closed(self):
        settings = [("A", "無補正", 0, 0), ("B", "D25 L100", 25, 100), ("B2", "D25 L100", 25, 100)]
        out = RL.run_case("開き基準のずれ（+9°）", 3, settings=settings)
        notopen = {}
        for key, row in out["rows"].items():
            if key.endswith("|both"):
                continue
            form = key.split("|")[0]
            for tr in row["trials"]:
                rel = tr["release"]
                self.assertTrue(rel["evaluated"], key)
                notopen[form] = notopen.get(form, 0) + (rel["stable"] is None)
        self.assertEqual(notopen["B2"], 0)
        self.assertEqual(notopen["A"], 0)
        self.assertGreater(notopen["B"], 0)

    def test_settings_cover_the_review(self):
        names = {(f, l) for f, l, _, _ in RL.SETTINGS}
        for need in (("A", "無補正"), ("B", "D25 L100"), ("B", "D0 L100"), ("B", "D25 L0"), ("B", "D50 L50"),
                     ("B", "D100 L100"), ("B", "D25 L90"), ("B2", "D25 L100"), ("B2", "D25 L90"),
                     ("C", "D25 L100"), ("C2", "D25 L100")):
            self.assertIn(need, names)
        self.assertEqual(RL.SEEDS, (3, 101, 202, 303, 404, 505))
        self.assertIn("開き基準のずれ（+12°、限界の記録）", S.LIMIT_ONLY)
        self.assertNotIn("開き基準のずれ（+12°、限界の記録）", RL.POPULATION)


if __name__ == "__main__":
    unittest.main()
