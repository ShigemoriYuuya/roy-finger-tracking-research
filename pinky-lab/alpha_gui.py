"""PINKY_WIP Alpha 0.2 test version screen (Tk). Draws Session.tick()'s dict and forwards user input to the Session.

No correction or calibration arithmetic here (it lives in alpha_session / alpha_calib and, for the output, in the C++
driver), so the screen can be replaced by the product's WPF screen later. A background pump calls Session.tick()
every 20 ms, so moving or resizing this window does not stall the 400 ms heartbeat to the driver.
"""
import ctypes
import hashlib
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

VERSION = "Alpha 0.2"
INK = "#142940"
TEAL = "#00665c"
RED = "#a51e31"
AMBER = "#874500"
PAPER = "#f1f5f8"
KEYS = [("right", "pinky"), ("right", "ring"), ("left", "pinky"), ("left", "ring")]
COLORS = {"active": TEAL, "nochange": INK, "pending": INK, "waiting": AMBER, "paused": AMBER, "off": "#5b6b7a",
          "nobase": RED}
FONT = "Yu Gothic UI"
APP_LOCK = r"Local\RoyPinkyAlpha02Screen"
TEST_CHANNEL = r"Local\RoyPinkyAlphaTest01"
ALREADY_OPEN, SAVE_FAILED = 3, 4
REPLACES = ("この Alpha は通常版の平滑化を含む置き換えドライバーです（通常版を導入済みの方向け）。全体 OFF でも"
            "通常版の平滑化は続きます。通常版へ戻すには SteamVR を終了して 3_Restore_Normal.cmd。")


def label(parent, text="", color=INK, size=14, bold=False, **options):
    return tk.Label(parent, text=text, bg=parent["bg"], fg=color,
                    font=(FONT, -size, "bold" if bold else "normal"), **options)


def finger_name(key):
    return ("右 " if key[0] == "right" else "左 ") + ("小指" if key[1] == "pinky" else "薬指")


class FingerRow:
    def __init__(self, frame, key, session):
        self.session, self.key = session, key
        c = session.control(*key)
        bg = frame["bg"]
        self.selected = tk.BooleanVar(frame, c["selected"])
        self.pick = tk.Checkbutton(frame, text=finger_name(key) + "\n補正する", variable=self.selected, bg=bg, fg=INK,
                                   font=(FONT, -15, "bold"), justify="left", anchor="w",
                                   command=lambda: session.set_selected(*key, self.selected.get()))
        self.pick.grid(row=0, column=0, rowspan=2, sticky="w", padx=(4, 0))
        self.gauge = ttk.Progressbar(frame, length=110, maximum=1)
        self.gauge.grid(row=0, column=1, padx=6, sticky="ew")
        self.input = label(frame, size=12)
        self.input.grid(row=1, column=1)
        self.status = label(frame, size=16, bold=True, anchor="w")
        self.status.grid(row=0, column=2, sticky="w")
        self.base = label(frame, size=12, anchor="w")
        self.base.grid(row=1, column=2, sticky="w")
        self.sliders, self.values = {}, {}
        for col, field in enumerate(("deadZone", "level", "openOverride"), 3):
            value = tk.IntVar(frame, c[field] or 0)
            slider = tk.Scale(frame, from_=0, to=100, variable=value, orient="horizontal", length=120,
                              showvalue=False, sliderlength=16, width=13, bg=bg, troughcolor="#d3e2e9",
                              highlightthickness=1, highlightbackground=bg, highlightcolor=TEAL, takefocus=True)
            slider.grid(row=1, column=col, sticky="ew", padx=8)
            self.sliders[field], self.values[field] = slider, value
            if field == "openOverride":
                head = tk.Frame(frame, bg=bg)
                head.grid(row=0, column=col)
                self.override = tk.BooleanVar(frame, c[field] is not None)
                tk.Checkbutton(head, variable=self.override, text="個別に指定", font=(FONT, -12), bg=bg, fg=INK,
                               command=self.change_override).pack(side="left")
                self.open_value = label(head, textvariable=value, bold=True)
                self.open_value.pack(side="left", padx=4)
                self._show_override()
            else:
                label(frame, textvariable=value, bold=True).grid(row=0, column=col)
            value.trace_add("write", lambda *_, f=field: self.change(f))
        bases = tk.Frame(frame, bg=bg)
        bases.grid(row=0, column=6, rowspan=2, sticky="w", padx=4)
        self.reset = ttk.Button(bases, text="標準に戻す", command=lambda: session.set_base(*key, "standard"))
        self.reset.pack(fill="x")
        self.mine = ttk.Button(bases, text="自分の設定を使う", command=lambda: session.set_base(*key, "personal"))
        self.mine.pack(fill="x", pady=(3, 0))
        self.result = tk.Frame(frame, bg="#fff6e0")
        self.result_text = label(self.result, size=13, anchor="w", justify="left", wraplength=640)
        self.result_text.pack(side="left", padx=6, pady=3)
        self.result_buttons = {}
        for choice, text in (("standard", "標準を使用"), ("keep", "前回の設定を維持"), ("update", "自分の設定に更新")):
            b = ttk.Button(self.result, text=text, command=lambda c=choice: session.choose(*key, c))
            b.pack(side="right", padx=3, pady=3)
            self.result_buttons[choice] = b
        self.shown_result = None

    def change(self, field):
        try:
            v = int(self.values[field].get())
        except (tk.TclError, ValueError):
            return
        if field == "openOverride":
            if self.override.get():
                self.session.set_control(*self.key, openOverride=v)
        else:
            self.session.set_control(*self.key, **{field: v})

    def _show_override(self):
        active = self.override.get()
        self.sliders["openOverride"].configure(state="normal" if active else "disabled")
        self.open_value.configure(fg=INK if active else "#9aa7b3")

    def change_override(self):
        self._show_override()
        active = self.override.get()
        self.session.set_control(*self.key, openOverride=int(self.values["openOverride"].get()) if active else None)

    def render(self, row, usable):
        if self.selected.get() != row["selected"]:
            self.selected.set(row["selected"])
        state = "normal" if usable and row["status"] != "nobase" else "disabled"
        self.pick.configure(state=state)
        self.gauge.configure(value=row["gauge"] if row["seen"] else 0)
        self.input.configure(text="入力あり（目安）" if row["seen"] else "入力なし")
        self.status.configure(text=row["text"], fg=COLORS.get(row["status"], INK))
        if row["base"] is None:
            base = "基準なし"
        elif row["base"] == "personal":
            base = "基準: 自分の設定"
        else:
            base = "基準: 標準" + ("（自分の設定あり）" if row["has_personal"] else "")
        self.base.configure(text=base)
        self.reset.configure(state="normal" if usable and row["base"] == "personal" else "disabled")
        self.mine.configure(state="normal" if usable and row["has_personal"] and row["base"] != "personal"
                            else "disabled")
        res = row["result"]
        key = None if not res else (res["ok"], res["text"], row["has_personal"])
        if key != self.shown_result:
            self.shown_result = key
            if res:
                self.result.grid(row=2, column=0, columnspan=7, sticky="ew", padx=4, pady=(2, 0))
                self.result_text.configure(text=res["text"], fg=INK if res["ok"] else AMBER)
                self.result_buttons["update"].configure(text="自分の設定に更新" if res["ok"] else "閉じる")
                self.result_buttons["update"].configure(
                    command=lambda: self.session.choose(*self.key, "update" if res["ok"] else "keep"))
                for c in ("standard", "keep"):
                    if res["ok"]:
                        self.result_buttons[c].pack(side="right", padx=3, pady=3)
                    else:
                        self.result_buttons[c].pack_forget()
                self.result_buttons["keep"].configure(
                    text="前回の設定を維持" if row["has_personal"] else "今の設定を維持")
            else:
                self.result.grid_remove()
        return row["status"] == "active"


class App:
    def __init__(self, root, session, pump=True, notify=True):
        self.root, self.session = root, session
        self.notify, self.exit_code = notify, 0
        root.title(f"Roy  |  薬指・小指アシスト   {VERSION}（試験版）")
        root.configure(bg=PAPER)
        root.minsize(1060, 640)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Escape>", self.off)
        top = tk.Frame(root, bg=INK, padx=18, pady=12)
        top.pack(fill="x")
        label(top, "薬指・小指アシスト", "white", 21, True).pack(side="left")
        self.output = label(top, "オフ", "white", 17, True)
        self.output.pack(side="left", padx=20)
        tk.Button(top, text="全体 OFF   Esc", command=self.off, bg=RED, fg="white",
                  font=(FONT, -17, "bold"), padx=18).pack(side="right")
        label(root, f"{VERSION} 試験版・ローカル専用（PINKY_WIP）   R1 のみ   /   目標角は暫定（ゲームの正解値ではありません）"
                    "   /   各関節 ±10° まで   /   Aux 変更なし", AMBER, bold=True).pack(anchor="w", padx=16, pady=(6, 0))
        label(root, REPLACES, AMBER, size=13, wraplength=1040, justify="left").pack(anchor="w", padx=16, pady=(2, 6))
        self.message = label(root, bold=True, wraplength=1020, justify="left")
        self.message.pack(anchor="w", padx=16, pady=(0, 6))
        self.rows = {}
        for i, key in enumerate([None] + KEYS):
            frame = tk.Frame(root, bg=PAPER if not key else ("white" if i % 2 else "#e6eff5"), pady=6)
            frame.pack(fill="x", padx=16)
            for col, width in enumerate((120, 130, 210, 150, 150, 170, 140)):
                frame.columnconfigure(col, minsize=width, weight=1)
            if key:
                self.rows[key] = FingerRow(frame, key, session)
            else:
                for col, title in enumerate(("指", "入力", "出力（ドライバー応答）", "D  デッドゾーン", "L  強さ",
                                             "開き側", "基準")):
                    label(frame, title, bold=True).grid(row=0, column=col)
        panel = tk.Frame(root, bg="white", padx=12, pady=8)
        panel.pack(fill="x", padx=16, pady=(10, 0))
        label(panel, "自分の設定を作る（任意・約 10 秒）", bold=True, size=16).grid(row=0, column=0, sticky="w")
        self.phase = label(panel, size=15, bold=True)
        self.phase.grid(row=0, column=1, sticky="w", padx=10)
        self.progress = ttk.Progressbar(panel, maximum=10)
        self.progress.grid(row=0, column=2, sticky="ew", padx=10)
        panel.columnconfigure(2, weight=1)
        self.starts = []
        for col, (name, hands) in enumerate((("右手を測る", ["right"]), ("左手を測る", ["left"])), 3):
            b = ttk.Button(panel, text=name, command=lambda h=hands: session.start(h))
            b.grid(row=0, column=col, padx=4)
            self.starts.append(b)
        self.cancel = ttk.Button(panel, text="中止", command=session.cancel)
        self.cancel.grid(row=0, column=5, padx=4)
        label(panel, "校正しなくても標準の基準で補正できます。測る間はその手の補正を止め、終わると結果を指ごとに選べます。"
                     "D と L は変わりません。", size=13).grid(row=1, column=0, columnspan=6, sticky="w", pady=(4, 0))
        self.save = label(root, color=TEAL, bold=True, wraplength=1020, size=13)
        self.save.pack(anchor="w", padx=16, pady=(6, 10))
        self.state = session.tick()
        self.stop = threading.Event()
        self.thread = None
        if pump:
            self.thread = threading.Thread(target=self._pump, name="alpha-pump", daemon=True)
            self.thread.start()
        self.timer = None
        self.poll()

    def _pump(self):
        while not self.stop.wait(.02):
            try:
                self.state = self.session.tick()
            except Exception as e:                      # never let the pump die silently
                self.state = dict(self.state, message=f"内部エラー: {e.__class__.__name__}。全体 OFF にしました。")
                try:
                    self.session.all_off(self.state["message"])
                except Exception:
                    pass

    def off(self, event=None):
        self.session.all_off()

    def poll(self):
        if self.thread is None:
            self.state = self.session.tick()
        state = self.state
        phase, remaining = state["phase"], state["remaining"]
        idle = phase == "idle"
        usable = not state["save_error"]
        for b in self.starts:
            b.configure(state="normal" if idle and state["connected"] and usable else "disabled")
        self.cancel.configure(state="disabled" if idle else "normal")
        title = "準備: 手を開いて待つ" if phase == "prep" else "計測中"
        self.phase.configure(text="" if idle else f"{title}   残り {remaining:.1f} 秒")
        self.progress.configure(value=max(0, 10 - remaining) if phase == "measuring" else 0)
        link = "接続済み" if state["connected"] else ("入力待ち" if state["linked"] else "未接続")
        self.message.configure(text=f"{link}    {state['message']}")
        if usable:
            self.save.configure(text="設定は自動保存。正常に閉じたときだけ次回もチェックを復元します。異常を感じたら"
                                     "この画面で Esc（全体 OFF）。", fg=TEAL)
        else:
            self.save.configure(text="保存できません・全体 OFF   " + state["save_error"], fg=RED)
        count = sum(w.render(state["rows"][k], usable) for k, w in self.rows.items())
        on = sum(r["selected"] for r in state["rows"].values())
        self.output.configure(text=f"{count} 指を補正中" if count else ("補正オン・変化なし" if on else "オフ"))
        self.timer = self.root.after(50, self.poll)

    def close(self):
        if self.timer:
            self.root.after_cancel(self.timer)
        self.stop.set()
        if self.thread:
            self.thread.join(1.)
        try:
            saved, error = self.session.close()
            if not saved:
                self.exit_code = SAVE_FAILED
                if self.notify:
                    messagebox.showerror("Alpha 0.2", "補正は OFF にしましたが、設定を保存できませんでした。\n"
                                         f"{error}\n次回はすべての指がオフで起動します。", parent=self.root)
        finally:
            self.root.destroy()


def single_instance(name):
    """Hold a named mutex for the whole run; None if another screen already holds it (nothing read or written)."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = ctypes.c_void_p
    k.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    k.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = k.CreateMutexW(None, 0, name)
    if handle and ctypes.get_last_error() != 183:          # ERROR_ALREADY_EXISTS
        return handle
    if handle:
        k.CloseHandle(handle)
    return None


def release(handle):
    k = ctypes.WinDLL("kernel32")
    k.CloseHandle.argtypes = (ctypes.c_void_p,)
    k.CloseHandle(handle)


def main(argv=None, on_start=None):
    """The screen. A second screen exits before reading or writing any setting. The lock is held until the final
    save is done. --test-root <folder>: settings in that folder, TEST channel only, its own lock, no dialogs."""
    argv = sys.argv[1:] if argv is None else list(argv)
    if len(argv) == 2 and argv[0] == "--selftest":
        import alpha_selftest
        return alpha_selftest.main(argv[1])
    test_root = None
    if len(argv) == 2 and argv[0] == "--test-root":
        test_root = Path(argv[1]).resolve()
    elif argv:
        return 2
    name = APP_LOCK
    if test_root:
        name += "Test" + hashlib.sha256(str(test_root).lower().encode("utf8")).hexdigest()[:16]
    lock = single_instance(name)
    if not lock:
        if not test_root:
            root = tk.Tk()
            root.withdraw()
            messagebox.showinfo("Alpha 0.2", "Alpha の画面はすでに開いています。開いている画面を使ってください。"
                                             "\n（この 2 つ目の画面は何も保存せずに閉じます）", parent=root)
            root.destroy()
        return ALREADY_OPEN
    try:
        from alpha_session import Session
        if test_root:
            import alpha_ipc
            import alpha_settings as AS
            alpha_ipc._NAME = TEST_CHANNEL
            session = Session(settings_path=test_root / AS.FILE_NAME)
        else:
            session = Session()
        root = tk.Tk()
        app = App(root, session, notify=not test_root)
        if on_start:
            on_start(app)
        root.mainloop()
        return app.exit_code
    finally:
        release(lock)


if __name__ == "__main__":
    sys.exit(main())
