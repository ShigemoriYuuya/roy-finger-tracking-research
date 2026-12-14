"""PINKY_WIP 02K (REVIEW_OPUS_5_5_02J 3.2): the opening check, kept apart from the calibration. Offline only.

1. reference <record> --cue-log <log>: inside the SAME 30 s record take of a valid 02J observation, outside the
   calibration window, two fixed reference windows on each Range's driver.ms where the person was told to keep the
   hand open: the preparation [1500, 2800) ms and after the opening cue [16000, 19500) ms. Per joint: the signed
   deviation from the calibration's open reference o (along its closing axis u; + = more closed), its ratio to the
   range C, the spread (1.4826 MAD), samples / serial gaps (including the same-ms frames the 02J rule drops),
   and the raw - sent difference. These values never
   decide or rescue a calibration. A take whose cue or record is not valid, a key without a calibration (no
   reference) or a window without samples is unevaluated. Same grip of the controller, short time only: this is
   not the score after re-gripping.
2. study [--out <file>]: synthetic comparison of two ways to use an explicit opening check. 'keep' always uses the
   stored calibration; 'check' shows the deviation when the person deliberately opens and suggests recalibrating
   when the estimated deviation is >= theta (an explicit action, never a required step at every start). The
   estimate is made from a 1.3 s open hold of the synthetic 55 % person (sensor noise 0.15 deg per sample) with an
   open-reference shift s and a per-take pose difference ~ N(0, sd) deg (sd 0 / 1 / 2: an ASSUMPTION; the existing
   logs show 1.2-3.2 deg between takes for the open holds, 4 takes only). The ideal control that knows s exactly is
   printed apart and is NOT a detection result. Nothing here rewrites settings, latches a grip or adds a delay.
"""
import json
import math
import random
import sys
from pathlib import Path
from statistics import median

import analyze as A
import assist_calib as C
import assist_capture as CP
import assist_core as K
import assist_eval as E
import assist_scenarios as S

REF_WINDOWS = (("準備（開いて保持）", 1500, 2800), ("開放後（開いて保持）", 16000, 19500))
SEEDS = (3, 101, 202, 303, 404, 505)
SHIFTS = (-3., 0., 3., 6., 9.)
POSE_SD = (0., 1., 2.)
THETAS = (2., 3., 4., 5.)
HOLD_MS = 1300.


def _angles(frame, prof, finger, which):
    out = {}
    pose = frame.sent if which == "sent" else frame.raw
    for j in K.FINGER[finger]["joints"]:
        sp = K.split(tuple(prof["o"][j]), tuple(prof["u"][j]), pose[j][3:])
        if sp is not None:
            out[j] = sp[0]
    return out


def calibrate_take(path):
    """The 02J calibration of one take, exactly as assist_capture.analyze_take runs it (same window and clock).
    Returns (hand, frames, cal) or (None, None, None)."""
    meta, rows, _, problem = A.load(Path(path))
    meta = meta or {}
    hand = meta.get("hand")
    if hand not in K.HANDS or problem:
        return None, None, None
    mock = meta.get("mock") == CP.MOCK
    device = C.SYN_DEVICE if mock else C.LOG_DEVICE
    axis = C.syn_axis_data() if mock else C.log_axis_data(Path(__file__).resolve().parent / "runs")
    frames, _, _ = CP.frames_of(rows, hand, device)
    clock = C.Clock(float(CP.PREP_CUE_MS))
    cal = C.Calibrator((hand,), axis, clock).start()
    cal.feed([f for f in frames if f.t < CP.START_CUE_MS])
    clock.advance(C.PREP_MS)
    cal.feed([f for f in frames if f.t >= CP.START_CUE_MS])
    clock.advance(C.MEASURE_MS)
    cal.tick()
    return hand, frames, cal


def reference(path, cue_log):
    res = CP.analyze_take(path, cue_log=cue_log)
    out = {"file": Path(path).name, "valid": res["valid"], "status": res["status"], "windows": {}}
    if not res["valid"]:
        out["note"] = "未評価: 合図または記録が有効でない観測（参考窓は計算しない）"
        return out
    hand, frames, cal = calibrate_take(path)
    for name, a, b in REF_WINDOWS:
        w = out["windows"][name] = {}
        for key in CP.keys(hand):
            v = cal.results.get(key)
            k = "|".join(key)
            if not v or not v.get("ok"):
                w[k] = {"status": "未評価（この組の校正基準なし）"}
                continue
            prof, finger, rng = v["profile"], key[1], key[2]
            fr = [f for f in frames if f.rng == rng and a <= f.t < b]
            if not fr:
                w[k] = {"status": "未評価（窓内のサンプルなし）"}
                continue
            serials = sorted({f.serial for f in fr})
            missing = sum(max(0, y - x - 1) for x, y in zip(serials, serials[1:]))
            joints = {}
            for j in K.FINGER[finger]["joints"]:
                s_ = [x for x in (_angles(f, prof, finger, "sent").get(j) for f in fr) if x is not None]
                r_ = [x for x in (_angles(f, prof, finger, "raw").get(j) for f in fr) if x is not None]
                if not s_:
                    joints[j] = {"status": "未評価（角度なし）"}
                    continue
                m = median(s_)
                joints[j] = {"dev_deg": round(m, 2), "dev_over_C": round(m / prof["C"][j], 3) if prof["C"][j] else None,
                             "spread_deg": round(1.4826 * median([abs(x - m) for x in s_]), 2),
                             "raw_minus_sent_deg": round(median(r_) - m, 3) if r_ else None, "n": len(s_)}
            # serial gaps include the frames dropped as same-ms duplicates by the 02J rule (not only missing ones)
            w[k] = {"status": "ok", "samples": len(fr), "serial_gaps_incl_same_ms": missing, "joints": joints}
    return out


# ---------------------------------------------------------------- synthetic study
def estimate(profs, offsets, seed):
    """Estimated open deviation (deg, mean of the consensus joints' medians) per (hand, finger) from a 1.3 s open
    hold of the synthetic person with the given per-finger offsets."""
    fs = {(h, f): C.FingerSim(track=C.still(), deficit="linear", open_shift=offsets[(h, f)])
          for h in K.HANDS for f in K.FINGERS}
    st = C.SyntheticStream(fs, seed=seed)
    frames = [f for f in st.frames_until(HOLD_MS) if f.rng == "1"]
    out = {}
    for h in K.HANDS:
        for f in K.FINGERS:
            p = profs.get((h, f, "1"))
            if p is None:
                out[(h, f)] = None
                continue
            vals = []
            for j in K.FINGER[f]["consensus"]:
                a = [x for x in (K.split(tuple(p["o"][j]), tuple(p["u"][j]), fr.sent[j][3:])
                                 for fr in frames if fr.hand == h) if x is not None]
                vals.append(median(x[0] for x in a))
            out[(h, f)] = sum(vals) / len(vals)
    return out


def study(out=print, trials=4):
    out("Synthetic opening check (55 % person, R1; 6 seeds x 2 hands x 2 fingers x 4 takes = 96 finger-takes per"
        " cell). est = deviation measured in a 1.3 s deliberate open hold; s = open-reference shift; sd = per-take pose"
        " difference (assumed). warn = est >= theta (more closed than calibrated: the side that makes false grips);"
        " neg = est <= -theta. The ideal control knows s and is not a detection result.")
    rows = {}
    for seed in SEEDS:
        profs, _ = E.calibrate_for(S.evaluation("両指不足")[0], seed)
        for sd in POSE_SD:
            for s in SHIFTS:
                for t in range(trials):
                    rnd = random.Random(seed * 100003 + int(sd * 10) * 1009 + int((s + 10) * 10) * 31 + t)
                    off = {(h, f): s + (rnd.gauss(0, sd) if sd else 0.) for h in K.HANDS for f in K.FINGERS}
                    est = estimate(profs, off, seed * 1000 + t)
                    for k, v in est.items():
                        rows.setdefault((sd, s), []).append((v, off[k]))
    summary = {}
    for sd in POSE_SD:
        out(f"\n## pose difference sd {sd:.0f} deg")
        for s in SHIFTS:
            r = [x for x in rows[(sd, s)] if x[0] is not None]
            err = [e - o for e, o in r]
            cells = []
            for th in THETAS:
                w = sum(1 for e, _ in r if e >= th)
                ng = sum(1 for e, _ in r if e <= -th)
                summary[(sd, s, th)] = (w, ng, len(r))
                cells.append(f"theta {th:.0f}: warn {w}/{len(r)} neg {ng}")
            out(f"  s {s:+.0f}°  est median {median(e for e, _ in r):+.2f}°  est - true offset median"
                f" {median(err):+.2f}° max |.| {max(abs(x) for x in err):.2f}°  |  " + "  ".join(cells))
    out("\n## ideal control (knows s exactly; not a detection result): warn iff s >= theta")
    for th in THETAS:
        out(f"  theta {th:.0f}: " + "  ".join(f"s {s:+.0f}° {'warn' if s >= th else '-'}" for s in SHIFTS))
    return summary


def policy(kgrid_path, summary, out=print, settings=(("B2", "D25 L50"), ("B2", "D25 L100"))):
    """Combine the study with the 02K grid: expected new unintended shallow grips (>= 100 ms, per finger-trial of
    the 55 % person, intents 50/75/80 %) under 'keep' and under 'check' (warned -> recalibrated -> the unshifted
    rate; missed -> the shifted rate), the warnings at s = 0 and the grip improvement put at risk if a warned
    person declines and the assist is switched off until recalibrated."""
    import assist_release as R
    data = json.loads(Path(kgrid_path).read_text(encoding="utf8"))
    runs = data["runs"]
    plan = R.PLANS["02k"]

    def shallow_cases(s):
        tag = "" if s == 0 else ("（+3°）" if s == 3 else "（−3°）" if s == -3 else f"（+{s:.0f}°）")
        return [f"意図的な浅握り（目標の {d}%）" + (f"と開き基準のずれ{tag}" if tag else "") for d in (50, 75, 80)]

    out("\n## policy: keep (stored calibration) vs check (explicit open check, recalibrate when warned)")
    out("  rate = new >= 100 ms unintended shallow grips / evaluated finger-trials (OFF-paired, 55 % person,"
        " intents 50/75/80 %). check = P(warn | s) x rate(0) + (1 - P) x rate(s). P from the study (sd and theta"
        " below). Grip at risk = 55 % stable grips of the setting minus OFF (両指不足), lost while a warned person has"
        " not recalibrated if the assist is switched off meanwhile.")
    for cand in settings:
        res0, _ = R.kcount(runs, cand, shallow_cases(0), plan)
        tot = lambda res, k: sum(res[f].get(k, 0) for f in ("ring", "pinky"))
        rate = {}
        for s in SHIFTS:
            res, probs = R.kcount(runs, cand, shallow_cases(s), plan)
            n = tot(res, "sh_n")
            rate[s] = (tot(res, "sh_new_run100") / n if n else None, n, len(probs))
        g, _ = R.kcount(runs, cand, ["両指不足"], plan)
        gain = (tot(g, "grip_x") - tot(g, "grip_y")) / tot(g, "grip_n") if tot(g, "grip_n") else None
        out(f"\n  {cand[0]} {cand[1]}: rate by s " + "  ".join(
            f"{s:+.0f}° {('-' if r is None else f'{r:.2f}')} (n {n}{', problems ' + str(p) if p else ''})"
            for s, (r, n, p) in rate.items()) + f"; grip improvement at risk {gain:+.2f} per finger-trial")
        for sd in POSE_SD:
            for th in THETAS:
                cells = []
                for s in SHIFTS:
                    w, ng, n = summary[(sd, s, th)]
                    p = w / n if n else 0.
                    r0, rs = rate[0][0], rate[s][0]
                    chk = None if r0 is None or rs is None else p * r0 + (1 - p) * rs
                    cells.append(f"{s:+.0f}° keep {('-' if rs is None else f'{rs:.2f}')} check"
                                 f" {('-' if chk is None else f'{chk:.2f}')} (warn {w}/{n})")
                fa = summary[(sd, 0., th)]
                out(f"    sd {sd:.0f} theta {th:.0f}: " + "  ".join(cells)
                    + f"  | false warnings at 0° {fa[0]}/{fa[2]}")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] == "reference" and len(argv) >= 2:
        opts = dict(zip(argv[2::2], argv[3::2]))
        if set(opts) - {"--cue-log", "--json"} or "--cue-log" not in opts:
            raise SystemExit("usage: assist_opencheck.py reference <record> --cue-log <log> [--json <out>]")
        res = reference(argv[1], opts["--cue-log"])
        text = json.dumps(res, ensure_ascii=False, indent=1)
        if "--json" in opts:
            Path(opts["--json"]).write_text(text, encoding="utf8")
        print(text)
        return 0
    if argv and argv[0] == "study":
        opts = dict(zip(argv[1::2], argv[2::2]))
        lines = []
        summ = study(out=lines.append)
        if "--kgrid" in opts:
            policy(opts["--kgrid"], summ, out=lines.append)
        text = "\n".join(lines) + "\n"
        if "--out" in opts:
            Path(opts["--out"]).write_text(text, encoding="utf8")
        sys.stdout.buffer.write(text.encode("utf8"))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
