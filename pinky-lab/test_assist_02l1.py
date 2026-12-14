"""PINKY_WIP 02L1 tests (REVIEW_OPUS_5_5_02L): the explicit OFF across repeated failed saves, the 02J window on any
clock, the provenance of a take, and (further below) the selection, the reference pose reader and the studies.
Real Tk widgets, temporary prototype files, synthetic mock takes; the two 02J takes only if present."""
import json
import shutil
import unittest
from tkinter import font as tkfont
from pathlib import Path
from unittest import mock

import analyze as A
import assist_calib as C
import assist_capture as CP
import assist_core as K
import assist_gui as G
import assist_store as ST
import assist_take as TK
from test_assist_02l import Base, RUNS, EVID, _mock_pair

ORIG_WRITE = ST.Store._write


def failing(kinds=("synthetic", "measured")):
    """A _write that fails for the prototype files of these kinds only."""
    def w(st, s):
        if st.kind in kinds:
            raise OSError(f"disk full (test, {st.kind})")
        return ORIG_WRITE(st, s)
    return mock.patch.object(ST.Store, "_write", autospec=True, side_effect=w)


class OffHold02L1(Base):
    """REVIEW_OPUS_5_5_02L 2 priority 1: from a saved ON, an explicit OFF never comes back ON by itself."""
    def setUp(self):
        super().setUp()
        for st in self.app.stores.values():         # both files saved ON first
            self.assertEqual(st.set_enabled(True), (True, None))
        self.app.load_controls()
        self.step(300)

    def effective_off(self):
        f = self.app.latest[(self.app.hand_var.get(), "1")]
        st = self.app.store
        res = K.correct_hand(f.sent, self.app.hand_var.get(), "1", st.state["controls"],
                             st.profiles_for(self.app.device, self.app.axis), self.app.targets(),
                             master=st.state["enabled"], formula=G.FORMULA)
        return all(r["status"] == "pass" for r in res["fingers"].values())

    def check_off(self, saved_syn, saved_log):
        """Box, effective state and saved content, each on its own."""
        self.assertFalse(self.app.master_var.get())                       # the box
        self.assertFalse(self.app.stores["syn"].state["enabled"])          # in effect (both inputs)
        self.assertFalse(self.app.stores["log"].state["enabled"])
        self.assertTrue(self.effective_off())                             # correction candidate not applied
        self.assertIn("全体 OFF", self.text(self.app.rows["ring"]["status"]))
        self.assertEqual(self.saved()["enabled"], saved_syn)              # the files
        self.assertEqual(self.saved(self.mpath)["enabled"], saved_log)

    def test_repeated_failures_then_calibration_setting_switch_close_and_recovery(self):
        self.calibrate()                                                   # a saved calibration, still ON
        self.app.load_controls()
        with failing():
            self.app.all_off()
            self.check_off(True, True)
            self.assertIn("全体 OFF を保存できていません（合成用・実測用のファイル）", self.text(self.app.save_lbl))
            self.assertIn("再起動後の状態は保証できません", self.text(self.app.save_lbl))
            # a setting change whose save fails: the slider goes back, the OFF stays
            self.app.vars["ring"]["L"].set(80)
            self.app.commit("ring")
            self.assertEqual(self.app.vars["ring"]["L"].get(), K.DEFAULT_CONTROL["level"])
            self.check_off(True, True)
            # the next calibration's save fails: profiles not updated, the OFF stays
            before = dict(self.app.store.state["profiles"])
            self.calibrate()
            self.assertIn("保存に失敗しました", self.text(self.app.result_lbl))
            self.assertEqual(self.app.store.state["profiles"], before)
            self.check_off(True, True)
            # switching input retries both files and names the failure
            self.app.connect(list(self.app.sources)[1])
            self.assertIn("入力を切り替える前の保存に失敗しました", self.text(self.app.save_lbl))
            self.step(300)
            self.check_off(True, True)
            # closing retries both and warns once, naming both
            self.assertFalse(self.app.close())
            r = self.text(self.app.result_lbl)
            self.assertIn("合成用", r)
            self.assertIn("実測用", r)
            self.assertIn("全体 OFF を保存できていません", r)
            self.check_off(True, True)
        # the write works again: the next save writes the OFF of both files
        self.app.close_warned = False
        self.assertEqual(self.app.save_all(), [])
        self.check_off(False, False)
        self.assertNotIn("保存できていません", self.text(self.app.save_lbl))
        self.restart()
        self.assertFalse(self.app.store.state["enabled"])
        self.assertFalse(self.app.master_var.get())

    def test_one_side_failure_is_named(self):
        with failing(("measured",)):
            self.app.all_off()
            self.check_off(False, True)
            lbl = self.text(self.app.save_lbl)
            self.assertIn("実測用", lbl)
            self.assertIn("全体 OFF を保存できていません（実測用のファイル）", lbl)
            self.assertFalse(self.app.stores["syn"].off_unsaved())
            self.assertTrue(self.app.stores["log"].off_unsaved())

    def test_unticking_the_box_holds_like_all_off(self):
        with failing():
            self.app.master_var.set(False)
            self.app.on_master()
            self.assertFalse(self.app.store.state["enabled"])
            self.app.vars["pinky"]["D"].set(60)
            self.app.commit("pinky")                         # a later failed save
            self.assertFalse(self.app.store.state["enabled"])
            self.assertFalse(self.app.master_var.get())
            self.assertIn("全体 OFF を保存できていません（合成用のファイル）", self.text(self.app.save_lbl))
        self.assertTrue(self.saved()["enabled"])               # nothing was written

    def test_only_an_explicit_on_releases_it(self):
        with failing():
            self.app.all_off()
        self.app.vars["ring"]["L"].set(70)
        self.app.commit("ring")                              # works now: the OFF is written, never turned ON
        self.check_off(False, True)                          # the other file waits for a switch / close / all off
        self.assertIn("実測用のファイル", self.text(self.app.save_lbl))
        self.app.save_all()
        self.check_off(False, False)
        self.assertEqual(self.saved()["controls"]["left"]["ring"]["level"], 70)
        self.app.master_var.set(True)
        self.app.on_master()                                 # the explicit ON
        self.assertTrue(self.app.store.state["enabled"])
        self.assertTrue(self.saved()["enabled"])
        self.assertFalse(self.saved(self.mpath)["enabled"])   # the other input is not turned ON with it

    def test_a_failed_explicit_on_shows_the_saved_state(self):
        self.app.all_off()
        with failing():
            self.app.master_var.set(True)
            self.app.on_master()
        self.assertFalse(self.app.master_var.get())
        self.assertFalse(self.app.store.state["enabled"])

    def test_ordinary_rollback_kept(self):
        with failing():
            self.app.vars["ring"]["D"].set(70)
            self.app.commit("ring")
        self.assertEqual(self.app.store.state["controls"]["left"]["ring"]["deadZone"], K.DEFAULT_CONTROL["deadZone"])
        self.assertTrue(self.app.store.state["enabled"])     # nothing turned OFF by a failure either

    def test_store_level(self):
        st = ST.Store(self.dir / "s" / ST.FILE_NAME, kind="synthetic")
        st.set_enabled(True)
        with failing():
            self.assertFalse(st.set_enabled(False)[0])
            self.assertTrue(st.off_unsaved())
            for _ in range(3):
                st.set_control("left", "ring", level=90)
                self.assertFalse(st.state["enabled"])
                self.assertTrue(st.pending)                   # the OFF is still to be written
        self.assertEqual(st.commit(), (True, None))
        self.assertFalse(st.off_unsaved())
        self.assertFalse(json.loads(st.path.read_text(encoding="utf8"))["enabled"])


# ---------------------------------------------------------------- the 02J window on any clock
class Creep(C.Clock):
    """Every reading moves the clock on a little (the origin can no longer be read twice alike)."""
    def now(self):
        self.t += .37
        return self.t


def cp_route(path):
    """{key: [(driver.ms, serial), ...]} adopted by the 02J route (assist_capture.analyze_take's own procedure)."""
    meta, rows, end, problem = A.load(path)
    hand, mockd = meta["hand"], meta.get("mock") == CP.MOCK
    device = C.SYN_DEVICE if mockd else C.LOG_DEVICE
    axis = C.syn_axis_data() if mockd else C.log_axis_data(RUNS)
    frames, per, _ = CP.frames_of(rows, hand, device)
    serial = {(f.rng, f.t): f.serial for f in frames}
    clock = C.Clock(float(CP.PREP_CUE_MS))
    cal = C.Calibrator((hand,), axis, clock).start()
    cal.feed([f for f in frames if f.t < CP.START_CUE_MS])
    clock.advance(C.PREP_MS)
    cal.feed([f for f in frames if f.t >= CP.START_CUE_MS])
    clock.advance(C.MEASURE_MS)
    cal.tick()
    return {k: [(t, serial[(k[2], t)]) for t in b["t"]] for k, b in cal.data.items()}, cal.results


class WindowRun:
    def run_gui(self, paths, every=33, before=300, creep=False, start=0., runs=None):
        if creep or start:
            self.root.destroy()
            import tkinter as tk
            self.root = tk.Tk()
            self.root.withdraw()
            self.clock = Creep(start) if creep else C.Clock(start)
            self.app = self.make(runs)
        self.app.sources["t"] = ("mock", tuple(paths)) if len(paths) == 2 else ("take", paths[0])
        self.app.connect("t")
        self.step(before, every)
        self.app.show_guide()
        self.app.start_cal()
        self.step(C.PREP_MS + C.MEASURE_MS + 800, every)
        self.assertEqual(self.app.cal.state, "done")
        off = self.app.arm_offset
        self.assertEqual(off, int(off))
        got = {}
        for k, b in self.app.cal.data.items():
            got[k] = [t - off for t in b["t"]]
        return got

    def compare(self, paths, **kw):
        got = self.run_gui(paths, **kw)
        for p in paths:
            want, res = cp_route(p)
            for k, v in want.items():
                self.assertEqual(got[k], [t for t, _ in v], k)
                self.assertEqual(self.app.cal.results[k]["ok"], res[k]["ok"], k)
                self.assertEqual(self.app.cal.results[k]["why"], res[k]["why"], k)
        return got

class Window02L1(WindowRun, Base):
    """REVIEW_OPUS_5_5_02L 2 priority 1: one origin for arm, offset and calibrator; the adopted samples are those
    of the 02J route whatever the clock, the boundaries, the drawing interval or the display loop."""
    def test_creeping_clock(self):
        self.compare(_mock_pair(self.dir / "takes"), creep=True)

    def test_fractional_origin(self):
        self.compare(_mock_pair(self.dir / "takes"), start=1234.999)

    def test_late_drawing(self):
        self.compare(_mock_pair(self.dir / "takes"), every=700, before=1400)

    def test_after_display_loops(self):
        self.compare(_mock_pair(self.dir / "takes"), before=31000, creep=True)

    def test_boundaries_exact(self):
        got = self.compare(_mock_pair(self.dir / "takes"), creep=True)
        for ts in got.values():
            self.assertGreaterEqual(min(ts), CP.WINDOW[0])
            self.assertLess(max(ts), CP.WINDOW[1])

    def test_origin_clock_reads_origin_once(self):
        c = G.OriginClock(lambda: 99., 10.)
        self.assertEqual((c.now(), c.now()), (10., 99.))


@unittest.skipUnless(all((RUNS / (n + ".jsonl")).is_file() for n in G.TAKES), "02J takes not present")
class Window02JTakes(WindowRun, Base):
    """The two 02J takes on a creeping clock: both Ranges, counts, first / last ms, serial lists and 8 verdicts."""
    def test_02j_both_ranges_on_a_creeping_clock(self):
        paths = [RUNS / (n + ".jsonl") for n in G.TAKES]
        got = self.run_gui(paths, creep=True, start=777.77, runs=RUNS)
        n = 0
        for p, used, last in ((paths[0], 631, 14485.), (paths[1], 635, 14484.)):
            want, res = cp_route(p)
            for k, v in want.items():
                self.assertEqual(got[k], [t for t, _ in v], k)
                self.assertEqual((len(got[k]), got[k][0], got[k][-1]), (used, 4500., last), k)
                self.assertEqual((self.app.cal.results[k]["ok"], self.app.cal.results[k]["why"]),
                                 (res[k]["ok"], res[k]["why"]), k)
                n += 1
        self.assertEqual(n, 8)
        old = json.loads((EVID / "5_calib_left_49798093.json").read_text(encoding="utf-8"))["results"]
        self.assertEqual(sum(v["ok"] for v in old.values()), 1)

    def test_02j_takes_are_verified_by_hash(self):
        for n in G.TAKES:
            st = TK.TakeStream(RUNS / (n + ".jsonl"))
            self.assertTrue(st.verified)
            self.assertIn("SHA-256 一致", st.how)


# ---------------------------------------------------------------- provenance
def _write_take(folder, hand="left", start=4100000, header=None, name_hand=None, cue=None, no_cue=False, **kw):
    folder.mkdir(parents=True, exist_ok=True)
    h, body, tail = CP.mock_body(hand=hand, **kw)
    if header:
        h.update(header)
    name = f"record_{name_hand or hand}_3_{start}.jsonl"
    CP.write_log(folder / name, h, body, tail)
    if not no_cue:
        CP.mock_cue_log(folder / f"cue_{hand}_{start}.log", name, name_hand or hand, start, **(cue or {}))
    return folder / name


class Provenance02L1(Base):
    """A take that is not a verified 02J input and fails the record or cue check is shown only: never calibrated,
    so never written over a calibration."""
    def refused(self, path):
        self.app.sources["p"] = ("take", path)
        self.app.connect("p")
        self.assertIn("出所を確認できない", self.text(self.app.conn_lbl))
        self.step(600)
        self.assertTrue(self.app.latest)                         # still shown
        old = self.app.cal
        self.app.show_guide()
        self.app.start_cal()
        self.assertIn("表示だけに使い、校正・保存はしません", self.text(self.app.result_lbl))
        self.assertIs(self.app.cal, old)                         # no calibration started
        return TK.TakeStream(path).reasons

    def setUp(self):
        super().setUp()
        good = _write_take(self.dir / "good")
        self.assertTrue(TK.TakeStream(good).verified)
        self.app.sources["g"] = ("take", good)
        self.app.connect("g")
        self.calibrate("left")
        self.before = self.saved()

    def tearDown(self):
        if hasattr(self, "before"):
            self.assertEqual(self.saved(), self.before)        # the verified calibration is never overwritten
        super().tearDown()

    def test_parent_table(self):
        r = self.refused(_write_take(self.dir / "a", header={"parent": [0] * 31}))
        self.assertTrue(any("親表" in x for x in r))

    def test_interrupted(self):
        r = self.refused(_write_take(self.dir / "b", cut_ms=20000, end="stopped"))
        self.assertTrue(any("complete ではない" in x for x in r))

    def test_wrong_hand(self):
        r = self.refused(_write_take(self.dir / "c", hand="right", name_hand="left"))
        self.assertTrue(any("ファイル名の手" in x for x in r))

    def test_cue_mismatch(self):
        r = self.refused(_write_take(self.dir / "d", cue={"late": {"start": 900}}))
        self.assertTrue(any(x.startswith("合図:") for x in r))

    def test_no_cue_log(self):
        r = self.refused(_write_take(self.dir / "e", no_cue=True))
        self.assertTrue(any("合図の記録がない" in x for x in r))

    def test_other_mode(self):
        r = self.refused(_write_take(self.dir / "f", header={"op": "replay"}))
        self.assertTrue(any("record 以外" in x for x in r))

    def test_02j_name_with_other_bytes(self):
        p = _write_take(self.dir / "g", start=49798093)
        r = self.refused(p)
        self.assertTrue(any("SHA-256 が 02J の記録と違う" in x for x in r))

    def test_mock_needs_both_verified(self):
        lp = _write_take(self.dir / "h", hand="left")
        rp = _write_take(self.dir / "h", hand="right", start=4200000, no_cue=True)
        s = TK.MockSimulStream(TK.TakeStream(lp), TK.TakeStream(rp))
        self.assertFalse(s.verified)



# ---------------------------------------------------------------- 2 priority 2: missing data reach the final verdict
import copy  # noqa: E402
import random  # noqa: E402

import assist_release as R  # noqa: E402
import assist_scenarios as S  # noqa: E402
import assist_score as SC  # noqa: E402

L75 = ("B2", "D25 L75")
D50 = ("B2", "D50 L75")


def perfect(groups, plan, cand):
    """A table in which every planned comparison is present, improved where a hold must improve, and clean."""
    need = {gn: R.lneed(cs, plan) for gn, cs in groups}
    table = {}
    for gn, _ in groups:
        t = {}
        for k in R.KINDS:
            n = need[gn][k]
            t[k] = {"grip_n": n.get("grip", 0), "grip_x": n.get("grip", 0), "grip_y": 0, "sh_n": n.get("sh", 0),
                    "op_n": n.get("op", 0), "rel_n": n.get("rel", 0), "still_n": n.get("still", 0)}
        table[(gn, cand)] = t
    return table, need


class Final02L1(unittest.TestCase):
    """REVIEW_OPUS_5_5_02L 2 priority 2: the final selection needs every comparison; a missing one never helps."""
    @classmethod
    def setUpClass(cls):
        cls.groups = [(gn, cs) for gn, cs in R.L_GROUPS]
        cls.plan = R.PLANS["02l"]
        cls.need = {gn: R.lneed(cs, cls.plan) for gn, cs in cls.groups}

    def final(self, table):
        sel = R.lcheck(table, self.need, D50, self.groups)
        return R.lfinal(table, self.need, D50, self.groups, sel)

    def test_complete_and_clean_is_a_candidate(self):
        table, _ = perfect(self.groups, self.plan, D50)
        self.assertEqual(self.final(table)["verdict"], "標準候補")

    def test_review_counterexample_missing_shallow_never_promotes(self):
        """The one-finger shift's pinky: 48 shallow trials whose candidate run100 is unevaluated (releases complete).
        02L summed the false grips (0) and would promote; 02L1 keeps the check unevaluated."""
        table, _ = perfect(self.groups, self.plan, D50)
        t = table[("片指だけのずれ（+6°）", D50)]["pinky"]
        self.assertEqual(t["sh_n"], 48)
        t["sh_n"], t["sh_na"] = 0, 48
        f = self.final(table)
        self.assertEqual(f["checks"]["SH"][0], "未評価")
        self.assertIn("未評価 48", f["checks"]["SH"][1])
        self.assertEqual(f["verdict"], "未評価")
        pair_02l = {"gain": 1, "false_noshift": 0, "false_3": 0, "false_one": 0, "false_open": 0, "release": 0}
        self.assertTrue(R.standard_02l(R.lcheck(table, self.need, D50, self.groups), pair_02l))   # the defect

    def test_each_kind_must_improve_on_its_own(self):
        table, _ = perfect(self.groups, self.plan, D50)
        sw = table[("揺れ（指ごとの位相）", D50)]
        sw["pinky"]["grip_x"] = sw["both"]["grip_x"] = 0          # D50 L75: ring +4, pinky 0, both 0
        sw["ring"]["grip_x"] = 4
        f = self.final(table)
        self.assertEqual(f["checks"]["Hsway"], ("NG", "NG（改善なし: 小指・両指同時）"))
        self.assertEqual(f["verdict"], "不合格")

    def test_confirmed_worsening_rejects_even_with_missing(self):
        table, _ = perfect(self.groups, self.plan, D50)
        table[("浅握り ±3°", D50)]["ring"]["sh_new_run100"] = 1
        table[("正常", D50)]["ring"]["op_n"] -= 5
        f = self.final(table)
        self.assertEqual(f["checks"]["SH"][0], "NG")
        self.assertEqual(f["checks"]["OP"][0], "未評価")
        self.assertEqual(f["verdict"], "不合格")

    def test_random_removals_never_promote(self):
        rnd = random.Random(7)
        # the +6 / +9 groups are the known limits, shown only: they never enter the verdict, so nothing there can
        # improve it (their open holds and still fingers do count)
        lim = {g for g, _ in self.groups if "+6°/+9°" in g}
        keys = [(g, k, m) for g, _ in self.groups for k in R.KINDS for m in ("grip", "sh", "op", "rel", "still")
                if self.need[g][k].get(m) and (g not in lim or m in ("op", "still"))]
        for _ in range(200):
            table, _ = perfect(self.groups, self.plan, D50)
            g, k, m = rnd.choice(keys)
            table[(g, D50)][k][f"{m}_n"] -= rnd.randint(1, self.need[g][k][m])
            self.assertNotEqual(self.final(table)["verdict"], "標準候補", (g, k, m))

    def test_still_and_release_are_required(self):
        for g, k, m in (("片指が無反応", "pinky", "still"), ("開放時に残る（12%）", "ring", "rel")):
            table, _ = perfect(self.groups, self.plan, D50)
            table[(g, D50)][k][f"{m}_n"] -= 1
            self.assertEqual(self.final(table)["verdict"], "未評価", (g, m))


class Identity02L1(unittest.TestCase):
    """Trials matched by identity; unknown keys, duplicated or unplanned runs stop the selection."""
    @classmethod
    def setUpClass(cls):
        cls.cases = ["正常（不足なし）", "意図的な浅握り（目標の 50%）", S.SHIFT_ONE_02K[2]]
        cls.groups = [("正常", [cls.cases[0]]), ("浅握り（ずれなし）", [cls.cases[1]]), ("片指", [cls.cases[2]])]
        cls.settings = [s for s in R.L_SETTINGS if (s[0], s[1]) in (R.RAW, D50)]
        cls.plan = {"cases": cls.cases, "seeds": (3,), "variants": ("",), "settings": cls.settings}
        cls.runs = [R.run_case(c, 3, settings=cls.settings) for c in cls.cases]

    def count(self, runs, g):
        cs = dict(self.groups)[g]
        return R.lcount(runs, D50, cs, self.plan)[0], R.lneed(cs, self.plan)

    def test_complete_has_keys(self):
        tr = self.runs[0]["rows"]["B2|D50 L75|left|ring"]["trials"]
        self.assertEqual([t["intent"] for t in tr], [t[0] for t in R.planned_trials(self.cases[0])[("left", "ring")]])
        self.assertEqual([t["key"] for t in tr], [t[1] for t in R.planned_trials(self.cases[0])[("left", "ring")]])
        c, n = self.count(self.runs, "正常")
        self.assertEqual(R.lmissing(c, n, R.KINDS, ["grip"]), (0, 0))

    def test_same_count_duplicate_substitution_is_caught(self):
        runs = copy.deepcopy(self.runs)
        for key in ("B2|D50 L75|left|ring", "A|無補正|left|ring"):
            tr = runs[0]["rows"][key]["trials"]
            self.assertGreater(len(tr), 1)
            tr[1] = copy.deepcopy(tr[0])                       # same count, same intent: 02L counted it
        c, n = self.count(runs, "正常")
        self.assertEqual(c["ring"].get("mismatch"), 1)
        self.assertEqual(R.lmissing(c, n, ["ring"], ["grip"])[0], 1)

    def test_both_pair_substitution_is_caught(self):
        runs = copy.deepcopy(self.runs)
        for key in ("B2|D50 L75|left|both", "A|無補正|left|both"):
            nw = runs[0]["rows"][key]["new"]
            nw[1] = copy.deepcopy(nw[0])
        c, n = self.count(runs, "正常")
        self.assertEqual(c["both"].get("mismatch"), 1)
        self.assertEqual(R.lmissing(c, n, ["both"], ["grip"])[0], 1)

    def test_candidate_run100_unevaluated_moves_to_unevaluated(self):
        """Real data: the one-finger shift's pinky shallow trials get run100 None on the candidate only."""
        c0, n = self.count(self.runs, "片指")
        runs = copy.deepcopy(self.runs)
        for h in ("left", "right"):
            for tr in runs[2]["rows"][f"B2|D50 L75|{h}|pinky"]["trials"]:
                if tr["intent"] == "shallow":
                    tr["over"] = dict(tr["over"], run100=None)
        c1, _ = self.count(runs, "片指")
        self.assertGreater(c0["pinky"].get("sh_new_run100", 0), 0)
        self.assertEqual(c1["pinky"].get("sh_new_run100", 0), 0)              # the count went down ...
        miss, _ = R.lmissing(c1, n, ["pinky"], ["sh"])
        self.assertEqual(miss, c0["pinky"]["sh_n"])                           # ... and all of it is unevaluated
        self.assertEqual(R.lstate(0, miss, 0)[0], "未評価")

    def target(self, runs):
        data = {"plan": "test02l1", "settings": self.settings, "runs": runs}
        R.PLANS["test02l1"] = self.plan
        try:
            return R.ltarget(data, self.plan, "test02l1")
        finally:
            del R.PLANS["test02l1"]

    def test_complete_target_known(self):
        self.assertIsNone(self.target(self.runs))

    def test_unknown_hand_finger_key_stops(self):
        runs = copy.deepcopy(self.runs)
        runs[0]["rows"]["B2|D50 L75|left|middle"] = runs[0]["rows"]["B2|D50 L75|left|ring"]
        self.assertIn("不明な手・指の行", self.target(runs))

    def test_duplicate_only_stops(self):
        self.assertIn("重複", self.target(copy.deepcopy(self.runs) + [copy.deepcopy(self.runs[0])]))

    def test_unplanned_seed_stops(self):
        self.assertIn("予定外", self.target(copy.deepcopy(self.runs) + [dict(copy.deepcopy(self.runs[0]), seed=999)]))

    def test_unplanned_variant_stops(self):
        self.assertIn("予定外", self.target(copy.deepcopy(self.runs) + [dict(copy.deepcopy(self.runs[0]),
                                                                           variant="開放動作 500 ms")]))


class HoldRelease02L1(unittest.TestCase):
    """hold / release: a window whose missing updates could hide the 100 ms grip or opening is not decided."""
    P = 11.

    def series(self, values, start=0.):
        return [(start + i * self.P, v, i) for i, v in enumerate(values)]

    def test_hold_complete_unchanged(self):
        self.assertTrue(SC.hold(self.series([.95] * 20), 0, 220)["stable"])
        h = SC.hold(self.series([.95] * 12 + [.5] + [.95] * 7), 0, 220)
        self.assertFalse(h["stable"])                                   # held, then a real drop: decided
        self.assertEqual(h["drops"], 1)

    def test_hold_hidden_by_missing(self):
        s = [x for x in self.series([.95] * 12) if x[2] not in (6, 7)]  # 55 ms + 33 ms seen, 22 ms missing
        self.assertIsNone(SC.hold(s, 0, 132)["stable"])                # 02L: False
        s = self.series([.95] * 5 + [None] * 3 + [.95] * 4)
        self.assertIsNone(SC.hold(s, 0, 132)["stable"])
        s = self.series([.95] * 5 + [.5] + [None] * 2 + [.95] * 4)     # a real drop as well: decided False
        self.assertFalse(SC.hold(s, 0, 132)["stable"])
        s = self.series([.95] * 6)                                      # the window's end never arrived
        self.assertIsNone(SC.hold(s, 0, 132)["stable"])

    def test_release_one_closed_point_is_not_not_opened(self):
        """The review's case: an OFF release window with one closed point only."""
        y = SC.release([(0., .95, 0)], 0, 297)
        self.assertIsNone(y["stable"])
        self.assertIsNone(y["opened"])
        x = SC.release(self.series([.95] * 27), 0, 297)              # the candidate truly stayed closed
        self.assertFalse(x["opened"])
        self.assertEqual(R.compare_open(x, y)[0], "na")               # 02L said: both closed, no worsening
        self.assertIsNone(R.compare_open(y, x)[0])                    # OFF stayed closed: nothing to worsen
        self.assertEqual(R.open_side({"evaluated": True, "stable": None}), "not_opened")   # 02K data unchanged

    def test_release_complete_unchanged(self):
        r = SC.release(self.series([.95] * 3 + [.05] * 24), 0, 297)
        self.assertTrue(r["opened"])
        self.assertTrue(r["kept"])
        r = SC.release(self.series([.95] * 27), 0, 297)
        self.assertIsNone(r["stable"])
        self.assertFalse(r["opened"])
        self.assertEqual(R.compare_open(r, r)[0], None)
        x = SC.release(self.series([.95] * 27), 0, 297)
        y = SC.release(self.series([.95] * 3 + [.05] * 24), 0, 297)
        self.assertEqual(R.compare_open(x, y)[0], "rel")



# ---------------------------------------------------------------- 2 screen
import assist_core as K  # noqa: E402


class Advice02L1(unittest.TestCase):
    """The advice reads only the joints that failed the gate (02L compared the largest spread of every joint)."""
    def test_failed_joint_only(self):
        v = {"ok": False, "why": ["snr"], "joints": {
            "22": {"sigma_open": 1., "sigma_closed": 3., "C": 20., "snr": 6.7},      # failed: closed side
            "23": {"sigma_open": 9., "sigma_closed": .5, "C": 90., "snr": 10.}}}     # passed: not read
        self.assertEqual(G.advice(v), "握った位置が安定しませんでした。次は握って少し止めてください")

    def test_split_causes_name_both_ends(self):
        v = {"ok": False, "why": ["snr", "joint_c"], "joints": {
            "22": {"sigma_open": 1., "sigma_closed": 3., "C": 20., "snr": 6.7},
            "24": {"sigma_open": 2., "sigma_closed": 1., "C": 4., "snr": 2.}}}
        self.assertIn("両端", G.advice(v))
        self.assertIn("握って少し止め、開いて少し止め", G.advice(v))

    def test_no_joint_evidence_names_both_ends(self):
        self.assertIn("両端", G.advice({"ok": False, "why": ["snr"], "joints": {}}))


class Headline02L1(unittest.TestCase):
    def test_partial_result_first_lines(self):
        ok, bad = {"ok": True}, {"ok": False}
        res = {("right", "ring", "1"): ok, ("right", "pinky", "1"): ok, ("left", "ring", "1"): ok,
               ("left", "ring", "0"): bad, ("left", "pinky", "1"): bad}
        self.assertEqual(G.headline(res, K.HANDS), "左薬指は一部保存・左小指は再測定・右手は保存済み")

    def test_whole_hand(self):
        res = {(h, f, "1"): {"ok": False} for h in K.HANDS for f in K.FINGERS}
        self.assertEqual(G.headline(res, ("left",)), "左手は再測定")


class Screen02L1(Base):
    def test_hands_fixed_from_guidance_to_result_and_details_hidden(self):
        self.app.cal_hands.set("left")
        self.step(300)
        self.app.show_guide()
        self.assertTrue(all(str(b.cget("state")) == "disabled" for b in self.app.hand_btns))
        self.app.start_cal()
        self.assertTrue(all(str(b.cget("state")) == "disabled" for b in self.app.hand_btns))
        self.step(300)
        self.assertEqual(self.app.cal.state, "prep")
        self.assertIn("手を開いたまま待って", self.text(self.app.cal_msg))
        c = self.app.gauges[("left", "ring")][0]
        self.assertIn("準備中（手を開いたまま）", [c.itemcget(i, "text") for i in c.find_all()])
        self.step(C.PREP_MS)
        self.assertEqual(self.app.cal.state, "measuring")
        self.assertIn("測定中", self.text(self.app.cal_msg))
        self.step(C.MEASURE_MS + 300)
        self.assertEqual(self.app.cal.state, "done")
        self.assertTrue(all(str(b.cget("state")) == "normal" for b in self.app.hand_btns))
        self.assertEqual(self.app.cal.hands, ("left",))
        self.assertTrue(self.text(self.app.head_lbl).startswith("左"))
        self.assertTrue(self.text(self.app.detail_lbl))
        self.assertEqual(self.app.detail_lbl.winfo_manager(), "")     # the details are behind the button
        self.assertEqual(self.app.detail_btn.winfo_manager(), "grid")
        self.app.toggle_detail()
        self.assertEqual(self.app.detail_lbl.winfo_manager(), "grid")
        self.app.toggle_detail()
        self.assertEqual(self.app.detail_lbl.winfo_manager(), "")

    def test_cancel_releases_hands(self):
        self.step(300)
        self.app.show_guide()
        self.app.cancel_cal()
        self.assertTrue(all(str(b.cget("state")) == "normal" for b in self.app.hand_btns))

    def test_gauge_label_is_whole(self):
        lbl = self.app.gauges[("left", "pinky")][1]
        text = "小指 12 往復を検出（仮目盛）"
        f = tkfont.nametofont(str(lbl.cget("font")) or "TkDefaultFont")
        self.assertLessEqual(f.measure(text), int(lbl.cget("width")) * f.measure("0"))

    def test_short_window_keeps_save_state_visible(self):
        root = self.app.root
        root.deiconify()
        root.geometry("1000x520")
        self.app.fit_scroll(height=760)
        root.update()
        y = self.app.save_lbl.winfo_rooty() - root.winfo_rooty() + self.app.save_lbl.winfo_height()
        self.assertLessEqual(y, root.winfo_height())
        self.assertLess(float(self.app.scroll.yview()[1]), 1.)        # the rest scrolls



# ---------------------------------------------------------------- 4.1 reference pose reader (mock outputs), 4.2 axis
import tempfile  # noqa: E402

import assist_axis as XA  # noqa: E402
import assist_refpose as RP  # noqa: E402

MOCK = Path(__file__).resolve().parent / "out" / "refpose_mock"


@unittest.skipUnless((MOCK / "ok.json").is_file(), "run build_refpose.py first (mock outputs absent)")
class RefposeMock02L1(unittest.TestCase):
    def test_python_recheck_agrees_with_reader(self):
        for f in sorted(MOCK.glob("*.json")):
            r, probs = RP.load(f)
            self.assertEqual(probs, [], f.name)
            if r.get("mode") == "dynamic":
                continue
            mine, theirs = RP.recheck(r), r.get("status", {})
            for pose in RP.POSES:
                self.assertEqual(mine[pose] == "ok", theirs.get(pose) == "ok", (f.name, pose))

    def test_ok_angles_and_every_scenario_unusable_where_expected(self):
        r, _ = RP.load(MOCK / "ok.json")
        self.assertEqual({j: round(v, 3) for j, v in RP.flex(r, "Fist").items()}, {"22": 60., "23": 80., "24": 70.})
        self.assertEqual({j: round(v, 3) for j, v in RP.flex(r, "GripLimit").items()}, {"22": 40., "23": 50., "24": 45.})
        bad = {"missing_fist": ["Fist"], "nan_fist": ["Fist"], "identical": ["Fist"], "fist_equals_open": ["Fist"],
               "wrong_hand": RP.POSES, "switch": RP.POSES, "parent": RP.POSES, "model_mismatch": RP.POSES,
               "bones30": RP.POSES, "inactive": RP.POSES}
        for name, poses in bad.items():
            r, _ = RP.load(MOCK / f"{name}.json")
            mine = RP.recheck(r)
            for pose in poses:
                self.assertTrue(mine[pose].startswith("未評価"), (name, pose))

    def test_foreign_file_is_not_used(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.json"
            p.write_text(json.dumps({"tool": "other"}), encoding="utf8")
            _, probs = RP.load(p)
            self.assertIn("refpose 02L1 の出力ではない", probs)


class Axis02L1(unittest.TestCase):
    def test_fit_has_no_duplicate_and_no_overlap(self):
        import assist_scenarios as S
        fs, _ = S.CALIBRATION["標準: 両手 4 指とも届かない（55%）"](C.PREP_MS)
        st = C.SyntheticStream(fs, seed=3)
        frames = [f for f in st.frames_until(C.PREP_MS + C.MEASURE_MS) if C.PREP_MS <= f.t]
        e = XA.estimate(frames, "right", "pinky", "1")
        self.assertGreater(e["fit_dup"], 0)                   # the shared open visit existed and was removed
        self.assertEqual(e["overlap"], 0)
        self.assertIsNone(e["sign_reference"])                # no external reference: the sign stays exploratory


if __name__ == "__main__":
    unittest.main()
