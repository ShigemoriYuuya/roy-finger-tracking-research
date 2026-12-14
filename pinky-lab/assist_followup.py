"""PINKY_WIP 02K1 (REVIEW_OPUS_5_5_02J_DEVICE 3): offline follow-up of the two 02J device takes. Diagnostic only.

Nothing here decides, rescues or stores a calibration, changes a gate, or touches a device. Every value comes from
the same input, axes, window, same-ms representative, visits and gates as `assist_capture.analyze_take` (02J):
the calibrator is run through `assist_opencheck.calibrate_take`, and the per-visit values below are rebuilt from
the calibrator's own buffers with its own `detect` / `idx` / `settled`, then checked against the calibrator's
per-joint numbers (`rebuild` raises if they differ).

1. fixed:     the 8 verdicts again, compared with the committed 02J JSON (ok, reasons, cycles, rounded values).
2. joints:    per joint C, sigma open / closed, SNR, joint repro, the largest raw-sent endpoint gap with the round
              trip and side it came from, each gate, unrounded, and which gate failed. A joint repro that the
              calibrator does not judge (its SNR check comes first) is shown as 'not judged'.
3. visits:    per endpoint visit of the listed pairs: driver ms, dwell, samples, raw spread, raw drift, the CURRENT
              gap (median of sent - median of raw over the second half of each part) and, separately, the median
              of the same-time differences in the first and second halves and in the last 50 ms (which already
              contains the start of leaving the end); the share of samples equal to the most common raw value;
              a diagnostic class from the second half only (MOVING / SHRINKS / PERSISTS / WITHIN / SHORT). The
              class thresholds are for this report only and are not gates.
4. reference: the two fixed open-hold windows of 02K 4.1 for all 8 pairs (only pairs with a calibration are
              candidates), with exclusions, valid counts, time range, received / same-ms / missing serials, raw
              and sent compared at the same times, and the window-to-window difference (same grip, short time).
"""
import json
import math
import re
import sys
from pathlib import Path
from statistics import median

import analyze as A
import assist_calib as C
import assist_capture as CP
import assist_core as K
import assist_opencheck as OC

HERE = Path(__file__).resolve().parent
EVID = HERE.parent / "reports" / "evidence" / "OPUS_5_5_02J"
TAKES = (("left", "runs/record_left_3_49798093.jsonl", "runs/cue_calib_left_02j.log", "5_calib_left_49798093.json"),
         ("right", "runs/record_right_3_49936109.jsonl", "runs/cue_calib_right_02j.log",
          "5_calib_right_49936109.json"))
# diagnostic thresholds of the visit classes (this report only; never a calibration gate)
MOVE_DEG = 2.0           # raw drift across the second half of a part >= this: the finger is still moving
SHRINK = .5              # |same-time gap, 2nd half| <= SHRINK x |1st half| (1st half over the limit): shrinks
MIN_HALF = 5             # fewer samples in a half of a part: not enough to tell
END_MS = 50.             # the 'end' of a visit: its last part's samples in the last END_MS of driver time
HOLD_SHARE = .9          # reference window: share of samples inside the calibration's open zone for a clear hold


def mad(xs):
    if not xs:
        return None
    m = median(xs)
    return 1.4826 * median(abs(x - m) for x in xs)


def rnd(x, n=3):
    return None if x is None else round(x, n)


def limits(Cj):
    return {"MIN_C": C.MIN_C, "snr_min_sigma": None, "MAX_REL": C.MAX_REL,
            "sent_limit": C.MAX_REL * max(Cj, C.MIN_C)}


# ---------------------------------------------------------------- 1. fixed verdicts
def fixed(path, cue_log, json_path):
    """Re-run the 02J judgement and compare with the committed JSON. Returns (result, list of differences)."""
    res = CP.analyze_take(path, cue_log=cue_log)
    old = json.loads(Path(json_path).read_text(encoding="utf-8"))
    diffs = []
    for k in ("mock", "record_ok", "cue_ok", "valid", "complete4", "accepted", "partial", "status", "lost",
              "window_ms", "clock"):
        if res.get(k) != old.get(k):
            diffs.append(f"{k}: {old.get(k)!r} -> {res.get(k)!r}")
    for k, v in old["results"].items():
        n = res["results"].get(k, {})
        for f in ("ok", "why", "cycles", "C", "sent_gap_deg", "repro", "release", "used", "first_ms", "last_ms"):
            if n.get(f) != v.get(f):
                diffs.append(f"{k}.{f}: {v.get(f)!r} -> {n.get(f)!r}")
    if set(res["results"]) != set(old["results"]):
        diffs.append("pair keys differ")
    return res, diffs


# ---------------------------------------------------------------- 2. per joint, rebuilt from the buffers
def rebuild(cal, key):
    """Per-visit and per-joint values of one pair, with the calibrator's own visit detection. Returns None when
    the calibrator stopped before the endpoint step (few cycles, no axis, ...)."""
    b, v = cal.data.get(key), cal.results.get(key)
    if not b or not v or not b["s"]:
        return None
    visits, cyc, info = C.detect(b["t"], b["s"], b["seg_of"])
    if len(cyc) < C.MIN_CYCLES or info.get("range", 0) < C.MIN_C:
        return None
    finger = key[1]
    joints = K.FINGER[finger]["joints"]
    jv = v.get("joints") or v.get("profile", {}).get("quality", {}).get("joints", {})
    if not jv:
        return None
    opens = [c[0] for c in cyc] + [cyc[-1][2]]
    closes = [c[1] for c in cyc]
    # visit labels: closed k = round trip k's closed end; open k = the open end that starts round trip k,
    # open n+1 = the final open end
    vis = [("open", k + 1, o) for k, o in enumerate(opens)] + [("closed", k + 1, c) for k, c in enumerate(closes)]
    vis.sort(key=lambda x: x[2][1])
    out = {"cycles": len(cyc), "info": {k: info[k] for k in ("p10", "p90", "range")}, "joints": {}, "visits": []}
    ax = cal.axis[(cal.meta[(key[0], key[2])]["device"], key[0], finger, key[2])]
    for j in joints:
        o = A.center([A.center([b["q"][i][j] for i in C.idx(x)]) for x in opens])
        u = ax["joints"][j]["u"]
        th = lambda i: K.split(o, u, b["q"][i][j])[0]
        close_rep = [median(th(i) for i in C.idx(c)) for c in closes]
        open_rep = [median(th(i) for i in C.idx(x)) for x in opens]
        Cj = sum(close_rep) / len(close_rep) - sum(open_rep) / len(open_rep)
        mad_o = median(abs(th(i) - median(th(k) for k in C.idx(x))) for x in opens for i in C.idx(x))
        mad_c = median(abs(th(i) - median(th(k) for k in C.idx(c))) for c in closes for i in C.idx(c))
        sig_o, sig_c = max(.25, 1.4826 * mad_o), max(.25, 1.4826 * mad_c)
        sig = max(sig_o, sig_c)
        gaps = []
        for kind, n, x in [("closed", k + 1, c) for k, c in enumerate(closes)] + [("open", k + 1, o_) for k, o_
                                                                                    in enumerate(opens)]:
            st = C.settled(x)
            g = median(b["ths"][i][j] for i in st) - median(b["th"][i][j] for i in st)
            gaps.append((abs(g), g, kind, n))
        amax = max(gaps)
        jamp = [cr - orp for cr, orp in zip(close_rep, open_rep)]
        jrel = abs(jamp[-1] - sum(jamp[:2]) / 2) / (sum(jamp[:2]) / 2) if sum(jamp[:2]) > 0 else math.inf
        ref = jv[j]
        for name, mine, theirs in (("C", Cj, ref["C"]), ("sigma", sig, ref["sigma"]), ("repro", jrel, ref["repro"]),
                                   ("sent_gap", amax[0], ref["sent_gap"])):
            if not math.isclose(mine, theirs, rel_tol=1e-9, abs_tol=1e-9):
                raise AssertionError(f"{key} joint {j} {name}: rebuilt {mine} != calibrator {theirs}")
        lim = C.MAX_REL * max(Cj, C.MIN_C)
        fails = []
        if ref.get("inverted"):
            fails.append("inverted")
        if Cj < C.MIN_C:
            fails.append("joint_c")
            repro_state = "not judged (C < 5)"
        elif Cj / sig < C.MIN_SNR:
            fails.append("snr")
            repro_state = "not judged (SNR first)"
        else:
            repro_state = "fail" if jrel > C.MAX_REL else "ok"
            if jrel > C.MAX_REL:
                fails.append("repro")
        if amax[0] > lim:
            fails.append("sent")
        per_visit_mad = {f"{kind}{n}": rnd(1.4826 * median(abs(th(i) - median(th(k) for k in C.idx(x)))
                                                         for i in C.idx(x)), 2)
                         for kind, n, x in vis}
        out["joints"][j] = {
            "C": Cj, "sigma_open": sig_o, "sigma_closed": sig_c, "sigma": sig,
            "sigma_side": "closed" if sig_c > sig_o else "open" if sig_o > sig_c else "equal",
            "snr": Cj / sig, "snr_min": C.MIN_SNR, "repro": jrel, "repro_state": repro_state,
            "repro_max": C.MAX_REL, "amplitudes": jamp, "sent_gap": amax[0], "sent_gap_signed": amax[1],
            "sent_gap_at": f"{amax[2]} {amax[3]}", "sent_limit": lim, "sent_over_limit": amax[0] / lim,
            "fails": fails, "visit_mad": per_visit_mad}
    out["finger"] = {"repro": v.get("repro"), "release": v.get("release"), "amplitudes": v.get("amplitudes"),
                     "max": C.MAX_REL, "why": v["why"], "ok": v["ok"]}
    # per visit and per part: time, dwell, samples, raw spread / drift, gaps (two different medians kept apart)
    for kind, n, x in vis:
        parts = []
        for a, z in x[3]:
            ii = list(range(a, z + 1))
            h = (a + z + 1) // 2
            first, second = list(range(a, h)), list(range(h, z + 1))
            row = {"t0": b["t"][a], "t1": b["t"][z], "dwell_ms": b["t"][z] - b["t"][a], "n": len(ii),
                   "n_first": len(first), "n_second": len(second), "joints": {}}
            for j in joints:
                raw = [b["th"][i][j] for i in ii]
                d = lambda idx_: [b["ths"][i][j] - b["th"][i][j] for i in idx_]
                end = [i for i in ii if b["t"][i] >= b["t"][z] - END_MS]
                third = max(1, len(second) // 3)
                drift = (median(b["th"][i][j] for i in second[-third:]) -
                         median(b["th"][i][j] for i in second[:third])) if second else None
                row["joints"][j] = {
                    "raw_spread": mad(raw), "raw_drift_second_half": drift,
                    "current_gap_second_half": (median(b["ths"][i][j] for i in second) -
                                                median(b["th"][i][j] for i in second)) if second else None,
                    "sametime_first_half": median(d(first)) if first else None,
                    "sametime_second_half": median(d(second)) if second else None,
                    "sametime_end": median(d(end)) if end else None,
                    "mode_share": _mode_share(raw)}
            parts.append(row)
        out["visits"].append({"kind": kind, "n": n, "parts": parts})
    return out


def _mode_share(raw):
    """Share of samples equal (to 1e-6 deg) to the most common value: repeated identical input."""
    r = [round(x, 6) for x in raw]
    return max(r.count(x) for x in set(r)) / len(r) if r else None


def classify(part, j, limit):
    """Diagnostic class of one part of a visit for joint j, from its second half (see the module text):
    SHORT too few samples; MOVING the raw still drifts >= MOVE_DEG; after the raw stopped: SHRINKS the same-time
    gap was over the limit in the first half and fell to <= SHRINK of it; PERSISTS still over the limit;
    WITHIN inside the limit."""
    v = part["joints"][j]
    if part["n_first"] < MIN_HALF or part["n_second"] < MIN_HALF:
        return "SHORT"
    if abs(v["raw_drift_second_half"]) >= MOVE_DEG:
        return "MOVING"
    first, second = abs(v["sametime_first_half"]), abs(v["sametime_second_half"])
    if second > limit:
        return "PERSISTS"
    return "SHRINKS" if first > limit and second <= SHRINK * first else "WITHIN"


# ---------------------------------------------------------------- 4. reference windows
def _window_rows(rows, rng, a, b):
    """Received rows of one Range inside [a, b) by driver.ms: serials in file order, same-ms repeats, missing."""
    seen, last_ms, same, sers = set(), None, 0, []
    for x in rows:
        d = x.get(f"driver{rng}")
        if not d or not isinstance(d.get("ms"), (int, float)) or not a <= d["ms"] < b:
            continue
        s = d.get("serial")
        if s in seen:
            continue
        seen.add(s)
        sers.append(s)
        if d["ms"] == last_ms:
            same += 1
        last_ms = d["ms"]
    ks = sorted(sers)
    return {"received": len(sers), "same_ms": same,
            "missing_serials": sum(y - x - 1 for x, y in zip(ks, ks[1:]) if y > x + 1)}


def cue_detect(cue_log, take_name):
    """The detection of the run file as cue_voice printed it (+N ms after the probe start) and as its log tick
    (tick - start), kept apart (02K: detect_read_ms / detect_tick_ms)."""
    text = Path(cue_log).read_text(encoding="utf-8-sig")
    start = re.search(r"run file created \(" + re.escape(take_name) + r"\) start=(\d+)", text)
    det = re.search(r"tick=(\d+) run file detected \+(\d+) ms", text)
    if not start or not det:
        return {"detect_read_ms": None, "detect_tick_ms": None}
    return {"detect_read_ms": int(det.group(2)), "detect_tick_ms": CP.signed(int(det.group(1)), int(start.group(1)))}


def reference(path, cue_log):
    res = CP.analyze_take(path, cue_log=cue_log)
    out = {"file": Path(path).name, "valid": res["valid"], "status": res["status"], "windows": {},
           "cue": cue_detect(cue_log, Path(path).name), "pairs_with_calibration": []}
    if not res["valid"]:
        out["note"] = "未評価: 合図または記録が有効でない観測"
        return out
    hand, frames, cal = OC.calibrate_take(path)
    _, rows, _, _ = A.load(Path(path))
    out["pairs_with_calibration"] = ["|".join(k) for k in CP.keys(hand) if cal.results.get(k, {}).get("ok")]
    for name, a, b in OC.REF_WINDOWS:
        w = out["windows"][name] = {"range_ms": [a, b], "rows": {r: _window_rows(rows, r, a, b) for r in CP.RANGES},
                                    "pairs": {}}
        for key in CP.keys(hand):
            k, finger, rng = "|".join(key), key[1], key[2]
            v = cal.results.get(key)
            fr = [f for f in frames if f.rng == rng and a <= f.t < b]
            row = {"kept_frames": len(fr), "first_ms": fr[0].t if fr else None, "last_ms": fr[-1].t if fr else None}
            if not v or not v.get("ok"):
                w["pairs"][k] = dict(row, status="未評価（この組の校正基準なし）", why=v["why"] if v else [])
                continue
            prof = v["profile"]
            ax = cal.axis[(cal.meta[(hand, rng)]["device"], hand, finger, rng)]
            rb = rebuild(cal, key)
            lo = rb["info"]["p10"] + C.ZONE * rb["info"]["range"]
            excl = {"finger_invalid": 0, "decompose": 0}
            good = []
            for f in fr:
                if not (K.common_ok(f.raw) and K.common_ok(f.sent) and K.finger_ok(f.raw, finger)
                        and K.finger_ok(f.sent, finger)):
                    excl["finger_invalid"] += 1
                    continue
                r_, s_ = OC._angles(f, prof, finger, "raw"), OC._angles(f, prof, finger, "sent")
                cons = [K.split(ax["joints"][j]["o"], ax["joints"][j]["u"], f.raw[j][3:])
                        for j in K.FINGER[finger]["consensus"]]
                if len(r_) < 3 or len(s_) < 3 or any(c is None for c in cons):
                    excl["decompose"] += 1
                    continue
                good.append((f.t, r_, s_, sum(c[0] for c in cons) / len(cons)))
            row.update(excluded=excl, valid=len(good))
            if not good:
                w["pairs"][k] = dict(row, status="未評価（有効なサンプルなし）")
                continue
            ts = [g[0] for g in good]
            gaps = [y - x for x, y in zip(ts, ts[1:])]
            in_open = sum(1 for g in good if g[3] <= lo) / len(good)
            row.update(valid_first_ms=ts[0], valid_last_ms=ts[-1], max_gap_ms=max(gaps) if gaps else None,
                       open_zone_share=in_open)
            if ts[0] - a > 300 or b - ts[-1] > 300 or (gaps and max(gaps) > C.LOST_MS):
                w["pairs"][k] = dict(row, status="未評価（欠測: 窓の端か途中に 300/500 ms を超える空き）")
                continue
            if in_open < HOLD_SHARE:
                w["pairs"][k] = dict(row, status=f"未評価（保持不明: 開きの帯に {in_open:.0%}）")
                continue
            js = {}
            for j in K.FINGER[finger]["joints"]:
                s_ = [g[2][j] for g in good]
                dd = [g[1][j] - g[2][j] for g in good]          # raw - sent at the same time, both valid
                m = median(s_)
                js[j] = {"dev_deg": m, "dev_over_C": m / prof["C"][j], "spread_deg": mad(s_),
                         "raw_minus_sent_sametime_deg": median(dd), "n": len(s_)}
            w["pairs"][k] = dict(row, status="ok", joints=js)
    a_name, b_name = (n for n, _, _ in OC.REF_WINDOWS)
    diff = {}
    for k in out["pairs_with_calibration"]:
        pa, pb = out["windows"][a_name]["pairs"][k], out["windows"][b_name]["pairs"][k]
        if pa.get("status") != "ok" or pb.get("status") != "ok":
            diff[k] = {"status": "未評価（どちらかの窓が未評価）"}
            continue
        diff[k] = {"status": "ok", "joints": {j: {"post_minus_prep_deg": pb["joints"][j]["dev_deg"] -
                                                  pa["joints"][j]["dev_deg"],
                                                  "spread_prep_deg": pa["joints"][j]["spread_deg"],
                                                  "spread_post_deg": pb["joints"][j]["spread_deg"]}
                                              for j in pa["joints"]}}
    out["post_minus_prep"] = diff
    return out


# ---------------------------------------------------------------- report text
def _f(x, n=2):
    return "—" if x is None else f"{x:.{n}f}"


def report(out=print, takes=TAKES, evid=EVID):
    data = {}
    for hand, rec, cue, js in takes:
        rec, cue = HERE / rec, HERE / cue
        res, diffs = fixed(rec, cue, evid / js)
        hand_, frames, cal = OC.calibrate_take(rec)
        data[hand] = {"res": res, "diffs": diffs, "cal": cal,
                      "pairs": {"|".join(k): rebuild(cal, k) for k in CP.keys(hand)},
                      "reference": reference(rec, cue)}
    out("# 1. 8 組の判定（02J と同じ入力・軸・窓・代表・区間・基準で再実行）")
    for hand, d in data.items():
        out(f"{d['res']['file']}: {d['res']['status']}  valid={d['res']['valid']} complete4={d['res']['complete4']}"
            f"  committed JSON との差: {len(d['diffs'])} 件" + ("".join("\n    " + x for x in d["diffs"])))
    out("\n# 2. 関節ごとの根拠（丸め前の値で基準と比較。表示は丸め）")
    out("pair | joint | C | sigma_open | sigma_closed | side | SNR (min 8) | joint repro (max 0.20) | "
        "max |sent-raw| at | limit 0.2*max(C,5) | ratio | fails")
    for hand, d in data.items():
        for k, rb in d["pairs"].items():
            if rb is None:
                out(f"{k} | (端点の段階まで進まなかった)")
                continue
            fg = rb["finger"]
            out(f"{k}: finger ok={fg['ok']} why={fg['why']} repro={fg['repro']:.4f} release={fg['release']:.4f} "
                f"amplitudes={[round(x, 2) for x in fg['amplitudes']]}")
            for j, v in rb["joints"].items():
                out(f"  {k} | {j} | {v['C']:.3f} | {v['sigma_open']:.3f} | {v['sigma_closed']:.3f} | "
                    f"{v['sigma_side']} | {v['snr']:.3f} | {v['repro']:.3f} ({v['repro_state']}) | "
                    f"{v['sent_gap']:.3f} ({v['sent_gap_signed']:+.3f}) at {v['sent_gap_at']} | {v['sent_limit']:.3f}"
                    f" | {v['sent_over_limit']:.2f} | {','.join(v['fails']) or '-'}")
                out(f"      per-visit MAD*1.4826 of theta: {v['visit_mad']}  joint amplitudes "
                    f"{[round(x, 2) for x in v['amplitudes']]}")
    out("\n# 3. 端点ごとの内訳（driver ms、各 part = 端の帯域に 100 ms 以上いた区間）")
    out("current = median(sent) - median(raw) over the 2nd half (the gate's value); sametime = median of "
        "(sent - raw) at the same frames; drift = raw change across the 2nd half; class thresholds "
        f"MOVE {MOVE_DEG} deg, SHRINK {SHRINK}, MIN_HALF {MIN_HALF}, END {END_MS} ms (diagnostic only)")
    for hand, d in data.items():
        for k, rb in d["pairs"].items():
            if rb is None:
                continue
            for vis in rb["visits"]:
                for p in vis["parts"]:
                    cells = []
                    for j, jv in p["joints"].items():
                        lim = rb["joints"][j]["sent_limit"]
                        cells.append(f"{j}: spread {_f(jv['raw_spread'])} drift {_f(jv['raw_drift_second_half'], 1)}"
                                     f" cur {_f(jv['current_gap_second_half'])} same 1st {_f(jv['sametime_first_half'])}"
                                     f" 2nd {_f(jv['sametime_second_half'])} end {_f(jv['sametime_end'])}"
                                     f" mode {jv['mode_share']:.0%} [{classify(p, j, lim)}]")
                    out(f"{k} {vis['kind']} {vis['n']}: {p['t0']:.0f}-{p['t1']:.0f} ms dwell {p['dwell_ms']:.0f} "
                        f"n {p['n']} ({p['n_first']}/{p['n_second']}) | " + " | ".join(cells))
    out("\n# 3b. 端点の滞在と分類の集計（閉じた端 = 各往復の握り側。part ごと、関節ごと）")
    for hand, d in data.items():
        for side in ("closed", "open"):
            dw = [p["dwell_ms"] for k, rb in d["pairs"].items() if rb for v in rb["visits"] if v["kind"] == side
                  for p in v["parts"]]
            if dw:
                out(f"{hand} {side}: parts {len(dw)} dwell median {median(dw):.0f} ms, min {min(dw):.0f}, "
                    f"max {max(dw):.0f}")
    for hand, d in data.items():
        for k, rb in d["pairs"].items():
            if rb is None:
                continue
            cnt = {}
            for v in rb["visits"]:
                if v["kind"] != "closed":
                    continue
                for p in v["parts"]:
                    for j in p["joints"]:
                        c = classify(p, j, rb["joints"][j]["sent_limit"])
                        cnt[c] = cnt.get(c, 0) + 1
            out(f"{k} closed parts x joints: " + ", ".join(f"{c} {n}" for c, n in sorted(cnt.items())))
    out("\n# 3c. 不合格の理由ごとの該当端点（理由を出した関節、その端点の part と分類）")
    for hand, d in data.items():
        for k, rb in d["pairs"].items():
            if rb is None or rb["finger"]["ok"]:
                continue
            for j, jv in rb["joints"].items():
                for why in jv["fails"]:
                    if why == "sent":
                        kind, n = jv["sent_gap_at"].split()
                        vis = [v for v in rb["visits"] if v["kind"] == kind and v["n"] == int(n)]
                    elif why == "snr":
                        side = jv["sigma_side"] if jv["sigma_side"] != "equal" else "closed"
                        top = sorted(((m, name) for name, m in jv["visit_mad"].items() if name.startswith(side)),
                                     reverse=True)[:3]
                        vis = [v for v in rb["visits"] if f"{v['kind']}{v['n']}" in {t[1] for t in top}]
                    else:
                        vis = [v for v in rb["visits"] if v["kind"] == "closed"]
                    cells = [f"{v['kind']}{v['n']} {p['t0']:.0f}-{p['t1']:.0f} ms ({p['dwell_ms']:.0f} ms) "
                             f"{classify(p, j, jv['sent_limit'])}" for v in vis for p in v["parts"]]
                    out(f"{k} joint {j} {why}: " + "; ".join(cells))
            if rb["finger"]["repro"] > C.MAX_REL:
                out(f"{k} finger repro {rb['finger']['repro']:.4f} > {C.MAX_REL}: amplitudes "
                    f"{[round(x, 2) for x in rb['finger']['amplitudes']]}")
    out("\n# 4. 開きの参考窓（02K 4.1。同じ装着、短時間。持ち直し後の差ではない）")
    for hand, d in data.items():
        rf = d["reference"]
        out(f"{rf['file']}: valid={rf['valid']} 基準のある組 {rf['pairs_with_calibration']}  "
            f"合図: 検出値 +{rf['cue']['detect_read_ms']} ms（cue_voice の表示）、記入 tick +{rf['cue']['detect_tick_ms']} ms")
        for name, w in rf["windows"].items():
            out(f"  {name} {w['range_ms']}: rows " + ", ".join(
                f"R{r} 受信 {c['received']} 同時刻 {c['same_ms']} serial 欠け {c['missing_serials']}"
                for r, c in w["rows"].items()))
            for k, p in w["pairs"].items():
                head = (f"    {k}: {p['status']} kept {p['kept_frames']}"
                        + (f" valid {p['valid']} excluded {p['excluded']}" if "valid" in p else "")
                        + (f" {p['valid_first_ms']:.0f}-{p['valid_last_ms']:.0f} ms max gap {p['max_gap_ms']:.0f}"
                           f" open-zone {p['open_zone_share']:.0%}" if "valid_first_ms" in p else ""))
                out(head)
                for j, jv in (p.get("joints") or {}).items():
                    out(f"      {j}: dev {jv['dev_deg']:+.2f} deg ({jv['dev_over_C']:+.3f} C) spread "
                        f"{jv['spread_deg']:.2f} raw-sent same-time {jv['raw_minus_sent_sametime_deg']:+.3f} n {jv['n']}")
        out("  開放後 - 準備（中央値の差。同じ装着・同じ記録内）:")
        for k, v in rf["post_minus_prep"].items():
            if v["status"] != "ok":
                out(f"    {k}: {v['status']}")
                continue
            out(f"    {k}: " + "  ".join(f"{j} {x['post_minus_prep_deg']:+.2f} (spread {x['spread_prep_deg']:.2f}/"
                                         f"{x['spread_post_deg']:.2f})" for j, x in v["joints"].items()))
    return data


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    lines = []
    report(out=lines.append)
    text = "\n".join(lines) + "\n"
    if argv[:1] == ["--out"] and len(argv) > 1:
        Path(argv[1]).write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.buffer.write(text.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
