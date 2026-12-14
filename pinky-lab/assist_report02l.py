"""PINKY_WIP 02L: evidence text for reports/OPUS_5_5_02L_OFFLINE_PREVIEW.md. Offline, read-only on stored files.

  python -B assist_report02l.py <lgrid.json> <out dir>

Writes 1_gui_02j_verdicts.txt, 2_lgrid_report.txt, 3_target_search.txt, 4_axis_study.txt, 5_aux_separation.txt,
6_install_mock.txt. No device, no SteamVR, no registration, no command is run.
"""
import json
import math
import sys
import tkinter as tk
from pathlib import Path

import assist_aux as AUX
import assist_axis as XA
import assist_calib as C
import assist_core as K
import assist_gui as G
import assist_install as IN
import assist_readiness as RD
import assist_release as R
import assist_store as ST
import assist_take as TK

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNS = HERE / "runs"
EVID02J = ROOT / "reports" / "evidence" / "OPUS_5_5_02J"


def gui_verdicts(out, store_dir):
    """The 8 02J pairs on the screen (mock simultaneous input of the two separately recorded takes)."""
    root = tk.Tk()
    root.withdraw()
    clock = C.Clock(0)
    app = G.App(root, ST.Store(Path(store_dir) / ST.FILE_NAME), clock=clock, runs=RUNS, tick_ms=0)
    name = next(n for n in app.sources if n.startswith("模擬同時入力"))
    app.connect(name)

    def step(ms, every=33):
        for _ in range(int(ms / every)):
            clock.advance(every)
            app.tick(schedule=False)
    step(2000)
    app.show_guide()
    out("画面の手順: キャリブレーション → 説明表示（測定なし）: " + app.cal_msg.cget("text").replace("\n", " / "))
    app.start_cal()
    step(C.PREP_MS + 6000)
    out("10 秒の途中: " + app.prog_lbl.cget("text") + " / " + " | ".join(
        f"{K.HAND_LABEL[h]}{lbl.cget('text')}" for (h, f), (c, lbl) in sorted(app.gauges.items())))
    step(C.MEASURE_MS - 6000 + 300)
    out("入力: " + app.conn_lbl.cget("text"))
    out("\npair | 02J JSON（ok / why / cycles / used / first_ms / last_ms） | 画面の結果（同じ項目） | 一致")
    res, same = app.cal.results, 0
    for js in ("5_calib_left_49798093.json", "5_calib_right_49936109.json"):
        old = json.loads((EVID02J / js).read_text(encoding="utf-8"))["results"]
        for k, v in old.items():
            key = tuple(k.split("|"))
            n, b = res[key], app.cal.data[key]
            a = (v["ok"], v["why"], v["cycles"], v["used"], v["first_ms"], v["last_ms"])
            g = (n["ok"], [C.FAIL_TEXT.get(w, w) for w in n["why"]], n.get("cycles", 0), len(b["t"]),
                 b["t"][0] - app.arm_offset, b["t"][-1] - app.arm_offset)
            same += a == g
            out(f"  {k} | {a} | {g} | {'同じ' if a == g else '違う'}")
    out(f"一致 {same}/8")
    out("\n結果表示: " + app.result_lbl.cget("text"))
    out("助言: " + app.advice_lbl.cget("text"))
    for hand in K.HANDS:
        app.hand_var.set(hand)
        app.load_controls()
        for finger in K.FINGERS:
            out(f"状態 {K.HAND_LABEL[hand]}{K.FINGER[finger]['label']}: " + app.rows[finger]["status"].cget("text"))
    out("保存先: " + app.file_lbl.cget("text").split(":")[0] + "（合成用ファイルへの書き込み: "
        + ("あり" if app.stores["syn"].path.exists() else "なし") + "）")
    root.destroy()


def target_search(out):
    """Stored development material only (tracked evidence and reports, the runs folder): grip limit lines."""
    out("目標角 T の手掛かり: 保存済みの開発資料（reports/、reports/evidence/、pinky-lab/runs/）にある [PinkyLab] の生成時"
        "ログ行を数える。SteamVR の現在のログは保存資料ではないため読まない。")
    files = sorted(list((ROOT / "reports").rglob("*.txt")) + list((ROOT / "reports").rglob("*.md"))
                   + list(RUNS.glob("*.jsonl")) + list(RUNS.glob("*.log")))
    n_count = n_vals = 0
    for p in files:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        c = sum(1 for line in text.splitlines() if "[PinkyLab]" in line and "grip count=" in line)
        v = sum(1 for line in text.splitlines() if "[PinkyLab]" in line and "grip[" in line and "xyz=" in line)
        if c or v:
            out(f"  {p.relative_to(ROOT).as_posix()}: grip count 行 {c}、grip[i] の数値行 {v}")
        n_count += c
        n_vals += v
    out(f"合計: grip count 行 {n_count}、grip[i] の数値行 {n_vals}（調べたファイル {len(files)}）")
    out("判定: " + ("数値行あり（用途・座標系・手・機種・Range を確認するまで目標にしない）" if n_vals else
                   "grip[i] の数値は保存されていない → 目標角 T は未取得。件数（count=31 present=1）だけでは姿勢を復元できない"))


def axis_study(out):
    out("A. 既存の基準軸（作者の過去の記録テイク、02F 方式）の再現: assist_readiness.closing と log_axis_data の一致")
    base = C.log_axis_data(RUNS)
    worst = 0.
    for hand, (x, _) in RD.TAKES.items():
        for rng in ("0", "1"):
            cx = RD.closing(RUNS, x, rng)
            for finger in K.FINGERS:
                b = base.get((C.LOG_DEVICE, hand, finger, rng))
                for j in K.FINGER[finger]["joints"]:
                    if cx and cx.get(j) and b:
                        worst = max(worst, XA.angle(cx[j][0], b["joints"][j]["u"]) or 0.)
    out(f"  基準軸 {len(base)} 組、同じ方法での再計算との差 最大 {worst:.3f}°（再現。新しい方法の結果とは別）")
    out("\nB. 新しい方法（10 秒の中だけ: 最初の 0.5 秒の開き姿勢 → 軸なしの区切り → 最初の 2 往復で当てはめ → 別の往復で検証）")
    out(f"  探索用の目安（合否ではない）: 検証の往復の軸のずれ ≤ {XA.MAX_AXIS_DEG}°、軸外の回転の割合 ≤ {XA.MAX_OFF_SHARE}")
    for name in TK_TAKES:
        st = TK.TakeStream(RUNS / f"{name}.jsonl")
        fr = [f for f in st.frames if TK.CP.WINDOW[0] <= f.t < TK.CP.WINDOW[1]]
        for finger in K.FINGERS:
            for rng in ("0", "1"):
                e = XA.estimate(fr, st.hand, finger, rng)
                cmp_ = XA.compare_base(e, base.get((C.LOG_DEVICE, st.hand, finger, rng)))
                trips = "; ".join(
                    f"{j}: 当てはめ幅 {jr['amp_fit']:.1f}° 検証 " + (", ".join(
                        f"軸 {t['axis_deg']:.1f}° 符号 {'+' if t['sign'] > 0 else '-'} 軸外 {t['off_share']:.2f}"
                        for t in jr.get("trips", []) if t["axis_deg"] is not None) or "なし")
                    for j, jr in e["joints"].items())
                ref = ", ".join(f"{j} {v['deg']:.1f}°{'' if v['same_sign'] else '（逆符号）'}" if v else f"{j} -"
                                for j, v in cmp_.items())
                out(f"  {st.hand} {finger} R{rng}: {e['status']}（往復 {e.get('cycles')}）{e['why']}")
                out(f"      {trips}")
                out(f"      参考: 既存の基準軸との角度 {ref}（基準軸は別のテイク由来。正解ではない）")


TK_TAKES = G.TAKES


def install_mock(out):
    prod, lab = r"<main>\driver\build\roy_finger_smoother", r"<lab>\pinky-lab\out\build\roy_finger_smoother"
    others = [("spacesync", r"<steam>\spacesync"), ("VirtualDesktop", r"<steam>\VirtualDesktop"),
              ("questlhsync", r"<home>\questlhsync")]
    before = others + [("roy_finger_smoother", prod)]
    out("模擬の登録一覧だけで確認（実コマンドは呼ばない）。02J の交換前と同じ形の 4 件。")
    cases = [
        ("既存の 1 件 → 交換 → 戻す", before, None),
        ("交換の途中（adddriver）で失敗", before, 1),
        ("交換の最初（removedriver）で失敗", before, 0),
        ("二重登録（本体と試験版の両方）", before + [("roy_finger_smoother", lab)], None),
        ("不明なパスの roy_finger_smoother", others + [("roy_finger_smoother", r"<other>\roy_finger_smoother")], None),
        ("未登録", others, None),
    ]
    for title, lst, fail in cases:
        steps, why = IN.plan_swap(lst, prod, lab)
        if steps is None:
            out(f"  {title}: 開始前に停止（{'; '.join(why)}）。一覧は変更しない")
            continue
        after, log, ok = IN.run(lst, steps, fail_at=fail)
        line = f"  {title}: " + " / ".join(log)
        if ok:
            back, log2, ok2 = IN.run(after, IN.plan_restore(after, prod, lab)[0])
            v = IN.verify_restored(lst, back)
            line += f" → 戻す: {' / '.join(log2)} → 交換前と{'同じ' if v[0] and not v[1] else '違う: ' + '; '.join(v[1])}"
            line += f"、ほかの登録 {'不変' if IN.others_kept(lst, after) else '変化'}"
        else:
            v = IN.verify_restored(lst, after)
            line += f" → 交換前と{'同じ' if v[0] and not v[1] else '違う: ' + '; '.join(v[1])}"
        out(line)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    grid, d = Path(argv[0]), Path(argv[1])
    d.mkdir(parents=True, exist_ok=True)
    jobs = [("1_gui_02j_verdicts.txt", lambda o: gui_verdicts(o, d / "_gui_store")),
            ("2_lgrid_report.txt", lambda o: R.lreport(json.loads(grid.read_text(encoding="utf8")), out=o)),
            ("3_target_search.txt", target_search), ("4_axis_study.txt", axis_study),
            ("5_aux_separation.txt", lambda o: AUX.report(out=o)), ("6_install_mock.txt", install_mock)]
    for fn, job in jobs:
        lines = []
        job(lines.append)
        (d / fn).write_text("\n".join(lines) + "\n", encoding="utf8")
        print(f"written {fn} ({len(lines)} lines)")
    import shutil
    shutil.rmtree(d / "_gui_store", ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
