"""PINKY_WIP 02H tests: the grip comparison pipeline on two cases with the 02G seed (synthetic, ~15 s)."""
import math
import unittest

import assist_core as K
import assist_grip as G


class Pipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.both = G.run_case("両指不足", G.SEED_FIRST)
        cls.shift = G.run_case("開き基準のずれ（+6°）", G.SEED_FIRST)

    def test_every_candidate_sees_the_same_frames(self):
        n = {sum(r["status"].values()) for k, r in self.both["rows"].items() if not k.endswith("both")}
        self.assertEqual(len(n), 1)
        self.assertTrue(all(v["ok"] for v in self.both["calibration"].values()))
        lo, hi = self.both["used"]
        self.assertTrue(1500 <= lo and hi < 11500)

    def test_55_percent_uncorrected_never_stable_l90_always(self):
        runs = [self.both]
        for h in K.HANDS:
            for f in K.FINGERS:
                self.assertEqual(G.agg(runs, "A", "無補正", h, f)["stable"], 0)
                for form in ("A", "B", "C"):
                    a = G.agg(runs, form, "D25 L90", h, f)
                    self.assertEqual((a["stable"], a["trials"], a["notrel"]), (4, 4, 0), (form, h, f))
            self.assertEqual(G.agg_both(runs, "B", "D25 L90", h)["stable"], 4)

    def test_open_drift_a_holds_b_releases(self):
        runs = [self.shift]
        for h in K.HANDS:
            for f in K.FINGERS:
                a, b, raw = (G.agg(runs, "A", "D25 L90", h, f), G.agg(runs, "B", "D25 L90", h, f),
                             G.agg(runs, "A", "無補正", h, f))
                self.assertEqual(raw["notrel"], 0)
                self.assertEqual(a["notrel"], 4)
                self.assertEqual(a["extra"], [math.inf] * 4)
                self.assertEqual(b["notrel"], 0)
                self.assertLessEqual(max(b["extra"]), G.UPDATE_MS)

    def test_verdict_shape(self):
        lines = []
        res = G.verdict({"runs": [self.both, self.shift]}, out=lines.append)
        self.assertEqual(res[("A", "D25 L90")]["REL"][:1], ["開き基準のずれ（+6°） left ring 4>0"])
        self.assertEqual(res[("B", "D25 L90")]["REL"], [])
        self.assertTrue(any("DLY" in x for x in lines))


if __name__ == "__main__":
    unittest.main()
