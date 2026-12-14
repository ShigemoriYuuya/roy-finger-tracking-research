"""PINKY_WIP 02L tests (REVIEW_OPUS_5_5_02K1 3.1): the offline prototype screen's acceptance items, driven with a
test clock (real Tk widgets, temporary prototype files, synthetic mock takes; the two 02J takes only if present)."""
import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

import assist_calib as C
import assist_capture as CP
import assist_core as K
import assist_gui as G
import assist_store as ST
import assist_take as TK

HERE = Path(__file__).resolve().parent
EVID = HERE.parent / "reports" / "evidence" / "OPUS_5_5_02J"
RUNS = HERE / "runs"


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / ST.FILE_NAME
        self.mpath = self.dir / "measured" / ST.FILE_NAME
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(str(e))
        self.root.withdraw()
        self.clock = C.Clock(0)
        self.app = self.make()

    def make(self, runs=None):
        return G.App(self.root, ST.Store(self.path), clock=self.clock, runs=runs, tick_ms=0)

    def restart(self, runs=None):
        self.root.destroy()
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = self.make(runs)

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

    def calibrate(self, hands="both"):
        self.app.cal_hands.set(hands)
        self.step(300)
        self.app.show_guide()
        self.app.start_cal()
        self.step(C.PREP_MS + C.MEASURE_MS + 300)
        self.assertEqual(self.app.cal.state, "done")
        return self.app.cal.results

    def saved(self, path=None):
        return json.loads((path or self.path).read_text(encoding="utf8"))


class Flow02L(Base):
    def test_guidance_before_measuring(self):
        self.step(500)
        self.app.show_guide()
        self.assertIn(G.GUIDE, self.text(self.app.cal_msg))
        self.assertEqual(G.GUIDE, "最初は手を開きます。いつもの力で握って少し止め、開いて少し止めます。ゆっくり 3 回。")
        self.assertEqual(str(self.app.start_btn.cget("state")), "normal")
        self.assertIsNone(self.app.cal)                     # nothing is measured while the guidance is shown
        self.step(4000)
        self.assertIsNone(self.app.cal)
        self.assertFalse(self.path.exists())
        self.app.start_cal()
        self.assertEqual(self.app.cal.state, "prep")
        self.step(500)
        self.assertIn("準備: 手を開いたまま", self.text(self.app.prog_lbl))

    def test_no_stronger_grip_or_rule_words(self):
        for t in (G.GUIDE, G.GUIDE_NOTE, G.MEASURE_TEXT):
            for bad in ("強く", "しっかり", "延長", "手の大き", "握力"):
                self.assertNotIn(bad, t)
        self.assertIn("4 回になっても構いません", G.GUIDE_NOTE)

    def test_measuring_shows_remaining_gauge_and_round_trips(self):
        self.step(300)
        self.app.show_guide()
        self.app.start_cal()
        self.step(C.PREP_MS + 6000)
        self.assertIn("残り 4.", self.text(self.app.prog_lbl))
        self.assertIn("経過 6.", self.text(self.app.prog_lbl))
        labels = [self.text(l) for _, l in self.app.gauges.values()]
        self.assertTrue(all("往復を検出" in l for l in labels), labels)
        self.assertTrue(any(c.find_all() for c, _ in self.app.gauges.values()))
        self.assertIn("少し止め", self.text(self.app.cal_msg))

    def test_four_round_trips_are_not_refused(self):
        self.app.connect("合成: 指ごとにタイミングがずれる")
        res = self.calibrate()
        self.assertTrue(any(v.get("cycles", 0) >= 4 and v["ok"] for v in res.values()),
                        {k: (v["ok"], v.get("cycles")) for k, v in res.items()})

    def test_both_hands_success_saved_and_status(self):
        self.calibrate()
        self.assertEqual(self.text(self.app.result_lbl), "左薬指・左小指・右薬指・右小指を保存しました。")
        self.assertEqual(self.text(self.app.advice_lbl), "")
        self.assertEqual(len(self.saved()["profiles"]), 4)
        st = self.text(self.app.rows["pinky"]["status"])
        for word in ("校正済み", "保存済み", "補正候補（合成目標・表示のみ）", "実出力なし"):
            self.assertIn(word, st)
        self.assertFalse(self.mpath.exists())                # synthetic never goes to the measured file

    def test_partial_failure_named_with_previous_and_advice(self):
        self.calibrate()
        rev = self.saved()["revision"]
        self.app.connect("合成: 片手失敗: 左手が動かない")
        res = self.calibrate()
        txt = self.text(self.app.result_lbl)
        self.assertTrue(txt.startswith("右薬指・右小指を保存しました。"), txt)
        self.assertIn("左薬指は開閉不足（動きが小さい）のため前回の値を維持しました", txt)
        self.assertIn("開閉が読み取れませんでした", self.text(self.app.advice_lbl))
        self.assertFalse(any(v["ok"] for k, v in res.items() if k[0] == "left"))
        d = self.saved()
        self.assertEqual(d["revision"], rev + 1)
        self.assertNotIn("previous", d["profiles"][ST.profile_key(C.SYN_DEVICE, "left", "ring", "1")])
        self.assertIn("previous", d["profiles"][ST.profile_key(C.SYN_DEVICE, "right", "ring", "1")])

    def test_one_hand_only(self):
        res = self.calibrate("right")
        self.assertEqual({k[0] for k in res}, {"right"})
        self.assertEqual({k.split("|")[1] for k in self.saved()["profiles"]}, {"right"})
        self.assertEqual(self.text(self.app.result_lbl), "右薬指・右小指を保存しました。")

    def test_cancel_keeps_previous_values_and_sliders(self):
        self.calibrate()
        self.app.hand_var.set("left")
        self.app.load_controls()
        self.app.vars["pinky"]["L"].set(70)
        self.app.commit("pinky")
        before = self.saved()
        self.app.show_guide()
        self.app.start_cal()
        self.step(4000)
        self.app.cancel_cal()
        self.step(9000)
        self.assertIn("中止しました", self.text(self.app.result_lbl))
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.app.vars["pinky"]["L"].get(), 70)
        # cancelling the guidance itself measures nothing either
        self.app.show_guide()
        self.app.cancel_cal()
        self.assertEqual(str(self.app.start_btn.cget("state")), "disabled")
        self.assertEqual(self.saved(), before)

    def test_recalibration_never_touches_on_off_or_d_l(self):
        self.app.hand_var.set("right")
        self.app.load_controls()
        self.app.vars["ring"]["en"].set(False)
        self.app.commit("ring")
        self.app.vars["pinky"]["D"].set(40)
        self.app.vars["pinky"]["L"].set(65)
        self.app.commit("pinky")
        for _ in range(2):
            self.calibrate()
        c = self.saved()["controls"]["right"]
        self.assertFalse(c["ring"]["enabled"])
        self.assertEqual((c["pinky"]["deadZone"], c["pinky"]["level"]), (40, 65))
        self.assertEqual(c["pinky"]["openOverride"], None)
        self.assertEqual(self.saved()["controls"]["left"]["ring"], K.DEFAULT_CONTROL)

    def test_settings_restored_after_restart(self):
        self.calibrate()
        self.app.hand_var.set("left")
        self.app.load_controls()
        self.app.vars["ring"]["D"].set(33)
        self.app.vars["ring"]["ovon"].set(True)
        self.app.vars["ring"]["ov"].set(12)
        self.app.commit("ring")
        self.restart()
        self.app.hand_var.set("left")
        self.app.load_controls()
        self.assertEqual(self.app.vars["ring"]["D"].get(), 33)
        self.assertTrue(self.app.vars["ring"]["ovon"].get())
        self.assertEqual(self.app.vars["ring"]["ov"].get(), 12)
        self.assertIn("校正済み・保存済み", self.text(self.app.rows["ring"]["status"]))

    def test_input_loss_during_measuring(self):
        self.app.cal_hands.set("both")
        self.step(300)
        self.app.show_guide()
        self.app.start_cal()
        self.step(C.PREP_MS + 3000)
        self.app.toggle_pause()
        self.step(7500)
        self.assertFalse(any(v["ok"] for v in self.app.cal.results.values()))
        self.assertFalse(self.path.exists())
        self.assertIn("入力が途切れました", self.text(self.app.advice_lbl))

    def test_write_failure_keeps_previous_and_sliders(self):
        self.calibrate()
        before = self.saved()
        self.app.hand_var.set("left")
        self.app.load_controls()
        with mock.patch.object(ST.Store, "_write", side_effect=OSError("disk full (test)")):
            self.calibrate()
            self.assertIn("保存に失敗しました", self.text(self.app.result_lbl))
            self.assertIn("校正は更新していません", self.text(self.app.result_lbl))
            self.app.vars["ring"]["L"].set(80)
            self.app.commit("ring")
            self.assertEqual(self.app.vars["ring"]["L"].get(), K.DEFAULT_CONTROL["level"])
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.app.store.state["profiles"], before["profiles"])

    def test_corrupt_file_is_kept_aside(self):
        self.path.write_text("{broken", encoding="utf8")
        self.restart()
        self.assertIn("壊れています", self.app.store.notice)
        self.calibrate()
        kept = list(self.dir.glob(ST.FILE_NAME + ".corrupt-*"))
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].read_text(encoding="utf8"), "{broken")

    def test_instant_all_off(self):
        self.calibrate()
        self.app.hand_var.set("left")
        self.step(200)
        self.app.all_off()                    # one operation, drawn at once (no tick needed)
        self.assertFalse(self.app.master_var.get())
        self.assertFalse(self.saved()["enabled"])
        self.assertFalse(self.saved(self.mpath)["enabled"])
        self.assertIn("全体 OFF", self.text(self.app.bars["ring"][1]))
        f = self.app.latest[("left", "1")]
        res = K.correct_hand(f.sent, "left", "1", self.app.store.state["controls"],
                             self.app.store.profiles_for(self.app.device, self.app.axis), self.app.targets(),
                             master=self.app.store.state["enabled"], formula=G.FORMULA)
        self.assertTrue(all(r["status"] == "pass" for r in res["fingers"].values()))

    def test_instant_off_holds_even_if_the_save_fails(self):
        self.step(300)
        with mock.patch.object(ST.Store, "_write", side_effect=OSError("disk full (test)")):
            self.app.all_off()
        self.assertFalse(self.app.store.state["enabled"])
        self.assertIn("全体 OFF にしました", self.text(self.app.save_lbl))
        self.assertIn("保存に失敗", self.text(self.app.save_lbl))

    def test_out_of_scope_fingers_and_adopted_output_unchanged(self):
        self.calibrate()
        self.step(500)
        f = self.app.latest[("left", "1")]
        res = K.correct_hand(f.sent, "left", "1", self.app.store.state["controls"],
                             self.app.store.profiles_for(self.app.device, self.app.axis), self.app.targets(),
                             formula=G.FORMULA)
        self.assertIs(res["adopted"], f.sent)
        mine = {b for fi in K.FINGERS for b in list(K.FINGER[fi]["joints"]) + [K.FINGER[fi]["aux"]]}
        for b, v in f.sent.items():
            if b not in mine:
                self.assertEqual(res["virtual"][b], v, b)


class Advice02L(unittest.TestCase):
    def test_left_pinky_example(self):
        # 02L1: the failed joint is named by its own gate values (C, snr), as in every real result
        v = {"ok": False, "why": ["snr"], "joints": {"22": {"sigma_open": 1.2, "sigma_closed": 10.3, "C": 40., "snr": 3.9}}}
        self.assertEqual(G.advice(v), "握った位置が安定しませんでした。次は握って少し止めてください")

    def test_open_side(self):
        v = {"ok": False, "why": ["snr"], "joints": {"22": {"sigma_open": 6., "sigma_closed": 1., "C": 30., "snr": 5.}}}
        self.assertEqual(G.advice(v), "開いた位置が安定しませんでした。次は開いて少し止めてください")

    def test_never_blames_hand_or_strength(self):
        for w in C.FAIL_TEXT:
            a = G.advice({"ok": False, "why": [w], "joints": {}})
            for bad in ("手の大き", "握る力", "力不足", "強く", "握力", "弱い"):
                self.assertNotIn(bad, a, w)

    def test_raw_sent_gap_is_not_called_unsupported(self):
        self.assertNotIn("未対応", G.advice({"ok": False, "why": ["sent"]}))


def _mock_pair(folder, **kw):
    lp, _ = CP.mock_take(folder, hand="left", start=4100000, **kw)
    rp, _ = CP.mock_take(folder, hand="right", start=4200000, **kw)
    return lp, rp


class Takes02L(Base):
    def add(self, name, kind, arg):
        self.app.sources[name] = (kind, arg)
        self.app.connect(name)

    def test_mock_take_window_matches_analyze_take(self):
        lp, rp = _mock_pair(self.dir / "takes")
        self.add("模擬同時入力: test", "mock", (lp, rp))
        self.assertIn(TK.MOCK_LABEL, self.text(self.app.conn_lbl))
        self.assertEqual(self.app.cal_hands.get(), "both")
        res = self.calibrate()
        for p in (lp, rp):
            old = CP.analyze_take(p)
            for k, v in old["results"].items():
                n = res[tuple(k.split("|"))]
                self.assertEqual((v["ok"], v["cycles"]), (n["ok"], n.get("cycles", 0)), k)
                self.assertEqual(v["used"], len(self.app.cal.data[tuple(k.split("|"))]["t"]), k)
        self.assertIn("記録の driver.ms", self.text(self.app.detail_lbl))
        self.assertIn("4.5", self.text(self.app.detail_lbl))

    def test_single_take_only_its_hand(self):
        lp, _ = _mock_pair(self.dir / "takes")
        self.add("記録 10 秒窓: test", "take", lp)
        self.assertEqual(self.app.cal_hands.get(), "left")
        res = self.calibrate("left")
        self.assertEqual({k[0] for k in res}, {"left"})

    def test_display_loop_never_enters_a_calibration(self):
        lp, rp = _mock_pair(self.dir / "takes")
        self.add("模擬同時入力: test", "mock", (lp, rp))
        self.step(30000)                                      # several display passes first
        res = self.calibrate()
        self.assertFalse(any("loop" in v["why"] for v in res.values()))

    def test_unsupported_data_refused(self):
        bad = self.dir / "takes" / "record_left_3_1.jsonl"
        bad.parent.mkdir(parents=True)
        bad.write_text('{"op":"record","hand":"middle"}\n', encoding="utf8")
        self.add("記録 10 秒窓: bad", "take", bad)
        self.assertIn("使用不可", self.text(self.app.conn_lbl))
        self.step(300)
        self.app.show_guide()
        self.app.start_cal()
        self.assertIn("未対応のデータ", self.text(self.app.result_lbl))
        self.assertIsNone(self.app.cal)
        self.assertFalse(self.path.exists() or self.mpath.exists())

    def test_measured_and_synthetic_files_are_separate(self):
        self.calibrate()
        syn = self.saved()
        st = self.app.stores["log"]
        res = {k: v for k, v in self.app.cal.results.items()}
        ok, err = st.apply_calibration(res)                   # synthetic profiles into the measured file: refused
        self.assertFalse(ok)
        self.assertFalse(self.mpath.exists())
        ok, err = ST.Store(self.dir / "x" / ST.FILE_NAME, kind="synthetic").apply_calibration(
            {k: dict(v, profile=dict(v["profile"], device=C.LOG_DEVICE)) for k, v in res.items()})
        self.assertFalse(ok)
        self.assertEqual(self.saved(), syn)


@unittest.skipUnless(all((RUNS / (n + ".jsonl")).is_file() for n in G.TAKES), "02J takes not present")
class Device02L(Base):
    """The 8 02J verdicts on the screen, with the same window, samples and gates (mock simultaneous input)."""
    def test_eight_02j_verdicts(self):
        self.restart(RUNS)
        name = next(n for n in self.app.sources if n.startswith("模擬同時入力"))
        self.app.connect(name)
        self.assertIn("実際の同時入力ではない", self.text(self.app.conn_lbl))
        res = self.calibrate()
        n_same = 0
        for side, js in (("left", "5_calib_left_49798093.json"), ("right", "5_calib_right_49936109.json")):
            old = json.loads((EVID / js).read_text(encoding="utf-8"))["results"]
            for k, v in old.items():
                key = tuple(k.split("|"))
                n = res[key]
                self.assertEqual(v["ok"], n["ok"], k)
                self.assertEqual(v["why"], [C.FAIL_TEXT.get(w, w) for w in n["why"]], k)
                self.assertEqual(v["cycles"], n.get("cycles", 0), k)
                b = self.app.cal.data[key]
                off = self.app.arm_offset
                self.assertEqual((v["used"], v["first_ms"], v["last_ms"]),
                                 (len(b["t"]), b["t"][0] - off, b["t"][-1] - off), k)
                n_same += 1
        self.assertEqual(n_same, 8)
        self.assertIn("左小指 R1: 握った位置が安定しませんでした。次は握って少し止めてください",
                      self.text(self.app.advice_lbl))
        self.assertTrue(self.app.stores["log"].path.exists())
        self.assertFalse(self.path.exists())
        self.app.hand_var.set("right")
        self.app.load_controls()
        st = self.text(self.app.rows["pinky"]["status"])
        self.assertIn("目標角未確認", st)
        self.assertIn("実出力なし", st)
        self.step(300)
        self.assertIn("目標角未確認", self.text(self.app.bars["pinky"][1]))



# ---------------------------------------------------------------- 3.2 completeness reaches the verdict
import copy  # noqa: E402
import random  # noqa: E402

import assist_release as R  # noqa: E402
import assist_score as SC  # noqa: E402

P = 11
L75 = ("B2", "D25 L75")


def old_excursion(series, a, b, period=P):
    """The 02K excursion, kept here as the reference for complete input."""
    w = SC.window(series, a, b, period)
    if not any(v is not None for _, v, _ in w):
        return {"evaluated": False}
    up = SC.runs(w, lambda v: v >= SC.GRIP, period)
    long_runs = [r for r in up if r[1] - r[0] >= SC.STABLE_MS]
    return {"evaluated": True, "reached": bool(up), "run100": bool(long_runs),
            "held": bool(SC.hold(w, a, b, period).get("stable")),
            "longest": max((r[1] - r[0] for r in up), default=0.), "runs": len(up), "runs100": len(long_runs),
            "missing": SC.missing_in(w)}


def ser(vals, missing=(), t0=0):
    return [(t0 + i * P, None if i in missing else v, i) for i, v in enumerate(vals)]


class Excursion02L(unittest.TestCase):
    def test_complete_input_reproduces_02k(self):
        rnd = random.Random(5)
        for _ in range(300):
            n = rnd.randint(5, 80)
            vals, v = [], rnd.random()
            for _ in range(n):
                v = min(1., max(0., v + rnd.gauss(0, .15)))
                vals.append(v)
            s = ser(vals)
            new, old = SC.excursion(s, 0, n * P), old_excursion(s, 0, n * P)
            self.assertTrue(new["complete"])
            self.assertEqual({k: new[k] for k in old}, old)

    def test_empty_window(self):
        self.assertEqual(SC.excursion(ser([.9] * 10), 500, 600), {"evaluated": False})
        self.assertEqual(SC.excursion(ser([.5] * 10, missing=set(range(10))), 0, 110), {"evaluated": False})

    def test_single_point_cannot_rule_out(self):
        e = SC.excursion(ser([.5] * 30, missing=set(range(30)) - {12}), 0, 30 * P)
        self.assertTrue(e["evaluated"])
        self.assertIsNone(e["run100"])
        self.assertIsNone(e["reached"])
        self.assertFalse(e["complete"])

    def test_missing_at_window_start_and_end(self):
        vals = [.9] * 12 + [.5] * 20
        e = SC.excursion(ser(vals)[5:], 0, 32 * P)     # the first 5 updates (and the start of the run) are missing
        self.assertIsNone(e["run100"])                 # 66 ms observed + 55 ms missing could be one 121 ms run
        self.assertEqual(e["missing_edges"], 5)
        e = SC.excursion(ser([.5] * 20 + [.9] * 6), 0, 32 * P)   # 6 updates missing after the last sample
        self.assertIsNone(e["run100"])
        self.assertEqual(e["missing_edges"], 6)
        e = SC.excursion(ser([.5] * 32)[5:], 0, 32 * P)   # 5 missing updates (44 ms) cannot hide a 100 ms run
        self.assertFalse(e["run100"])
        e = SC.excursion(ser([.5] * 32)[10:], 0, 32 * P)  # 10 missing updates span 99 ms: still ruled out
        self.assertFalse(e["run100"])
        e = SC.excursion(ser([.5] * 32)[11:], 0, 32 * P)  # 11 missing updates span 110 ms: cannot be ruled out
        self.assertIsNone(e["run100"])

    def test_interrupted_run(self):
        vals = [.5] * 10 + [.9] * 12 + [.5] * 10
        self.assertIsNone(SC.excursion(ser(vals, missing={16}), 0, 32 * P)["run100"])    # missing: undetermined
        vals[16] = .5
        self.assertFalse(SC.excursion(ser(vals), 0, 32 * P)["run100"])                  # a real drop: none
        vals[16] = .9
        self.assertTrue(SC.excursion(ser(vals, missing={30}), 0, 32 * P)["run100"])     # observed run stays

    def test_over_new_with_undetermined(self):
        t, f, n = {"evaluated": True, "run100": True}, {"evaluated": True, "run100": False}, \
            {"evaluated": True, "run100": None}
        self.assertIsNone(R.over_new(n, f))
        self.assertIsNone(R.over_new(t, n))
        self.assertFalse(R.over_new(f, n))
        self.assertTrue(R.over_new(t, f))


class Selection02L(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = ["正常（不足なし）", "意図的な浅握り（目標の 50%）", "両指不足"]
        cls.groups = [("正常", [cls.cases[0]]), ("浅握り（ずれなし）", [cls.cases[1]]), ("55% 両指（握り）", [cls.cases[2]])]
        cls.settings = [s for s in R.L_SETTINGS if (s[0], s[1]) in (R.RAW, L75)]
        cls.plan = {"cases": cls.cases, "seeds": (3,), "variants": ("",), "settings": cls.settings}
        cls.runs = [R.run_case(c, 3, settings=cls.settings) for c in cls.cases]

    def check(self, runs):
        need = {gn: R.lneed(cs, self.plan) for gn, cs in self.groups}
        table = {(gn, L75): R.lcount(runs, L75, cs, self.plan)[0] for gn, cs in self.groups}
        return {k: v[0] for k, v in R.lcheck(table, need, L75, self.groups).items()}, table, need

    def test_complete_passes_like_02k(self):
        st, table, need = self.check(self.runs)
        self.assertEqual(st, {"A": "ok", "B": "ok", "C": "ok", "D": "ok"})
        old = {gn: R.kcount(self.runs, L75, cs, self.plan)[0] for gn, cs in self.groups}
        self.assertEqual(old["浅握り（ずれなし）"]["ring"].get("sh_new_run100", 0), 0)       # 02K C: ok as well

    def test_all_rows_missing(self):
        runs = copy.deepcopy(self.runs)
        for r in runs:
            r["rows"] = {k: v for k, v in r["rows"].items() if not k.startswith("B2|D25 L75|")}
        st, _, _ = self.check(runs)
        self.assertEqual(st, {"A": "未評価", "B": "未評価", "C": "未評価", "D": "未評価"})
        # the 02K count passes C on the same data (the defect this fixes)
        old = R.kcount(runs, L75, [self.cases[1]], self.plan)[0]
        self.assertEqual(sum(old[k].get("sh_new_run100", 0) for k in R.KINDS), 0)

    def test_only_both_rows_missing(self):
        runs = copy.deepcopy(self.runs)
        for r in runs:
            r["rows"] = {k: v for k, v in r["rows"].items() if not (k.startswith("B2|D25 L75|") and k.endswith("|both"))}
        st, _, _ = self.check(runs)
        self.assertEqual((st["A"], st["B"], st["C"]), ("未評価", "未評価", "未評価"))
        self.assertEqual(st["D"], "ok")                     # releases are per finger and complete

    def test_trial_missing_and_row_duplicated_same_total(self):
        runs = copy.deepcopy(self.runs)
        rows = runs[1]["rows"]
        a, b = rows["B2|D25 L75|left|pinky"]["trials"], rows["B2|D25 L75|right|pinky"]["trials"]
        b.append(copy.deepcopy(b[0]))
        a.pop()
        self.assertEqual(len(a) + len(b), 8)                # the total still matches the plan
        st, _, _ = self.check(runs)
        self.assertEqual(st["C"], "未評価")

    def test_run_missing_and_another_duplicated(self):
        runs = copy.deepcopy(self.runs)
        runs[1] = copy.deepcopy(runs[0])                    # same count of runs, the shallow case is gone
        st, _, _ = self.check(runs)
        self.assertEqual(st["C"], "未評価")

    def test_worsening_stays_ng_with_unevaluated_count(self):
        runs = copy.deepcopy(self.runs)
        rows = runs[0]["rows"]
        tr = rows["B2|D25 L75|left|ring"]["trials"][0]
        tr["open_over"] = dict(tr["open_over"], run100=True)
        del rows["B2|D25 L75|right|pinky"]
        need = {gn: R.lneed(cs, self.plan) for gn, cs in self.groups}
        table = {(gn, L75): R.lcount(runs, L75, cs, self.plan)[0] for gn, cs in self.groups}
        st, text = R.lcheck(table, need, L75, self.groups)["B"]
        self.assertEqual(st, "NG")
        self.assertIn("悪化 1", text)
        self.assertIn("未評価", text)

    def test_unknown_condition_stops_the_selection(self):
        runs = copy.deepcopy(self.runs) + [dict(copy.deepcopy(self.runs[0]), case="計画にない条件")]
        data = {"plan": "test02l", "settings": self.settings, "runs": runs}
        R.PLANS["test02l"] = self.plan
        try:
            lines = []
            self.assertIsNone(R.lreport(data, out=lines.append, plan_name="test02l", groups=self.groups))
            self.assertTrue(any(l.startswith("選定停止") for l in lines), lines)
            data = {"plan": "02k", "settings": self.settings, "runs": self.runs}     # another plan's data
            self.assertIsNone(R.lreport(data, out=lines.append, plan_name="test02l", groups=self.groups))
        finally:
            del R.PLANS["test02l"]

    def test_intent_mismatch_is_unevaluated(self):
        runs = copy.deepcopy(self.runs)
        runs[1]["rows"]["B2|D25 L75|left|ring"]["trials"][0]["intent"] = "grip"
        st, _, _ = self.check(runs)
        self.assertEqual(st["C"], "未評価")


# ---------------------------------------------------------------- 3.3 axis study, Aux separation; 3.4 mock registration
import math  # noqa: E402

import analyze as A  # noqa: E402
import assist_aux as AX  # noqa: E402
import assist_axis as XA  # noqa: E402
import assist_install as IN  # noqa: E402
import assist_scenarios as S  # noqa: E402


def syn_frames(fs, t_end=C.PREP_MS + C.MEASURE_MS, seed=3):
    st = C.SyntheticStream(fs, seed=seed)
    return [f for f in st.frames_until(t_end) if C.PREP_MS <= f.t]


def tilt(frames, hand, finger, t0, t1, axis, deg, by_closure=False):
    """Add a rotation about another axis to the finger's joints inside [t0, t1) (sideways spread); by_closure:
    scaled by the synthetic closure of that frame (spreading while closing)."""
    out = []
    for f in frames:
        if f.hand == hand and t0 <= f.t < t1:
            h = math.radians(deg * (f.truth.get(finger, 0.) if by_closure else 1.)) / 2
            r = (math.cos(h), *(math.sin(h) * c for c in axis))
            raw = dict(f.raw)
            for j in K.FINGER[finger]["joints"]:
                q = A.mul(tuple(raw[j][3:]), r)
                raw[j] = list(raw[j][:3]) + list(q)
            f = C.Frame(f.t, f.hand, f.rng, raw, raw, f.device, f.gen, f.serial)
        out.append(f)
    return out


class Axis02L(unittest.TestCase):
    def setUp(self):
        fs, _ = S.CALIBRATION["標準: 両手 4 指とも届かない（55%）"](C.PREP_MS)
        self.fs = fs
        self.frames = syn_frames(fs)

    def test_recovers_the_synthetic_axis(self):
        for hand in K.HANDS:
            for finger in K.FINGERS:
                e = XA.estimate(self.frames, hand, finger, "1")
                self.assertEqual(e["status"], "fit+validated", (hand, finger, e["why"]))
                for j, jr in e["joints"].items():
                    self.assertLess(XA.angle(jr["u"], C.SYN[hand][finger]["u"][j]), 3., (hand, finger, j))

    def test_fit_and_validation_never_share_samples(self):
        e = XA.estimate(self.frames, "left", "pinky", "1")
        self.assertGreaterEqual(e["cycles"], 3)
        self.assertTrue(all(len(jr["trips"]) == e["cycles"] - XA.FIT_TRIPS for jr in e["joints"].values()))

    def test_sign_flip_against_a_base_axis(self):
        fs = dict(self.fs)
        fs[("left", "pinky")] = C.FingerSim(track=fs[("left", "pinky")].track, inverted=True)
        e = XA.estimate(syn_frames(fs), "left", "pinky", "1")
        base = C.syn_axis_data()[(C.SYN_DEVICE, "left", "pinky", "1")]
        cmp_ = XA.compare_base(e, base)
        self.assertTrue(all(v is not None and not v["same_sign"] for v in cmp_.values()), cmp_)

    def test_sideways_spread_in_a_validation_trip_fails(self):
        e0 = XA.estimate(self.frames, "left", "ring", "1")
        u = e0["joints"]["17"]["u"]
        perp = (u[1], -u[0], 0.)
        n = math.sqrt(sum(x * x for x in perp))
        perp = tuple(x / n for x in perp)
        # a constant spread over the last seconds already breaks the axis-free segmentation: not validated either
        frames = tilt(self.frames, "left", "ring", C.PREP_MS + 6200, C.PREP_MS + 10000, perp, 40.)
        self.assertIn(XA.estimate(frames, "left", "ring", "1")["status"], ("validation fails", "axis unknown"))
        # spreading while closing, only in the third round trip (a validation trip): the validation catches it
        e0c = e0["cycles"]
        frames = tilt(self.frames, "left", "ring", C.PREP_MS + 5800, C.PREP_MS + 8600, perp, 15., by_closure=True)
        e = XA.estimate(frames, "left", "ring", "1")
        self.assertEqual(e["cycles"], e0c)
        self.assertEqual(e["status"], "validation fails", e["why"])

    def test_still_finger_axis_unknown(self):
        fs = dict(self.fs)
        fs[("right", "ring")] = C.FingerSim(track=C.still())
        e = XA.estimate(syn_frames(fs), "right", "ring", "1")
        self.assertEqual(e["status"], "axis unknown")

    def test_two_round_trips_cannot_be_validated(self):
        fs, _ = S.CALIBRATION["入力不足: ゆっくり 1 往復半"](C.PREP_MS)
        fs = {k: C.FingerSim(track=C.cycles(period=4200, start=C.PREP_MS + 200)) for k in fs}
        e = XA.estimate(syn_frames(fs), "left", "ring", "1")
        self.assertIn(e["status"], ("no validation trip", "axis unknown"))
        self.assertNotEqual(e["status"], "fit+validated")


class Install02L(unittest.TestCase):
    PROD, LAB_ = r"E:\main\driver\build\roy_finger_smoother", r"E:\lab\pinky-lab\out\build\roy_finger_smoother"
    OTHERS = [("spacesync", r"C:\x\spacesync"), ("VirtualDesktop", r"C:\x\vd"), ("questlhsync", r"<home>\q")]

    def lst(self, *extra):
        return self.OTHERS + [("roy_finger_smoother", self.PROD)] + list(extra)

    def test_parse_show(self):
        text = "Config path = x\nExternal Drivers:\n\t\tspacesync : C:\\x\\spacesync\n\t\troy_finger_smoother : " \
               + self.PROD + "\n"
        self.assertEqual(IN.parse_show(text), [("spacesync", r"C:\x\spacesync"), ("roy_finger_smoother", self.PROD)])
        with self.assertRaises(ValueError):
            IN.parse_show("External Drivers:\n\t\tsomething odd\n")

    def test_existing_single_entry_swap_and_restore(self):
        before = self.lst()
        steps, why = IN.plan_swap(before, self.PROD, self.LAB_)
        self.assertEqual(why, [])
        swapped, log, ok = IN.run(before, steps)
        self.assertTrue(ok)
        self.assertEqual([p for n, p in swapped if n == "roy_finger_smoother"], [self.LAB_])
        self.assertTrue(IN.others_kept(before, swapped))
        back, _, ok = IN.run(swapped, IN.plan_restore(swapped, self.PROD, self.LAB_)[0])
        self.assertTrue(ok)
        self.assertEqual(IN.verify_restored(before, back), (True, []))

    def test_unknown_or_duplicate_entries_stop(self):
        for bad in ([("roy_finger_smoother", self.LAB_)], [("roy_finger_smoother", r"D:\other\roy_finger_smoother")]):
            lst = self.lst(*bad)
            self.assertFalse(IN.check_before_start(lst)[0])
            self.assertIsNone(IN.plan_swap(lst, self.PROD, self.LAB_)[0])
        self.assertIsNone(IN.plan_swap(self.OTHERS, self.PROD, self.LAB_)[0])      # not registered at all
        unknown = self.OTHERS + [("roy_finger_smoother", r"D:\other\roy_finger_smoother")]
        steps, why = IN.plan_swap(unknown, self.PROD, self.LAB_)
        self.assertIsNone(steps)
        self.assertIn("不明なパス", why[0])
        self.assertIsNone(IN.plan_swap(self.lst() + [self.OTHERS[0]], self.PROD, self.LAB_)[0])   # same path twice

    def test_failure_midway_is_undone(self):
        before = self.lst()
        steps, _ = IN.plan_swap(before, self.PROD, self.LAB_)
        after, log, ok = IN.run(before, steps, fail_at=1)     # removed the product, adding the lab build failed
        self.assertFalse(ok)
        self.assertTrue(any(l.startswith("undo adddriver") for l in log), log)
        self.assertTrue(IN.verify_restored(before, after)[0])
        after, log, ok = IN.run(before, steps, fail_at=0)
        self.assertEqual(after, before)

    def test_order_change_is_reported(self):
        before = [("roy_finger_smoother", self.PROD)] + self.OTHERS
        swapped, _, _ = IN.run(before, IN.plan_swap(before, self.PROD, self.LAB_)[0])
        back, _, _ = IN.run(swapped, IN.plan_restore(swapped, self.PROD, self.LAB_)[0])
        ok, why = IN.verify_restored(before, back)
        self.assertTrue(ok)
        self.assertIn("順序だけ", why[0])

    def test_never_calls_real_commands(self):
        src = (HERE / "assist_install.py").read_text(encoding="utf8")
        for bad in ("subprocess", "os.system", "Popen", "import os", "winreg", "open("):
            self.assertNotIn(bad, src)


@unittest.skipUnless(all((RUNS / f"{n}.jsonl").is_file() for ns in AX.RD.TAKES.values() for n in ns),
                     "record takes not present")
class Aux02L(unittest.TestCase):
    def test_left_ring_r1_maxima_are_separate_and_one_update(self):
        r = AX.analyse(RUNS, "record_left_3_50233093", "1", "ring")
        mm = max(r["steps"][("pred", "serial")], key=lambda x: x["mm"])
        deg = max(r["steps"][("pred", "serial")], key=lambda x: x["deg"])
        self.assertAlmostEqual(mm["mm"], 45.5, delta=.05)
        self.assertAlmostEqual(deg["deg"], 110.7, delta=.05)
        self.assertNotEqual(mm["serials"], deg["serials"])       # two different places, not one jump
        for x in (mm, deg):
            self.assertEqual(x["serials"][1] - x["serials"][0], 1)

    def test_right_pinky_r1_keep_p95_reproduced_and_no_change_apart(self):
        for name, p95 in (("record_right_3_50359859", 41.8), ("record_right_3_50414062", 44.8)):
            r = AX.analyse(RUNS, name, "1", "pinky")
            self.assertAlmostEqual(AX._q(r["keep"]["deg"], .95), p95, delta=.05)
            self.assertEqual(r["keep"]["match"], 0)
            self.assertEqual(r["none"]["match"], 0)


# 02L1 (REVIEW_OPUS_5_5_02L 2): at the end, so a direct run defines every class first
if __name__ == "__main__":
    unittest.main()
