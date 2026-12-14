"""PINKY_WIP 02G/02H/02I: offline prototype screen for the ring and pinky assist (CALIBRATION.md section 1).

Stand-alone tkinter window. It reads a synthetic stream or replays an existing JSONL log, runs the 10 s
calibration of both hands' ring and pinky, lets each finger's dead zone and level be set independently and saves
the settings automatically to an isolated prototype file. It never starts SteamVR, never talks to a driver, the
existing GUI, shared memory or the product settings, and its adopted output is always the original sent pose.

  python -B assist_gui.py                       # normal use (prototype file under out/assist_02g/)
  python -B assist_gui.py --store <file>        # another isolated prototype file
  python -B assist_gui.py --demo <dir>          # scripted run that saves window-only screenshots

PINKY_WIP 02J (REVIEW_OPUS_5_5_02I 4): the synthetic preview uses B2; a recorded input gets no target at all (the
exploration control T=C is gone, nothing unverified is passed on); an R1 gauge that lost its input while R0 of the
same hand still measures no longer says that the whole hand is not saved.

PINKY_WIP 02L (REVIEW_OPUS_5_5_02K1 3.1): the adopted guidance is explained before measuring (button -> guidance ->
open hand and start -> 10 s with remaining time, gauge and round trips -> result -> automatic save); the 02J record
takes can be played on their fixed 10 s window, alone or as a labelled MOCK of simultaneous input; synthetic and
measured calibrations go to separate prototype files; the status separates calibrated / saved / correction
candidate / no real output, and a recorded input says 'target angle not confirmed'; a failed pair gets a short
advice that never blames hand size or grip strength; 'all OFF now' is one immediate operation.

PINKY_WIP 02L1 (REVIEW_OPUS_5_5_02L 2): the result starts with one line per hand / finger (saved / partly saved /
measure again) and the Range, angle and raw diagnostics are behind a details button; the window scrolls on a
short screen while the save state stays at the bottom; the hands to measure are fixed from the guidance to the
end; the preparation says 'wait with the hand open'; the advice reads only the failed joints, and says to stop
briefly at both ends when their evidence splits.
"""
import math
import sys
import tkinter as tk
from argparse import ArgumentParser
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk

import assist_calib as C
import assist_core as K
import assist_scenarios as S
import assist_store as ST
import assist_take as TK

LAB = Path(__file__).resolve().parent
BANNER = "オフライン試作・実機への出力なし（採用出力は常に元の sent。補正値は表示用の診断）"
REP = {"ring": "19", "pinky": "24"}          # joint drawn on the curve (DIP)
COLORS = {"ring": "#2f6fb3", "pinky": "#c0602a"}
LOST_MS = C.LOST_MS                                # 02I: judged on the samples' own (source) times
FORMULA = K.SCREEN_FORMULA                        # 02J: the synthetic preview uses B2 (curve, point, bars, text)
NEED_MS = C.PREP_MS + C.MEASURE_MS + 100          # a replay pass must hold the preparation and the 10 s
# 02L (REVIEW_OPUS_5_5_02K1 2): the adopted wording. "3" is a guide only: 4 round trips are never refused, there is
# no stronger-grip instruction, no automatic extension and no new pass rule on dwell time.
GUIDE = "最初は手を開きます。いつもの力で握って少し止め、開いて少し止めます。ゆっくり 3 回。"
GUIDE_NOTE = "3 回は目安です（4 回になっても構いません）。測定は 10 秒で自動的に終わります。準備ができたら、手を開いた状態で「開始」を押してください。"
MEASURE_TEXT = "測定中: 握って少し止め、開いて少し止めます（ゆっくり 3 回が目安）"
PREP_TEXT = "準備: 手を開いたまま待ってください。あと {:.1f} 秒で測定が始まります"        # 02L1: one wording
IDLE_TEXT = "「キャリブレーション」を押すと、測る前にやり方を表示します"
TAKES = ("record_left_3_49798093", "record_right_3_49936109")      # the 02J takes (fixed 10 s window)
MEASURED_KINDS = ("file", "take", "mock")


def advice(v):
    """02L: one short next-step advice for a failed pair, from its own failure reasons (never a cause such as hand
    size or grip strength). The closed / open side of an unstable joint is told by which spread was larger."""
    why = set(v.get("why") or ())
    if why & {"disconnect", "no_frames"}:
        return "入力が途切れました。接続を確認して、もう一度お試しください"
    if why & {"no_axis", "device", "loop", "inverted", "redecompose"}:
        return "この入力では校正できません（未対応のデータ）"
    if why & {"no_signal", "few_cycles"}:
        return "開閉が読み取れませんでした。最初に手を開き、いつもの力で握って開く動きを 10 秒の間にゆっくり 3 回してください"
    if "few_samples" in why:
        return "止まっている時間が短く測れませんでした。次は握って少し止め、開いて少し止めてください"
    if why & {"snr", "joint_c"}:
        # 02L1 (REVIEW_OPUS_5_5_02L 2): only the joints that failed the range / noise gate are read, each on its
        # own; when they point at different ends (or nothing tells), both ends are named
        sides = {d["sigma_closed"] >= d["sigma_open"] for d in (v.get("joints") or {}).values()
                 if d.get("sigma_closed") is not None and d.get("sigma_open") is not None
                 and (d.get("C", math.inf) < C.MIN_C or d.get("snr", math.inf) < C.MIN_SNR)}
        if sides == {True}:
            return "握った位置が安定しませんでした。次は握って少し止めてください"
        if sides == {False}:
            return "開いた位置が安定しませんでした。次は開いて少し止めてください"
        return "止まった位置が安定しませんでした。次は握って少し止め、開いて少し止めてください（両端とも短く止める）"
    if "repro" in why:
        return "往復ごとの開閉がそろいませんでした。次は握って少し止め、開いて少し止めるのを同じように繰り返してください"
    if "sent" in why:            # raw / sent endpoints differ: the cause (motion or smoothing lag) is not known
        return "止まった位置が読み取れませんでした。次は握って少し止め、開いて少し止めてください"
    if "release" in why:
        return "開いた位置が毎回そろいませんでした。次は開いて少し止めてください"
    return "校正できませんでした。もう一度お試しください"


def headline(results, hands):
    """02L1: the first lines of a result, one per hand when the whole hand agrees, else one per finger."""
    out = []
    for hand in hands:
        state = {}
        for finger in K.FINGERS:
            rs = [v for k, v in results.items() if k[0] == hand and k[1] == finger]
            ok = sum(1 for v in rs if v["ok"])
            state[finger] = "保存済み" if rs and ok == len(rs) else "一部保存" if ok else "再測定"
        if len(set(state.values())) == 1:
            out.append(f"{K.HAND_LABEL[hand]}手は{state[K.FINGERS[0]]}")
        else:
            out += [f"{K.HAND_LABEL[hand]}{K.FINGER[f]['label']}は{st}" for f, st in state.items()]
    return "・".join(out)


def axis_label(device, status):
    """Synthetic data is 'for synthetic tests', never shown as verified (REVIEW_OPUS_5_5_02G 3)."""
    if device == C.SYN_DEVICE:
        return "合成用"
    return "検証済み" if status == "verified" else "探索用"


class OriginClock:
    """02L1: the source clock of a calibration whose first reading (the calibrator's start) is the origin already
    read by the screen, so the take's arm, its offset and the calibrator share one origin."""
    def __init__(self, fn, origin):
        self.fn, self.origin = fn, origin

    def now(self):
        if self.origin is not None:
            t, self.origin = self.origin, None
            return t
        return self.fn()


class App:
    def __init__(self, root, store, clock=None, runs=None, tick_ms=40, mstore=None):
        self.clock, self.tick_ms = clock or C.RealClock(), tick_ms
        self.root = root
        # 02L: synthetic and measured calibrations in separate prototype files (the measured one next to it)
        if store.kind is None:
            store.kind = "synthetic"
        self.stores = {"syn": store, "log": mstore or ST.Store(store.path.parent / "measured" / ST.FILE_NAME,
                                                              kind="measured")}
        self.runs = Path(runs) if runs else None
        self.axis = C.syn_axis_data()
        if self.runs and self.runs.is_dir():
            self.axis.update(C.log_axis_data(self.runs))
        self.sources = {"合成: " + n: ("syn", n) for n in S.CALIBRATION}
        if self.runs and self.runs.is_dir():
            for p in sorted(self.runs.glob("*.jsonl")):
                if p.name.startswith(("record_", "pinky_")):
                    self.sources["ファイル: " + p.stem] = ("file", p)
            have = [self.runs / (n + ".jsonl") for n in TAKES if (self.runs / (n + ".jsonl")).is_file()]
            for path in have:
                self.sources[f"記録 10 秒窓: {path.stem}"] = ("take", path)
            if len(have) == 2:
                self.sources["模擬同時入力: " + "＋".join(p.stem for p in have)] = ("mock", tuple(have))
        self.stream, self.device, self.kind, self.t_conn = None, None, None, 0.
        self.guiding, self.advice = False, {}
        self.latest, self.last_seen, self.paused, self.recent = {}, {}, False, {}
        self.cal, self.loading, self.alive, self.before = None, False, True, set()
        self.close_warned = False
        self.vars = {}
        self._build()
        self.connect(next(iter(self.sources)))
        self.load_controls()
        if tick_ms:
            self.root.after(tick_ms, self.tick)

    @property
    def store(self):
        """02L: the prototype file of the current input's kind (synthetic device / anything recorded)."""
        return self.stores["syn" if self.device in (None, C.SYN_DEVICE) else "log"]

    # ---------------------------------------------------------------- layout
    def _build(self):
        r = self.root
        r.title("薬指・小指アシスト（02L オフライン試作）")
        r.protocol("WM_DELETE_WINDOW", self.close)
        tk.Label(r, text=BANNER, bg="#fff1c2", fg="#5a3b00", anchor="w", padx=8, pady=4).grid(
            row=0, column=0, sticky="ew")
        top = ttk.Frame(r, padding=(8, 6))
        top.grid(row=1, column=0, sticky="ew")
        # 02L1: calibration, settings and preview scroll on a short screen; the save state stays visible below
        r.columnconfigure(0, weight=1)
        r.rowconfigure(2, weight=1)
        area = ttk.Frame(r)
        area.grid(row=2, column=0, sticky="nsew")
        area.columnconfigure(0, weight=1)
        area.rowconfigure(0, weight=1)
        self.scroll = tk.Canvas(area, highlightthickness=0, borderwidth=0)
        self.scroll.grid(row=0, column=0, sticky="nsew")
        bar = ttk.Scrollbar(area, orient="vertical", command=self.scroll.yview)
        bar.grid(row=0, column=1, sticky="ns")
        self.scroll.configure(yscrollcommand=bar.set)
        body = self.body = ttk.Frame(self.scroll)
        self.scroll.create_window(0, 0, window=body, anchor="nw")
        body.bind("<Configure>", lambda e: self.fit_scroll())
        self.scroll.bind_all("<MouseWheel>", lambda e: self.scroll.yview_scroll(int(-e.delta / 120), "units"))
        self.master_var = tk.BooleanVar(value=self.store.state["enabled"])
        ttk.Checkbutton(top, text="全体 ON", variable=self.master_var, command=self.on_master).grid(row=0, column=0)
        tk.Button(top, text="今すぐ全体 OFF", command=self.all_off, bg="#f6d6d6", relief="groove").grid(
            row=0, column=5, padx=(12, 0))
        ttk.Label(top, text="  入力").grid(row=0, column=1)
        self.src_var = tk.StringVar()
        self.src_box = ttk.Combobox(top, textvariable=self.src_var, values=list(self.sources), width=44,
                                    state="readonly")
        self.src_box.grid(row=0, column=2, padx=4)
        ttk.Button(top, text="接続", command=lambda: self.connect(self.src_var.get())).grid(row=0, column=3)
        self.pause_btn = ttk.Button(top, text="切断を模擬", command=self.toggle_pause)
        self.pause_btn.grid(row=0, column=4, padx=4)
        self.conn_lbl = ttk.Label(top, text="", wraplength=900)
        self.conn_lbl.grid(row=1, column=0, columnspan=5, sticky="w")

        # calibration
        cal = ttk.LabelFrame(body, text="キャリブレーション（10 秒）", padding=8)
        cal.grid(row=0, column=0, sticky="ew", padx=8)
        ttk.Label(cal, text="校正する手").grid(row=0, column=0, sticky="w")
        self.cal_hands = tk.StringVar(value="both")
        self.hand_btns = []
        for i, (v, t) in enumerate((("both", "両手"), ("left", "左のみ"), ("right", "右のみ"))):
            b = ttk.Radiobutton(cal, text=t, value=v, variable=self.cal_hands)
            b.grid(row=0, column=1 + i)
            self.hand_btns.append(b)
        self.cal_btn = ttk.Button(cal, text="キャリブレーション", command=self.show_guide)
        self.cal_btn.grid(row=0, column=4, padx=(16, 4))
        self.cancel_btn = ttk.Button(cal, text="中止", command=self.cancel_cal, state="disabled")
        self.cancel_btn.grid(row=0, column=5)
        self.start_btn = ttk.Button(cal, text="開始（手を開いた状態で）", command=self.start_cal, state="disabled")
        self.start_btn.grid(row=0, column=6, padx=(4, 0))
        self.cal_msg = ttk.Label(cal, text=IDLE_TEXT, wraplength=880)
        self.cal_msg.grid(row=1, column=0, columnspan=6, sticky="w", pady=(6, 2))
        self.prog = ttk.Progressbar(cal, length=520, maximum=100)
        self.prog.grid(row=2, column=0, columnspan=4, sticky="w")
        self.prog_lbl = ttk.Label(cal, text="経過 0.0 / 10 秒")
        self.prog_lbl.grid(row=2, column=4, columnspan=2, sticky="w")
        self.gauges = {}
        for i, hand in enumerate(K.HANDS):
            ttk.Label(cal, text=K.HAND_LABEL[hand] + "手").grid(row=3 + i, column=0, sticky="w")
            for k, finger in enumerate(K.FINGERS):
                c = tk.Canvas(cal, width=150, height=14, bg="#eeeeee", highlightthickness=0)
                c.grid(row=3 + i, column=1 + 2 * k, padx=(4, 2), pady=2, sticky="w")
                lbl = ttk.Label(cal, text="", width=30)        # 02L1: '... 往復を検出（仮目盛）' fits
                lbl.grid(row=3 + i, column=2 + 2 * k, sticky="w")
                self.gauges[(hand, finger)] = (c, lbl)
        self.head_lbl = ttk.Label(cal, text="", wraplength=880, font=("", 10, "bold"))
        self.head_lbl.grid(row=5, column=0, columnspan=7, sticky="w", pady=(6, 0))
        self.result_lbl = ttk.Label(cal, text="", wraplength=880, foreground="#1d5e20")
        self.result_lbl.grid(row=6, column=0, columnspan=7, sticky="w")
        self.advice_lbl = ttk.Label(cal, text="", wraplength=880, foreground="#7a4a00")
        self.advice_lbl.grid(row=7, column=0, columnspan=7, sticky="w")
        self.detail_btn = ttk.Button(cal, text="詳細（Range・角度・診断） ▸", command=self.toggle_detail)
        self.detail_lbl = ttk.Label(cal, text="", wraplength=880, foreground="#555555")

        # settings
        st = ttk.LabelFrame(body, text="設定（手・指ごとに独立。値はすべて 0～100）", padding=8)
        st.grid(row=1, column=0, sticky="ew", padx=8, pady=6)
        ttk.Label(st, text="設定する手").grid(row=0, column=0, sticky="w")
        self.hand_var = tk.StringVar(value="left")
        for i, (v, t) in enumerate((("left", "左手"), ("right", "右手"))):
            ttk.Radiobutton(st, text=t, value=v, variable=self.hand_var, command=self.load_controls).grid(
                row=0, column=1 + i, sticky="w")
        self.rows = {}
        for k, finger in enumerate(K.FINGERS):
            self.rows[finger] = self._finger_row(st, finger, 1 + 4 * k)
        ttk.Label(st, text="記録の再生には目標を渡しません（検証済みの目標がないため。補正は合成入力だけで表示）",
                  foreground="#555555").grid(row=9, column=0, columnspan=8, sticky="w", pady=(6, 0))

        # preview
        pv = ttk.LabelFrame(body, text="プレビュー（診断のみ・出力しない）", padding=8)
        pv.grid(row=2, column=0, sticky="ew", padx=8)
        self.curve = tk.Canvas(pv, width=340, height=210, bg="white", highlightthickness=1,
                               highlightbackground="#cccccc")
        self.curve.grid(row=0, column=0, rowspan=4, padx=(0, 12))
        self.bars = {}
        for k, finger in enumerate(K.FINGERS):
            ttk.Label(pv, text=K.FINGER[finger]["label"], foreground=COLORS[finger]).grid(row=2 * k, column=1,
                                                                                         sticky="nw")
            c = tk.Canvas(pv, width=360, height=44, bg="white", highlightthickness=0)
            c.grid(row=2 * k, column=2, sticky="w")
            lbl = ttk.Label(pv, text="", wraplength=440, foreground="#444444")
            lbl.grid(row=2 * k + 1, column=1, columnspan=2, sticky="w")
            self.bars[finger] = (c, lbl)
        bottom = ttk.Frame(r, padding=(8, 4))
        bottom.grid(row=3, column=0, sticky="ew")
        ttk.Label(bottom, text="設定は自動保存").grid(row=0, column=0, sticky="w")
        self.save_lbl = ttk.Label(bottom, text="", foreground="#555555")
        self.save_lbl.grid(row=0, column=1, sticky="w", padx=12)
        self.file_lbl = ttk.Label(bottom, text="", foreground="#777777")
        self.file_lbl.grid(row=1, column=0, columnspan=2, sticky="w")
        self.update_file_label()
        self.update_save_label()

    def fit_scroll(self, height=None):
        """02L1: the scrolling part is as tall as its content, but never taller than the screen leaves room for."""
        self.body.update_idletasks()
        room = (height or self.root.winfo_screenheight()) - 230
        self.scroll.configure(width=self.body.winfo_reqwidth(), height=max(160, min(self.body.winfo_reqheight(), room)),
                              scrollregion=(0, 0, self.body.winfo_reqwidth(), self.body.winfo_reqheight()))

    def toggle_detail(self, show=None):
        show = not self.detail_lbl.winfo_manager() if show is None else show
        if show:
            self.detail_lbl.grid(row=9, column=0, columnspan=7, sticky="w")
            self.detail_btn.config(text="詳細（Range・角度・診断） ▾")
        else:
            self.detail_lbl.grid_remove()
            self.detail_btn.config(text="詳細（Range・角度・診断） ▸")

    def clear_result(self):
        for w in (self.head_lbl, self.result_lbl, self.advice_lbl, self.detail_lbl):
            w.config(text="")
        self.toggle_detail(False)
        self.detail_btn.grid_remove()

    def lock_hands(self, locked):
        """02L1: the hands to measure are fixed from the guidance until the result (or cancel)."""
        for b in self.hand_btns:
            b.config(state="disabled" if locked else "normal")

    def update_file_label(self):
        try:
            shown = self.store.path.resolve().relative_to(LAB)
        except ValueError:
            shown = Path(self.store.path.parent.name) / self.store.path.name
        self.file_lbl.config(text=f"試作用ファイル（{ST.KIND_LABEL[self.store.kind]}。合成と実測は別ファイル）: {shown}")
        if self.store.notice.startswith(("自動保存しました", "校正結果の書き込みなし")):
            self.store.mark_idle()               # a notice of an earlier action is not this input's result
        self.update_save_label()

    def _finger_row(self, parent, finger, row):
        v = {"en": tk.BooleanVar(), "D": tk.IntVar(), "L": tk.IntVar(), "ovon": tk.BooleanVar(), "ov": tk.IntVar(),
             "Dt": tk.StringVar(), "Lt": tk.StringVar()}      # typed text is kept apart from the slider value
        w = {}
        name = K.FINGER[finger]["label"]
        ttk.Label(parent, text=name, foreground=COLORS[finger], font=("", 11, "bold")).grid(row=row, column=0,
                                                                                           sticky="w", pady=(8, 0))
        ttk.Checkbutton(parent, text="ON", variable=v["en"], command=lambda: self.commit(finger)).grid(
            row=row, column=1, sticky="w", pady=(8, 0))
        for k, (key, label) in enumerate((("D", "デッドゾーン"), ("L", "補正レベル"))):
            col = 2 + 3 * k
            ttk.Label(parent, text=label).grid(row=row, column=col, sticky="e", pady=(8, 0))
            sc = tk.Scale(parent, from_=0, to=100, orient="horizontal", resolution=1, showvalue=0, length=170,
                          variable=v[key], command=lambda _=None, f=finger: self.preview(f))
            sc.grid(row=row, column=col + 1, sticky="w", pady=(8, 0))
            sc.bind("<ButtonRelease-1>", lambda e, f=finger: self.commit(f))
            sc.bind("<KeyRelease>", lambda e, f=finger: self.commit(f))
            sp = tk.Spinbox(parent, from_=0, to=100, width=4, textvariable=v[key + "t"],
                            command=lambda f=finger, k=key: self.commit_text(f, k))
            sp.grid(row=row, column=col + 2, sticky="w", pady=(8, 0))
            sp.bind("<Return>", lambda e, f=finger, k=key: self.commit_text(f, k))
            sp.bind("<FocusOut>", lambda e, f=finger, k=key: self.commit_text(f, k))
            w[key], w[key + "spin"] = sc, sp
        w["desc"] = ttk.Label(parent, text="", foreground="#444444")
        w["desc"].grid(row=row + 1, column=1, columnspan=7, sticky="w")
        w["status"] = ttk.Label(parent, text="", foreground="#1d4f7a")
        w["status"].grid(row=row + 2, column=1, columnspan=5, sticky="w")
        w["revert"] = ttk.Button(parent, text="前回の校正に戻す", command=lambda f=finger: self.revert(f))
        w["revert"].grid(row=row + 2, column=6, columnspan=2, sticky="e")
        ov = ttk.Frame(parent)
        ov.grid(row=row + 3, column=1, columnspan=7, sticky="w")
        w["ovbtn"] = ttk.Button(ov, text="開き側を指ごとに調整 ▸", command=lambda f=finger: self.toggle_ov(f))
        w["ovbtn"].grid(row=0, column=0, sticky="w")
        w["ovframe"] = ttk.Frame(ov)
        ttk.Checkbutton(w["ovframe"], text="開き側を個別指定", variable=v["ovon"],
                        command=lambda f=finger: self.commit(f)).grid(row=0, column=0)
        sc = tk.Scale(w["ovframe"], from_=0, to=100, orient="horizontal", resolution=1, showvalue=1, length=170,
                      variable=v["ov"], command=lambda _=None, f=finger: self.preview(f))
        sc.grid(row=0, column=1)
        sc.bind("<ButtonRelease-1>", lambda e, f=finger: self.commit(f))
        sc.bind("<KeyRelease>", lambda e, f=finger: self.commit(f))
        w["ovscale"] = sc
        self.vars[finger] = v
        return w

    # ---------------------------------------------------------------- input sources
    def connect(self, name):
        """02L1: unsaved changes of either prototype file are saved before switching, and a failure is named."""
        failed = self.save_all() if hasattr(self, "save_lbl") else []
        self._connect(name)
        if failed:
            self.save_lbl.config(text="入力を切り替える前の保存に失敗しました（" + "、".join(failed) + "）。"
                                 + self.unsaved_text(), foreground="#a33")

    def _connect(self, name):
        kind, arg = self.sources[name]
        self.src_var.set(name)
        self.cancel_cal()
        self.t_conn, self.latest, self.last_seen, self.paused, self.recent = self.clock.now(), {}, {}, False, {}
        self.pause_btn.config(text="切断を模擬")
        self.kind, self.src_name = kind, name
        if hasattr(self, "result_lbl"):           # results of another input are not shown under this one
            self.clear_result()
            self.reset_progress()
        if kind in ("take", "mock"):
            self.stream = (TK.TakeStream(arg) if kind == "take" else
                           TK.MockSimulStream(TK.TakeStream(arg[0]), TK.TakeStream(arg[1])))
            self.device = self.stream.device
            c = self.stream.counts
            info = ((TK.MOCK_LABEL + "。" if kind == "mock" else f"記録の再生 {self.stream.hand} 手のみ。")
                    + "02J テイクの固定窓（準備 driver.ms 3.0～4.5 秒、測定 4.5～14.5 秒）だけを使用。"
                    + ("目標角未確認。" if self.device != C.SYN_DEVICE else "合成の模擬テイク。")
                    + (f"{self.stream.how}。" if self.stream.how else "")
                    + f"テイク全体で同じ ms の重複 {c['same_ms']}、serial 重複 {c['dup_serial']}、除外 {c['refused']}"
                    + (f"、使用不可: {self.stream.problem}" if self.stream.problem else ""))
            if self.stream.hand in K.HANDS:
                self.hand_var.set(self.stream.hand)
                self.cal_hands.set(self.stream.hand)
            elif kind == "mock":
                self.cal_hands.set("both")
            self.conn_lbl.config(text="接続: " + info)
            if hasattr(self, "rows"):
                self.update_file_label()
                self.load_controls()
            return
        if kind == "syn":
            fs, kw = S.CALIBRATION[arg](C.PREP_MS)
            self.stream, self.device = C.SyntheticStream(fs, **kw), C.SYN_DEVICE
            info = "合成機種（試験データ。目標 T は合成試験用）"
        else:
            self.stream, self.device = C.FileStream(arg, rngs=("0", "1"), loop=True), C.LOG_DEVICE
            c = self.stream.counts
            info = (f"記録の再生 {self.stream.hand} 手（軸は探索用、検証済み目標なし）。applied 不明 {c['applied_unknown']}、"
                    f"適用済み {c['applied']}、重複 {c['duplicate']}" +
                    (f"、使用不可: {self.stream.problem}" if self.stream.problem else ""))
            if self.stream.hand in K.HANDS:
                self.hand_var.set(self.stream.hand)
        self.conn_lbl.config(text="接続: " + info)
        if hasattr(self, "rows"):
            self.update_file_label()
            self.load_controls()                  # 02L: the controls of this input's prototype file

    def stream_time(self):
        return self.clock.now() - self.t_conn

    def reset_progress(self):
        """02I (REVIEW_OPUS_5_5_02H 3.1): a new input or a refused start shows the idle progress, and the save
        notice of an earlier action is no longer shown as this input's result."""
        self.prog["value"] = 0
        self.prog_lbl.config(text="経過 0.0 / 10 秒")
        if self.store.notice.startswith(("自動保存しました", "校正結果の書き込みなし")):
            self.store.mark_idle()
        self.update_save_label()

    def toggle_pause(self):
        self.paused = not self.paused
        self.pause_btn.config(text="接続を戻す" if self.paused else "切断を模擬")

    # ---------------------------------------------------------------- the loop
    def tick(self, schedule=True):
        if not self.alive:
            return
        now = self.clock.now()
        frames = self.stream.frames_until(self.stream_time()) if self.stream else []
        if self.paused:
            frames = []
        for f in frames:
            self.latest[(f.hand, f.rng)] = f
            self.last_seen[f.hand] = now
            if f.rng == "1":
                self.remember(f)
        # 02I: "not received" by the samples' own times (source time), per hand and Range, not by drawing time
        st = self.stream_time()
        for k in [k for k, f in self.latest.items() if st - f.t > LOST_MS]:
            del self.latest[k]
            if k[1] == "1":
                self.recent.pop((k[0], "ring"), None)
                self.recent.pop((k[0], "pinky"), None)
        if self.cal and self.cal.state in ("prep", "measuring"):
            self.cal.feed(frames)                   # the calibrator finds lost hands / Ranges by sample time
            if self.cal.tick():
                self.finish_cal()
        self.draw_calibration()
        self.draw_preview()
        if schedule and self.tick_ms:
            self.root.after(self.tick_ms, self.tick)

    def seen_hands(self):
        return [h for h in K.HANDS if any(k[0] == h for k in self.latest)]

    # ---------------------------------------------------------------- calibration
    def show_guide(self):
        """02L: the guidance is shown before anything is measured; measuring starts only with 'start'."""
        if self.cal and self.cal.state in ("prep", "measuring"):
            return
        self.guiding = True
        self.cal_msg.config(text=GUIDE + "\n" + GUIDE_NOTE)
        self.start_btn.config(state="normal")
        self.cancel_btn.config(state="normal")
        self.cal_btn.config(state="disabled")
        self.lock_hands(True)
        self.clear_result()

    def start_cal(self):
        self.guiding = False
        self.start_btn.config(state="disabled")
        self.cal_btn.config(state="normal")
        self.cancel_btn.config(state="disabled")
        self.clear_result()
        self.lock_hands(False)                  # locked again below once measuring really starts
        hands = K.HANDS if self.cal_hands.get() == "both" else (self.cal_hands.get(),)
        if getattr(self.stream, "problem", None):
            self.reset_progress()
            self.detail_lbl.config(text="")
            self.result_lbl.config(text=f"この入力は未対応のデータです（{self.stream.problem}）。校正していません",
                                   foreground="#a33")
            return
        if self.kind in ("take", "mock") and not self.stream.verified:     # 02L1: view only
            self.reset_progress()
            self.detail_lbl.config(text="")
            self.result_lbl.config(text="出所を確認できない記録です。表示だけに使い、校正・保存はしません（"
                                        + "；".join(self.stream.reasons[:3]) + "）", foreground="#a33")
            return
        if not any(h in self.seen_hands() for h in hands):
            self.reset_progress()
            self.detail_lbl.config(text="")
            self.result_lbl.config(text="接続できた手がありません。入力を確認してください", foreground="#a33")
            return
        if self.kind == "file":                 # never calibrate across the end of a looping replay
            length, rem = self.stream.length(), self.stream.remaining(self.stream_time())
            self.detail_lbl.config(text="")
            if length < NEED_MS:
                self.reset_progress()
                self.result_lbl.config(text=f"このファイルは {length / 1000:.1f} 秒しかなく、準備 1.5 秒と測定 10 秒が"
                                            "入りません。校正していません", foreground="#a33")
                return
            if rem < NEED_MS:
                self.reset_progress()
                self.result_lbl.config(text=f"ファイルの残りが {max(0, rem) / 1000:.1f} 秒で、準備 1.5 秒と測定 10 秒が"
                                            "入りません。先頭に戻ってから開始してください（繰り返しの境界をまたいで"
                                            "校正しません）", foreground="#a33")
                return
        # 02L1 (REVIEW_OPUS_5_5_02L 2 priority 1): the time origin is read ONCE, as a whole ms, and shared by the
        # synthetic restart, the take's arm, its offset and the calibrator's start. A take's samples are then at
        # driver.ms + a whole-ms offset (exact in floating point), so the calibrator's [origin + 1500,
        # origin + 11500) is exactly driver.ms [4500, 14500), whatever the clock does between reads.
        t0 = float(math.floor(self.stream_time()))
        if self.kind == "syn":                  # restart the scenario so its 10 s starts after the preparation
            fs, kw = S.CALIBRATION[self.sources[self.src_name][1]](t0 + C.PREP_MS)
            self.stream = C.SyntheticStream(fs, start=self.stream.t, **kw)
        self.arm_offset = None
        if self.kind in ("take", "mock"):           # 02L: the fixed window from its preparation cue
            self.stream.arm(t0)
            self.arm_offset = t0 - TK.START
        self.before = self.store.had_profile(self.device)
        # the calibrator runs on the input's own time (02H): same origin as the frames it measures
        self.cal = C.Calibrator(hands, self.axis, OriginClock(self.stream_time, t0)).start()
        if self.cal.t0 != t0:
            raise RuntimeError("calibration origin not shared")
        self.cal_btn.config(state="disabled")
        self.cancel_btn.config(state="normal")
        self.lock_hands(True)
        self.cal_msg.config(text=PREP_TEXT.format(C.PREP_MS / 1000))

    def cancel_cal(self):
        if self.cal and self.cal.state in ("prep", "measuring"):
            self.cal.cancel()
            self.result_lbl.config(text="中止しました。校正は更新していません（前回の値と設定はそのまま）",
                                   foreground="#a33")
        if hasattr(self, "cal_btn"):
            self.guiding = False
            self.cal_btn.config(state="normal")
            self.cancel_btn.config(state="disabled")
            self.start_btn.config(state="disabled")
            self.lock_hands(False)
            self.cal_msg.config(text=IDLE_TEXT)

    def finish_cal(self):
        res = self.cal.results
        ok, err = self.store.apply_calibration(res)
        text = C.summary(res, self.cal.hands, self.before)
        if not ok:
            text = f"保存に失敗しました（{err}）。校正は更新していません。" + text.split("。", 1)[-1]
        self.result_lbl.config(text=text, foreground="#1d5e20" if ok and any(v["ok"] for v in res.values())
                               else "#a33")
        self.head_lbl.config(text=headline(res, self.cal.hands) if ok else "保存に失敗しました（校正は更新していません）",
                             foreground="#1d5e20" if ok and all(v["ok"] for v in res.values()) else "#a33")
        det = []
        for (hand, finger, rng), v in sorted(res.items()):
            name = f"{K.HAND_LABEL[hand]}{K.FINGER[finger]['label']} R{rng}"
            if v["ok"]:
                q = v["profile"]["quality"]
                det.append(f"{name}: {q['cycles']} 往復、再現差 {round(100 * q['repro'])}%、開放差 {round(100 * q['release']):+d}%"
                           + (f"、浅い往復 {q['partial']} 回は数えず" if q.get("partial") else "")
                           + f"、軸 {axis_label(v['profile']['device'], v['profile']['axisStatus'])}")
            else:
                det.append(f"{name}: {'・'.join(C.FAIL_TEXT[w] for w in v['why'])}（往復 {v.get('cycles', 0)}）")
        self.advice = {k: advice(v) for k, v in res.items() if not v["ok"]}
        self.advice_lbl.config(text=" ／ ".join(
            f"{K.HAND_LABEL[h]}{K.FINGER[f]['label']} R{r}: {a}" for (h, f, r), a in sorted(self.advice.items())))
        self.cal_msg.config(text=IDLE_TEXT)
        self.lock_hands(False)
        used = self.cal.used
        if used:
            if self.kind == "file":
                off = getattr(self.stream, "offset", 0.)
            elif self.kind in ("take", "mock"):
                off = self.arm_offset
            else:
                off = 0.
            det.append(f"採用した測定サンプル {(used[0] - off) / 1000:.2f}～{(used[1] - off) / 1000:.2f} 秒"
                       f"（{'ファイルの時刻' if self.kind == 'file' else '記録の driver.ms' if off else '入力の時刻、接続時 0 秒'}）")
        else:
            det.append("採用した測定サンプルなし")
        self.detail_lbl.config(text=" ／ ".join(det))
        self.detail_btn.grid(row=8, column=0, columnspan=3, sticky="w", pady=(2, 0))
        self.toggle_detail(False)
        self.cal_btn.config(state="normal")
        self.cancel_btn.config(state="disabled")
        self.load_controls()
        self.update_save_label()

    def draw_calibration(self):
        cal = self.cal
        if cal and cal.state in ("prep", "measuring"):
            if cal.state == "prep":
                left = max(0, (cal.t_measure - cal.clock.now()) / 1000)
                self.prog_lbl.config(text=f"準備: 手を開いたまま {left:.1f} 秒")
                self.cal_msg.config(text=PREP_TEXT.format(left))
                self.prog["value"] = 0
            else:
                self.cal_msg.config(text=MEASURE_TEXT)
                e = cal.elapsed()
                self.prog["value"] = 10 * e
                self.prog_lbl.config(text=f"経過 {e:.1f} / 10 秒（残り {10 - e:.1f} 秒）")
            live = cal.live()
        else:
            live = None
        rng = "1"
        for (hand, finger), (c, lbl) in self.gauges.items():
            c.delete("all")
            if live is None:
                g, how = self.input_fraction(hand, finger), "校正幅に対する入力"
                if g is None:
                    g, how = self.provisional(hand, finger)
                if g is None:
                    c.create_text(75, 7, text=how, fill="#888888", font=("", 8))
                    lbl.config(text=f"{K.FINGER[finger]['label']}")
                else:
                    c.create_rectangle(0, 0, 150 * g, 14, fill=COLORS[finger], width=0)
                    lbl.config(text=f"{K.FINGER[finger]['label']}（{how}）")
                continue
            if cal and hand not in cal.hands:
                c.create_text(75, 7, text="対象外", fill="#888888", font=("", 8))
                lbl.config(text=K.FINGER[finger]["label"])
                continue
            d = live.get((hand, finger, rng)) or {"received": False, "cycles": 0, "gauge": None, "lost": False}
            if d.get("lost"):
                c.create_text(75, 7, text=lost_text(live, hand, finger), fill="#a33", font=("", 8))
            elif not d["received"] and cal.state == "prep" and (hand, rng) in self.latest:
                # 02L1: the calibrator keeps measuring samples only; a hand sending in the preparation is waiting
                c.create_text(75, 7, text="準備中（手を開いたまま）", fill="#888888", font=("", 8))
            elif not d["received"]:
                c.create_text(75, 7, text="未受信", fill="#888888", font=("", 8))
            elif d["gauge"] is None:
                c.create_text(75, 7, text="仮目盛を作成中", fill="#888888", font=("", 8))
            else:
                c.create_rectangle(0, 0, 150 * d["gauge"], 14, fill=COLORS[finger], width=0)
            lbl.config(text=f"{K.FINGER[finger]['label']} {d['cycles']} 往復を検出（仮目盛）")

    def remember(self, f):
        """Recent consensus angle per finger (last ~6 s) for the provisional scale used before calibration."""
        for finger in K.FINGERS:
            ax = self.axis.get((f.device, f.hand, finger, f.rng))
            if ax is None or not (K.common_ok(f.sent) and K.finger_ok(f.sent, finger)):
                continue
            vals = [K.split(ax["joints"][j]["o"], ax["joints"][j]["u"], f.sent[j][3:]) for j in K.FINGER[finger]["consensus"]]
            if any(v is None for v in vals):
                continue
            buf = self.recent.setdefault((f.hand, finger), [])
            buf.append((f.t, sum(v[0] for v in vals) / len(vals)))
            while buf and buf[0][0] < f.t - 6000:
                buf.pop(0)

    def provisional(self, hand, finger):
        """(gauge 0-1, label) on a provisional scale (p10-p90 of the last seconds), or (None, reason)."""
        buf = self.recent.get((hand, finger))
        if not buf:
            return None, "未受信" if (hand, "1") not in self.latest else "軸データなし（未対応）"
        s = sorted(v for _, v in buf)
        lo, hi = s[int(.1 * (len(s) - 1))], s[int(.9 * (len(s) - 1))]
        if hi - lo < C.MIN_C:
            return None, "仮目盛: 開閉を待っています"
        return min(1., max(0., (buf[-1][1] - lo) / (hi - lo))), "仮目盛"

    def input_fraction(self, hand, finger):
        f = self.latest.get((hand, "1"))
        prof = self.store.profiles_for(self.device, self.axis).get((hand, finger, "1"))
        if f is None or prof is None or not K.finger_ok(f.sent, finger) or not K.common_ok(f.sent):
            return None
        vals = []
        for j in K.FINGER[finger]["consensus"]:
            r = K.split(prof["o"][j], prof["u"][j], f.sent[j][3:])
            if r is None:
                return None
            vals.append(r[0] / prof["C"][j])
        return min(1., max(0., sum(vals) / len(vals)))

    # ---------------------------------------------------------------- settings
    def load_controls(self):
        self.loading = True
        hand = self.hand_var.get()
        for finger in K.FINGERS:
            c, v = self.store.control(hand, finger), self.vars[finger]
            v["en"].set(c["enabled"])
            v["D"].set(c["deadZone"])
            v["L"].set(c["level"])
            v["Dt"].set(str(c["deadZone"]))
            v["Lt"].set(str(c["level"]))
            v["ovon"].set(c["openOverride"] is not None)
            v["ov"].set(c["openOverride"] if c["openOverride"] is not None else c["deadZone"])
            self.describe(finger)
        self.master_var.set(self.store.state["enabled"])
        self.loading = False

    def values(self, finger):
        v = self.vars[finger]
        try:
            d, l, ov = int(v["D"].get()), int(v["L"].get()), int(v["ov"].get())
        except (tk.TclError, ValueError):
            return None
        if not all(0 <= x <= 100 for x in (d, l, ov)):
            return None
        return {"enabled": bool(v["en"].get()), "deadZone": d, "level": l,
                "openOverride": ov if v["ovon"].get() else None}

    def preview(self, finger):
        if self.loading:
            return
        vals = self.values(finger)
        if vals is None:
            return
        self.store.preview_control(self.hand_var.get(), finger, **vals)
        self.vars[finger]["Dt"].set(str(vals["deadZone"]))
        self.vars[finger]["Lt"].set(str(vals["level"]))
        self.describe(finger)
        self.update_save_label(pending=True)

    def commit(self, finger):
        if self.loading:
            return
        vals = self.values(finger)
        if vals is None:
            self.save_lbl.config(text="0～100 の整数を入力してください。直前の値に戻しました", foreground="#a33")
            self.load_controls()
            return
        ok, err = self.store.set_control(self.hand_var.get(), finger, **vals)
        if not ok:
            self.load_controls()
        self.describe(finger)
        self.update_save_label()

    def commit_text(self, finger, key):
        """Number typed (or spin arrows): an integer 0-100 is applied and saved, anything else is refused."""
        if self.loading:
            return
        txt = self.vars[finger][key + "t"].get().strip()
        if not (txt.isdigit() and 0 <= int(txt) <= 100):
            self.load_controls()
            self.save_lbl.config(text="0～100 の整数を入力してください。直前の値に戻しました", foreground="#a33")
            return
        self.vars[finger][key].set(int(txt))
        self.commit(finger)

    def all_off(self):
        """02L / 02L1: one immediate operation. Both inputs stop applying first (in memory, held apart from the
        rollback of a failed save), the screen shows it, then both prototype files are saved. A failed save never
        turns it back ON (later saves of settings or calibrations included); only an explicit ON does."""
        for st in self.stores.values():
            st.hold_off()
        self.show_master()
        self.save_all("全体 OFF にしました（画面上は即時）")

    def on_master(self):
        """The usual 'all ON' box of the current input. Unticking holds OFF like all_off (for this input); ticking
        is the explicit ON. 02I: a failed ON shows the saved state again."""
        if self.master_var.get():
            self.store.set_enabled(True)
            self.show_master()
            self.update_save_label()
        else:
            self.store.hold_off()
            self.show_master()
            ok, err = self.store.commit()
            self.update_save_label()

    def show_master(self):
        self.master_var.set(self.store.state["enabled"])
        self.draw_preview()
        for finger in K.FINGERS:
            self.describe(finger)

    def save_all(self, done=""):
        """02L1: save every prototype file that has unsaved changes; a failure of either one is named."""
        failed = []
        for st in self.stores.values():
            if st.pending:
                ok, err = st.commit()
                if not ok:
                    failed.append(f"{ST.KIND_LABEL[st.kind]}: {err}")
        self.update_save_label()
        if failed:
            self.save_lbl.config(text=(done + "。" if done else "") + "保存に失敗しました（" + "、".join(failed) + "）。"
                                 + self.unsaved_text(), foreground="#a33")
        return failed

    def unsaved_text(self):
        """02L1: the OFF holds on this screen but a file still says ON: a restart would not keep it."""
        kinds = [ST.KIND_LABEL[st.kind] for st in self.stores.values() if st.off_unsaved()]
        if not kinds:
            return ""
        return ("全体 OFF を保存できていません（" + "・".join(kinds) + "のファイル）。画面上は OFF のままですが、"
                "再起動後の状態は保証できません（保存済みの ON に戻る可能性があります）")

    def toggle_ov(self, finger):
        w = self.rows[finger]
        if w["ovframe"].winfo_ismapped():
            w["ovframe"].grid_remove()
            w["ovbtn"].config(text="開き側を指ごとに調整 ▸")
        else:
            w["ovframe"].grid(row=0, column=1, padx=8)
            w["ovbtn"].config(text="開き側を指ごとに調整 ▾")

    def revert(self, finger):
        """Each Range is reverted on its own; a partial failure is named, never hidden behind a success."""
        hand = self.hand_var.get()
        name = K.HAND_LABEL[hand] + K.FINGER[finger]["label"]
        keys = sorted(k for k in self.store.state["profiles"] if k.startswith(f"{self.device}|{hand}|{finger}|"))
        done, failed = [], []
        for k in keys:
            ok, msg = self.store.revert_profile(k)
            (done if ok else failed).append((k.split("|")[3], msg))
        many = len(keys) > 1
        if done and not failed:
            text = f"{name}{'（' + '・'.join('R' + r for r, _ in done) + '）' if many else ''}を前回の校正に戻しました"
        elif done:
            text = (f"{name}の" + "・".join("R" + r for r, _ in done) + " は前回の校正に戻しました。"
                    + "・".join(f"R{r} は戻せません（{m}）" for r, m in failed))
        else:
            text = f"{name}: " + ("・".join(f"R{r}: {m}" for r, m in failed) if many and failed else
                                  (failed[0][1] if failed else "戻せる前回の校正がありません"))
        self.result_lbl.config(text=text, foreground="#1d5e20" if done and not failed else "#a33")
        self.describe(finger)
        self.update_save_label()

    def describe(self, finger):
        hand = self.hand_var.get()
        c = self.store.control(hand, finger)
        w = self.rows[finger]
        text = "   ".join(K.describe(finger, c))
        if not c["enabled"]:
            text = "OFF（この指は演算せず元の出力のまま）   " + text
        elif K.no_effect(c):
            text = "デッドゾーン 0・補正レベル 0: 演算せず元の出力のまま   " + text
        w["desc"].config(text=text)
        profs = {k: v for k, v in self.store.state["profiles"].items()
                 if k.startswith(f"{self.device}|{hand}|{finger}|")}
        if profs:
            # 02I: every Range is shown; the revert button works if any Range has a previous calibration
            parts = []
            for k, p in sorted(profs.items()):
                why = ST.compatibility(p, self.axis)
                saved = "保存済み" if self.store.saved["profiles"].get(k) == p else "未保存"
                parts.append(f"R{k.split('|')[3]} " + (f"保存のみ・使いません（{why}）" if why else
                             f"校正済み・{saved} {p.get('createdAt', '')[11:16]}（軸 {axis_label(p['device'], p['axisStatus'])}、C "
                             + "/".join(f"{p['C'][j]:.0f}" for j in K.FINGER[finger]["joints"]) + "°）"))
            st = "、".join(parts)
            w["revert"].config(state="normal" if any("previous" in p for p in profs.values()) else "disabled")
        else:
            st = "未校正（素通し）"
            w["revert"].config(state="disabled")
        tgt = self.targets().get((hand, finger, "1"))
        usable = (hand, finger, "1") in self.store.profiles_for(self.device, self.axis)
        if self.device == C.SYN_DEVICE and tgt:
            st += "   " + ("補正候補なし（全体 OFF）" if not self.store.state["enabled"] else
                           "補正候補（合成目標・表示のみ）" if usable else "補正候補なし（未校正）")
        else:
            st += "   目標角未確認（補正候補なし）"
        if not self.store.state["enabled"]:
            st += "   全体 OFF（補正候補は無効）"
        st += "   実出力なし"
        w["status"].config(text=st)

    def update_save_label(self, pending=False):
        text = "操作中（離すと保存）" if pending else self.store.notice
        warn = self.unsaved_text()
        if warn:
            text = (text + "。" if text else "") + warn
        self.save_lbl.config(text=text, foreground="#a33" if warn or "失敗" in self.store.notice
                             or "壊れ" in self.store.notice else "#555555")

    # ---------------------------------------------------------------- preview
    def targets(self):
        """02J: only the synthetic device has a (synthetic, never shipped) target; a recorded input has none."""
        if self.device == C.SYN_DEVICE:
            return C.syn_targets()
        return {}

    def draw_preview(self):
        hand = self.hand_var.get()
        f = self.latest.get((hand, "1"))
        profiles, targets = self.store.profiles_for(self.device, self.axis), self.targets()
        res = None
        if f is not None:
            res = K.correct_hand(f.sent, hand, "1", self.store.state["controls"], profiles, targets,
                                 master=self.store.state["enabled"], formula=FORMULA)
        self.draw_curve(hand, profiles, targets, res)
        for finger in K.FINGERS:
            c, lbl = self.bars[finger]
            c.delete("all")
            if res is None:
                c.create_text(180, 22, text="未受信", fill="#888888")
                lbl.config(text="")
                continue
            r = res["fingers"][finger]
            tgt = targets.get((hand, finger, "1"))
            prof = profiles.get((hand, finger, "1"))
            if r["status"] == "ok":
                before = K.curl(r["theta"], tgt)
                after = K.curl(r["F"], tgt)
                mm, deg = K.gap(f.sent[K.FINGER[finger]["aux"]], r["aux"])
                self._bar(c, 4, "補正前", before, "#9a9a9a")
                self._bar(c, 24, "補正後", after, COLORS[finger])
                lbl.config(text=f"関節 " + "  ".join(f"{j}: {r['theta'][j]:.1f}→{r['F'][j]:.1f}°"
                                                   for j in K.FINGER[finger]["joints"])
                           + f"   Aux {K.FINGER[finger]['aux']} 診断変化 {mm:.1f} mm / {deg:.1f}°（正解との誤差ではない）")
            else:
                g = self.input_fraction(hand, finger) if prof else None
                lab = "入力"
                if g is None:
                    g, how = self.provisional(hand, finger)
                    lab = "入力(仮)"
                if g is not None:
                    self._bar(c, 4, lab, g, "#9a9a9a")
                else:
                    c.create_text(180, 22, text=how, fill="#888888")
                if self.device != C.SYN_DEVICE and r["status"] == "skip" and tgt is None:
                    lbl.config(text="目標角未確認: 補正前の入力だけを表示（補正候補なし・実出力なし）")
                else:
                    lbl.config(text=f"{'補正なし: ' if r['status'] == 'pass' else '見送り: '}{r['why']}")

    def _bar(self, c, y, label, v, color):
        c.create_text(2, y + 8, text=label, anchor="w", font=("", 8))
        c.create_rectangle(48, y, 348, y + 16, outline="#cccccc")
        c.create_rectangle(48, y, 48 + 300 * v, y + 16, fill=color, width=0)
        inside = v > .9                            # the label sits inside the filled bar, never past its end
        c.create_text(344 if inside else 352, y + 8, text=f"{100 * v:.0f}%", anchor="e", font=("", 8),
                      fill="white" if inside else "#333")

    def draw_curve(self, hand, profiles, targets, res):
        cv = self.curve
        cv.delete("all")
        W, H, L, B = 340, 210, 34, 22
        cv.create_text(L, 8, text="入力角 → 補正後の角（DIP 関節、度）", anchor="w", font=("", 8))
        items = []
        for finger in K.FINGERS:
            prof, tgt = profiles.get((hand, finger, "1")), targets.get((hand, finger, "1"))
            if prof and tgt:
                j = REP[finger]
                items.append((finger, j, prof["C"][j], prof["sigma"][j], tgt[j]))
        if not items:
            cv.create_text(W / 2, H / 2, text="校正と目標がそろうと曲線を表示", fill="#888888")
            return
        top = max(max(C_, T) for _, _, C_, _, T in items) * 1.15
        sx = lambda v: L + (W - L - 8) * v / top
        sy = lambda v: H - B - (H - B - 18) * v / top
        cv.create_line(sx(0), sy(0), sx(top), sy(top), fill="#bbbbbb", dash=(3, 3))
        cv.create_line(L, sy(0), W - 8, sy(0), fill="#888888")
        cv.create_line(L, sy(0), L, 18, fill="#888888")
        for v in range(0, int(top) + 1, 20):
            cv.create_text(L - 3, sy(v), text=str(v), anchor="e", font=("", 7), fill="#666666")
            cv.create_text(sx(v), H - B + 9, text=str(v), font=("", 7), fill="#666666")
        for finger, j, C_, sig, T in items:
            c = self.store.control(hand, finger)
            do = c["deadZone"] if c["openOverride"] is None else c["openOverride"]
            a, b = K.OPEN_MAX * do / 100 * C_, K.GRIP_MAX * c["deadZone"] / 100 * C_
            cv.create_rectangle(sx(0), sy(top) + 2, sx(3 * a), sy(0), fill="#f3f3f3", outline="")
            cv.create_rectangle(sx(C_ - 3 * b), sy(top) + 2, sx(C_), sy(0), fill="#fbefe6" if finger == "pinky"
                                else "#e9f0f9", outline="")
        for finger, j, C_, sig, T in items:
            c = self.store.control(hand, finger)
            pts = []
            for i in range(0, 161):
                th = top * i / 160
                F = th if (not c["enabled"] or K.no_effect(c) or not self.store.state["enabled"]) else \
                    K.map_angle(th, C_, sig, T, c["deadZone"], c["level"], c["openOverride"], FORMULA)[0]
                pts += [sx(th), sy(min(F, top))]
            cv.create_line(*pts, fill=COLORS[finger], width=2)
            cv.create_line(sx(T), sy(0), sx(T), sy(0) - 5, fill=COLORS[finger])
            cv.create_text(sx(T), sy(0) - 10, text="T", fill=COLORS[finger], font=("", 7))
            r = res and res["fingers"][finger]
            if r and r["status"] == "ok":
                cv.create_oval(sx(r["theta"][j]) - 4, sy(r["F"][j]) - 4, sx(r["theta"][j]) + 4, sy(r["F"][j]) + 4,
                               fill=COLORS[finger], outline="white")
        cv.create_text(W - 10, H - 6, text="入力角", anchor="e", font=("", 7), fill="#666666")

    # ---------------------------------------------------------------- closing and screenshots
    def close(self):
        """02I: a failed save on closing is shown; closing again leaves without saving. 02L1: both prototype files
        are saved (each is retried), and a failure of either one is named."""
        failed = self.save_all()
        if failed and not self.close_warned:
            self.close_warned = True
            self.result_lbl.config(text="終了時の保存に失敗しました（" + "、".join(failed) + "）。最後に保存できた設定が"
                                        "残っています。" + (self.unsaved_text() + "。" if self.unsaved_text() else "")
                                   + "もう一度閉じると保存せずに終了します", foreground="#a33")
            return False
        self.alive = False
        self.root.destroy()
        return True

    def shot(self, path):
        from PIL import ImageGrab
        self.root.update_idletasks()
        self.root.update()
        x, y = self.root.winfo_rootx(), self.root.winfo_rooty()
        w, h = self.root.winfo_width(), self.root.winfo_height()
        ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True).save(path)


def lost_text(live, hand, finger):
    """Text of an R1 gauge whose input is lost (02J): if R0 of the same hand still measures, only R1 is lost (and
    not saved), so the whole hand is not called unsaved. The result line names what was saved."""
    r0 = live.get((hand, finger, "0"))
    if r0 and r0.get("received") and not r0.get("lost"):
        return "R1 切断（R0 は継続）"
    return "切断（この手は保存しません）"


def setup_fonts(root):
    fam = "Yu Gothic UI" if "Yu Gothic UI" in tkfont.families(root) else None
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        f = tkfont.nametofont(name)
        if fam:
            f.configure(family=fam)
        f.configure(size=10)


def dpi_aware():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


def demo(app, out):
    """Scripted run for the 02H report: window-only screenshots, isolated prototype file. Real clock.
    02h_0 calibrating (synthetic) / 02h_1 saved, with the adopted sample times and the synthetic axis label /
    02h_2 the replay refused because the rest of the pass is too short (the replay position is moved forward by
    the script to reach that point quickly) / 02h_3 a replay calibrated from its first seconds, first time for this
    device: failures say 'uncalibrated', nothing is claimed as kept / 02h_4 input lost: bars back to 'not received'."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    root = app.root
    root.attributes("-topmost", True)
    root.geometry("+8+8")                     # whole window on screen for the window-only capture
    steps, mark = [], {}

    def at(cond, act):
        steps.append((cond, act))

    def after(name, ms):
        return lambda: mark.setdefault(name, app.clock.now()) + ms < app.clock.now()

    at(lambda: True, lambda: (app.hand_var.set("left"), app.load_controls()))
    at(lambda: app.stream_time() > 1200, app.start_cal)
    at(lambda: app.cal and app.cal.state == "measuring" and app.cal.elapsed() >= 6.4,
       lambda: app.shot(out / "02h_0_calibrating.png"))
    at(lambda: app.cal and app.cal.state == "done", lambda: None)
    at(after("saved", 1000), lambda: app.shot(out / "02h_1_saved_synthetic.png"))
    files = [n for n in app.sources if n.startswith("ファイル: record_right_3_50414062")]
    if files:
        def near_end():
            app.connect(files[0])
            app.cal_hands.set("right")
            app.t_conn -= max(0., app.stream.frames[-1].t - 9000.)       # jump to 9 s before the end of the pass
        at(lambda: True, near_end)
        at(after("short", 700), app.start_cal)
        at(after("short2", 1200), lambda: app.shot(out / "02h_2_replay_too_short.png"))
        at(lambda: True, lambda: (app.connect(files[0]), app.cal_hands.set("right")))
        at(lambda: app.stream_time() - app.stream.frames[0].t > 300, app.start_cal)
        at(lambda: app.cal and app.cal.state == "done", lambda: None)
        at(after("file", 1000), lambda: app.shot(out / "02h_3_replay_first_failure.png"))
    at(lambda: True, lambda: (app.connect(next(iter(app.sources))), app.hand_var.set("left"), app.load_controls()))
    at(after("syn", 1500), app.toggle_pause)
    at(after("lost", 1200), lambda: app.shot(out / "02h_4_input_lost.png"))
    at(lambda: True, app.close)

    def run():
        if not app.alive:
            return
        if steps and steps[0][0]():
            steps.pop(0)[1]()
        if app.alive:
            root.after(50, run)
    root.after(300, run)


def demo02i(app, out):
    """Scripted run for the 02I report (REVIEW_OPUS_5_5_02H 3), window-only screenshots, isolated prototype file.
    02i_0 the right hand stops sending during the 10 s: its gauges show 'lost, not saved' while the left goes on /
    02i_1 the result: left saved, right not saved (lost) / 02i_2 another input selected: progress back to 0 and the
    earlier save notice replaced by the saved revision / 02i_3 left ring with a previous calibration only for R0
    (the script moves the R1 history to R0 to show this case): the revert button is enabled and the message names
    both Ranges; the preview uses formula B and the new wording."""
    import copy as _copy
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    root = app.root
    root.attributes("-topmost", True)
    root.geometry("+8+8")
    steps, mark = [], {}

    def at(cond, act):
        steps.append((cond, act))

    def after(name, ms):
        return lambda: mark.setdefault(name, app.clock.now()) + ms < app.clock.now()

    def drop_right():
        t = app.stream_time()
        app.stream.drop = [("right", t + C.PREP_MS + 2500, 1e12)]

    def r0_only_history():
        st = app.store
        k1 = ST.profile_key(app.device, "left", "ring", "1")
        cur = _copy.deepcopy(st.state["profiles"][k1])
        r0 = _copy.deepcopy(cur)
        r0["range"] = "0"
        r0["previous"]["range"] = "0"
        cur.pop("previous", None)
        st.state["profiles"][k1] = cur
        st.state["profiles"][ST.profile_key(app.device, "left", "ring", "0")] = r0
        st.pending = True
        st.commit()
        app.hand_var.set("left")
        app.load_controls()
        app.describe("ring")

    syn = next(iter(app.sources))
    other = [n for n in app.sources if n.startswith("合成") and n != syn]
    at(lambda: True, lambda: (app.hand_var.set("left"), app.load_controls()))
    at(lambda: app.stream_time() > 1200, lambda: (app.start_cal(), drop_right()))
    at(lambda: app.cal and app.cal.state == "measuring" and app.cal.elapsed() >= 5.0,
       lambda: app.shot(out / "02i_0_right_lost_during_10s.png"))
    at(lambda: app.cal and app.cal.state == "done", lambda: None)
    at(after("saved", 1000), lambda: app.shot(out / "02i_1_right_not_saved.png"))
    at(lambda: True, lambda: app.connect(other[0] if other else syn))
    at(after("switched", 1200), lambda: app.shot(out / "02i_2_input_switched_progress_reset.png"))
    at(lambda: True, lambda: (app.connect(syn), app.hand_var.set("left"), app.load_controls()))
    at(after("again", 1200), app.start_cal)
    at(lambda: app.cal and app.cal.state == "done", r0_only_history)
    at(after("r0", 800), lambda: app.revert("ring"))
    at(after("reverted", 800), lambda: app.shot(out / "02i_3_revert_r0_only_history.png"))
    at(lambda: True, app.close)

    def run():
        if not app.alive:
            return
        if steps and steps[0][0]():
            steps.pop(0)[1]()
        if app.alive:
            root.after(50, run)
    root.after(300, run)


def demo02j(app, out):
    """Scripted run for the 02J report (REVIEW_OPUS_5_5_02I 4), window-only screenshots, isolated prototype file.
    The script makes the synthetic input send both Ranges and stops only the right hand's R1 during the 10 s.
    02j_0 during the 10 s: the right gauges say R1 is lost and not saved while R0 still measures / 02j_1 the result /
    02j_2 a recorded input: no target is passed (no exploration control), the preview corrects nothing."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    root = app.root
    root.attributes("-topmost", True)
    root.geometry("+8+8")
    steps, mark = [], {}

    def at(cond, act):
        steps.append((cond, act))

    def after(name, ms):
        return lambda: mark.setdefault(name, app.clock.now()) + ms < app.clock.now()

    def start_both_ranges():
        app.start_cal()
        t = app.stream_time()
        app.stream.rngs = ("0", "1")
        app.stream.drop = [("right", t + C.PREP_MS + 2500, 1e12, "1")]

    files = [n for n in app.sources if n.startswith("ファイル: record_left")]
    at(lambda: True, lambda: (app.hand_var.set("right"), app.load_controls()))
    at(lambda: app.stream_time() > 1200, start_both_ranges)
    at(lambda: app.cal and app.cal.state == "measuring" and app.cal.elapsed() >= 5.0,
       lambda: app.shot(out / "02j_0_right_r1_lost_r0_measuring.png"))
    at(lambda: app.cal and app.cal.state == "done", lambda: None)
    at(after("saved", 1000), lambda: app.shot(out / "02j_1_result_r0_saved_r1_not.png"))
    if files:
        at(lambda: True, lambda: app.connect(files[0]))
        at(after("file", 1500), lambda: app.shot(out / "02j_2_recorded_input_no_target.png"))
    at(lambda: True, app.close)

    def run():
        if not app.alive:
            return
        if steps and steps[0][0]():
            steps.pop(0)[1]()
        if app.alive:
            root.after(50, run)
    root.after(300, run)


def demo02l(app, out):
    """Scripted run for the 02L report (REVIEW_OPUS_5_5_02K1 3.1), window-only screenshots, isolated prototype
    files. 02l_0 the guidance before measuring / 02l_1 synthetic, both hands, during the 10 s (remaining time,
    gauges, detected round trips) / 02l_2 the synthetic result (calibrated, saved, correction candidate, no real
    output) / 02l_3 the mock simultaneous input of the two 02J takes during the 10 s / 02l_4 its result (the 02J
    verdicts, the advice of the failed pairs, target angle not confirmed) / 02l_5 'all OFF now'."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    root = app.root
    root.attributes("-topmost", True)
    root.geometry("+8+8")
    steps, mark = [], {}

    def at(cond, act):
        steps.append((cond, act))

    def after(name, ms):
        return lambda: mark.setdefault(name, app.clock.now()) + ms < app.clock.now()

    mock = [n for n in app.sources if n.startswith("模擬同時入力")]

    def snap(name):
        def go():                                  # the whole window at its natural size, then the capture
            root.update_idletasks()
            root.geometry(f"{root.winfo_reqwidth()}x{root.winfo_reqheight()}+8+8")
            root.update()
            app.shot(out / name)
        return go
    at(lambda: True, lambda: (app.cal_hands.set("both"), app.hand_var.set("left"), app.load_controls()))
    at(lambda: app.stream_time() > 1200, app.show_guide)
    at(after("guide", 700), snap("02l_0_guidance_before_measuring.png"))
    at(lambda: True, app.start_cal)
    at(lambda: app.cal and app.cal.state == "measuring" and app.cal.elapsed() >= 6.0,
       snap("02l_1_synthetic_both_hands_measuring.png"))
    at(lambda: app.cal and app.cal.state == "done", lambda: None)
    at(after("syn_done", 1000), snap("02l_2_synthetic_result_status.png"))
    if mock:
        at(lambda: True, lambda: (app.connect(mock[0]), app.hand_var.set("left"), app.load_controls()))
        at(after("mock", 1200), app.show_guide)
        at(after("mock_guide", 400), app.start_cal)
        at(lambda: app.cal and app.cal.state == "measuring" and app.cal.elapsed() >= 6.0,
           snap("02l_3_mock_simultaneous_measuring.png"))
        at(lambda: app.cal and app.cal.state == "done", lambda: None)
        at(after("mock_done", 1000), snap("02l_4_mock_simultaneous_result.png"))
    at(lambda: True, app.all_off)
    at(after("off", 600), snap("02l_5_all_off_now.png"))
    at(lambda: True, app.close)

    def run():
        if not app.alive:
            return
        if steps and steps[0][0]():
            steps.pop(0)[1]()
        if app.alive:
            root.after(50, run)
    root.after(300, run)


def demo02l1(app, out):
    """02L1 screenshots (REVIEW_OPUS_5_5_02L 2, screen), window only, isolated prototype files: 02l1_0 guidance
    (hands fixed) / 02l1_1 preparation, wait with the hand open / 02l1_2 the mock simultaneous input measuring
    (the '(仮目盛)' label whole) / 02l1_3 its result, summary first / 02l1_4 the details opened / 02l1_5 a short
    window: the content scrolls, the save state stays visible."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    root = app.root
    root.attributes("-topmost", True)
    root.geometry("+8+8")
    steps, mark = [], {}

    def at(cond, act):
        steps.append((cond, act))

    def after(name, ms):
        return lambda: mark.setdefault(name, app.clock.now()) + ms < app.clock.now()

    mock = [n for n in app.sources if n.startswith("模擬同時入力")]

    def snap(name, height=None):
        def go():
            root.update_idletasks()
            h = height or root.winfo_reqheight()
            root.geometry(f"{root.winfo_reqwidth()}x{h}+8+8")
            root.update()
            app.shot(out / name)
        return go
    if not mock:
        at(lambda: True, app.close)
    else:
        at(lambda: True, lambda: (app.connect(mock[0]), app.hand_var.set("left"), app.load_controls()))
        at(after("mock", 1200), app.show_guide)
        at(after("guide", 500), snap("02l1_0_guidance_hands_fixed.png"))
        at(lambda: True, app.start_cal)
        at(lambda: app.cal and app.cal.state == "prep", lambda: None)
        at(after("prep", 500), snap("02l1_1_preparation_hand_open.png"))
        at(lambda: app.cal and app.cal.state == "measuring" and app.cal.elapsed() >= 6.0,
           snap("02l1_2_mock_measuring.png"))
        at(lambda: app.cal and app.cal.state == "done", lambda: None)
        at(after("done", 800), snap("02l1_3_mock_result_summary_first.png"))
        at(lambda: True, lambda: app.toggle_detail(True))
        at(after("detail", 500), snap("02l1_4_mock_result_details.png"))
        at(lambda: True, lambda: app.toggle_detail(False))
        at(after("short", 400), snap("02l1_5_short_window_scrolls.png", height=620))
        at(lambda: True, app.close)

    def run():
        if not app.alive:
            return
        if steps and steps[0][0]():
            steps.pop(0)[1]()
        if app.alive:
            root.after(50, run)
    root.after(300, run)


def main(argv=None):
    ap = ArgumentParser(description="PINKY_WIP 02G/02H ring and pinky assist, offline prototype screen")
    ap.add_argument("--store", type=Path, help="isolated prototype settings file (default out/assist_02g/...)")
    ap.add_argument("--runs", type=Path, default=LAB / "runs", help="folder of existing JSONL logs (optional)")
    ap.add_argument("--demo", type=Path, help="scripted run: save window-only screenshots into this folder")
    ap.add_argument("--demo02i", type=Path, help="02I scripted run: window-only screenshots into this folder")
    ap.add_argument("--demo02j", type=Path, help="02J scripted run: window-only screenshots into this folder")
    ap.add_argument("--demo02l", type=Path, help="02L scripted run: window-only screenshots into this folder")
    ap.add_argument("--demo02l1", type=Path, help="02L1 scripted run: window-only screenshots into this folder")
    a = ap.parse_args(argv)
    dpi_aware()
    root = tk.Tk()
    setup_fonts(root)
    app = App(root, ST.Store(a.store, kind="synthetic"), runs=a.runs)
    if a.demo:
        demo(app, a.demo)
    elif a.demo02i:
        demo02i(app, a.demo02i)
    elif a.demo02j:
        demo02j(app, a.demo02j)
    elif a.demo02l:
        demo02l(app, a.demo02l)
    elif a.demo02l1:
        demo02l1(app, a.demo02l1)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
