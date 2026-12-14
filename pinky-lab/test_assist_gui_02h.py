"""PINKY_WIP 02H tests: screen fixes of REVIEW_OPUS_5_5_02G 3 (test clock, real Tk widgets, temporary files)."""
import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

import assist_calib as C
import assist_core as K
import assist_gui as G
import assist_scenarios as S
import assist_store as ST

STD = "標準: 両手 4 指とも届かない（55%）"


def write_log(folder, until, name="record_right_3_1"):
    fs, kw = S.CALIBRATION[STD](0)
    st = C.SyntheticStream(fs, hands=("right",), **kw)
    p = Path(folder) / f"{name}.jsonl"
    with open(p, "w", encoding="utf8") as f:
        f.write(json.dumps({"op": "record", "hand": "right", "mask": 1, "parent": C.PARENT}) + "\n")
        n = 0
        for i, fr in enumerate(st.frames_until(until)):
            f.write(json.dumps({"t": fr.t, "stage": 0, "driver1": {"ms": fr.t, "serial": i, "raw": fr.raw,
                                                                     "sent": fr.sent, "why": 0, "applied": 0}}) + "\n")
            n += 1
        f.write(json.dumps({"end": "complete", "rows": n}) + "\n")
    return p


class Gui02H(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / ST.FILE_NAME
        self.runs = self.dir / "runs"
        self.runs.mkdir()
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(str(e))
        self.root.withdraw()
        self.clock = C.Clock(0)
        self.app = self.make()

    def make(self, runs=None):
        app = G.App(self.root, ST.Store(self.path), clock=self.clock, runs=runs, tick_ms=0)
        # the log replay uses the synthetic axes (test only: the file holds synthetic frames)
        app.axis.update({(C.LOG_DEVICE, h, f, r): dict(v, status="exploration")
                         for (d, h, f, r), v in C.syn_axis_data().items()})
        return app

    def tearDown(self):
        if getattr(self, "root", None):
            try:
                self.root.destroy()
            except tk.TclError:
                pass

    def step(self, ms, every=33):
        for _ in range(int(ms / every)):
            self.clock.advance(every)
            self.app.tick(schedule=False)

    def text(self, w):
        return w.cget("text")

    def file_app(self, until):
        write_log(self.runs, until)
        self.root.destroy()
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = self.make(self.runs)
        self.app.connect("ファイル: record_right_3_1")

    def test_one_hand_log_with_both_hands_selected(self):
        self.file_app(15000)
        self.assertEqual(self.app.cal_hands.get(), "both")
        self.step(300)
        self.app.start_cal()
        self.step(C.PREP_MS + C.MEASURE_MS + 300)
        self.assertEqual(self.app.cal.state, "done")
        res = self.text(self.app.result_lbl)
        self.assertTrue(res.startswith("右薬指・右小指を保存しました。"), res)
        self.assertIn("左薬指は未受信のため未校正のままです", res)
        det = self.text(self.app.detail_lbl)
        self.assertIn("左小指 R1: 未受信（往復 0）", det)
        self.assertIn("採用した測定サンプル", det)
        self.assertIn("ファイルの時刻", det)
        self.assertIn("軸 探索用", det)

    def test_replay_remaining_time(self):
        self.file_app(12000)
        self.step(500)
        self.app.start_cal()
        self.assertIsNone(self.app.cal)
        self.assertIn("ファイルの残りが", self.text(self.app.result_lbl))
        self.assertIn("繰り返しの境界をまたいで校正しません", self.text(self.app.result_lbl))
        self.assertFalse(self.path.exists())

    def test_replay_too_short(self):
        self.file_app(7000)
        self.step(100)
        self.app.start_cal()
        self.assertIsNone(self.app.cal)
        self.assertIn("このファイルは", self.text(self.app.result_lbl))

    def test_disconnect_returns_to_not_received(self):
        self.step(700)
        self.app.start_cal()
        self.step(C.PREP_MS + C.MEASURE_MS + 300)
        cv, lbl = self.app.bars["pinky"]
        texts = lambda: [cv.itemcget(i, "text") for i in cv.find_all() if cv.type(i) == "text"]
        self.assertIn("補正後", texts())
        self.app.toggle_pause()
        self.step(G.LOST_MS + 200)
        self.assertEqual(texts(), ["未受信"])
        self.assertEqual(self.text(lbl), "")
        for (hand, finger), (c, l) in self.app.gauges.items():
            self.assertIn("未受信", [c.itemcget(i, "text") for i in c.find_all() if c.type(i) == "text"])
        self.app.toggle_pause()
        self.step(300)
        self.assertIn("補正後", texts())

    def test_all_failed_no_write_and_no_saved_message(self):
        self.app.connect("合成: 片手失敗: 左手が動かない")
        self.app.cal_hands.set("left")
        self.step(300)
        self.app.start_cal()
        self.step(C.PREP_MS + C.MEASURE_MS + 300)
        res = self.text(self.app.result_lbl)
        self.assertTrue(res.startswith("保存した指はありません（書き込みなし）。"), res)
        self.assertIn("未校正のままです", res)
        self.assertNotIn("前回の値を維持", res)
        self.assertFalse(self.path.exists())
        self.assertNotIn("自動保存しました", self.text(self.app.save_lbl))
        self.assertIn("書き込みなし", self.text(self.app.save_lbl))

    def test_failure_after_success_keeps_previous_and_revision(self):
        self.step(300)
        self.app.start_cal()
        self.step(C.PREP_MS + C.MEASURE_MS + 300)
        rev = json.loads(self.path.read_text(encoding="utf8"))["revision"]
        self.app.connect("合成: 片手失敗: 左手が動かない")
        self.app.cal_hands.set("left")
        self.step(300)
        self.app.start_cal()
        self.step(C.PREP_MS + C.MEASURE_MS + 300)
        self.assertIn("前回の値を維持しました", self.text(self.app.result_lbl))
        self.assertEqual(json.loads(self.path.read_text(encoding="utf8"))["revision"], rev)

    def test_synthetic_axis_shown_as_synthetic(self):
        self.step(300)
        self.app.start_cal()
        self.step(C.PREP_MS + C.MEASURE_MS + 300)
        self.assertIn("軸 合成用", self.text(self.app.detail_lbl))
        self.assertNotIn("検証済み", self.text(self.app.detail_lbl))
        self.assertIn("軸 合成用", self.text(self.app.rows["ring"]["status"]))
        self.assertIn("入力の時刻、接続時 0 秒", self.text(self.app.detail_lbl))

    def test_partial_revert_is_named(self):
        for _ in range(2):
            self.step(300)
            self.app.start_cal()
            self.step(C.PREP_MS + C.MEASURE_MS + 300)
        st = self.app.store
        k1 = ST.profile_key(C.SYN_DEVICE, "left", "ring", "1")
        r0 = {k: v for k, v in st.state["profiles"][k1].items() if k != "previous"}
        r0["range"] = "0"
        st.state["profiles"][ST.profile_key(C.SYN_DEVICE, "left", "ring", "0")] = r0   # R0 without a previous
        st.pending = True
        self.assertTrue(st.commit()[0])
        self.app.hand_var.set("left")
        self.app.load_controls()
        self.app.revert("ring")
        t = self.text(self.app.result_lbl)
        self.assertIn("R1 は前回の校正に戻しました", t)
        self.assertIn("R0 は戻せません", t)
        self.assertEqual(str(self.app.result_lbl.cget("foreground")), "#a33")

    def test_same_samples_whatever_the_draw_interval(self):
        used = []
        for every in (33, 220):
            self.root.destroy()
            self.root = tk.Tk()
            self.root.withdraw()
            self.clock = C.Clock(0)
            self.app = self.make()
            self.step(660, every)
            self.app.start_cal()
            self.step(C.PREP_MS + C.MEASURE_MS + 660, every)
            self.assertEqual(self.app.cal.state, "done")
            used.append((self.app.cal.used, {k: tuple(b["t"]) for k, b in self.app.cal.data.items()}))
        self.assertEqual(used[0], used[1])
        self.assertTrue(660 + C.PREP_MS <= used[0][0][0] < 660 + C.PREP_MS + 11)    # first sample on the 11 ms grid
        self.assertLess(used[0][0][1], 660 + C.PREP_MS + C.MEASURE_MS)


if __name__ == "__main__":
    unittest.main()
