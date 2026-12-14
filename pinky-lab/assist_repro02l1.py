"""PINKY_WIP 02L1 (REVIEW_OPUS_5_5_02L 2 priority 1): the two screen defects, run against whichever assist_gui /
assist_store / assist_take are first on sys.path (the 02L ones extracted with `git show 90f2d35:...` into a scratch
folder, or the current ones). Temporary prototype files only; prints the observations.

  python -B assist_repro02l1.py [<folder with the 02L modules>]
"""
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from unittest import mock

if len(sys.argv) > 1:
    sys.path.insert(0, sys.argv[1])

import assist_calib as C          # noqa: E402
import assist_capture as CP       # noqa: E402
import assist_gui as G            # noqa: E402
import assist_store as ST         # noqa: E402
import analyze as A               # noqa: E402

HERE = Path(__file__).resolve().parent
RUNS = HERE / "runs"


class Creep(C.Clock):
    def now(self):
        self.t += .37
        return self.t


def route(path):
    meta, rows, end, problem = A.load(path)
    mockd = meta.get("mock") == CP.MOCK
    axis = C.syn_axis_data() if mockd else C.log_axis_data(RUNS)
    frames, _, _ = CP.frames_of(rows, meta["hand"], C.SYN_DEVICE if mockd else C.LOG_DEVICE)
    clock = C.Clock(float(CP.PREP_CUE_MS))
    cal = C.Calibrator((meta["hand"],), axis, clock).start()
    cal.feed([f for f in frames if f.t < CP.START_CUE_MS])
    clock.advance(C.PREP_MS)
    cal.feed([f for f in frames if f.t >= CP.START_CUE_MS])
    clock.advance(C.MEASURE_MS)
    cal.tick()
    return {k: b["t"] for k, b in cal.data.items()}, cal.results


def step(app, clock, ms, every=33):
    for _ in range(int(ms / every)):
        clock.advance(every)
        app.tick(schedule=False)


def off_case(out):
    d = Path(tempfile.mkdtemp())
    root = tk.Tk()
    root.withdraw()
    clock = C.Clock(0)
    app = G.App(root, ST.Store(d / ST.FILE_NAME), clock=clock, runs=None, tick_ms=0)
    for st in app.stores.values():
        st.set_enabled(True)
    app.load_controls()
    step(app, clock, 300)

    def show(what):
        out(f"  {what}: 箱 {'ON' if app.master_var.get() else 'OFF'}・合成用の実効 "
            f"{'ON' if app.stores['syn'].state['enabled'] else 'OFF'}・実測用の実効 "
            f"{'ON' if app.stores['log'].state['enabled'] else 'OFF'}")
    with mock.patch.object(ST.Store, "_write", side_effect=OSError("disk full (test)")):
        app.all_off()
        show("保存済み ON → 全体 OFF（保存失敗）")
        app.vars["ring"]["L"].set(80)
        app.commit("ring")
        show("→ スライダー確定（保存失敗）")
        app.vars["ring"]["L"].set(80)
        app.commit("ring")
        show("→ もう一度（保存失敗）")
    out("  保存ラベル: " + app.save_lbl.cget("text"))
    root.destroy()


def window_case(out, paths, title):
    root = tk.Tk()
    root.withdraw()
    clock = Creep(777.77)
    app = G.App(root, ST.Store(Path(tempfile.mkdtemp()) / ST.FILE_NAME), clock=clock, runs=RUNS, tick_ms=0)
    app.sources["t"] = ("mock", tuple(paths))
    app.connect("t")
    step(app, clock, 300)
    if hasattr(app, "show_guide"):
        app.show_guide()
    app.start_cal()
    step(app, clock, C.PREP_MS + C.MEASURE_MS + 800)
    out(f"  {title}（毎回の読取で 0.37 ms 進む時計）: arm_offset {app.arm_offset}, 校正の開始 {app.cal.t0}")
    for p in paths:
        want, res = route(p)
        for k in sorted(want):
            got = app.cal.data.get(k, {"t": []})["t"]
            r = app.cal.results[k]
            first = got[0] - app.arm_offset if got else None
            out(f"    {'|'.join(k)}: 採用 {len(got)} 点（02J の経路 {len(want[k])} 点）、先頭 driver.ms "
                f"{first if first is None else round(first, 2)}（経路 {want[k][0]}）、判定 "
                f"{'ok' if r['ok'] else ','.join(r['why'])}（経路 {'ok' if res[k]['ok'] else ','.join(res[k]['why'])}）")
    root.destroy()


def main():
    out = print
    out("全体 OFF（保存が続けて失敗）")
    off_case(out)
    out("02J の測定窓")
    d = Path(tempfile.mkdtemp())
    lp, _ = CP.mock_take(d, hand="left", start=4100000)
    rp, _ = CP.mock_take(d, hand="right", start=4200000)
    window_case(out, (lp, rp), "合成の模擬テイク 2 本")
    real = [RUNS / f"{n}.jsonl" for n in ("record_left_3_49798093", "record_right_3_49936109")]
    if all(p.is_file() for p in real):
        window_case(out, real, "02J の 2 本")


if __name__ == "__main__":
    main()
