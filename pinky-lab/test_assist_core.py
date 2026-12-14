"""PINKY_WIP 02G tests: per-finger correction (CALIBRATION.md 4, REVIEW_OPUS_5_5_02F 3.1 / 3.2-3)."""
import copy
import itertools
import math
import unittest

import analyze as A
import assist_calib as C
import assist_core as K
import assist_eval as E


def prof_for(hand, finger, Cdeg=40., sigma=.25):
    d = C.SYN[hand][finger]
    j = K.FINGER[finger]["joints"]
    return {"o": d["o"], "u": d["u"], "C": {x: Cdeg for x in j}, "sigma": {x: sigma for x in j}}


def pose_at(hand, ring, pinky, splay=0.):
    ang = {"17": ring, "18": ring, "19": ring, "22": pinky, "23": pinky, "24": pinky}
    return C.synth_pose(hand, ang, swing={j: splay for j in ang})


def ctl(**kw):
    return dict(K.DEFAULT_CONTROL, **kw)


class SpecTable(unittest.TestCase):
    def test_map_angle_table(self):
        for th, D, L, F in E.SPEC:
            self.assertAlmostEqual(K.map_angle(th, 40, .25, 60, D, L)[0], F, places=9, msg=(th, D, L))

    def test_table_through_both_fingers_and_swing_kept(self):
        rows = E.spec_rows()
        self.assertEqual(len(rows), 2 * len(E.SPEC))
        self.assertEqual({r[0] for r in rows}, {"ring", "pinky"})
        for finger, th, D, L, F, got, sw in rows:
            for j, v in got.items():
                self.assertAlmostEqual(v, F, places=6, msg=(finger, j, th, D, L))
            self.assertLess(sw, 1e-6)

    def test_left_hand_too(self):
        for finger, th, D, L, F, got, sw in E.spec_rows("left"):
            for v in got.values():
                self.assertAlmostEqual(v, F, places=6)

    def test_open_override(self):
        # open side from openOverride, grip side still from D
        a = K.map_angle(1.0, 40, .25, 40, 50, 0, open_override=0)[0]
        self.assertAlmostEqual(a, 1.0)                    # no open dead zone
        b = K.map_angle(1.0, 40, .25, 40, 50, 0)[0]        # a = 0.8, 3a = 2.4 -> x = 0.3
        self.assertAlmostEqual(b, 0.3)
        self.assertEqual(K.map_angle(39., 40, .25, 40, 50, 0, open_override=0)[0],
                         K.map_angle(39., 40, .25, 40, 50, 0)[0])
        self.assertEqual(K.widths(ctl(deadZone=50, openOverride=20)), (.04 * .2, .16 * .5))

    def test_describe_matches_screen_example(self):
        self.assertEqual(K.describe("pinky", ctl(deadZone=50, level=75)),
                         ["小指の幅   開き側 2.0%   握り側 8.0%", "補正レベル 75: 最大の補正量を調整します（開き付近では補正を弱めます）"])   # 02I wording

    def test_bad_values_refused(self):
        for bad in (dict(deadZone=101), dict(level=-1), dict(deadZone=2.5), dict(level=True), dict(openOverride=101),
                    dict(enabled=1), dict(openOverride="3")):
            with self.assertRaises(ValueError, msg=bad):
                K.check_control(ctl(**bad))
        with self.assertRaises(ValueError):
            K.map_angle(float("nan"), 40, .25, 60, 25, 50)
        with self.assertRaises(ValueError):
            K.map_angle(10, 0, .25, 60, 25, 50)


class Grid(unittest.TestCase):
    def test_no_reversal_no_jump(self):
        for C_, T in ((40., 60.), (40., 40.), (40., 40.4), (12., 30.), (5., 80.)):
            for r in E.grid(C_, T, step=.05):
                self.assertGreaterEqual(r["min_slope"], -1e-9, (C_, T, r["D"], r["L"]))
                self.assertLess(r["bnd_gap"], 1e-4, (C_, T, r["D"], r["L"]))
                # continuity: the steepest part is the smooth onset between 2 sigma and 4 sigma (bounded, no jump)
                self.assertLessEqual(r["max_slope"], 6., (C_, T, r["D"], r["L"]))
                self.assertLessEqual(r["max_jump"], 6 * .05 + 1e-9)
                self.assertEqual(r["F_neg"], -.5 * C_)          # extension passes through
                self.assertEqual(r["F0"], 0.)
                self.assertGreaterEqual(r["F_above"], 1.5 * C_)  # input above C never pulled down
                self.assertLessEqual(r["F_above"], max(1.5 * C_, T) + 1e-9)

    def test_end_points(self):
        for D, L in itertools.product((0, 25, 50, 75, 100), repeat=2):
            self.assertAlmostEqual(K.map_angle(40, 40, .25, 60, D, L)[0], 40 + L / 100 * 20)
            self.assertEqual(K.map_angle(0, 40, .25, 60, D, L)[0], 0.)
            self.assertEqual(K.map_angle(-5, 40, .25, 60, D, L)[0], -5.)

    def test_order_of_adjustment(self):
        base = {h: {f: ctl() for f in K.FINGERS} for h in K.HANDS}
        target = {"deadZone": 75, "level": 25, "openOverride": 10, "enabled": True}
        results = set()
        for order in itertools.permutations(target):
            c = copy.deepcopy(base)
            for k in order:
                c["right"]["pinky"] = K.check_control(dict(c["right"]["pinky"], **{k: target[k]}))
            results.add(tuple(sorted(c["right"]["pinky"].items())))
        self.assertEqual(len(results), 1)


class Fingers(unittest.TestCase):
    def setUp(self):
        self.profs = {(h, f, "1"): prof_for(h, f) for h in K.HANDS for f in K.FINGERS}
        self.tg = {(h, f, "1"): {j: 60. for j in K.FINGER[f]["joints"]} for h in K.HANDS for f in K.FINGERS}
        self.ctl = {h: {f: ctl(deadZone=50, level=50) for f in K.FINGERS} for h in K.HANDS}

    def test_sent_not_modified_and_adopted_is_sent(self):
        p = pose_at("right", 30, 34)
        before = copy.deepcopy(p)
        r = K.correct_hand(p, "right", "1", self.ctl, self.profs, self.tg)
        self.assertIs(r["adopted"], p)
        self.assertEqual(p, before)

    def test_independent_inputs_settings_and_order(self):
        p = pose_at("right", 30, 34, splay=4)
        base = K.correct_hand(p, "right", "1", self.ctl, self.profs, self.tg)
        c2 = copy.deepcopy(self.ctl)
        c2["right"]["ring"] = ctl(deadZone=100, level=100, openOverride=0)
        self.assertEqual(K.correct_hand(p, "right", "1", c2, self.profs, self.tg)["fingers"]["pinky"],
                         base["fingers"]["pinky"])
        self.assertEqual(K.correct_hand(p, "right", "1", self.ctl, self.profs, self.tg, order=("pinky", "ring")),
                         base)
        q = pose_at("right", 10, 34, splay=4)           # only the ring input differs
        self.assertEqual(K.correct_hand(q, "right", "1", self.ctl, self.profs, self.tg)["fingers"]["pinky"],
                         base["fingers"]["pinky"])
        q = pose_at("right", 30, 12, splay=4)           # only the pinky input differs
        self.assertEqual(K.correct_hand(q, "right", "1", self.ctl, self.profs, self.tg)["fingers"]["ring"],
                         base["fingers"]["ring"])
        p2 = copy.deepcopy(self.profs)                  # only the pinky calibration differs
        p2[("right", "pinky", "1")]["C"] = {j: 20. for j in ("22", "23", "24")}
        self.assertEqual(K.correct_hand(p, "right", "1", self.ctl, p2, self.tg)["fingers"]["ring"],
                         base["fingers"]["ring"])

    def test_selection_keeps_every_other_bone(self):
        p = pose_at("left", 30, 34, splay=3)
        sel = E.selection(p, "left", self.profs, self.tg)
        for label, (changed, allowed, same) in sel.items():
            self.assertTrue(changed <= allowed, label)
            self.assertTrue(same)
        self.assertEqual(sel["OFF"][0], set())
        self.assertEqual(sel["薬指のみ"][0], {"17", "18", "19", "29"})
        self.assertEqual(sel["小指のみ"][0], {"22", "23", "24", "30"})
        self.assertEqual(sel["両指"][0], {"17", "18", "19", "29", "22", "23", "24", "30"})

    def test_pass_and_skip_rules(self):
        p = pose_at("right", 30, 34)
        r = K.correct_hand(p, "right", "1", self.ctl, self.profs, self.tg, master=False)
        self.assertEqual({v["status"] for v in r["fingers"].values()}, {"pass"})
        c = copy.deepcopy(self.ctl)
        c["right"]["ring"] = ctl(deadZone=0, level=0)
        c["right"]["pinky"] = ctl(enabled=False)
        r = K.correct_hand(p, "right", "1", c, self.profs, self.tg)
        self.assertEqual(r["fingers"]["ring"]["status"], "pass")
        self.assertEqual(r["fingers"]["pinky"]["why"], "指 OFF")
        self.assertEqual(r["virtual"], p)
        # no verified target -> unsupported (never T = C by default)
        r = K.correct_hand(p, "right", "1", self.ctl, self.profs, {})
        self.assertEqual({v["status"] for v in r["fingers"].values()}, {"skip"})
        self.assertIn("未対応", r["fingers"]["ring"]["why"])
        # one finger's bone invalid -> only that finger skipped
        q = copy.deepcopy(p)
        q["23"] = [0, 0, 0, float("nan"), 0, 0, 0]
        r = K.correct_hand(q, "right", "1", self.ctl, self.profs, self.tg)
        self.assertEqual(r["fingers"]["pinky"]["status"], "skip")
        self.assertEqual(r["fingers"]["ring"]["status"], "ok")
        q = copy.deepcopy(p)
        q["29"] = None                                     # ring Aux missing
        r = K.correct_hand(q, "right", "1", self.ctl, self.profs, self.tg)
        self.assertEqual((r["fingers"]["ring"]["status"], r["fingers"]["pinky"]["status"]), ("skip", "ok"))
        # shared input invalid -> both skipped
        q = copy.deepcopy(p)
        q["1"] = [0, 0, 0, 2, 0, 0, 0]
        r = K.correct_hand(q, "right", "1", self.ctl, self.profs, self.tg)
        self.assertEqual({v["status"] for v in r["fingers"].values()}, {"skip"})
        self.assertEqual(r["virtual"], q)

    def test_aux_diag_rule(self):
        p = pose_at("right", 30, 34)
        r = K.correct_finger(p, "pinky", ctl(deadZone=50, level=50), self.profs[("right", "pinky", "1")],
                             self.tg[("right", "pinky", "1")])
        v = dict(p)
        for j, q in r["joints"].items():
            v[j] = list(p[j][:3]) + list(q)
        exp = A.compose(A.compose(K.fk(v, "pinky"), K.inverse(K.fk(p, "pinky"))), p["30"])
        self.assertLess(max(K.gap(exp, r["aux"])), 1e-9)

    def test_ring_and_pinky_same_math(self):
        for th in (5., 20., 34., 39.):
            p = pose_at("left", th, th)
            r = K.correct_hand(p, "left", "1", self.ctl, self.profs, self.tg)["fingers"]
            for a, b in zip(("17", "18", "19"), ("22", "23", "24")):
                self.assertAlmostEqual(r["ring"]["F"][a], r["pinky"]["F"][b], places=6)


if __name__ == "__main__":
    unittest.main()
