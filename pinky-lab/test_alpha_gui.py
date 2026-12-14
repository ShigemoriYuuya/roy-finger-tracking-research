"""PINKY_WIP Alpha 0.2: Tk smoke test on the real Session with a fake driver link. No IPC, settings or SteamVR."""
import tkinter as tk
import unittest

from alpha_gui import App, KEYS
from test_alpha_session import Base, RP, LR


class TestScreen(Base):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f"no display: {e}")
        self.root.withdraw()
        self.app = App(self.root, self.session, pump=False)
        self.addCleanup(self._close)

    def _close(self):
        try:
            for job in self.root.tk.splitlist(self.root.tk.call("after", "info")):
                self.root.after_cancel(job)
            self.root.destroy()
        except tk.TclError:
            pass

    def draw(self):
        self.advance()
        self.app.poll()
        self.root.update()

    def test_check_shows_driver_response_and_esc(self):
        self.draw()
        row = self.app.rows[RP]
        self.assertEqual(row.status["text"], "オフ")
        row.pick.invoke()
        self.draw()
        self.assertEqual(row.status["text"], "補正中 3.0°")
        self.assertEqual(self.app.output["text"], "1 指を補正中")
        self.root.event_generate("<Escape>")
        self.root.update()
        self.draw()
        self.assertFalse(row.selected.get())
        self.assertFalse(self.client.enabled)
        self.assertEqual(row.status["text"], "オフ")
        for word in ("暫定ゲイン", "許可中", "合格", "不合格"):
            self.assertNotIn(word, self._all_text())

    def test_sliders_and_override(self):
        self.draw()
        row = self.app.rows[LR]
        row.values["deadZone"].set(50)
        row.override.set(True)
        row.change_override()
        row.values["openOverride"].set(7)
        c = self.session.control(*LR)
        self.assertEqual((c["deadZone"], c["openOverride"]), (50, 7))
        row.override.set(False)
        row.change_override()
        self.assertIsNone(self.session.control(*LR)["openOverride"])

    def test_close_saves_and_turns_off(self):
        self.app.rows[RP].pick.invoke()
        self.draw()
        self.app.close()
        self.assertTrue(self.session.closed)
        self.assertFalse(self.client.enabled)

    def _all_text(self):
        out, stack = [], [self.root]
        while stack:
            w = stack.pop()
            stack.extend(w.winfo_children())
            try:
                out.append(str(w.cget("text")))
            except tk.TclError:
                pass
        return " ".join(out)

    def test_failed_final_save_sets_exit_code(self):
        self.app.notify = False
        self.settings.save = lambda clean: (False, "PermissionError: test")
        self.app.close()
        self.assertEqual(self.app.exit_code, 4)
        self.assertFalse(self.client.enabled)


class TestSingleScreen(unittest.TestCase):
    """Alpha 0.2A: a second screen on the same settings folder exits before reading or writing anything."""
    def test_second_screen_writes_nothing(self):
        import hashlib
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import alpha_gui
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            name = alpha_gui.APP_LOCK + "Test" + hashlib.sha256(str(root).lower().encode("utf8")).hexdigest()[:16]
            held = alpha_gui.single_instance(name)
            self.assertTrue(held)
            try:
                self.assertEqual(alpha_gui.main(["--test-root", folder]), alpha_gui.ALREADY_OPEN)
                self.assertEqual(list(root.iterdir()), [])
            finally:
                alpha_gui.release(held)
            self.assertTrue(alpha_gui.single_instance(name) is not None)

    def test_unknown_arguments_refused(self):
        import alpha_gui
        self.assertEqual(alpha_gui.main(["--other"]), 2)


if __name__ == "__main__":
    unittest.main()
