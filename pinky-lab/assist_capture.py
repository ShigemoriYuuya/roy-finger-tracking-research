"""PINKY_WIP 02J (REVIEW_OPUS_5_5_02I 2): analysis entry for one 10 s calibration observation take.

The take uses the existing record method without replay (run_probe.ps1 record <hand>, 30 s, both Ranges,
nothing sent back to the driver) with the spoken cues of `cue_voice.ps1 calib <hand> -Log <new log>`. One take
per hand. The schedule is fixed in advance and never chosen afterwards. Zero is the probe's start tick (the
number at the end of the file name, GetTickCount64 read before the file is created):

        0 ms  cue "open and hold"
     3000 ms  cue "keep it open, get ready"        (the calibrator's 1.5 s preparation starts)
     4500 ms  cue "start"                          10 s window starts
    14500 ms  cue "open and hold"                  10 s window ends
    20000 ms  cue "hold"
    28000 ms  cue "end"; the probe ends the take at 30000 ms

02J (2.1): the main analysis uses each Range's own driver.ms (the time the driver built the skeleton, from the
same start) and keeps exactly the samples with driver.ms in [4500, 14500). Row t (the probe's polling time) is
shown for audit only; the two are never compared to pick the better one. Per Range, in file order: a row before
the first frame is "not yet received"; a repeated serial, a time or serial reversal, a missing or non-zero
`applied`, and non-zero refused / lapses / why are anomalies (the take is not a normal observation); frames
with the same driver.ms as the previous kept frame are dropped and the first one is the representative (one
time counts once, the elapsed time is never inflated); skipped serials are counted.

02J (2.2): the four keys hand x ring / pinky x R0 / R1 are always listed. The record's integrity, each finger's
calibration and "all four" are separate verdicts. A partial success is kept as partial; it is never promoted to
success and never discards another key's success. Nothing is saved to the real settings.

02J (2.3): the cue log must be the new per-run log of the calib branch (one CALIB BEGIN, hand, READY, one run
file that is this take, each cue once and in order, END complete). The start and stop cues must be requested
within +-300 ms of their schedule, measured on the same tick clock as the probe's start. This is the time of the
speech request, not of the voice or of the person's reaction. The window never moves.

Usage:  python -B assist_capture.py <record_<hand>_3_<start>.jsonl> --cue-log <cue log> [--json <out.json>]
        python -B assist_capture.py mock <folder> [--delay MS] [--hand left|right]
Offline only: it never starts the probe, the cue voice, SteamVR or the driver, and never writes a setting."""
import json
import math
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

import analyze as A
import assist_calib as C
import assist_core as K

PREP_CUE_MS, START_CUE_MS, STOP_CUE_MS = 3000, 4500, 14500
WINDOW = (START_CUE_MS, START_CUE_MS + C.MEASURE_MS)          # driver.ms [4500, 14500), fixed
assert PREP_CUE_MS + C.PREP_MS == START_CUE_MS and WINDOW[1] == STOP_CUE_MS
END_CUE_MS, RECORD_MS = 28000, 30000
CUES = ((0, "open"), (PREP_CUE_MS, "prep"), (START_CUE_MS, "start"), (STOP_CUE_MS, "stop"), (20000, "hold"),
        (END_CUE_MS, "end"))
TIMED = ("start", "stop")                 # |request - schedule| <= CUE_TOL_MS, early or late
CUE_TOL_MS = 300
END_T_MAX = RECORD_MS + 500               # end record t in [30000, 30500]
LAST_MIN = RECORD_MS - 500                # the last row t and each Range's last driver.ms >= 29500
OBSERVE = 1                               # channel.hpp Mode::Observe: the only mode of a record take
RANGES = ("0", "1")
NAME = re.compile(r"^record_(left|right)_3_(\d+)\.jsonl$")
MOCK = "synthetic-02J"                    # header mark of a synthetic mock log (tests only, never a real take)
TICK = 15.625                             # GetTickCount64 step used by the mock writer
WRAP = 1 << 32


def keys(hand):
    return [(hand, f, r) for f in K.FINGERS for r in RANGES]


def label(key):
    h, f, r = key
    return f"{K.HAND_LABEL[h]}{K.FINGER[f]['label']} R{r}"


def stage_of(t):
    i = t // 4000 if t < 24000 else 6
    return int(i) - 7


# ---------------------------------------------------------------- the record file
def check_record(path, meta, rows, end, problem):
    """Integrity of one record take (REVIEW_OPUS_5_5_02I 2.2). Returns (reasons, facts)."""
    reasons, facts = [], {}
    m = NAME.match(Path(path).name)
    if not m:
        reasons.append("ファイル名が record_<手>_3_<開始>.jsonl ではない")
    if problem:
        reasons.append(f"記録が不完全（{problem}）")
        return reasons, facts
    if meta.get("op") != "record":
        reasons.append(f"record 以外の記録（op {meta.get('op')}）。再生を伴う記録は使わない")
    if meta.get("hand") not in K.HANDS:
        reasons.append(f"手が不明（{meta.get('hand')}）")
    elif m and meta.get("hand") != m.group(1):
        reasons.append(f"ファイル名の手 {m.group(1)} と記録の手 {meta.get('hand')} が違う")
    if meta.get("mask") != 3:
        reasons.append(f"Range の指定が両方ではない（mask {meta.get('mask')}）")
    if meta.get("parent") != C.PARENT:
        reasons.append("骨の親表が想定と違う")
    if end.get("end") != "complete":
        reasons.append(f"終了記録が complete ではない（{end.get('end')}: {end.get('reason', '')}）")
    if not (isinstance(end.get("t"), (int, float)) and RECORD_MS <= end["t"] <= END_T_MAX):
        reasons.append(f"終了時刻 {end.get('t')} ms が 30 秒の記録として不正（{RECORD_MS}～{END_T_MAX} ms）")
    ts = [x.get("t") for x in rows]
    if not rows or not all(isinstance(t, (int, float)) and math.isfinite(t) for t in ts):
        reasons.append("行の時刻 t が欠けている")
        return reasons, facts
    if any(b < a for a, b in zip(ts, ts[1:])):
        reasons.append("行の時刻 t が逆行している")
    if not (LAST_MIN <= ts[-1] < RECORD_MS):
        reasons.append(f"最後の行が {ts[-1]} ms（{LAST_MIN} ms 以上 {RECORD_MS} ms 未満が必要）")
    modes = {x.get("mode") for x in rows}
    if modes != {OBSERVE}:
        reasons.append(f"Observe 以外のモードを含む（{sorted(map(str, modes))}）")
    if any(x.get("stage") != stage_of(x["t"]) for x in rows):
        reasons.append("段階番号が record の予定と合わない")
    ranges = end.get("ranges") or {}
    facts["end_t"], facts["rows"], facts["last_row_t"] = end.get("t"), len(rows), ts[-1]
    for r in RANGES:
        g = ranges.get(r)
        got = [x[f"driver{r}"] for x in rows if x.get(f"driver{r}")]
        if not g:
            reasons.append(f"終了記録に R{r} の情報がない")
            continue
        facts[f"R{r}_end"] = g
        if g.get("frames") != len(got):
            reasons.append(f"R{r} のフレーム数が終了記録 {g.get('frames')} と行 {len(got)} で違う")
        if not got:
            reasons.append(f"R{r} の記録が 1 件もない")
            continue
        if g.get("serial") != got[-1].get("serial"):
            reasons.append(f"R{r} の最後の serial が終了記録と違う")
        if g.get("released") or g.get("refused") or g.get("lapses") or g.get("why") or g.get("firstRefusedMs"):
            reasons.append(f"R{r} の終了記録に再生・拒否・期限切れの跡がある")
        last = got[-1].get("ms")
        if not (isinstance(last, (int, float)) and last >= LAST_MIN):
            reasons.append(f"R{r} の最後の取得時刻 {last} ms が {LAST_MIN} ms より前")
    return reasons, facts


def frames_of(rows, hand, device):
    """Frames by each Range's driver.ms, in file order, with the per-Range bookkeeping of 2.1. Returns
    (frames, per-Range facts, row t of each kept frame by (rng, ms))."""
    per = {r: {"before_first": 0, "rows_without": 0, "received": 0, "kept": 0, "same_ms": 0, "dup_serial": 0,
               "reversed": 0, "bad_stamp": 0, "applied_unknown": 0, "applied": 0, "refused_lapses": 0,
               "first_ms": None, "last_ms": None, "serials": []} for r in RANGES}
    frames, row_t, last, seen = [], {}, {}, {r: set() for r in RANGES}
    for x in rows:
        for r in RANGES:
            c, d = per[r], x.get(f"driver{r}")
            if not d:
                c["rows_without" if c["received"] else "before_first"] += 1
                continue
            c["received"] += 1
            ser, ms = d.get("serial"), d.get("ms")
            if (not isinstance(ser, int) or isinstance(ser, bool) or not isinstance(ms, (int, float))
                    or isinstance(ms, bool) or not math.isfinite(ms)):
                c["bad_stamp"] += 1
                continue
            if "applied" not in d:
                c["applied_unknown"] += 1
                continue
            if d["applied"] != 0:
                c["applied"] += 1
                continue
            if any(d.get(k) for k in ("refused", "lapses", "why")):
                c["refused_lapses"] += 1
                continue
            if ser in seen[r]:
                c["dup_serial"] += 1
                continue
            if r in last and (ms < last[r][0] or ser < last[r][1]):
                c["reversed"] += 1
                continue
            seen[r].add(ser)
            c["serials"].append((ser, ms))
            same = r in last and ms == last[r][0]
            last[r] = (ms, ser)
            if same:
                c["same_ms"] += 1             # the first frame at this ms is the representative
                continue
            c["kept"] += 1
            c["first_ms"] = ms if c["first_ms"] is None else c["first_ms"]
            c["last_ms"] = ms
            row_t[(r, ms)] = (x["t"], ser)
            frames.append(C.Frame(float(ms), hand, r, d.get("raw") or {}, d.get("sent") or {}, device, None, ser))
    for r, c in per.items():
        win = [(s, ms) for s, ms in c.pop("serials") if WINDOW[0] <= ms < WINDOW[1]]
        ks = sorted(s for s, _ in win)
        c["window_received"] = len(win)
        c["window_kept"] = sum(1 for f in frames if f.rng == r and WINDOW[0] <= f.t < WINDOW[1])
        c["window_missing_serials"] = sum(b - a - 1 for a, b in zip(ks, ks[1:]) if b > a + 1)
        kept = sorted((f.t, f.serial) for f in frames if f.rng == r and WINDOW[0] <= f.t < WINDOW[1])
        c["window_first"] = None if not kept else {"ms": kept[0][0], "serial": kept[0][1],
                                                   "row_t": row_t[(r, kept[0][0])][0]}
        c["window_last"] = None if not kept else {"ms": kept[-1][0], "serial": kept[-1][1],
                                                  "row_t": row_t[(r, kept[-1][0])][0]}
        # audit only: kept frames whose row t would put them on the other side of a window edge
        c["row_t_disagrees"] = sum(1 for f in frames if f.rng == r and
                                   (WINDOW[0] <= f.t < WINDOW[1]) != (WINDOW[0] <= row_t[(r, f.t)][0] < WINDOW[1]))
    return frames, per, row_t


ANOMALIES = {"bad_stamp": "時刻・serial の欠け", "applied_unknown": "applied 不明", "applied": "applied 非ゼロ",
             "refused_lapses": "拒否・期限切れの記録", "dup_serial": "同じ serial の重複", "reversed": "時刻・serial の逆行"}


# ---------------------------------------------------------------- the cue log of the calib branch
LINE = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}) tick=(\d+) (.*)$")


def signed(tick, start):
    """Tick (32-bit, Environment.TickCount) minus the probe's start (64-bit) in ms, across the 32-bit wrap."""
    d = (int(tick) - int(start)) % WRAP
    return d - WRAP if d >= WRAP // 2 else d


def read_cue_log(path, take_name, hand):
    """Check one per-run cue log of `cue_voice.ps1 calib` against this take. Returns (ok, facts, reasons)."""
    reasons, facts, events = [], {}, []
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError as e:
        return False, facts, [f"合図の記録を読めない（{e.__class__.__name__}）"]
    for line in text.splitlines():
        if not line.strip():
            continue
        m = LINE.match(line.strip())
        if not m:
            reasons.append("合図の記録に calib 形式でない行がある（他の合図モードや古い記録の混入）")
            continue
        events.append((m.group(1), int(m.group(2)), m.group(3)))
    if not events:
        return False, facts, reasons or ["合図の記録が空"]

    def only(prefix, what):
        hit = [(i, e) for i, e in enumerate(events) if e[2].startswith(prefix)]
        if len(hit) != 1:
            reasons.append(f"合図の記録の{what}が {len(hit)} 回（1 回だけが正常）")
        return hit[0] if hit else (None, None)

    _, begin = only("CALIB BEGIN", "開始（CALIB BEGIN）")
    if begin:
        m = re.search(r"hand=(\w+)", begin[2])
        if not m or m.group(1) != hand:
            reasons.append(f"合図の手（{m.group(1) if m else '不明'}）が記録の手（{hand}）と違う")
    i_ready, ready = only("READY", "準備完了（READY）")
    _, created = only("run file created", "記録ファイル")
    start = None
    if created:
        m = re.match(r"run file created \((\S+)\) start=(\d+)", created[2])
        if not m or m.group(1) != take_name:
            reasons.append(f"合図の記録が別の記録ファイルのもの（{m.group(1) if m else created[2]}）")
        else:
            start = int(m.group(2))
            n = NAME.match(take_name)
            if not n or int(n.group(2)) != start:
                reasons.append("合図の記録の開始時刻がファイル名と合わない")
    for bad, why in (("REFUSED", "合図側が記録を拒否した"), ("PROBE SIDE STOPPED", "計測側が途中で止まった"),
                     ("CUE SIDE STOPPED", "合図が途中で止まった")):
        for e in events:
            if e[2].startswith(bad):
                reasons.append(f"{why}（{e[2][:80]}）")
    m = [e for e in events if e[2].startswith("run file detected")]
    if m and start is not None:
        facts["detect_ms"] = signed(m[0][1], start)
    if ready and start is not None:
        facts["ready_before_start_ms"] = -signed(ready[1], start)
        if signed(ready[1], start) >= 0:
            reasons.append("準備完了の案内より前に計測が始まっていた（説明中の開始）")
    cue_re = re.compile(r"^cue (\d+) ms request ")
    got = [(i, int(cue_re.match(e[2]).group(1)), e[1]) for i, e in enumerate(events) if cue_re.match(e[2])]
    sched = dict(CUES)
    order = [ms for _, ms, _ in got]
    for ms in sorted(set(order)):
        if ms not in sched:
            reasons.append(f"予定にない合図 {ms} ms")
        elif order.count(ms) > 1:
            reasons.append(f"合図 {ms} ms（{sched[ms]}）が {order.count(ms)} 回ある")
    if order != sorted(order) or any(signed(b[2], a[2]) < 0 for a, b in zip(got, got[1:])):
        reasons.append("合図の順序が予定と違う")
    if i_ready is not None and any(i < i_ready for i, _, _ in got):
        reasons.append("準備完了の案内より前に合図がある")
    for ms, name in CUES:
        hit = [g for g in got if g[1] == ms]
        if not hit:
            reasons.append(f"合図 {ms} ms（{name}）が記録にない")
            continue
        if start is None:
            continue
        late = signed(hit[0][2], start) - ms
        facts[f"cue_{name}_ms"] = late
        if name in TIMED and abs(late) > CUE_TOL_MS:
            reasons.append(f"合図 {ms} ms（{name}）が{'早' if late < 0 else '遅'}く {abs(late)} ms ずれた"
                           f"（許容 ±{CUE_TOL_MS} ms、窓は動かさない）")
    i_end, end = only("END complete", "正常終了（END complete）")
    if end and i_end != len(events) - 1:
        reasons.append("正常終了の後に記録がある")
    return not reasons, facts, reasons


# ---------------------------------------------------------------- one take
def analyze_take(path, cue_log=None, axis=None, runs=None):
    """One take -> result dict. The window is fixed on driver.ms; it is never shifted, widened or stitched."""
    path = Path(path)
    meta, rows, end, problem = A.load(path)
    meta, end = meta or {}, end or {}
    res = {"file": path.name, "window_ms": list(WINDOW), "clock": "driver.ms", "hand": meta.get("hand"),
           "mock": meta.get("mock") == MOCK, "record_ok": False, "cue_ok": False, "results": {},
           "complete4": False, "valid": False, "accepted": False, "partial": [], "status": ""}
    rec_reasons, facts = check_record(path, meta, rows, end, problem)
    res["record"] = facts
    hand = meta.get("hand")
    if hand not in K.HANDS or problem:
        res.update(record_reasons=rec_reasons, cue_reasons=[], status="記録として無効")
        return res
    device = C.SYN_DEVICE if res["mock"] else C.LOG_DEVICE
    if axis is None:
        axis = C.syn_axis_data() if res["mock"] else C.log_axis_data(runs or Path(__file__).resolve().parent / "runs")
    frames, per, row_t = frames_of(rows, hand, device)
    for r, c in per.items():
        for k, text in ANOMALIES.items():
            if c[k]:
                rec_reasons.append(f"R{r}: {text} {c[k]} 件（正常な観測としない）")
    res["ranges"] = per
    # the calibrator on the probe's clock: preparation from the 3 s cue, then exactly the fixed 10 s
    clock = C.Clock(float(PREP_CUE_MS))
    cal = C.Calibrator((hand,), axis, clock).start()
    cal.feed([f for f in frames if f.t < START_CUE_MS])
    clock.advance(C.PREP_MS)
    cal.feed([f for f in frames if f.t >= START_CUE_MS])
    clock.advance(C.MEASURE_MS)
    cal.tick()
    res["lost"] = sorted(f"R{r}" for h, r in cal.lost if r is not None)
    for key in keys(hand):
        v = cal.results.get(key)
        b = cal.data.get(key) or {"t": [], "bad_common": 0, "bad_finger": 0}
        used = {"used": len(b["t"]), "excluded_shared": b["bad_common"], "excluded_finger": b["bad_finger"],
                "first_ms": b["t"][0] if b["t"] else None, "last_ms": b["t"][-1] if b["t"] else None,
                "first_row_t": row_t[(key[2], b["t"][0])][0] if b["t"] else None,
                "last_row_t": row_t[(key[2], b["t"][-1])][0] if b["t"] else None,
                "in_window": per[key[2]]["window_kept"]}
        if v is None:
            res["results"]["|".join(key)] = dict(used, ok=False, why=["この指・Range の入力が窓内に 1 件もない"],
                                                 cycles=0, C={}, sent_gap_deg={}, repro=None, release=None)
            continue
        q = v.get("profile", {}).get("quality", {})
        joints = v.get("joints") or q.get("joints") or {}
        res["results"]["|".join(key)] = dict(
            used, ok=v["ok"], why=[C.FAIL_TEXT.get(w, w) for w in v["why"]], cycles=v.get("cycles", 0),
            C={j: round(d["C"], 2) for j, d in joints.items()},
            sent_gap_deg={j: round(d["sent_gap"], 3) for j, d in joints.items()},
            repro=None if v.get("repro") is None else round(v["repro"], 3),
            release=None if v.get("release") is None else round(v["release"], 3))
    cue_reasons = []
    if cue_log:
        ok, cf, cue_reasons = read_cue_log(cue_log, path.name, hand)
        res["cue"] = cf
    else:
        cue_reasons = ["合図の記録（-Log）がない: 合図の時刻を確認できない"]
    res.update(record_reasons=rec_reasons, cue_reasons=cue_reasons, record_ok=not rec_reasons,
               cue_ok=not cue_reasons)
    oks = [k for k, v in res["results"].items() if v["ok"]]
    res["complete4"] = len(oks) == 4
    res["valid"] = res["record_ok"] and res["cue_ok"]
    res["accepted"] = res["valid"] and res["complete4"]
    res["partial"] = [] if res["complete4"] else oks
    res["status"] = ("観測として無効（記録・合図の異常）" if not res["valid"] else
                     "成立（4 組すべて）" if res["complete4"] else
                     ("部分成立（" + "・".join(label(tuple(k.split("|"))) for k in oks) + " のみ）") if oks else
                     "校正不成立（4 組とも不合格）")
    return res


def report(res, out=print):
    out(f"take {res['file']}  hand {res.get('hand')}  fixed window driver.ms [{WINDOW[0]}, {WINDOW[1]}) ms"
        f"{'  (synthetic mock, not a real take)' if res.get('mock') else ''}")
    for r, c in (res.get("ranges") or {}).items():
        a, b = c["window_first"], c["window_last"]
        out(f"  R{r}: received {c['received']} (before the first {c['before_first']} rows, rows without "
            f"{c['rows_without']}); same ms dropped {c['same_ms']}; in window received {c['window_received']}, "
            f"kept {c['window_kept']}, missing serials {c['window_missing_serials']}; "
            + (f"first {a['ms']:.0f} ms (serial {a['serial']}, row t {a['row_t']}), last {b['ms']:.0f} ms "
               f"(serial {b['serial']}, row t {b['row_t']}); row t disagrees {c['row_t_disagrees']}" if a else
               "nothing in the window")
            + "".join(f"; {ANOMALIES[k]} {c[k]}" for k in ANOMALIES if c[k]))
    if "cue" in res:
        out("  cue request vs schedule (ms): " + ", ".join(f"{k[4:-3]} {v:+d}" for k, v in res["cue"].items()
                                                          if k.startswith("cue_"))
            + (f"; file detected +{res['cue']['detect_ms']} ms" if "detect_ms" in res["cue"] else ""))
    for k, v in res["results"].items():
        name = label(tuple(k.split("|")))
        span = (f"used {v['used']}/{v['in_window']} {v['first_ms']:.0f}-{v['last_ms']:.0f} ms"
                if v["used"] else f"used 0/{v['in_window']}")
        if v["ok"]:
            out(f"  {name}: 合格  往復 {v['cycles']}  {span}  C " + "/".join(f"{c:.1f}" for c in v["C"].values())
                + "°  raw-sent 端点差 " + "/".join(f"{g:.2f}" for g in v["sent_gap_deg"].values()) + "°"
                + f"  再現差 {v['repro']:+.3f}  開放差 {v['release']:+.3f}")
        else:
            out(f"  {name}: 不合格（{'・'.join(v['why'])}）  往復 {v['cycles']}  {span}")
    out(f"  record: {'ok' if res['record_ok'] else 'NG'}"
        + ("" if res["record_ok"] else "  " + " / ".join(res.get("record_reasons", []))))
    out(f"  cue:    {'ok' if res['cue_ok'] else 'NG'}"
        + ("" if res["cue_ok"] else "  " + " / ".join(res.get("cue_reasons", []))))
    out(f"  verdict: {res['status']}  (accepted {'yes' if res['accepted'] else 'no'})")


# ---------------------------------------------------------------- synthetic mock take (tests and the procedure)
def tick_of(x):
    return int(math.floor(x / TICK) * TICK)


def mock_body(hand="left", delay=0., seed=7, period=2800, n=3, drop=(), cut_ms=RECORD_MS, end="complete",
              missing_range=None, bad_finger=None, nan=None, applied=None, reverse_at=None, dup_at=None,
              lapse_at=None, end_t=None):
    """Header, rows and end record of one synthetic record take in the probe's own format (mode 1, stage and age
    of the record schedule, driver.ms from the same start with a 15.6 ms tick, end record with ranges). Open
    hold, open / close from the start cue (+ delay), then open hold."""
    track = C.cycles(period=period, start=START_CUE_MS + delay, n=n)
    fs = {(hand, f): C.FingerSim(track=track, deficit="linear") for f in K.FINGERS}
    st = C.SyntheticStream(fs, hands=(hand,), seed=seed, rng=RANGES, drop=drop, start=11.)
    rows = [{"t": 0, "stage": -7, "age": 0, "mode": OBSERVE, "animation": {"error": 0, "curl": None},
             "device": {"error": 0, "curl": None}, "app0": None, "app1": None}]
    by_t = {}
    bad = set(K.FINGER[bad_finger]["chain"]) | {K.FINGER[bad_finger]["aux"]} if bad_finger else set()
    for f in st.frames_until(cut_ms - 20):
        if missing_range == f.rng:
            continue
        rt = tick_of(f.t + 4)
        row = by_t.setdefault(f.serial, {"t": rt, "stage": stage_of(rt), "age": rt - 4000 * min(6, rt // 4000),
                                         "mode": OBSERVE, "animation": {"error": 0, "curl": None},
                                         "device": {"error": 0, "curl": None}, "app0": None, "app1": None})
        raw, sent = dict(f.raw), dict(f.sent)
        for b in bad:
            raw[b] = sent[b] = None
        if nan and nan[1] <= f.t < nan[2]:
            j = K.FINGER[nan[0]]["chain"][-1]
            raw[j] = [float("nan")] + list(raw[j][1:])
        d = {"ms": tick_of(f.t), "serial": f.serial, "applied": 0, "saved": 0, "refused": 0, "lapses": 0, "why": 0,
             "refusedMs": None, "raw": raw, "sent": sent}
        if applied and applied[0] <= f.t < applied[1] and f.rng == applied[3]:
            if applied[2] is None:
                del d["applied"]
            else:
                d["applied"] = applied[2]
        if lapse_at and lapse_at <= f.t < lapse_at + 11 and f.rng == "0":
            d["lapses"] = 1
        row[f"driver{f.rng}"] = d
    body = [by_t[s] for s in sorted(by_t)]
    if reverse_at:                                     # one Range's driver.ms goes back in file order
        i = next(i for i, x in enumerate(body) if x["t"] >= reverse_at and "driver1" in x)
        body[i]["driver1"]["ms"] = body[i - 3]["driver1"]["ms"] - 16
    if dup_at:                                         # the same serial written twice
        i = next(i for i, x in enumerate(body) if x["t"] >= dup_at and "driver0" in x)
        body[i + 1]["driver0"] = dict(body[i]["driver0"])
    body = rows + body
    header = {"op": "record", "hand": hand, "mask": 3, "parent": C.PARENT, "mock": MOCK}
    ranges = {}
    for r in RANGES:
        got = [x[f"driver{r}"] for x in body if x.get(f"driver{r}")]
        ranges[r] = {"frames": len(got), "released": False, "refused": 0, "lapses": int(any(g["lapses"] for g in got)),
                     "why": 0, "serial": got[-1]["serial"] if got else 0, "firstRefusedMs": None}
    tail = None
    if end:
        tail = {"end": end, "t": end_t if end_t is not None else cut_ms, "rows": len(body), "ranges": ranges}
        if end != "complete":
            tail["reason"] = "synthetic stop"
    return header, body, tail


def write_log(path, header, body, tail):
    with open(path, "w", encoding="utf8", newline="\n") as fh:
        fh.write(dumps(header) + "\n")
        for r in body:
            fh.write(dumps(r) + "\n")
        if tail:
            fh.write(dumps(tail) + "\n")


def dumps(x):
    """Compact JSON like the probe writes it ({"end":"complete"...}; the cue script matches that text)."""
    return json.dumps(x, separators=(",", ":"))


def mock_cue_log(path, take_name, hand, start, late=None, drop=(), dup=(), extra=(), ready_after=-5000,
                 end_line=True, begin_hand=None):
    """A cue log in the calib branch's format for one take (tests). late: {cue name: ms off schedule}."""
    late = late or {}
    zero = datetime(2026, 12, 13, 10, 0, 0)
    lines = []

    def add(rel, what):
        tick = (start + rel) % WRAP
        lines.append(((zero + timedelta(milliseconds=rel)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3], tick, what))

    add(-9000, f"CALIB BEGIN hand={begin_hand or hand} log={Path(path).name}")
    add(-8990, "explanation start")
    add(ready_after - 10, "explanation end")
    add(ready_after, "READY: start run_probe.ps1 record only after the author has formed the open pose")
    add(2, f"run file created ({take_name}) start={start}")
    add(20, "run file detected +20 ms after the probe start")
    for ms, name in CUES:
        if name in drop:
            continue
        rel = max(20, ms) + late.get(name, 0)
        for _ in range(2 if name in dup else 1):
            add(rel, f"cue {ms} ms request +{rel} ms: {name}")
    for rel, what in extra:
        add(rel, what)
    if end_line:
        add(30100, "END complete: the probe wrote its complete end record")
    lines.sort(key=lambda x: x[0])
    Path(path).write_text("".join(f"{w} tick={t} {e}\n" for w, t, e in lines), encoding="utf8")
    return Path(path)


def mock_take(folder, hand="left", start=4000000, cue=None, **kw):
    """Write a mock record log + cue log in `folder` (never the real runs folder). Returns (log, cue log)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"record_{hand}_3_{start}.jsonl"
    p = folder / name
    write_log(p, *mock_body(hand=hand, **kw))
    c = mock_cue_log(folder / f"cue_{hand}_{start}.log", name, hand, start, **(cue or {}))
    return p, c


# ---------------------------------------------------------------- entry
USAGE = __doc__.split("Usage:")[1].split("Offline")[0]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] == "mock":
        if len(argv) < 2:
            raise SystemExit(USAGE)
        kw, i = {}, 2
        while i < len(argv):
            if argv[i] == "--delay":
                kw["delay"] = float(argv[i + 1])
            elif argv[i] == "--hand":
                kw["hand"] = argv[i + 1]
            else:
                raise SystemExit(f"unknown option {argv[i]}\n{USAGE}")
            i += 2
        print(*mock_take(argv[1], **kw))
        return 0
    flags = [a for a in argv if a.startswith("--")]
    unknown = set(flags) - {"--cue-log", "--json"}
    if unknown:
        raise SystemExit(f"refused: {sorted(unknown)} (the window is fixed; no window, offset or start option)\n{USAGE}")
    opts, files, i = {}, [], 0
    while i < len(argv):
        if argv[i].startswith("--"):
            if i + 1 >= len(argv):
                raise SystemExit(f"refused: {argv[i]} needs a value\n{USAGE}")
            opts[argv[i]] = argv[i + 1]
            i += 2
        else:
            files.append(argv[i])
            i += 1
    if len(files) != 1:
        raise SystemExit(f"refused: give exactly one take (got {len(files)}); takes are never stitched\n{USAGE}")
    res = analyze_take(files[0], cue_log=opts.get("--cue-log"))
    report(res)
    if "--json" in opts:
        Path(opts["--json"]).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf8")
    return 0 if res["accepted"] else 1


if __name__ == "__main__":
    sys.exit(main())
