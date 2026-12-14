"""PINKY_WIP 02H/02I tests: grip holding / release scoring (REVIEW_OPUS_5_5_02G 3 priority 1). Pure series, no I/O."""
import unittest

import assist_eval as E
import assist_score as R


def series(pairs, step=11):
    """[(duration ms, value)] -> [(t, value)] at one input update per step."""
    out, t = [], 0.
    for dur, v in pairs:
        for _ in range(int(dur / step)):
            out.append((t, v))
            t += step
    return out


PH = {"open": (0, 500), "grip": (500, 2000), "release": 2000, "next_open": (2500, 4000)}


class Hold(unittest.TestCase):
    def test_counterexample_drop_once_never_back(self):
        """Reached, held, then fell once and never came back: 02G counts a success with 0 breaks."""
        s = series([(500, 0.), (700, .95), (1300, .70), (1500, 0.)])
        h = R.hold(s, 500, 2000)
        self.assertTrue(h["reached"])
        self.assertFalse(h["stable"])
        self.assertEqual((h["drops"], h["regrips"]), (1, 0))
        old = E.metrics([(t, v, v, "ok", "") for t, v in s], [PH])
        self.assertEqual((old["reach"], old["breaks"]), (1, 0))          # the 02G metric misses it

    def test_stable_needs_100_ms_then_no_break(self):
        s = series([(500, 0.), (1450, .95), (100, .97)])            # held to the release
        h = R.hold(s, 500, 2000)
        self.assertTrue(h["stable"])
        self.assertLess(h["t_stable"], 20)
        late = series([(500, 0.), (1430, .5), (66, .95)])            # reached only 55 ms before the release
        self.assertFalse(R.hold(late, 500, 2000)["stable"])

    def test_break_after_first_hold_fails_even_if_regripped(self):
        s = series([(500, 0.), (400, .95), (44, .5), (1100, .95)])
        h = R.hold(s, 500, 2000)
        self.assertFalse(h["stable"])
        self.assertEqual((h["drops"], h["regrips"]), (1, 1))
        short = series([(500, 0.), (44, .95), (44, .5), (1450, .95)])   # a touch < 100 ms before the hold
        self.assertTrue(R.hold(short, 500, 2000)["stable"])

    def test_missing_samples_are_not_held_time(self):
        s = series([(500, 0.), (1500, .95)])
        gap = [x for x in s if not 1000 <= x[0] < 1100]                   # 100 ms without samples
        h = R.hold(gap, 500, 2000)
        self.assertFalse(h["stable"])                 # cannot be confirmed held: a gap breaks the hold
        self.assertLess(h["longest"], 1000)
        self.assertLess(h["ratio"], R.hold(s, 500, 2000)["ratio"])
        nones = [(t, None if 1000 <= t < 1100 else v) for t, v in s]
        h = R.hold(nones, 500, 2000)
        # 02I: missing is not a real drop; this series also ends 20 ms before the release (one more break)
        self.assertEqual((h["drops"], h["missing_breaks"]), (0, 2))
        end_missing = [x for x in s if x[0] < 1900]                        # no samples in the last 100 ms
        self.assertFalse(R.hold(end_missing, 500, 2000)["stable"])

    def test_not_evaluated_without_samples(self):
        self.assertEqual(R.hold([], 0, 100), {"evaluated": False})
        self.assertEqual(R.hold([(10, None), (20, None)], 0, 100), {"evaluated": False})
        self.assertEqual(R.release([(10, None)], 0, 100), {"evaluated": False})


class Release(unittest.TestCase):
    def test_first_crossing_vs_stable_open(self):
        s = series([(2000, .95), (100, .5), (22, .10), (88, .30), (500, .05)])
        r = R.release(s, 2000, 4000)
        t_first = next(t for t, v in s if v == .10)
        t_open = next(t for t, v in s if v == .05)
        self.assertEqual(r["first"], t_first - 2000)      # two samples at the threshold only
        self.assertEqual(r["stable"], t_open - 2000)      # the stretch that lasts >= 100 ms
        self.assertLess(r["first"], r["stable"])
        self.assertEqual(r["rerise"], 0)

    def test_not_released_and_rerise(self):
        s = series([(2000, .95), (2000, .20)])
        self.assertIsNone(R.release(s, 2000, 4000)["stable"])
        s = series([(2000, .95), (100, .05), (200, .05), (55, .4), (500, .05)])
        r = R.release(s, 2000, 4000)
        self.assertEqual(r["rerise"], 1)


class Together(unittest.TestCase):
    def test_common_window_only(self):
        ring = series([(500, 0.), (1530, .95), (500, 0.)])
        pinky = series([(500, 0.), (1900, .95), (100, 0.)])
        pr = [dict(PH)]
        pp = [dict(PH, grip=(500, 2400), release=2400)]
        r = R.together(ring, pinky, pr, pp)[0]
        self.assertEqual(r["common"], (500, 2000))                         # later start, earlier release
        self.assertTrue(r["stable"])

    def test_no_common_window_is_not_simultaneous(self):
        ring = series([(500, 0.), (1500, .95), (2000, 0.)])
        pinky = series([(1900, 0.), (1500, .95), (600, 0.)])
        pr = [dict(PH)]
        pp = [dict(PH, grip=(2100, 3400), release=3400)]
        self.assertEqual(R.together(ring, pinky, pr, pp), [{"common": None}])
        old = E.together([(t, v, v, "ok", "") for t, v in ring], [(t, v, v, "ok", "") for t, v in pinky],
                         [dict(PH, open=(0, 400))], [dict(PH, open=(0, 400), grip=(2100, 3400), release=3400)])
        self.assertEqual(old["both"], 1)          # 02G: early start to late release, overlap found

    def test_combine_needs_both_fingers(self):
        self.assertEqual(R.combine([(0, .9), (11, .95)], [(0, None), (11, .97)]), [(0, None, 0), (11, .95, 1)])


class MissingUpdates02I(unittest.TestCase):
    """REVIEW_OPUS_5_5_02H 2.1-1: continuity by the update number; one finger missing breaks the pair."""
    def grid(self, values, start=0., period=11.):
        return [(start + i * period, v, i) for i, v in enumerate(values)]

    def test_review_example_pinky_missing_at_55_ms(self):
        ring = self.grid([.95] * 11)                                    # 0..110 ms, all 0.95
        pinky = [x for x in self.grid([.95] * 11) if x[0] != 55]         # the 55 ms update is absent
        whole = R.hold(R.combine(ring, ring), 0, 121)
        self.assertTrue(whole["stable"])                                 # 0..110 ms unbroken: 110 ms held
        h = R.hold(R.combine(ring, pinky), 0, 121)
        self.assertFalse(h["stable"])                                    # [0, 121) is not 100 ms unbroken
        self.assertEqual((h["drops"], h["missing_breaks"], h["missing"]), (0, 1, 1))
        self.assertLess(h["longest"], 100)
        none_pinky = [(t, None if t == 55 else v, k) for t, v, k in self.grid([.95] * 11)]
        self.assertEqual(R.hold(R.combine(ring, none_pinky), 0, 121), h)   # absent and explicit None alike
        both_absent = [x for x in ring if x[0] != 55]
        # 02L1 (REVIEW_OPUS_5_5_02L 2 priority 2): still never counted as held (not True), but a missing update that
        # could complete the 100 ms makes it 'cannot be ruled out' (None) instead of a firm False
        self.assertIsNone(R.hold(R.combine(both_absent, both_absent), 0, 121)["stable"])

    def test_two_missing_updates_never_bridged(self):
        """02H bridged gaps up to 34 ms; 22-33 ms of missing updates must not count as held."""
        self.assertTrue(R.hold(self.grid([.95] * 12), 0, 132)["stable"])     # 0..121 ms unbroken
        for gap in ((55,), (55, 66), (44, 55, 66)):
            s = [x for x in self.grid([.95] * 12) if x[0] not in gap]
            h = R.hold(s, 0, 132)
            self.assertFalse(h["stable"], gap)
            self.assertEqual(h["missing"], len(gap))

    def test_tail_missing_is_not_held_to_the_release(self):
        s = self.grid([.95] * 20)                                        # 0..209 ms
        self.assertTrue(R.hold(s, 0, 220)["stable"])
        h = R.hold(s[:-1], 0, 220)                                       # the last update before 220 is absent
        self.assertFalse(h["stable"])
        self.assertEqual(h["missing_breaks"], 1)

    def test_release_same_counterexample(self):
        vals = [.95] * 10 + [.05] * 12                                   # open from 110 ms for 121 ms
        s = self.grid(vals)
        r = R.release(s, 100, 242)
        self.assertEqual((r["stable"], r["kept"]), (10, True))
        hole = [x for x in s if x[0] != 165]                             # one update missing inside the open stretch
        r = R.release(hole, 100, 242)
        self.assertIsNone(r["stable"])                                   # neither part is 100 ms unbroken
        self.assertEqual(r["missing"], 1)
        late = self.grid(vals + [.05] * 4)
        late = [x for x in late if x[0] != 253]                          # missing after the stable opening
        r = R.release(late, 100, 286)
        self.assertEqual((r["stable"], r["kept"]), (10, None))           # unobservable, not 'kept'

    def test_grip_off_and_kept(self):
        s = self.grid([.95] * 10 + [.5] * 3 + [.05] * 12 + [.3] + [.05] * 3)
        r = R.release(s, 99, 319)
        self.assertEqual(r["grip_off"], 11)                              # first < 0.85 from the release start
        self.assertEqual(r["stable"], 44)
        self.assertEqual((r["kept"], r["rerise"]), (False, 1))

    def test_serial_as_update_number(self):
        """Logs: the driver serial numbers the updates; a serial jump is unobservable, not a drop."""
        s = [(t, .95, k) for t, k in ((0, 100), (11, 101), (22, 102), (40, 104), (51, 105), (62, 106),
                                      (73, 107), (84, 108), (95, 109), (106, 110), (117, 111))]
        h = R.hold(s, 0, 128)
        self.assertFalse(h["stable"])
        self.assertEqual((h["drops"], h["missing_breaks"]), (0, 1))


class Percentile(unittest.TestCase):
    def test_rule(self):
        self.assertEqual(R.pctl([1, 2, 3, 4], .95), 4)
        self.assertEqual(R.pctl(list(range(1, 101)), .95), 95)
        self.assertIsNone(R.pctl([], .95))


if __name__ == "__main__":
    unittest.main()
