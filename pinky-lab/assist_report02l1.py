"""PINKY_WIP 02L1: evidence text for reports/OPUS_5_5_02L1_REFERENCE_READY.md. Offline, read-only on stored files.

  python -B assist_report02l1.py <lgrid_02l1.json> <lgrid_02l.json> <folder with the 02L modules> <out dir>
                                 [<shallow study text> <aux cross-take text>]

Writes 1_repro_priority1.txt (the 02L and the current screen on the same cases), 2_lgrid_report.txt (the final
selection, with the grid regenerated with trial keys and compared to the 02L grid), 3_refpose_mock.txt (build and
mock checks of the reference reader, then the Python re-check of its outputs), 4_appside.txt (app-side R1 vs the
driver's raw / sent in still stretches), 7_axis_study.txt (fit without duplicates, overlap check, stated limits)
and copies the two long studies (5_shallow_vs_sway.txt, 6_aux_cross_take.txt) when given. No device, no SteamVR,
no registration; the reader is never run with --live. Paths of this machine are masked.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import assist_axis as XA
import assist_calib as C
import assist_core as K
import assist_refpose as RP
import assist_release as R
import assist_take as TK

HERE = Path(__file__).resolve().parent
RUNS = HERE / "runs"
ENV = dict(os.environ, PYTHONIOENCODING="utf-8")


def mask(text):
    text = text.replace(str(HERE.parent), "<repo>").replace(str(HERE.parent).replace("\\", "/"), "<repo>")
    text = text.replace(tempfile.gettempdir(), "<scratch>").replace(tempfile.gettempdir().replace("\\", "/"), "<scratch>")
    return re.sub(r"[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s]+", "<home>", text)


def run(cmd):
    p = subprocess.run(cmd, cwd=HERE, env=ENV, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p.returncode, mask(p.stdout + p.stderr)


def repro(out, old):
    out("優先 1 の再現と回帰（同じスクリプト assist_repro02l1.py を、02L のモジュール（git show 90f2d35 で取り出した "
        "assist_gui / assist_store / assist_take）と現在のモジュールで実行）")
    for name, extra in (("02L（90f2d35）", [str(old)]), ("02L1（現在）", [])):
        code, text = run([sys.executable, "-B", "assist_repro02l1.py", *extra])
        out(f"\n## {name}  終了コード {code}")
        out(text.rstrip())


def grid(out, new, old):
    a, b = json.loads(old.read_text(encoding="utf8")), json.loads(new.read_text(encoding="utf8"))
    diff, n = 0, 0
    for x, y in zip(a["runs"], b["runs"]):
        for k, rx in x["rows"].items():
            ry = y["rows"][k]
            if "trials" not in rx:
                diff += rx != ry
                continue
            for p, q in zip(rx["trials"], ry["trials"]):
                n += 1
                q = dict(q)
                key = q.pop("key", None)
                q["release"] = {kk: v for kk, v in q["release"].items() if kk != "opened"}
                diff += (p != q) or key is None
    out(f"比較グリッド: 02L1 で試行キー（握り窓）と release.opened を加えて再生成。02L のグリッドと同じ計画・設定・seed、"
        f"{len(b['runs'])} 実行・{n} 試行で、追加項目を除いた差 {diff}")
    out("")
    R.lreport(b, out=out)


def refpose(out):
    out("参照姿勢の読み取りツール（refpose）: ビルドとモック確認（SteamVR 接続なし、--live は実行しない）")
    code, text = run([sys.executable, "-B", "build_refpose.py"])
    out(f"\n## build_refpose.py  終了コード {code}")
    out(text.rstrip())
    files = sorted((HERE / "out" / "refpose_mock").glob("*.json"))
    out(f"\n## Python 側の再確認（assist_refpose.check、読み取り器とは独立に再計算）  {len(files)} ファイル")
    RP.check([str(f) for f in files], out=out)


def appside(out):
    RP.appside(out=out)
    out("\n読み方: 静止区間では app1 と driver1.sent がほぼ一致（7 値とも同じ行が大半）。raw との差は平滑化の分。動作中は"
        "取得時刻が違うため一致を仮定しない。これはアプリ側 R1 が driver の sent を見ていることの既存記録での確認で、"
        "OpenHand / Fist / GripLimit の参照姿勢そのものは含まない（参照姿勢は次の作者試験で取得）")


def axis(out):
    base = C.log_axis_data(RUNS)
    out("軸推定（02L 方式）の 02L1 修正: 当てはめで共有された開き区間の重複を除き、当てはめと検証の添字の重なりを直接確認")
    out(f"  探索用の目安（合否ではない）: 検証の往復の軸のずれ ≤ {XA.MAX_AXIS_DEG}°、軸外の回転の割合 ≤ {XA.MAX_OFF_SHARE}")
    out("  残る限界（修正しない・明記）: 仮の区切りは窓全体の分位で決まる（検証の往復が閾値に影響。軸そのものには使わない）。"
        "全往復が同じ向きに反転していれば自己整合では屈曲の符号を確かめられない（外部の参照なし = 符号は探索用のまま）")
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
                out(f"      除いた重複 {e.get('fit_dup', '-')}・当てはめと検証の重なり {e.get('overlap', '-')}・符号の外部参照 "
                    f"{'なし（探索用）' if e.get('sign_reference') is None else e['sign_reference']}")
                out(f"      {trips}")
                out(f"      参考: 既存の基準軸との角度 {ref}（別のテイク由来。正解ではない）")


TK_TAKES = ("record_left_3_49798093", "record_right_3_49936109")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    new, old, old_mod, d = Path(argv[0]), Path(argv[1]), Path(argv[2]), Path(argv[3])
    d.mkdir(parents=True, exist_ok=True)
    jobs = [("1_repro_priority1.txt", lambda o: repro(o, old_mod)), ("2_lgrid_report.txt", lambda o: grid(o, new, old)),
            ("3_refpose_mock.txt", refpose), ("4_appside.txt", appside), ("7_axis_study.txt", axis)]
    for fn, job in jobs:
        lines = []
        job(lines.append)
        (d / fn).write_text(mask("\n".join(lines)) + "\n", encoding="utf8")
        print(f"written {fn} ({len(lines)} lines)")
    for src, fn in zip(argv[4:6], ("5_shallow_vs_sway.txt", "6_aux_cross_take.txt")):
        (d / fn).write_text(mask(Path(src).read_text(encoding="utf8")), encoding="utf8")
        print(f"written {fn}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
