"""PINKY_WIP 02I/02J tests: the analysis of the 10 s calibration observation take (REVIEW_OPUS_5_5_02I 2), on
synthetic mock logs in a temporary folder (and, read-only, the existing record takes for the window edges).
Nothing is recorded, spoken or sent; cue_voice.ps1 is only read as text here (capture_e2e.py runs it isolated)."""
import json
import re
import tempfile
import unittest
from pathlib import Path

import assist_capture as CP
import assist_calib as C

HERE = Path(__file__).resolve().parent


class Capture(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.n = 4000000

    def take(self, cue=None, hand="left", **kw):
        self.n += 100000
        p, c = CP.mock_take(self.dir, hand=hand, start=self.n, cue=cue, **kw)
        return CP.analyze_take(p, cue_log=c), p, c

    def rewrite(self, p, fn):
        lines = p.read_text(encoding="utf8").splitlines()
        lines = fn(lines)
        p.write_text("\n".join(lines) + "\n", encoding="utf8")

    # ---- 2.1 the window on driver.ms
    def test_window_is_fixed_by_the_schedule(self):
        self.assertEqual(CP.WINDOW, (4500, 14500))
        self.assertEqual(CP.PREP_CUE_MS + C.PREP_MS, CP.START_CUE_MS)
        self.assertEqual(CP.STOP_CUE_MS, CP.WINDOW[1])
        self.assertEqual([ms for ms, _ in CP.CUES], [0, 3000, 4500, 14500, 20000, 28000])

    def test_cue_script_matches_the_schedule(self):
        text = (HERE / "cue_voice.ps1").read_text(encoding="utf-8-sig")
        block = re.search(r"\$cueC = @\((.*?)\)\r?\n    \$explainC", text, re.S).group(1)
        self.assertEqual([int(x) for x in re.findall(r"@\((\d+),", block)], [ms for ms, _ in CP.CUES])
        self.assertNotIn("'calib' {", text.split("$cues = switch")[1])     # calib has only its own branch
        self.assertIn("record_$($Hand)_3_", text)
        self.assertIn("[Environment]::TickCount", text)

    def test_normal_takes_accepted(self):
        for hand in ("left", "right"):
            res, _, _ = self.take(hand=hand)
            self.assertTrue(res["accepted"], (res["record_reasons"], res["cue_reasons"]))
            self.assertEqual(res["status"], "成立（4 組すべて）")
            self.assertEqual(sorted(res["results"]), sorted("|".join(k) for k in CP.keys(hand)))
            for k, v in res["results"].items():
                self.assertGreaterEqual(v["cycles"], 3)
                self.assertTrue(4500 <= v["first_ms"] < 4516 and 14484 <= v["last_ms"] < 14500, v)
                self.assertEqual(v["used"], v["in_window"])

    def test_same_ms_counts_once(self):
        res, p, _ = self.take()
        for r in CP.RANGES:
            c = res["ranges"][r]
            self.assertGreater(c["same_ms"], 100)          # a 15.6 ms tick: about a third of the frames
            self.assertEqual(c["window_kept"] + 0, c["window_kept"])
        _, rows, _, _ = __import__("analyze").load(p)
        frames, per, _ = CP.frames_of(rows, "left", C.SYN_DEVICE)
        for r in CP.RANGES:
            ts = [f.t for f in frames if f.rng == r]
            self.assertEqual(len(ts), len(set(ts)))       # one sample per ms, so no inflated elapsed time
            self.assertEqual(ts, sorted(ts))

    def test_existing_take_edges(self):
        """REVIEW_OPUS_5_5_02I 2.1 table, on the existing left take (read only)."""
        p = HERE / "runs" / "record_left_3_50233093.jsonl"
        if not p.is_file():
            self.skipTest("existing record take not present")
        res = CP.analyze_take(p)
        for r in CP.RANGES:
            c = res["ranges"][r]
            self.assertEqual(c["window_first"], {"ms": 4500, "serial": 428, "row_t": 4500})   # 427 (4485) is out
            self.assertEqual(c["window_last"], {"ms": 14485, "serial": 1377, "row_t": 14485})  # 1378 same ms
            self.assertEqual(c["before_first"], 1)
            self.assertFalse(any(c[k] for k in CP.ANOMALIES))
        self.assertTrue(res["record_ok"], res["record_reasons"])
        self.assertFalse(res["cue_ok"])                    # no cue log: not a calibration take
        _, rows, _, _ = __import__("analyze").load(p)
        frames, _, row_t = CP.frames_of(rows, "left", C.LOG_DEVICE)
        kept = {f.serial for f in frames if f.rng == "0" and CP.WINDOW[0] <= f.t < CP.WINDOW[1]}
        self.assertNotIn(427, kept)
        self.assertNotIn(1379, kept)                       # 14500 ms: the end is excluded
        self.assertIn(428, kept)

    def test_late_motion_keeps_the_window(self):
        late, _, _ = self.take(delay=6000)
        self.assertEqual(late["window_ms"], [4500, 14500])
        self.assertTrue(late["valid"])
        self.assertFalse(late["accepted"])
        self.assertTrue(all(v["cycles"] < 3 for v in late["results"].values()))

    # ---- 2.2 the four keys, the record and partial results
    def test_one_range_missing_from_start_to_end(self):
        for gone, kept in (("0", "1"), ("1", "0")):
            res, _, _ = self.take(missing_range=gone)
            self.assertEqual(len(res["results"]), 4)
            self.assertFalse(res["record_ok"])
            self.assertTrue(any(f"R{gone} の記録が 1 件もない" in x for x in res["record_reasons"]))
            for f in ("ring", "pinky"):
                self.assertFalse(res["results"][f"left|{f}|{gone}"]["ok"])
                self.assertTrue(res["results"][f"left|{f}|{kept}"]["ok"])
            self.assertFalse(res["accepted"])
            self.assertFalse(res["complete4"])
            self.assertEqual(sorted(res["partial"]), sorted(f"left|{f}|{kept}" for f in ("ring", "pinky")))

    def test_one_finger_invalid_is_partial(self):
        res, _, _ = self.take(bad_finger="pinky")
        self.assertTrue(res["valid"], (res["record_reasons"], res["cue_reasons"]))
        self.assertFalse(res["accepted"])
        self.assertEqual(sorted(res["partial"]), ["left|ring|0", "left|ring|1"])
        self.assertTrue(res["status"].startswith("部分成立"))
        for r in CP.RANGES:
            self.assertFalse(res["results"][f"left|pinky|{r}"]["ok"])

    def test_cut_and_short_takes_refused(self):
        res, _, _ = self.take(cut_ms=12000, end="aborted")
        self.assertFalse(res["record_ok"])
        self.assertTrue(any("complete ではない" in x for x in res["record_reasons"]))
        res, _, _ = self.take(cut_ms=15000)                  # complete, but a 15 s take
        self.assertFalse(res["record_ok"])
        self.assertTrue(any("終了時刻 15000" in x for x in res["record_reasons"]))
        res, _, _ = self.take(end=None)
        self.assertFalse(res["record_ok"])
        self.assertIn("記録が不完全", res["record_reasons"][0])

    def test_anomalies_make_the_take_not_normal(self):
        cases = {"reverse_at": (9000, "逆行"), "dup_at": (9000, "重複"), "lapse_at": (9000, "拒否・期限切れ"),
                 "applied": ((8000, 8100, 1, "1"), "applied 非ゼロ")}
        for k, (v, text) in cases.items():
            res, _, _ = self.take(**{k: v})
            self.assertFalse(res["record_ok"], k)
            self.assertTrue(any(text in x for x in res["record_reasons"]), (k, res["record_reasons"]))
            self.assertFalse(res["accepted"], k)
        res, _, _ = self.take(applied=(8000, 8100, None, "0"))
        self.assertTrue(any("applied 不明" in x for x in res["record_reasons"]))

    def test_non_finite_values_are_excluded(self):
        res, _, _ = self.take(nan=("pinky", 8000, 8300))
        self.assertTrue(res["record_ok"], res["record_reasons"])
        for r in CP.RANGES:
            self.assertGreater(res["results"][f"left|pinky|{r}"]["excluded_finger"], 10)
            self.assertEqual(res["results"][f"left|ring|{r}"]["excluded_finger"], 0)

    def test_header_checks(self):
        for field, value, text in (("op", "trial", "record 以外"), ("mask", 1, "mask 1"), ("hand", "right", "手 left"),
                                   ("parent", [0] * 31, "親表")):
            res, p, c = self.take()
            self.rewrite(p, lambda L: [json.dumps(dict(json.loads(L[0]), **{field: value}))] + L[1:])
            res = CP.analyze_take(p, cue_log=c)
            self.assertFalse(res["accepted"], field)
            self.assertTrue(any(text in x for x in res["record_reasons"]), (field, res["record_reasons"]))

    def test_mode_other_than_observe_refused(self):
        res, p, c = self.take()
        self.rewrite(p, lambda L: L[:100] + [L[100].replace('"mode":1', '"mode":4')] + L[101:])
        res = CP.analyze_take(p, cue_log=c)
        self.assertTrue(any("Observe 以外" in x for x in res["record_reasons"]))

    # ---- 2.3 the cue log
    def cue_reasons(self, **cue):
        res, _, _ = self.take(cue=cue)
        return res["cue_ok"], " / ".join(res["cue_reasons"])

    def test_cue_log_checks(self):
        self.assertEqual(self.cue_reasons(), (True, ""))
        ok, why = self.cue_reasons(late={"start": 290})
        self.assertTrue(ok, why)
        for cue, text in ((dict(late={"start": -400}), "早く 400 ms"), (dict(late={"stop": 301}), "遅く 301 ms"),
                          (dict(drop=("start",)), "4500 ms（start）が記録にない"),
                          (dict(dup=("stop",)), "14500 ms（stop）が 2 回"),
                          (dict(ready_after=100), "説明中の開始"), (dict(end_line=False), "END complete"),
                          (dict(begin_hand="right"), "合図の手（right）"),
                          (dict(extra=((15000, "PROBE SIDE STOPPED before the 20000 ms cue: x"),)), "計測側が途中で止まった"),
                          (dict(extra=((9000, "run file created (record_left_3_1.jsonl) start=1"),)), "記録ファイルが 2 回")):
            ok, why = self.cue_reasons(**cue)
            self.assertFalse(ok, cue)
            self.assertIn(text, why, cue)

    def test_cue_log_of_another_take_or_missing(self):
        _, _, cue = self.take()
        res, p, _ = self.take()
        res = CP.analyze_take(p, cue_log=cue)
        self.assertFalse(res["cue_ok"])
        self.assertTrue(any("別の記録ファイル" in r for r in res["cue_reasons"]))
        res = CP.analyze_take(p)
        self.assertFalse(res["accepted"])
        self.assertTrue(any("合図の記録（-Log）がない" in r for r in res["cue_reasons"]))
        old = self.dir / "old.log"                          # an old-format (02I) cue log
        old.write_text("2026-12-13T10:00:00.000 cue 3000 ms: start\n", encoding="utf8")
        self.assertFalse(CP.read_cue_log(old, p.name, "left")[0])

    def test_tick_wrap(self):
        self.assertEqual(CP.signed(5, (1 << 32) - 5 + (7 << 32)), 10)
        self.assertEqual(CP.signed(100, 200), -100)
        res, _, _ = self.take()
        n = (1 << 32) * 3 - 6000                            # the 32-bit tick wraps during the take
        p, c = CP.mock_take(self.dir / "wrap", start=n)
        self.assertTrue(CP.analyze_take(p, cue_log=c)["accepted"])

    def test_entry_refuses_window_options_and_stitching(self):
        _, p, cue = self.take()
        _, p2, _ = self.take()
        for argv in ([str(p), "--start", "3000"], [str(p), "--window", "5000,15000"], [str(p), str(p2)], [],
                     [str(p), "--cue-log"]):
            with self.assertRaises(SystemExit, msg=argv):
                CP.main(argv)
        self.assertEqual(CP.main([str(p), "--cue-log", str(cue)]), 0)

    def test_analysis_never_saves(self):
        src = (HERE / "assist_capture.py").read_text(encoding="utf8")
        self.assertNotIn("assist_store", src)
        self.assertNotIn("APPDATA", src)


class Repro(unittest.TestCase):
    def test_saturation_and_wrist_relative_aux(self):
        import assist_repro as RP
        q = [0., 0., 0., 1., 0., 0., 0.]
        frames = [{"17": q} for _ in range(8)] + [{"17": [0., 0., 0., .99, .1, 0., 0.]} for _ in range(2)]
        self.assertAlmostEqual(RP.saturated(frames, "17"), .8)
        f = {"1": [.1, .2, .3, 1., 0., 0., 0.], "29": [.1, .25, .3, 1., 0., 0., 0.]}
        rel = RP.aux_rel([f], "29")[0]
        self.assertAlmostEqual(rel[1], .05)
        self.assertAlmostEqual(rel[0], 0.)

    def test_study_on_the_existing_takes(self):
        import assist_repro as RP
        runs = Path(RP.__file__).resolve().parent / "runs"
        if not all((runs / f"{n}.jsonl").is_file() for t in RP.TAKES.values() for n in t):
            self.skipTest("existing record takes not present")
        lines = []
        summary = RP.study(runs, out=lines.append)
        self.assertEqual({k for k in summary if k[1] in ("ring", "pinky")},
                         {(h, f) for h in ("left", "right") for f in ("ring", "pinky")})
        for (h, what), v in summary.items():
            if what in ("ring", "pinky"):
                self.assertEqual(len(v), 6)                      # 3 joints x both directions
        self.assertTrue(any("張り付き" in x for x in lines))


if __name__ == "__main__":
    unittest.main()
