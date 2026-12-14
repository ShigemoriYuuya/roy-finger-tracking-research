"""PINKY_WIP 02L1 (REVIEW_OPUS_5_5_02L 4.1): the Python side of the read-only reference pose reader.

  python -B assist_refpose.py check <reader json> ...     validate and summarise refpose output (mock or later live)
  python -B assist_refpose.py appside                     app-side R1 (app1) against driver R1 raw / sent, stored takes

check: the file must be the reader's own format; the statuses are recomputed here independently of the C++
(missing reference, abnormal value, every joint identical, Fist = OpenHand, wrong hand, source switch, bone count,
parent table, parent / model space). Fist and GripLimit are reported as the rotation of joints 22 / 23 / 24 from
OpenHand in the parent space. A read Fist is a comparison candidate for R1 only: never the target T by itself.

appside: in the existing record takes every row holds the probe's app-side GetSkeletalBoneData(Parent,
WithoutController) ('app1') and the driver's R1 frame ('driver1' raw / sent) of the same row. They are read at
different times (the row time t and the driver frame's ms), so the correspondence is judged in still stretches
only (the driver raw of the joint moved < 0.5 deg within +-100 ms); during motion no exact match is assumed.
Read only; nothing is written.
"""
import json
import math
import sys
from pathlib import Path
from statistics import median

import analyze as A
import assist_calib as C

HERE = Path(__file__).resolve().parent
RUNS = HERE / "runs"
KEPT = ["0", "1", "21", "22", "23", "24", "25", "30"]
CHAIN = ["21", "22", "23", "24", "25"]
FLEX = ["22", "23", "24"]
POSES = ("BindPose", "OpenHand", "Fist", "GripLimit")
ROLE = {"left": 1, "right": 2}
SAME_DEG, MODEL_TOL = .5, .5
STILL_DEG, STILL_MS = .5, 100
APP_TAKES = ("record_left_3_49798093", "record_right_3_49936109", "record_left_3_50233093",
             "record_left_3_50292281", "record_right_3_50359859", "record_right_3_50414062")


def finite_unit(b):
    if b is None or len(b) != 7 or not all(isinstance(x, (int, float)) and math.isfinite(x) for x in b):
        return False
    return abs(math.hypot(*b[3:]) - 1) < 1e-3 and all(abs(x) < 1 for x in b[:3])


def model_of(par, i):
    """Model-space [x, y, z, w, qx, qy, qz] of bone i from parent-space bones (ancestors must be present)."""
    p = C.PARENT[i]
    if p < 0:
        return par[str(i)]
    return A.compose(model_of(par, p), par[str(i)])


def load(path):
    """(report, problems): problems are format problems (the file is then not used at all)."""
    try:
        r = json.loads(Path(path).read_text(encoding="utf8"))
    except (OSError, ValueError) as e:
        return None, [f"読めない（{e.__class__.__name__}）"]
    probs = []
    if r.get("tool") != "refpose" or r.get("version") != "02L1":
        probs.append("refpose 02L1 の出力ではない")
    if [str(b) for b in r.get("bones", [])] != KEPT:
        probs.append("骨の一覧が違う")
    if r.get("side") not in ROLE:
        probs.append("手が不明")
    if "units" not in r:
        probs.append("単位の記載がない")
    return r, probs


def recheck(r):
    """{pose: 'ok' or '未評価: ...'} recomputed from the values (independent of the reader's own statuses)."""
    out = {}
    if r.get("start_error"):
        return {p: "未評価: 読み取り開始できない" for p in POSES}
    frame = []
    b, a = r.get("origin_before") or {}, r.get("origin_after") or {}
    if not b.get("ok") or b.get("role") != ROLE.get(r.get("side")):
        frame.append("入力元の手")
    if not r.get("same_origin"):
        frame.append("入力元の切替")
    if r.get("bone_count") != 31:
        frame.append("骨数")
    if r.get("parent") != C.PARENT:
        frame.append("親表")
    reads = {}
    for p in POSES:
        for sp in ("Parent", "Model"):
            rd = (r.get("poses", {}).get(p) or {}).get(sp)
            if not rd or rd.get("error") != 0 or not rd.get("bones"):
                reads[(p, sp)] = "取得できない"
                continue
            bs = rd["bones"]
            if not all(finite_unit(bs.get(k)) for k in KEPT):
                reads[(p, sp)] = "異常値"
                continue
            if all(bs[k] == bs[CHAIN[0]] for k in CHAIN):
                reads[(p, sp)] = "全関節が同じ値"
                continue
            reads[(p, sp)] = "ok"
    for p in POSES:
        why = None if reads.get((p, "Parent")) == "ok" else reads.get((p, "Parent"), "読み取りなし")
        if why is None and reads.get((p, "Model")) == "ok":
            par, mod = r["poses"][p]["Parent"]["bones"], r["poses"][p]["Model"]["bones"]
            for k in KEPT:
                m = model_of(par, int(k))
                if math.dist(m[:3], mod[k][:3]) * 1000 > MODEL_TOL or A.dist(m[3:], mod[k][3:]) > MODEL_TOL:
                    why = "親空間とモデル空間が整合しない"
                    break
        if why is None and p in ("Fist", "GripLimit") and reads.get(("OpenHand", "Parent")) == "ok":
            fl = flex(r, p)
            if max(fl.values()) < SAME_DEG:
                why = "OpenHand と同じ姿勢"
        if why is None and frame:
            why = "入力元・骨数・親表の確認が通らない（" + "・".join(frame) + "）"
        out[p] = "ok" if why is None else "未評価: " + why
    return out


def flex(r, pose):
    """Rotation (deg) of joints 22 / 23 / 24 from OpenHand to `pose`, parent space."""
    o = r["poses"]["OpenHand"]["Parent"]["bones"]
    q = r["poses"][pose]["Parent"]["bones"]
    return {j: A.dist(o[j][3:], q[j][3:]) for j in FLEX}


def check(paths, out=print):
    for path in paths:
        r, probs = load(path)
        name = Path(path).name
        if probs:
            out(f"{name}: 使わない（{'; '.join(probs)}）")
            continue
        if r.get("mode") == "dynamic":
            rows = r.get("rows") or []
            out(f"{name}: 動的 {r['source']}・{r['side']} 手・{len(rows)} 行"
                + (f"、{rows[0]['t']}～{rows[-1]['t']} ms、R0 欠け {sum(1 for x in rows if not x['r0'])}・"
                   f"R1 欠け {sum(1 for x in rows if not x['r1'])}" if rows else "")
                + (f"・開始できない: {r['start_error']}" if r.get("start_error") else "")
                + (f"  注記: {'; '.join(r['notes'])}" if r.get("notes") else ""))
            continue
        mine = recheck(r)
        theirs = r.get("status", {})
        agree = all((mine[p] == "ok") == (theirs.get(p) == "ok") for p in POSES) if theirs else not r.get("poses")
        out(f"{name}: 入力 {r['source']}・{r['side']} 手・骨数 {r.get('bone_count')}・親表 "
            f"{'一致' if r.get('parent_ok') else '不一致'}・入力元 {'同じ' if r.get('same_origin') else '切替/不明'}"
            f"（種類 {r['origin_before'].get('type') or '-'}）" + (f"・開始できない: {r['start_error']}" if r.get("start_error") else ""))
        for p in POSES:
            extra = ""
            if mine[p] == "ok" and p in ("Fist", "GripLimit"):
                extra = "  OpenHand からの回転 " + " / ".join(f"{j} {v:.1f}°" for j, v in flex(r, p).items())
            if p in r.get("model_err_mm", {}):
                extra += f"  親→モデルの差 {r['model_err_mm'][p]:.3f} mm / {r['model_err_deg'][p]:.3f}°"
            out(f"    {p:9s} 読み取り器 {theirs.get(p, '-')} ／ 再計算 {mine[p]}{extra}")
        out(f"    読み取り器と再計算の判定: {'一致' if agree else '不一致'}" + (
            f"  注記: {'; '.join(r['notes'])}" if r.get("notes") else ""))


# ---------------------------------------------------------------- app side vs driver, stored takes
def appside(names=APP_TAKES, out=print, joints=("22", "23", "24", "30")):
    out("app1（アプリ側 GetSkeletalBoneData 親空間・コントローラーなし）と driver1（ドライバーの R1 raw / sent）の対応。"
        f"静止 = その関節の driver raw が ±{STILL_MS} ms で {STILL_DEG}° 未満の変化。角度は四元数の差（°）、位置は mm")
    for name in names:
        p = RUNS / f"{name}.jsonl"
        if not p.is_file():
            out(f"  {name}: なし（未評価）")
            continue
        meta, rows, _, problem = A.load(p)
        if problem:
            out(f"  {name}: 使えない（{problem}）")
            continue
        rs = [x for x in rows if x.get("app1") and x.get("driver1") and x["driver1"].get("applied") == 0]
        lag = [x["t"] - x["driver1"]["ms"] for x in rs]
        out(f"  {name}（{meta.get('hand')}）: 行 {len(rs)}、行の時刻 − ドライバーの取得時刻 中央値 {median(lag):.0f} ms"
            f"（{min(lag):.0f}～{max(lag):.0f}）")
        ms = [x["driver1"]["ms"] for x in rs]
        for j in joints:
            still = {"sent": [], "raw": [], "same": 0, "n": 0}
            moving = {"sent": [], "raw": []}
            lo = 0
            for i, x in enumerate(rs):
                a, s, w = x["app1"].get(j), x["driver1"]["sent"].get(j), x["driver1"]["raw"].get(j)
                if not (finite_unit(a) and finite_unit(s) and finite_unit(w)):
                    continue
                while ms[lo] < ms[i] - STILL_MS:
                    lo += 1
                hi = i
                while hi + 1 < len(rs) and ms[hi + 1] <= ms[i] + STILL_MS:
                    hi += 1
                near = [rs[k]["driver1"]["raw"].get(j) for k in range(lo, hi + 1)]
                st = all(finite_unit(y) and A.dist(y[3:], w[3:]) < STILL_DEG for y in near)
                d_sent, d_raw = A.dist(a[3:], s[3:]), A.dist(a[3:], w[3:])
                if st:
                    still["sent"].append(d_sent)
                    still["raw"].append(d_raw)
                    still["n"] += 1
                    still["same"] += a == s
                else:
                    moving["sent"].append(d_sent)
                    moving["raw"].append(d_raw)

            def q(v):
                if not v:
                    return "-"
                v = sorted(v)
                return f"中央値 {median(v):.3f}・p95 {v[max(0, math.ceil(.95 * len(v)) - 1)]:.3f}・最大 {v[-1]:.3f}"
            out(f"    関節 {j}: 静止 {still['n']} 行 app1−sent {q(still['sent'])}（7 値とも同じ {still['same']}）"
                f" ／ app1−raw {q(still['raw'])} ／ 動作中 {len(moving['sent'])} 行 app1−sent {q(moving['sent'])}"
                f"・app1−raw {q(moving['raw'])}")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["check"] and len(argv) > 1:
        check(argv[1:])
        return 0
    if argv[:1] == ["appside"]:
        appside()
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
