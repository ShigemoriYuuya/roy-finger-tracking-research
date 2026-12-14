"""PINKY_WIP 02J tests (REVIEW_OPUS_5_5_02I 4): unevaluated comparisons never pass, the shift x shallow grid and its
design prediction, the T5 split, the repeat-rate wording, the store's computation view, the screen's target and
lost wording. Offline and synthetic only."""
import copy
import tempfile
import types
import unittest
from pathlib import Path

import assist_calib as C
import assist_core as K
import assist_release as R
import assist_scenarios as S
import assist_store as ST

B2 = ("B2", "D25 L100")


class Verdict02J(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = (R.POPULATION, R.SETTINGS)
        R.POPULATION = ["両指不足", "意図的な浅握り（目標の 50%）"]
        R.SETTINGS = [s for s in cls.saved[1] if (s[0], s[1]) in (R.RAW, B2)]
        cls.runs = [R.run_case(c, 3, settings=R.SETTINGS) for c in R.POPULATION]

    @classmethod
    def tearDownClass(cls):
        R.POPULATION, R.SETTINGS = cls.saved

    def states(self, runs):
        plan = {"cases": R.POPULATION, "seeds": (3,), "variants": ("",), "settings": R.SETTINGS}   # 02K: fixed plan
        return R.verdict(runs, out=lambda s: None, plan=plan)[B2]["state"]

    def test_complete_rows_pass(self):
        st = self.states(self.runs)
        self.assertEqual(st, {k: "ok" for k in ("G55", "REL", "FAL", "SHA", "DLY")})

    def test_missing_row_short_row_duplicate_or_absent_run_is_unevaluated(self):
        runs = copy.deepcopy(self.runs)
        del runs[0]["rows"]["B2|D25 L100|left|ring"]
        self.assertEqual(self.states(runs)["G55"], "未評価")
        runs = copy.deepcopy(self.runs)
        runs[1]["rows"]["B2|D25 L100|right|pinky"]["trials"].pop()
        st = self.states(runs)
        self.assertEqual((st["REL"], st["FAL"], st["SHA"]), ("未評価",) * 3)
        st = self.states(copy.deepcopy(self.runs) + [copy.deepcopy(self.runs[1])])
        self.assertEqual(st["REL"], "未評価")
        st = self.states([copy.deepcopy(self.runs[0])])                     # the shallow case is absent
        self.assertEqual(st["SHA"], "未評価")

    def test_unobservable_kept_false_window_and_shallow_hold(self):
        runs = copy.deepcopy(self.runs)
        y = runs[0]["rows"]["A|無補正|left|ring"]["trials"][0]
        x = runs[0]["rows"]["B2|D25 L100|left|ring"]["trials"][0]
        self.assertIs(y["release"]["kept"], True)
        x["release"]["kept"] = None
        self.assertEqual(self.states(runs)["REL"], "未評価")
        runs = copy.deepcopy(self.runs)
        for c in ("A|無補正", "B2|D25 L100"):
            runs[0]["rows"][f"{c}|left|pinky"]["trials"][1]["false"] = {"evaluated": False}
        self.assertEqual(self.states(runs)["FAL"], "未評価")
        runs = copy.deepcopy(self.runs)
        runs[1]["rows"]["B2|D25 L100|left|ring"]["trials"][2]["over"] = {"evaluated": False}    # 02K: SHA uses 'over'
        self.assertEqual(self.states(runs)["SHA"], "未評価")

    def test_a_failure_is_ng_even_with_unevaluated_pairs(self):
        runs = copy.deepcopy(self.runs)
        x = runs[0]["rows"]["B2|D25 L100|right|ring"]["trials"][1]
        x["release"]["stable"] = None
        runs[1]["rows"]["B2|D25 L100|left|pinky"]["trials"].pop()
        self.assertEqual(self.states(runs)["REL"], "NG")

    def test_t5_split(self):
        a = R.agg(self.runs, B2, "両指不足")
        self.assertEqual(len(a["off_held"]) + len(a["off_unheld"]), len(a["off"]))
        self.assertGreater(len(a["off_held"]), 0)
        raw = R.agg(self.runs, R.RAW, "両指不足")
        self.assertEqual(len(raw["off_held"]), 0)                         # uncorrected 55 % never holds a grip


class Shallow02J(unittest.TestCase):
    def test_grid(self):
        self.assertEqual(len(R.SHALLOW_CASES), 18)
        self.assertEqual({(s[0], s[1]) for s in R.SHALLOW_SETTINGS},
                         {R.RAW, ("B", "D25 L100"), B2, ("B2", "D0 L100"), ("C2", "D25 L100")})
        for name in R.SHALLOW_CASES:
            _, evb = S.evaluation(name)
            ev = evb(0.)
            self.assertTrue(all(p["intent"] == "shallow" for _, ph in ev.values() for p in ph), name)
        new = [c for c in R.SHALLOW_CASES if "ずれ" in c or "40%" in c]
        self.assertEqual(len(new), 15)
        self.assertFalse(set(new) & set(R.POPULATION))                    # a separate study, not the 02I population

    def test_design_prediction_matches_the_review(self):
        f, cu = R.predict("意図的な浅握り（目標の 75%）と開き基準のずれ（+6°）", B2)
        for got, want in zip(f.values(), (.958, .903, .983)):
            self.assertAlmostEqual(got, want, delta=.01)
        self.assertAlmostEqual(cu, .948, delta=.01)
        self.assertGreater(cu, .85)                                       # the shallow grip becomes a grip


class Repro02J(unittest.TestCase):
    def test_repeat_table_has_every_hold_and_denominator(self):
        import assist_repro as RP
        q = [0., 0., 0., 1., 0., 0., 0.]
        frame = {j: q for f in K.FINGERS for j in K.FINGER[f]["joints"]}
        frame.update({"29": q, "30": q})
        lines = []
        rates = RP.repeat_table({"take_a": [[frame] * 4, [frame] * 2, [], [frame]]}, lines.append)
        self.assertEqual(len(rates), 4)
        self.assertTrue(any("| 2 |" in x for x in lines))
        self.assertEqual(rates[("take_a", 2)]["17"], 0.)
        self.assertIn("張り付きの疑い", Path(RP.__file__).read_text(encoding="utf8"))


class Store02J(unittest.TestCase):
    def test_computation_needs_axis_data(self):
        d = Path(tempfile.mkdtemp())
        s = ST.Store(d / ST.FILE_NAME)
        with self.assertRaises(TypeError):
            s.profiles_for(C.SYN_DEVICE)
        with self.assertRaises(ValueError):
            s.profiles_for(C.SYN_DEVICE, None)
        self.assertEqual(s.profiles_for(C.SYN_DEVICE, C.syn_axis_data()), {})
        self.assertEqual(s.stored_profiles(C.SYN_DEVICE), {})


class Screen02J(unittest.TestCase):
    def test_lost_text_and_targets(self):
        import assist_gui as G
        live = {("right", "ring", "0"): {"received": True, "lost": False}}
        self.assertIn("R0 は継続", G.lost_text(live, "right", "ring"))
        live = {("right", "ring", "0"): {"received": True, "lost": True}}
        self.assertIn("この手は保存しません", G.lost_text(live, "right", "ring"))
        self.assertIn("この手は保存しません", G.lost_text({}, "right", "ring"))
        self.assertEqual(G.App.targets(types.SimpleNamespace(device=C.LOG_DEVICE)), {})
        self.assertTrue(G.App.targets(types.SimpleNamespace(device=C.SYN_DEVICE)))
        self.assertNotIn("explore_var", Path(G.__file__).read_text(encoding="utf8"))
        self.assertEqual(G.FORMULA, "B2")


if __name__ == "__main__":
    unittest.main()
