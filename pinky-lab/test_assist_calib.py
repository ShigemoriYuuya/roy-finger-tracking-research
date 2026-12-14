"""PINKY_WIP 02G tests: the 10 s calibration of both hands' ring and pinky (CALIBRATION.md 3, REVIEW 3.2-2)."""
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path

import assist_calib as C
import assist_core as K
import assist_eval as E
import assist_scenarios as S

ALL = [(h, f) for h in K.HANDS for f in K.FINGERS]


def run(name, **kw):
    fs, skw = S.CALIBRATION[name](C.PREP_MS)
    return E.run_cal(fs, skw, **kw)


def status(cal):
    return {(h, f): (v["ok"], tuple(v["why"])) for (h, f, r), v in cal.results.items()}


class Cases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = {name: run(name) for name in S.CALIBRATION}

    def ok(self, name):
        return {k for k, v in status(self.res[name]).items() if v[0]}

    def why(self, name, key):
        return status(self.res[name])[key][1]

    def test_standard_all_four_saved(self):
        self.assertEqual(self.ok("標準: 両手 4 指とも届かない（55%）"), set(ALL))
        cal = self.res["標準: 両手 4 指とも届かない（55%）"]
        for (h, f, r), v in cal.results.items():
            for j in K.FINGER[f]["joints"]:      # C close to 55 % of the known target, sigma at the floor
                self.assertAlmostEqual(v["profile"]["C"][j], .55 * C.SYN[h][f]["T"][j], delta=.6)
                self.assertGreaterEqual(v["profile"]["sigma"][j], .25)
            self.assertGreaterEqual(v["cycles"], 3)
            self.assertGreaterEqual(min(v["samples_open"], v["samples_closed"]), 30)

    def test_one_hand_fails_other_saved(self):
        self.assertEqual(self.ok("片手失敗: 左手が動かない"), {("right", "ring"), ("right", "pinky")})
        self.assertEqual(self.why("片手失敗: 左手が動かない", ("left", "ring")), ("no_signal",))

    def test_started_closed_not_counted(self):
        self.assertEqual(self.ok("開始時から握っている"), set())
        for k in ALL:
            self.assertEqual(self.why("開始時から握っている", k), ("few_cycles",))

    def test_timing_offsets(self):
        self.assertEqual(self.ok("指ごとにタイミングがずれる"), set(ALL))

    def test_one_shallow_trip(self):
        cal = self.res["浅い 1 往復を含む"]
        self.assertEqual(self.ok("浅い 1 往復を含む"), set(ALL))
        for v in cal.results.values():
            self.assertEqual(v["profile"]["quality"]["partial"], 1)       # seen, not counted
            self.assertLess(v["profile"]["quality"]["repro"], .05)

    def test_noise(self):
        for k in ALL:
            self.assertIn("snr", self.why("ノイズが大きい", k))

    def test_gaps(self):
        self.assertEqual(self.ok("欠測あり（300 ms の途切れ 2 回）"), set())
        for k in ALL:
            self.assertEqual(self.why("欠測あり（300 ms の途切れ 2 回）", k), ("few_cycles",))

    def test_inverted(self):
        self.assertEqual(self.why("上下反転: 左小指", ("left", "pinky")), ("inverted",))
        self.assertEqual(self.ok("上下反転: 左小指"), set(ALL) - {("left", "pinky")})

    def test_still_finger(self):
        self.assertEqual(self.ok("動かない指: 右薬指"), set(ALL) - {("right", "ring")})
        self.assertEqual(self.why("動かない指: 右薬指", ("right", "ring")), ("no_signal",))

    def test_only_ring_moves(self):
        self.assertEqual(self.ok("薬指だけ動く（小指は静止）"), {("left", "ring"), ("right", "ring")})

    def test_not_enough_input(self):
        self.assertEqual(self.ok("入力不足: ゆっくり 1 往復半"), set())

    def test_one_finger_short(self):
        for name in ("薬指だけ届かない", "小指だけ届かない"):
            self.assertEqual(self.ok(name), set(ALL))
        a = self.res["薬指だけ届かない"].results
        for h in K.HANDS:
            r, p = a[(h, "ring", "1")]["profile"], a[(h, "pinky", "1")]["profile"]
            self.assertAlmostEqual(r["C"]["18"], .55 * C.SYN[h]["ring"]["T"]["18"], delta=.6)
            self.assertAlmostEqual(p["C"]["23"], C.SYN[h]["pinky"]["T"]["23"], delta=.6)

    def test_message(self):
        res = self.res["動かない指: 右薬指"].results
        self.assertEqual(C.summary(res, K.HANDS),          # 02H: no earlier calibration -> stays uncalibrated
                         "左薬指・左小指・右小指を保存しました。右薬指は開閉不足（動きが小さい）のため未校正のままです。")
        self.assertEqual(C.summary(res, K.HANDS, before={("right", "ring", "1")}),
                         "左薬指・左小指・右小指を保存しました。右薬指は開閉不足（動きが小さい）のため前回の値を維持しました。")


class Mechanics(unittest.TestCase):
    def test_test_clock_controls_duration(self):
        fs, kw = S.CALIBRATION["標準: 両手 4 指とも届かない（55%）"](C.PREP_MS)
        clock = C.Clock(0)
        st = C.SyntheticStream(fs, **kw)
        cal = C.Calibrator(K.HANDS, C.syn_axis_data(), clock).start()
        clock.advance(C.PREP_MS - 1)
        cal.feed(st.frames_until(clock.now()))
        self.assertFalse(cal.tick())
        self.assertEqual(cal.state, "prep")
        self.assertEqual(cal.data, {})                     # preparation frames are not measured
        clock.advance(1)
        cal.feed(st.frames_until(clock.now()))
        clock.advance(5000)
        cal.feed(st.frames_until(clock.now()))
        self.assertFalse(cal.tick())
        self.assertAlmostEqual(cal.elapsed(), 5.0)
        live = cal.live()
        self.assertEqual(set(live), {(h, f, "1") for h, f in ALL})
        self.assertTrue(all(v["received"] for v in live.values()))
        clock.advance(5000)
        cal.feed(st.frames_until(clock.now()))
        self.assertTrue(cal.tick())
        self.assertEqual(cal.state, "done")

    def test_cancel_discards(self):
        fs, kw = S.CALIBRATION["標準: 両手 4 指とも届かない（55%）"](C.PREP_MS)
        clock = C.Clock(0)
        st = C.SyntheticStream(fs, **kw)
        cal = C.Calibrator(K.HANDS, C.syn_axis_data(), clock).start()
        clock.advance(6000)
        cal.feed(st.frames_until(clock.now()))
        cal.cancel()
        clock.advance(6000)
        cal.feed(st.frames_until(clock.now()))
        self.assertFalse(cal.tick())
        self.assertEqual((cal.state, cal.results), ("cancelled", None))

    def test_one_hand_selected(self):
        fs, kw = S.CALIBRATION["標準: 両手 4 指とも届かない（55%）"](C.PREP_MS)
        cal = E.run_cal(fs, kw, hands=("left",))
        self.assertEqual({k[0] for k in cal.results}, {"left"})

    def test_reversed_time_breaks_cycle(self):
        fs, kw = S.CALIBRATION["標準: 両手 4 指とも届かない（55%）"](C.PREP_MS)
        st = C.SyntheticStream(fs, **kw)
        frames = st.frames_until(C.PREP_MS + 10000)
        mixed = []
        for f in frames:                                   # time runs backwards 4 times during the measurement
            t = f.t
            for cut in (3000, 5500, 8000, 10500):
                if t >= cut:
                    t -= 150
            mixed.append(C.Frame(t, f.hand, f.rng, f.raw, f.sent, f.device, f.gen, f.serial))
        clock = C.Clock(0)
        cal = C.Calibrator(K.HANDS, C.syn_axis_data(), clock).start()
        i = 0
        while cal.state != "done":
            clock.advance(33)
            batch = []
            while i < len(mixed) and frames[i].t <= clock.now():
                batch.append(mixed[i])
                i += 1
            cal.feed(batch)
            cal.tick()
        self.assertTrue(all(not v["ok"] for v in cal.results.values()))

    def test_device_or_generation_change(self):
        fs, kw = S.CALIBRATION["標準: 両手 4 指とも届かない（55%）"](C.PREP_MS)
        st = C.SyntheticStream(fs, **kw)
        clock = C.Clock(0)
        cal = C.Calibrator(K.HANDS, C.syn_axis_data(), clock).start()
        while cal.state != "done":
            clock.advance(33)
            batch = st.frames_until(clock.now())
            if clock.now() > 6000:
                batch = [C.Frame(f.t, f.hand, f.rng, f.raw, f.sent, f.device, 2 if f.hand == "left" else f.gen,
                                 f.serial) for f in batch]
            cal.feed(batch)
            cal.tick()
        st_ = status(cal)
        self.assertEqual(st_[("left", "ring")], (False, ("device",)))
        self.assertTrue(st_[("right", "pinky")][0])

    def test_disconnect(self):
        fs, kw = S.CALIBRATION["標準: 両手 4 指とも届かない（55%）"](C.PREP_MS)
        clock = C.Clock(0)
        st = C.SyntheticStream(fs, **kw)
        cal = C.Calibrator(K.HANDS, C.syn_axis_data(), clock).start()
        while cal.state != "done":
            clock.advance(33)
            cal.feed(st.frames_until(clock.now()))
            if 5000 < clock.now() < 5100:
                cal.disconnect("right")
            cal.tick()
        self.assertEqual(status(cal)[("right", "ring")], (False, ("disconnect",)))
        self.assertTrue(status(cal)[("left", "ring")][0])

    def test_shared_vs_finger_invalid(self):
        fs, kw = S.CALIBRATION["標準: 両手 4 指とも届かない（55%）"](C.PREP_MS)
        clock = C.Clock(0)
        st = C.SyntheticStream(fs, **kw)
        cal = C.Calibrator(K.HANDS, C.syn_axis_data(), clock).start()
        n = 0
        while cal.state != "done":
            clock.advance(33)
            batch = []
            for f in st.frames_until(clock.now()):
                n += 1
                if n % 97 == 0 and f.hand == "right":            # pinky bone broken: only the pinky loses it
                    raw = copy.deepcopy(f.raw)
                    raw["24"] = [0, 0, 0, 0, 0, 0, 0]
                    f = C.Frame(f.t, f.hand, f.rng, raw, f.sent, f.device, f.gen, f.serial)
                if n % 89 == 0 and f.hand == "left":             # wrist broken: both fingers lose it
                    sent = copy.deepcopy(f.sent)
                    sent["1"] = [0, 0, 0, float("nan"), 0, 0, 0]
                    f = C.Frame(f.t, f.hand, f.rng, f.raw, sent, f.device, f.gen, f.serial)
                batch.append(f)
            cal.feed(batch)
            cal.tick()
        r = cal.results
        self.assertGreater(r[("right", "pinky", "1")]["excluded"]["finger input"], 0)
        self.assertEqual(r[("right", "ring", "1")]["excluded"]["finger input"], 0)
        self.assertGreater(r[("left", "ring", "1")]["excluded"]["shared input"], 0)
        self.assertEqual(r[("left", "ring", "1")]["excluded"]["shared input"],
                         r[("left", "pinky", "1")]["excluded"]["shared input"])

    def test_no_axis_is_unsupported(self):
        fs, kw = S.CALIBRATION["標準: 両手 4 指とも届かない（55%）"](C.PREP_MS)
        axis = {k: v for k, v in C.syn_axis_data().items() if k[2] != "ring"}
        cal = E.run_cal(fs, kw, axis=axis)
        st = status(cal)
        self.assertEqual(st[("left", "ring")], (False, ("no_axis",)))
        self.assertTrue(st[("left", "pinky")][0])

    def test_sent_lag_detected(self):
        fs, kw = S.CALIBRATION["標準: 両手 4 指とも届かない（55%）"](C.PREP_MS)
        cal = E.run_cal(fs, dict(kw, lag=.99))      # heavy smoothing: sent ends far from raw ends
        self.assertTrue(all("sent" in v["why"] for v in cal.results.values()))


class Files(unittest.TestCase):
    def write(self, rows, meta=None):
        d = tempfile.mkdtemp()
        p = Path(d) / "record_right_3_1.jsonl"
        with open(p, "w", encoding="utf8") as f:
            f.write(json.dumps(meta or {"op": "record", "hand": "right", "mask": 1, "parent": C.PARENT}) + "\n")
            for r in rows:
                f.write(json.dumps(r) + "\n")
            f.write(json.dumps({"end": "complete", "rows": len(rows)}) + "\n")
        return p

    def synthetic_rows(self, applied=lambda i: 0, drop_applied=lambda i: False):
        fs, kw = S.CALIBRATION["標準: 両手 4 指とも届かない（55%）"](0)
        st = C.SyntheticStream(fs, hands=("right",), **kw)
        rows = []
        for i, f in enumerate(st.frames_until(12000)):
            d = {"ms": f.t, "serial": i, "raw": f.raw, "sent": f.sent, "why": 0}
            if not drop_applied(i):
                d["applied"] = applied(i)
            rows.append({"t": f.t, "stage": 0, "driver1": d})
        return rows

    def test_file_and_synthetic_same_path(self):
        p = self.write(self.synthetic_rows())
        fsrc = C.FileStream(p)
        self.assertEqual(fsrc.counts["used"], len(fsrc.frames))
        axis = {("roy-log", h, f, r): v for (d, h, f, r), v in C.syn_axis_data().items()}
        clock = C.Clock(-C.PREP_MS)
        cal = C.Calibrator(("right",), axis, clock).start()
        while cal.state != "done":
            clock.advance(33)
            cal.feed(fsrc.frames_until(clock.now()))
            cal.tick()
        self.assertTrue(all(v["ok"] for v in cal.results.values()), C.summary(cal.results, ("right",)))
        self.assertEqual({v["gen"] for v in cal.results.values()}, {None})   # old format: generation unknown

    def test_file_rows_checked(self):
        rows = self.synthetic_rows(applied=lambda i: 1 if i % 5 == 0 else 0, drop_applied=lambda i: i % 7 == 0)
        rows.append(rows[10])                                 # duplicate serial
        fsrc = C.FileStream(self.write(rows))
        self.assertGreater(fsrc.counts["applied"], 0)
        self.assertGreater(fsrc.counts["applied_unknown"], 0)
        self.assertEqual(fsrc.counts["duplicate"], 1)
        self.assertTrue(all(f.serial % 5 and f.serial % 7 for f in fsrc.frames))

    def test_bad_file(self):
        p = self.write([], meta={"op": "record", "hand": "middle"})
        self.assertTrue(C.FileStream(p).problem)
        self.assertEqual(C.FileStream(p).frames_until(1e9), [])


if __name__ == "__main__":
    unittest.main()
