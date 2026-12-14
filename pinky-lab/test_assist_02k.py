"""PINKY_WIP 02K tests (REVIEW_OPUS_5_5_02J 2.2): unintended grips as three separate measures (short, mid-hold 150 ms,
drop and regrip, held to the end, across a missing update), comparisons against a plan fixed outside the results
(a whole seed, a whole case, the both-fingers rows), the kept comparison with an unobservable side, still-finger
rows, the 02K scenarios and grid. Offline and synthetic only."""
import copy
import unittest

import assist_release as R
import assist_scenarios as S
import assist_score as SC

P = 11
B2 = ("B2", "D25 L100")


def series(segments, n=100, base=.5, missing=()):
    v = [base] * n
    for a, b, x in segments:
        for i in range(a, b):
            v[i] = x
    return [(i * P, None if i in missing else v[i], i) for i in range(n)]


class Excursion02K(unittest.TestCase):
    def ex(self, seg, **kw):
        return SC.excursion(series(seg, **kw), 0, 100 * P)

    def test_shorter_than_100_ms(self):
        e = self.ex([(40, 48, .9)])                       # 7 intervals = 77 ms
        self.assertEqual((e["reached"], e["run100"], e["held"]), (True, False, False))

    def test_150_ms_in_the_middle_is_a_100_ms_run_but_not_held(self):
        e = self.ex([(40, 55, .9)])
        self.assertEqual((e["reached"], e["run100"], e["held"]), (True, True, False))
        self.assertEqual(e["longest"], 154)
        self.assertFalse(SC.hold(series([(40, 55, .9)]), 0, 100 * P)["stable"])   # the full-grip measure misses it

    def test_drop_and_regrip_counts_two_runs(self):
        e = self.ex([(40, 55, .9), (57, 70, .9)])
        self.assertEqual((e["runs"], e["runs100"], e["held"]), (2, 2, False))

    def test_to_the_end_is_held(self):
        e = self.ex([(40, 100, .9)])
        self.assertEqual((e["reached"], e["run100"], e["held"]), (True, True, True))

    def test_a_run_never_crosses_a_missing_update(self):
        e = self.ex([(40, 52, .9)], missing={46})          # 6 + 5 samples on each side: two short runs
        # 02L (REVIEW_OPUS_5_5_02K1 3.2): the runs are still never joined (2 runs), but the missing update could
        # hide a 121 ms run, so 'none' is no longer reported: run100 is None (cannot be ruled out), was False
        self.assertEqual((e["run100"], e["runs"], e["missing"]), (None, 2, 1))
        self.assertEqual(SC.excursion([(0, None, 0), (P, None, 1)], 0, 2 * P), {"evaluated": False})

    def test_trial_scores_carry_the_measures(self):
        ph = [{"open": (0, 300), "grip": (300, 800), "release": 800, "next_open": (800, 1100), "intent": "shallow",
               "target": .75}]
        tr = SC.trial_scores(series([(40, 55, .9)]), ph)[0]
        self.assertTrue(tr["over"]["run100"])
        self.assertFalse(tr["hold"]["stable"])
        self.assertIn("open_over", tr)


class Plan02K(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = ["両指不足", "意図的な浅握り（目標の 50%）", "片指が無反応（小指が動かない）"]
        cls.settings = [s for s in R.SETTINGS if (s[0], s[1]) in (R.RAW, B2)]
        cls.plan = {"cases": cls.cases, "seeds": (3, 101), "variants": ("",), "settings": cls.settings}
        cls.runs = [R.run_case(c, sd, settings=cls.settings) for sd in (3, 101) for c in cls.cases]
        cls.saved = R.POPULATION
        R.POPULATION = cls.cases

    @classmethod
    def tearDownClass(cls):
        R.POPULATION = cls.saved

    def states(self, runs, plan=None):
        return R.verdict(runs, out=lambda s: None, plan=plan or self.plan)[B2]["state"]

    def test_complete(self):
        self.assertEqual(set(self.states(self.runs).values()), {"ok"})

    def test_plan_is_required(self):
        with self.assertRaises(ValueError):
            R.verdict(self.runs, out=lambda s: None)
        with self.assertRaises(ValueError):
            list(R.pairs(self.runs, B2, {"両指不足"}))

    def test_a_whole_seed_missing_is_unevaluated(self):
        st = self.states([r for r in self.runs if r["seed"] != 101])
        self.assertEqual(set(st.values()), {"未評価"})

    def test_a_whole_case_missing_is_unevaluated(self):
        st = self.states([r for r in self.runs if r["case"] != "意図的な浅握り（目標の 50%）"])
        self.assertEqual(st["SHA"], "未評価")
        probs = []
        list(R.pairs([r for r in self.runs if r["case"] != "意図的な浅握り（目標の 50%）"], B2, None, probs, self.plan))
        self.assertTrue(any("欠落" in p for p in probs))

    def test_both_rows_only_missing_is_unevaluated(self):
        runs = copy.deepcopy(self.runs)
        del runs[0]["rows"]["B2|D25 L100|left|both"]
        self.assertEqual(self.states(runs)["G55"], "未評価")

    def test_a_run_outside_the_plan_is_a_problem(self):
        extra = copy.deepcopy(self.runs[0])
        extra["seed"] = 999
        probs = []
        list(R.pairs(self.runs + [extra], B2, {"両指不足"}, probs, self.plan))
        self.assertTrue(any("予定外" in p for p in probs))

    def test_still_row_missing_is_a_problem(self):
        runs = copy.deepcopy(self.runs)
        r = next(x for x in runs if x["case"] == "片指が無反応（小指が動かない）")
        r["rows"]["B2|D25 L100|left|pinky"]["still"] = None
        self.assertEqual(self.states(runs)["FAL"], "未評価")

    def test_mid_hold_150_ms_excursion_now_fails_sha(self):
        runs = copy.deepcopy(self.runs)
        r = next(x for x in runs if x["case"] == "意図的な浅握り（目標の 50%）")
        tr = r["rows"]["B2|D25 L100|right|pinky"]["trials"][1]
        tr["over"] = dict(tr["over"], reached=True, run100=True, held=False, longest=150., runs=1, runs100=1)
        self.assertFalse(tr["hold"]["stable"])
        self.assertEqual(self.states(runs)["SHA"], "NG")


class Kept02K(unittest.TestCase):
    def rel(self, stable, kept):
        return {"evaluated": True, "stable": stable, "kept": kept}

    def test_matrix(self):
        o = self.rel
        cases = [((o(10, True), o(None, None)), "rel"),       # (uncorrected, candidate)
                 ((o(10, True), o(10, False)), "kept"),
                 ((o(10, True), o(10, None)), "na"),
                 ((o(10, None), o(10, True)), "na"),          # 02K: the uncorrected side unobservable
                 ((o(10, None), o(10, None)), "na"),
                 ((o(10, None), o(None, None)), "rel"),       # a known worsening stays NG
                 ((o(10, False), o(10, False)), None),
                 ((o(None, None), o(10, True)), None),
                 (({"evaluated": False}, o(10, True)), "na")]
        for (y, x), want in cases:
            self.assertEqual(R.compare_open(x, y)[0], want, (y, x))


class Grid02K(unittest.TestCase):
    def test_new_cases(self):
        self.assertEqual(len(S.SHIFT_SMALL_02K), 8)
        self.assertEqual(len(S.SHIFT_ONE_02K), 3)
        for name in S.SHIFT_SMALL_02K + S.SHIFT_ONE_02K:
            _, evb = S.evaluation(name)
            ev = evb(0.)
            shifts = {k: v[0].open_shift for k, v in ev.items()}
            if "片指" in name:
                fi = "pinky" if "小指" in name else "ring"
                other = "ring" if fi == "pinky" else "pinky"
                self.assertTrue(all(shifts[(h, fi)] == 6. and shifts[(h, other)] == 0. for h in ("left", "right")))
            else:
                self.assertEqual(set(shifts.values()), {3. if "+3" in name else -3.})
        self.assertFalse(set(S.SHIFT_SMALL_02K + S.SHIFT_ONE_02K) & set(R.POPULATION))

    def test_plan_and_settings(self):
        k = {(s[0], s[1]) for s in R.K_SETTINGS}
        for lab in ("D25 L50", "D50 L50", "D25 L75", "D25 L90", "D25 L100", "D0 L100", "D50 L0", "D0 L50"):
            self.assertIn(("B2", lab), k)
        self.assertIn(R.RAW, k)
        self.assertEqual(len(R.K_CASES), len(set(R.K_CASES)))
        self.assertEqual(R.PLANS["02k"]["seeds"], R.SEEDS)
        self.assertEqual(R.PLANS["02k-seed3"]["seeds"], (3,))


class OpenCheck02K(unittest.TestCase):
    def test_reference_windows_on_a_mock_take(self):
        import tempfile
        from pathlib import Path
        import assist_capture as CP
        import assist_opencheck as OC
        d = Path(tempfile.mkdtemp())
        take, cue = CP.mock_take(d / "ok", hand="left")
        res = OC.reference(take, str(cue))
        self.assertTrue(res["valid"])
        for name, a, b in OC.REF_WINDOWS:
            for k, v in res["windows"][name].items():
                self.assertEqual(v["status"], "ok", (name, k))
                for j in v["joints"].values():
                    self.assertLess(abs(j["dev_deg"]), 1.)          # the mock keeps the calibrated open pose
        bad, cue2 = CP.mock_take(d / "bad", hand="left", cue={"drop": ("start",)})
        res = OC.reference(bad, str(cue2))
        self.assertFalse(res["valid"])
        self.assertEqual(res["windows"], {})                        # never computed for an invalid observation
        self.assertIn("未評価", res["note"])

    def test_windows_are_outside_the_calibration_window(self):
        import assist_capture as CP
        import assist_opencheck as OC
        for _, a, b in OC.REF_WINDOWS:
            self.assertTrue(b <= CP.PREP_CUE_MS or a >= CP.STOP_CUE_MS)

    def test_estimate_follows_the_shift(self):
        import assist_eval as E
        import assist_opencheck as OC
        profs, _ = E.calibrate_for(S.evaluation("両指不足")[0], 3)
        off = {(h, f): 6. for h in ("left", "right") for f in ("ring", "pinky")}
        est = OC.estimate(profs, off, 7)
        self.assertTrue(all(abs(v - 6.) < .5 for v in est.values()))


class Readiness02K(unittest.TestCase):
    def test_inventory_and_aux_check_on_the_existing_takes(self):
        import assist_readiness as RD
        if not all((RD.RUNS / f"{n}.jsonl").is_file() for t in RD.TAKES.values() for n in t):
            self.skipTest("the existing record takes are not in runs/")
        lines = []
        rows = RD.report(out=lines.append)
        self.assertEqual(len(rows), 24)                       # 2 hands x 2 Ranges x 6 joints
        self.assertTrue(all("T 未取得" in x for x in lines if x.startswith("  roy-log")))
        aux = RD.aux_check(out=lines.append)
        self.assertEqual(len(aux), 16)                        # 4 takes x 2 Ranges x 2 fingers


if __name__ == "__main__":
    unittest.main()
