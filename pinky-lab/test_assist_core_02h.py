"""PINKY_WIP 02H tests: comparison maps B and C (REVIEW_OPUS_5_5_02G 2.1) against A, both fingers, both hands."""
import math
import unittest

import assist_calib as C
import assist_core as K
import assist_eval as E

C40, T60, SIG = 40., 60., .25


def F(theta, D, L, form, C_=C40, T=T60, ov=None):
    return K.map_angle(theta, C_, SIG, T, D, L, ov, form)[0]


class Maps(unittest.TestCase):
    def test_a_is_the_02g_map(self):
        for th, D, L, want in E.SPEC:
            self.assertAlmostEqual(F(th, D, L, "A"), want, places=9)

    def test_b_no_added_bend_below_20_percent(self):
        for D in (0, 25, 50, 100):
            for L in (0, 50, 100):
                for th in (-10., 0., 2., 5., 8.):                          # 8 deg = 20 % of C
                    x = K.map_angle(th, C40, SIG, T60, D, L)[1]
                    self.assertEqual(F(th, D, L, "B"), x)
                    self.assertEqual(F(th, D, L, "C"), x)

    def test_b_equals_a_from_60_percent(self):
        for D in (0, 25, 50, 100):
            for L in (0, 50, 90, 100):
                for th in (24., 30., 34., 36.8, 40., 50., 60., 65.):
                    self.assertAlmostEqual(F(th, D, L, "B"), F(th, D, L, "A"), places=12)

    def test_b_middle_is_between(self):
        for th in (10., 14., 18., 22.):
            a, b, x = F(th, 25, 100, "A"), F(th, 25, 100, "B"), K.map_angle(th, C40, SIG, T60, 25, 100)[1]
            self.assertLess(x, b)
            self.assertLess(b, a)

    def test_c_raises_the_cap_only(self):
        """40 % input: C = 0.4 T. Max ratio 0.80 with A / B, 0.90 with C (theory)."""
        T, C_ = 100., 40.
        self.assertAlmostEqual(F(C_, 0, 100, "A", C_, T) / T, .80, places=9)
        self.assertAlmostEqual(F(C_, 0, 100, "B", C_, T) / T, .80, places=9)
        self.assertAlmostEqual(F(C_, 0, 100, "C", C_, T) / T, .90, places=9)
        for th in (30., 34., 50.):                     # cap not reached (T/C - 1 < 1): C equals B
            self.assertAlmostEqual(F(th, 25, 90, "C"), F(th, 25, 90, "B"), places=12)

    def test_grid_monotone_and_continuous(self):
        for form in ("B", "C"):
            for C_, T in ((40., 60.), (40., 100.), (40., 40.), (12., 30.)):
                ths = [-.5 * C_ + i * .01 for i in range(int(2 * C_ / .01) + 1)]
                for D in (0, 25, 50, 75, 100):
                    for L in (0, 25, 50, 75, 100):
                        v = [F(t, D, L, form, C_, T) for t in ths]
                        d = [b - a for a, b in zip(v, v[1:])]
                        self.assertGreaterEqual(min(d), -1e-9, (form, C_, T, D, L))
                        self.assertLess(max(d), 6 * .01 + 1e-9, (form, C_, T, D, L))
                        for x in (0., .2 * C_, .6 * C_, C_ - 3 * K.GRIP_MAX * D / 100 * C_, C_, T):
                            self.assertLess(abs(F(x + 1e-7, D, L, form, C_, T) - F(x - 1e-7, D, L, form, C_, T)),
                                            1e-5)

    def test_open_override_and_input_above_c(self):
        for form in ("B", "C"):
            self.assertEqual(F(70., 50, 100, form), 70.)                  # input above T: the input itself
            self.assertAlmostEqual(F(45., 50, 100, form), 60.)            # between C and T at L 100: T
            self.assertNotEqual(F(2., 50, 0, form, ov=0), F(2., 50, 0, form, ov=100))

    def test_unknown_formula_refused(self):
        with self.assertRaises(KeyError):
            K.map_angle(10., C40, SIG, T60, 25, 50, None, "D")


class Pose(unittest.TestCase):
    def setUp(self):
        self.tg = C.syn_targets()
        self.profs = {}
        for h in K.HANDS:
            for f in K.FINGERS:
                d = C.SYN[h][f]
                js = K.FINGER[f]["joints"]
                self.profs[(h, f, "1")] = {"o": d["o"], "u": d["u"], "C": {j: .55 * d["T"][j] for j in js},
                                           "sigma": {j: .3 for j in js}}

    def pose(self, hand, ring, pinky):
        ang = {j: ring * C.SYN[hand]["ring"]["T"][j] for j in K.FINGER["ring"]["joints"]}
        ang.update({j: pinky * C.SYN[hand]["pinky"]["T"][j] for j in K.FINGER["pinky"]["joints"]})
        return C.synth_pose(hand, ang, swing={j: 4. for j in ang})

    def test_independent_both_directions_and_order(self):
        for form in ("A", "B", "C"):
            for hand in K.HANDS:
                for me, other in (("ring", "pinky"), ("pinky", "ring")):
                    base_ctl = {h: {f: dict(K.DEFAULT_CONTROL) for f in K.FINGERS} for h in K.HANDS}
                    p = self.pose(hand, .4, .45)
                    base = K.correct_hand(p, hand, "1", base_ctl, self.profs, self.tg, formula=form)
                    alt_ctl = {h: {f: dict(K.DEFAULT_CONTROL) for f in K.FINGERS} for h in K.HANDS}
                    alt_ctl[hand][other] = dict(K.DEFAULT_CONTROL, deadZone=100, level=100, openOverride=0)
                    alt = K.correct_hand(p, hand, "1", alt_ctl, self.profs, self.tg, formula=form,
                                         order=tuple(reversed(K.FINGERS)))
                    moved = self.pose(hand, .4 if me == "ring" else .1, .45 if me == "pinky" else .1)
                    alt2 = K.correct_hand(moved, hand, "1", base_ctl, self.profs, self.tg, formula=form)
                    self.assertEqual(alt["fingers"][me], base["fingers"][me], (form, hand, me))
                    self.assertEqual(alt2["fingers"][me], base["fingers"][me], (form, hand, me))

    def test_bones_outside_selection_unchanged(self):
        for form in ("B", "C"):
            for hand in K.HANDS:
                p = self.pose(hand, .5, .5)
                ctl = {h: {f: dict(K.DEFAULT_CONTROL, deadZone=50, level=90) for f in K.FINGERS} for h in K.HANDS}
                r = K.correct_hand(p, hand, "1", ctl, self.profs, self.tg, formula=form)
                allowed = {j for f in K.FINGERS for j in (*K.FINGER[f]["joints"], K.FINGER[f]["aux"])}
                changed = {b for b in p if r["virtual"][b] != p[b]}
                self.assertTrue(changed <= allowed)
                self.assertTrue(changed)
                self.assertIs(r["adopted"], p)

    def test_aux_flag_does_not_change_joints(self):
        p = self.pose("left", .5, .5)
        for form in ("A", "B", "C"):
            a = K.correct_finger(p, "pinky", dict(K.DEFAULT_CONTROL, level=90), self.profs[("left", "pinky", "1")],
                                 self.tg[("left", "pinky", "1")], formula=form)
            b = K.correct_finger(p, "pinky", dict(K.DEFAULT_CONTROL, level=90), self.profs[("left", "pinky", "1")],
                                 self.tg[("left", "pinky", "1")], formula=form, aux=False)
            self.assertEqual(a["joints"], b["joints"])
            self.assertNotIn("aux", b)
            self.assertTrue(all(math.isfinite(c) for q in a["joints"].values() for c in q))


if __name__ == "__main__":
    unittest.main()
