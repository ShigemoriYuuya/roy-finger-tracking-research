"""PINKY_WIP 02G tests: the prototype screen driven with a test clock (real Tk widgets, temporary prototype file)."""
import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

import assist_calib as C
import assist_core as K
import assist_gui as G
import assist_store as ST

STD = "合成: 標準: 両手 4 指とも届かない（55%）"


class GuiTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / ST.FILE_NAME
        try:
            self.root = tk.Tk()
        except tk.TclError as e:                 # no display
            self.skipTest(str(e))
        self.root.withdraw()
        self.clock = C.Clock(0)
        self.app = self.make()

    def make(self):
        return G.App(self.root, ST.Store(self.path), clock=self.clock, runs=None, tick_ms=0)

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

    def test_banner_and_sources(self):
        self.assertIn("オフライン試作・実機への出力なし", G.BANNER)
        self.assertEqual(self.app.src_var.get(), STD)
        self.assertTrue(all(n.startswith("合成: ") for n in self.app.sources))     # runs=None: no files

    def test_calibration_from_screen(self):
        self.step(800)
        # before calibration: provisional scale, never "not received" as 0 %
        for (hand, finger), (c, lbl) in self.app.gauges.items():
            self.assertIn(finger == "ring" and "薬指" or "小指", self.text(lbl))
        self.app.start_cal()
        self.assertEqual(str(self.app.cancel_btn.cget("state")), "normal")
        self.step(C.PREP_MS + 5000)
        self.assertIn("経過 5.", self.text(self.app.prog_lbl))
        self.assertTrue(all("往復" in self.text(l) for _, l in self.app.gauges.values()))
        self.step(5200)
        self.assertEqual(self.app.cal.state, "done")
        self.assertEqual(self.text(self.app.result_lbl), "左薬指・左小指・右薬指・右小指を保存しました。")
        d = json.loads(self.path.read_text(encoding="utf8"))
        self.assertEqual(len(d["profiles"]), 4)
        self.assertIn("校正済み", self.text(self.app.rows["pinky"]["status"]))
        cv = self.app.bars["pinky"][0]
        texts = [cv.itemcget(i, "text") for i in cv.find_all() if cv.type(i) == "text"]
        self.assertIn("補正前", texts)
        self.assertIn("補正後", texts)
        self.assertIn("→", self.text(self.app.bars["ring"][1]))

    def test_cancel(self):
        self.step(500)
        self.app.start_cal()
        self.step(3000)
        self.app.cancel_cal()
        self.assertIn("中止", self.text(self.app.result_lbl))
        self.step(10000)
        self.assertFalse(self.path.exists())

    def test_disconnect_during_calibration(self):
        self.step(500)
        self.app.start_cal()
        self.step(C.PREP_MS + 3000)
        self.app.toggle_pause()
        self.step(1000)
        self.app.toggle_pause()
        self.step(7000)
        self.assertIn("切断", self.text(self.app.detail_lbl))
        self.assertIn("保存した指はありません（書き込みなし）", self.text(self.app.result_lbl))

    def test_failure_message_one_finger(self):
        self.app.connect("合成: 動かない指: 右薬指")
        self.step(500)
        self.app.start_cal()
        self.step(C.PREP_MS + 10200)
        self.assertEqual(self.text(self.app.result_lbl),
                         "左薬指・左小指・右小指を保存しました。右薬指は開閉不足（動きが小さい）のため未校正のままです。")

    def set_row(self, hand, finger, **v):
        self.app.hand_var.set(hand)
        self.app.load_controls()
        vars_ = self.app.vars[finger]
        for k, x in v.items():
            vars_[k].set(x)
        self.app.commit(finger)

    def test_per_hand_finger_settings_saved(self):
        self.set_row("left", "ring", D=25, L=50)
        self.set_row("left", "pinky", D=50, L=75)
        self.set_row("right", "ring", en=False)
        self.set_row("right", "pinky", D=50, L=50)
        self.root.destroy()
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = self.make()                                   # restart
        c = self.app.store.state["controls"]
        self.assertEqual((c["left"]["ring"]["deadZone"], c["left"]["ring"]["level"]), (25, 50))
        self.assertEqual((c["left"]["pinky"]["deadZone"], c["left"]["pinky"]["level"]), (50, 75))
        self.assertFalse(c["right"]["ring"]["enabled"])
        self.assertEqual((c["right"]["pinky"]["deadZone"], c["right"]["pinky"]["level"]), (50, 50))
        self.app.hand_var.set("left")
        self.app.load_controls()
        self.assertEqual(self.app.vars["pinky"]["L"].get(), 75)
        self.assertIn("小指の幅   開き側 2.0%   握り側 8.0%", self.text(self.app.rows["pinky"]["desc"]))
        self.assertIn("補正レベル 75: 最大の補正量", self.text(self.app.rows["pinky"]["desc"]))   # 02I wording

    def test_preview_does_not_save_until_release(self):
        self.set_row("left", "pinky", L=60)
        rev = json.loads(self.path.read_text(encoding="utf8"))["revision"]
        self.app.vars["pinky"]["L"].set(65)
        self.app.preview("pinky")
        self.assertEqual(json.loads(self.path.read_text(encoding="utf8"))["revision"], rev)
        self.assertIn("操作中", self.text(self.app.save_lbl))
        self.app.commit("pinky")
        self.assertEqual(json.loads(self.path.read_text(encoding="utf8"))["controls"]["left"]["pinky"]["level"], 65)

    def test_bad_key_entry_rejected(self):
        self.set_row("left", "ring", L=40)
        spin = self.app.rows["ring"]["Lspin"]
        for bad in ("", "abc", "150", "-3", "2.5"):
            spin.delete(0, "end")
            spin.insert(0, bad)
            self.app.commit_text("ring", "L")
            self.assertIn("0～100", self.text(self.app.save_lbl), bad)
            self.assertEqual(self.app.vars["ring"]["L"].get(), 40)
            self.assertEqual(spin.get(), "40")
            self.assertEqual(json.loads(self.path.read_text(encoding="utf8"))["controls"]["left"]["ring"]["level"], 40)
        spin.delete(0, "end")
        spin.insert(0, "85")
        self.app.commit_text("ring", "L")
        self.assertEqual(self.app.vars["ring"]["L"].get(), 85)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf8"))["controls"]["left"]["ring"]["level"], 85)

    def test_open_override_row(self):
        self.app.toggle_ov("pinky")
        self.set_row("left", "pinky", ovon=True, ov=20, D=50)
        self.assertEqual(self.app.store.control("left", "pinky")["openOverride"], 20)
        self.assertIn("開き側 0.8%", self.text(self.app.rows["pinky"]["desc"]))
        self.set_row("left", "pinky", ovon=False)
        self.assertIsNone(self.app.store.control("left", "pinky")["openOverride"])

    def test_recalibrate_and_revert(self):
        for _ in range(2):
            self.step(300)
            self.app.start_cal()
            self.step(C.PREP_MS + 10200)
        self.app.hand_var.set("right")
        self.app.load_controls()
        self.assertEqual(str(self.app.rows["ring"]["revert"].cget("state")), "normal")
        self.app.revert("ring")
        self.assertIn("前回の校正に戻しました", self.text(self.app.result_lbl))

    def test_master_off_is_passthrough(self):
        self.step(300)
        self.app.start_cal()
        self.step(C.PREP_MS + 10200)
        self.app.master_var.set(False)
        self.app.on_master()
        self.step(200)
        self.assertIn("全体 OFF", self.text(self.app.bars["ring"][1]))
        self.assertFalse(json.loads(self.path.read_text(encoding="utf8"))["enabled"])

    def test_close_flushes(self):
        self.app.vars["ring"]["D"].set(70)
        self.app.preview("ring")
        self.app.close()
        self.root = None
        self.assertEqual(json.loads(self.path.read_text(encoding="utf8"))["controls"]["left"]["ring"]["deadZone"], 70)


if __name__ == "__main__":
    unittest.main()
