"""PINKY_WIP 02L (REVIEW_OPUS_5_5_02K1 3.1): existing 02J record takes as input of the offline prototype screen.

A 02J record take is 30 s long; only its fixed calibration window is used (driver.ms [3000, 14500): the 1.5 s
preparation from the 'prep' cue and the fixed 10 s [4500, 14500) of assist_capture.WINDOW). The frames are those
of assist_capture.frames_of (same dedupe of serials, same-ms representative, refused rows), so a calibration
started on the screen sees exactly the samples assist_capture.analyze_take judged in 02J.

  TakeStream     one take. Before a calibration it loops over the window for the live display (each pass is a new
                 epoch, so no round trip can span two passes). arm(now) maps driver.ms 3000 to the screen's source
                 time `now`; the calibrator started at `now` then measures exactly [4500, 14500).
  MockSimulStream  two takes recorded SEPARATELY (one left, one right) played together. This is a MOCK of
                 simultaneous input and is always labelled so: the two hands were never measured at the same time.

PINKY_WIP 02L1 (REVIEW_OPUS_5_5_02L 2 priority 1): provenance. A take is used for a calibration only if it is
one of the verified 02J inputs (same SHA-256 as reports/evidence/OPUS_5_5_02J/0_hashes_tests.txt) or if it passes
the whole 02J record check (assist_capture.check_record and the per-Range anomalies of frames_of) AND a cue log in
the same folder matches it (assist_capture.read_cue_log). Anything else is shown only (view only): it is never
calibrated, so it can never overwrite a calibration. This applies to these research takes only: a future normal
user of the screen is never asked for a research cue log.

Nothing here writes anywhere, starts SteamVR or talks to a driver.
"""
import hashlib
from pathlib import Path

import analyze as A
import assist_calib as C
import assist_capture as CP
import assist_core as K

START = CP.PREP_CUE_MS                    # driver.ms of the preparation cue
END = CP.WINDOW[1]                        # end of the fixed 10 s
PASS_MS = END - START + 11                # one display pass; the next pass starts after the window end
MOCK_LABEL = "模擬同時入力（左右は別々に記録した 2 本を同時に再生。実際の同時入力ではない）"
# the two 02J inputs whose record and cue were checked in 02J (raw files stay outside Git)
VERIFIED = {"record_left_3_49798093.jsonl": "c562cd6b92ca0188c8d8b4047df664353899781ccd79777112ecd750e705be63",
            "record_right_3_49936109.jsonl": "9d42855e32dbedb76d70c70686b077e66bcd742a6a08eb09d7a73cb0bb6c636a"}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def provenance(path, meta, rows, end, problem, per):
    """(verified, how, reasons). verified: a known 02J hash, or the whole record check plus a matching cue log."""
    path = Path(path)
    known = VERIFIED.get(path.name)
    digest = sha256(path)
    if known and digest == known:
        return True, "02J で検証済みの入力（SHA-256 一致）", []
    reasons = [f"{path.name} の SHA-256 が 02J の記録と違う"] if known else []
    rec, _ = CP.check_record(path, meta or {}, rows or [], end or {}, problem)
    reasons += rec
    for r, c in (per or {}).items():
        for k, text in CP.ANOMALIES.items():
            if c.get(k):
                reasons.append(f"R{r}: {text} {c[k]} 件")
    cues = [c for c in sorted(path.parent.glob("cue_*.log"))
            if path.name in c.read_text(encoding="utf-8-sig", errors="replace")]
    if not cues:
        reasons.append("この記録に対応する合図の記録がない（出所を確認できない）")
    else:
        results = [CP.read_cue_log(c, path.name, (meta or {}).get("hand")) for c in cues]
        if not any(ok for ok, _, _ in results):
            reasons += ["合図: " + r for r in results[0][2]]
    if reasons:
        return False, "出所を確認できない入力（表示のみ。校正・保存はしない）", reasons
    return True, "記録と合図の照合済みの入力", []


class TakeStream:
    def __init__(self, path):
        path = Path(path)
        self.name = path.stem
        meta, rows, end, problem = A.load(path)
        self.meta = meta or {}
        self.hand = self.meta.get("hand")
        # a synthetic mock take (tests) keeps the synthetic device, like assist_capture.analyze_take
        self.device = C.SYN_DEVICE if self.meta.get("mock") == CP.MOCK else C.LOG_DEVICE
        self.problem = problem or (None if self.hand in K.HANDS else f"hand {self.hand} unknown")
        self.frames, self.per = [], {}
        self.verified, self.how, self.reasons = False, "", []
        if not self.problem:
            if CP.NAME.match(path.name) is None:
                self.problem = "02J の記録テイク（record_<hand>_3_<n>.jsonl）ではない"
            else:
                fr, self.per, _ = CP.frames_of(rows, self.hand, self.device)
                self.frames = sorted((f for f in fr if START <= f.t < END), key=lambda f: (f.t, f.rng))
                if not self.frames:
                    self.problem = "固定窓（driver.ms 3000～14500）にサンプルがない"
                else:
                    self.verified, self.how, self.reasons = provenance(path, meta, rows, end, problem, self.per)
        self.counts = {"frames": len(self.frames),
                       "same_ms": sum(c.get("same_ms", 0) for c in self.per.values()),
                       "dup_serial": sum(c.get("dup_serial", 0) for c in self.per.values()),
                       "refused": sum(c.get(k, 0) for c in self.per.values()
                                      for k in ("applied_unknown", "applied", "refused_lapses", "bad_stamp"))}
        self.offset, self.i, self.epoch, self.armed = -float(START), 0, 0, False

    def arm(self, now):
        """The next frames are the window from its start, driver.ms START at source time `now`."""
        self.offset, self.i, self.epoch, self.armed = now - START, 0, self.epoch + 1, True

    def frames_until(self, t_end):
        out = []
        while self.frames:
            if self.i >= len(self.frames):
                # next display pass; never before the end of the window just played (02L: no sample of a new
                # pass may fall inside a calibration of the old one)
                self.offset += PASS_MS
                self.i, self.epoch, self.armed = 0, self.epoch + 1, False
            f = self.frames[self.i]
            t = f.t + self.offset
            if t > t_end:
                break
            out.append(C.Frame(t, f.hand, f.rng, f.raw, f.sent, f.device, f.gen, f.serial, epoch=self.epoch))
            self.i += 1
        return out

    def length(self):
        return END - START


class MockSimulStream:
    """Left take + right take played together (mock simultaneous input, never real simultaneous input)."""
    def __init__(self, left, right):
        self.parts = (left, right)
        self.name = f"{left.name}+{right.name}"
        bad = [f"{p.name}: {p.problem}" for p in self.parts if p.problem]
        if left.hand != "left" or right.hand != "right":
            bad.append("左手のテイクと右手のテイクの組ではない")
        self.problem = "; ".join(bad) or None
        self.hand = None
        self.device = left.device if left.device == right.device else None
        if self.device is None:
            self.problem = (self.problem + "; " if self.problem else "") + "合成と実測の組み合わせ"
        self.counts = {k: left.counts[k] + right.counts[k] for k in left.counts}
        self.verified = all(p.verified for p in self.parts)
        self.how = " ／ ".join(f"{p.hand}: {p.how}" for p in self.parts)
        self.reasons = [f"{p.name}: {r}" for p in self.parts for r in p.reasons]

    def arm(self, now):
        for p in self.parts:
            p.arm(now)

    def frames_until(self, t_end):
        out = [f for p in self.parts for f in p.frames_until(t_end)]
        out.sort(key=lambda f: (f.t, f.hand, f.rng))
        return out

    def length(self):
        return END - START
