"""PINKY_WIP 02H tests: calibration fixes of REVIEW_OPUS_5_5_02G 3 priority 2 (10 s window by sample time, file
loop and time reversal, endpoint samples, per-end sigma, signed release, re-decomposition failure, no input)."""
import json
import tempfile
import unittest
from pathlib import Path
from statistics import median
from unittest import mock

import assist_calib as C
import assist_core as K
import assist_eval as E
import assist_scenarios as S

STD = "標準: 両手 4 指とも届かない（55%）"
ALL = [(h, f) for h in K.HANDS for f in K.FINGERS]


def calibrate(fs, kw=None, step=33, hands=K.HANDS):
    clock = C.Clock(0)
    st = C.SyntheticStream(fs, **(kw or {}))
    cal = C.Calibrator(hands, C.syn_axis_data(), clock).start()
    while cal.state != "done":
        clock.advance(step)
        cal.feed(st.frames_until(clock.now()))
        cal.tick()
    return cal


class Window(unittest.TestCase):
    def test_draw_interval_does_not_change_the_samples(self):
        fs, kw = S.CALIBRATION[STD](C.PREP_MS)
        ref = None
        for step in (7, 33, 100, 250, 1000, 4000):
            cal = calibrate(fs, kw, step)
            got = {k: (tuple(b["t"]), tuple(b["s"])) for k, b in cal.data.items()}
            prof = {k: (v["profile"]["C"], v["profile"]["sigma"]) for k, v in cal.results.items() if v["ok"]}
            self.assertEqual(len(prof), 4, step)
            if ref is None:
                ref = (got, prof, cal.used)
            self.assertEqual((got, prof, cal.used), ref, f"draw interval {step} ms")
        t0, t1 = ref[2]
        self.assertGreaterEqual(t0, C.PREP_MS)
        self.assertLess(t1, C.PREP_MS + C.MEASURE_MS)

    def test_batch_before_the_window_is_not_used(self):
        """02G took a whole late batch once the clock passed the start; now each sample's own time decides."""
        fs, kw = S.CALIBRATION[STD](C.PREP_MS)
        clock = C.Clock(0)
        st = C.SyntheticStream(fs, **kw)
        cal = C.Calibrator(K.HANDS, C.syn_axis_data(), clock).start()
        clock.advance(3000)
        frames = st.frames_until(clock.now())
        cal.feed(frames)
        early = sum(1 for f in frames if f.t < C.PREP_MS)
        self.assertGreater(early, 0)
        self.assertEqual(cal.outside, early)
        self.assertTrue(all(t >= C.PREP_MS for b in cal.data.values() for t in b["t"]))
        clock.advance(10000)                              # one late batch past the end
        cal.feed(st.frames_until(clock.now()))
        cal.tick()
        self.assertTrue(all(t < C.PREP_MS + C.MEASURE_MS for b in cal.data.values() for t in b["t"]))

    def test_source_clock(self):
        t = [5.]
        self.assertEqual(C.SourceClock(lambda: t[0]).now(), 5.)


class Files(unittest.TestCase):
    def write(self, rows, name="record_right_3_1.jsonl"):
        p = Path(tempfile.mkdtemp()) / name
        with open(p, "w", encoding="utf8") as f:
            f.write(json.dumps({"op": "record", "hand": "right", "mask": 1, "parent": C.PARENT}) + "\n")
            for r in rows:
                f.write(json.dumps(r) + "\n")
            f.write(json.dumps({"end": "complete", "rows": len(rows)}) + "\n")
        return p

    def rows(self, until=12000, shift=None):
        fs, kw = S.CALIBRATION[STD](0)
        st = C.SyntheticStream(fs, hands=("right",), **kw)
        out = []
        for i, f in enumerate(st.frames_until(until)):
            t = f.t
            if shift and t >= shift[0]:
                t -= shift[1]                           # the clock jumps back once in file order
            out.append({"t": t, "stage": 0, "driver1": {"ms": t, "serial": i, "raw": f.raw, "sent": f.sent,
                                                         "why": 0, "applied": 0}})
        return out

    def axis(self):
        return {("roy-log", h, f, r): v for (d, h, f, r), v in C.syn_axis_data().items()}

    def test_loop_boundary_is_never_crossed(self):
        fsrc = C.FileStream(self.write(self.rows(until=7000)), loop=True)
        self.assertLess(fsrc.length(), C.PREP_MS + C.MEASURE_MS)
        self.assertAlmostEqual(fsrc.remaining(1000.), fsrc.frames[-1].t - 1000.)
        clock = C.Clock(0)
        cal = C.Calibrator(("right",), self.axis(), clock).start()
        while cal.state != "done":
            clock.advance(33)
            cal.feed(fsrc.frames_until(clock.now()))
            cal.tick()
        self.assertTrue(all(v["why"] == ["loop"] for v in cal.results.values()), cal.results)
        self.assertIn("繰り返し境界", C.summary(cal.results, ("right",)))

    def test_reversal_found_before_sorting(self):
        fsrc = C.FileStream(self.write(self.rows(shift=(6000., 1000.))))
        self.assertEqual(fsrc.counts["reversed"], 1)
        self.assertEqual({f.piece for f in fsrc.frames}, {0, 1})
        self.assertEqual(fsrc.frames, sorted(fsrc.frames, key=lambda f: (f.t, f.rng)))
        clock = C.Clock(0)
        cal = C.Calibrator(("right",), self.axis(), clock).start()
        while cal.state != "done":
            clock.advance(33)
            cal.feed(fsrc.frames_until(clock.now()))
            cal.tick()
        b = cal.data[("right", "pinky", "1")]
        before = {s for t, s in zip(b["t"], b["seg_of"]) if t < 5000}
        after = {s for t, s in zip(b["t"], b["seg_of"]) if t > 6000}
        self.assertFalse(before & after)                  # no round trip can span the reversal
        straight = C.FileStream(self.write(self.rows()))
        self.assertEqual(straight.counts["reversed"], 0)


class Endpoints(unittest.TestCase):
    def test_shallow_trip_is_not_an_endpoint_sample(self):
        fs, kw = S.CALIBRATION["浅い 1 往復を含む"](C.PREP_MS)
        cal = calibrate(fs, kw)
        merged_with_gap = 0
        for key, b in cal.data.items():
            visits, cyc, info = C.detect(b["t"], b["s"], b["seg_of"])
            lo = info["p10"] + C.ZONE * info["range"]
            hi = info["p90"] - C.ZONE * info["range"]
            for v in visits:
                for i in C.idx(v):
                    self.assertTrue(b["s"][i] <= lo if v[0] == "L" else b["s"][i] >= hi)
                if len(C.idx(v)) < v[2] - v[1] + 1:
                    merged_with_gap += 1
            self.assertTrue(cal.results[key]["ok"])
            q = cal.results[key]["profile"]["quality"]
            opens = [c[0] for c in cyc] + [cyc[-1][2]]
            self.assertEqual(q["samples_open"], sum(len(C.idx(v)) for v in opens))
        self.assertGreaterEqual(merged_with_gap, 4)        # the shallow trip sits inside a merged open visit

    def test_sigma_is_the_larger_end(self):
        """Open end long and quiet, closed end short and shaking: the pooled MAD of 02G hid the shaking end."""
        tr = C.cycles(period=2500, start=C.PREP_MS + 200, shape=(.55, .1, .2, .1))
        fs = {(h, f): C.FingerSim(track=tr, deficit="linear", jitter=.012) for h, f in ALL}
        cal = calibrate(fs)
        for key, v in cal.results.items():
            self.assertTrue(v["ok"], (key, v["why"]))
            b = cal.data[key]
            for j, q in v["profile"]["quality"]["joints"].items():
                self.assertEqual(q["sigma"], max(q["sigma_open"], q["sigma_closed"]))
                self.assertGreater(q["sigma_closed"], 2 * q["sigma_open"])
            # the 02G pooled value from the same endpoint samples is smaller
            visits, cyc, _ = C.detect(b["t"], b["s"], b["seg_of"])
            opens = [c[0] for c in cyc] + [cyc[-1][2]]
            o = v["profile"]["o"]
            j = K.FINGER[key[1]]["joints"][1]
            th = lambda i: K.split(o[j], v["profile"]["u"][j], b["q"][i][j])[0]
            res = [th(i) - median(th(k) for k in C.idx(w)) for w in opens + [c[1] for c in cyc] for i in C.idx(w)]
            pooled = max(.25, 1.4826 * median(abs(x) for x in res))
            self.assertLess(pooled, v["profile"]["sigma"][j])

    def test_release_judged_on_both_signs(self):
        base = C.cycles(period=2500, start=C.PREP_MS + 200, phase=-350)   # last open rest: the final 400 ms

        def tr(t):                                         # the last open end opens 30 % further (extension)
            return base(t) - .3 * (t >= C.PREP_MS + 9500)
        fs = {(h, f): C.FingerSim(track=tr, deficit="none") for h, f in ALL}
        cal = calibrate(fs)
        for v in cal.results.values():
            self.assertIn("release", v["why"])
            self.assertLess(v["release"], -C.MAX_REL)       # recorded with its sign

    def test_redecompose_failure_keeps_the_other_fingers(self):
        fs, kw = S.CALIBRATION[STD](C.PREP_MS)
        ax = C.syn_axis_data()
        u_bad = tuple(ax[(C.SYN_DEVICE, "left", "pinky", "1")]["joints"]["23"]["u"])
        o_axis = tuple(ax[(C.SYN_DEVICE, "left", "pinky", "1")]["joints"]["23"]["o"])
        real = K.split

        def split(o, u, q):                                # fails only after the open pose was re-measured
            if tuple(u) == u_bad and tuple(o) != o_axis:
                return None
            return real(o, u, q)
        with mock.patch.object(C.K, "split", split):
            cal = calibrate(fs, kw)
        st = {k[:2]: (v["ok"], v["why"]) for k, v in cal.results.items()}
        self.assertEqual(st[("left", "pinky")], (False, ["redecompose"]))
        self.assertTrue(all(st[k][0] for k in ALL if k != ("left", "pinky")))


class NoInput(unittest.TestCase):
    def test_both_hands_selected_one_hand_present(self):
        fs, kw = S.CALIBRATION[STD](C.PREP_MS)
        cal = calibrate(fs, dict(kw, hands=("right",)))
        for f in K.FINGERS:
            r = cal.results[("left", f, "1")]
            self.assertEqual((r["ok"], r["why"], r["cycles"]), (False, ["no_frames"], 0))
            self.assertTrue(cal.results[("right", f, "1")]["ok"])
        self.assertEqual(C.summary(cal.results, K.HANDS),
                         "右薬指・右小指を保存しました。左薬指は未受信のため未校正のままです。左小指は未受信のため未校正のままです。")

    def test_nothing_at_all(self):
        clock = C.Clock(0)
        cal = C.Calibrator(K.HANDS, C.syn_axis_data(), clock).start()
        clock.advance(C.PREP_MS + C.MEASURE_MS)
        cal.feed([])
        self.assertTrue(cal.tick())
        self.assertIsNone(cal.used)
        self.assertTrue(all(v["cycles"] == 0 and v["why"] == ["no_frames"] for v in cal.results.values()))
        self.assertTrue(C.summary(cal.results, K.HANDS).startswith("保存した指はありません（書き込みなし）。"))

    def test_disconnected_hand_without_frames(self):
        clock = C.Clock(0)
        cal = C.Calibrator(("left",), C.syn_axis_data(), clock).start()
        clock.advance(C.PREP_MS + 100)
        cal.disconnect("left")
        clock.advance(C.MEASURE_MS)
        cal.tick()
        self.assertEqual(cal.results[("left", "ring", "1")]["why"], ["disconnect"])

    def test_partial_range_message(self):
        ok = {"ok": True, "why": []}
        bad = {"ok": False, "why": ["few_cycles"], "cycles": 1}
        res = {("right", "pinky", "0"): bad, ("right", "pinky", "1"): ok,
               ("right", "ring", "0"): ok, ("right", "ring", "1"): ok}
        self.assertEqual(C.summary(res, ("right",), before={("right", "pinky", "0")}),
                         "右薬指・右小指（R1）を保存しました。右小指 R0は開閉不足（往復が足りない）のため前回の値を維持しました。")


if __name__ == "__main__":
    unittest.main()
