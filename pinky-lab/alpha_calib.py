"""PINKY_WIP Alpha 0.2: the standard reference and the optional ~10 s personal adjustment, both on the sent pose.

The driver corrects the smoothed (sent) pose, so the personal adjustment is measured on sent too (instructions 0.2
section 3): round trips and endpoint holds are found in the sent time series, endpoints use only the settled second
half of each hold (the in-motion lag of the smoother is left out), trips whose amplitude or open end is an outlier are
dropped, and the raw - sent endpoint gap is kept as a diagnostic only. A finger whose result is not usable keeps its
previous personal setting or the standard one: a bad observation never replaces a setting.
"""
import json
import math
import sys
from pathlib import Path
from statistics import median

import analyze as A
import assist_calib as C
import assist_core as K

METHOD = "alpha02-sent-v1"
DEVICE = "roy-alpha-live-v1"
MODEL = {"left": "Roy_Left", "right": "Roy_Right"}
SHOWN = {"ring": ("17", "付け根の関節"), "pinky": ("22", "付け根の関節")}    # the joint named on the result screen
GRIP, OPEN = K.GRIP_MAX, K.OPEN_MAX          # grip-side play = 0.16 x D/100 x C (D50: 8 %)


def resource(name):
    """A file shipped next to the code (source tree) or inside the frozen bundle."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "alpha" / name


def load_standard(path=None):
    """{(hand, finger): profile} of the versioned standard reference, or {} if it is missing or malformed."""
    try:
        doc = json.loads(Path(path or resource("standard_v1.json")).read_text(encoding="utf8"))
        out = {}
        for key, v in doc["fingers"].items():
            hand, finger = key.split("|")
            js = v["joints"]
            prof = {"version": doc["version"], "o": {j: tuple(js[j]["o"]) for j in K.FINGER[finger]["joints"]},
                    "u": {j: tuple(js[j]["u"]) for j in K.FINGER[finger]["joints"]},
                    "C": {j: float(js[j]["C"]) for j in K.FINGER[finger]["joints"]},
                    "sigma": {j: float(js[j]["sigma"]) for j in K.FINGER[finger]["joints"]}}
            if check_profile(prof):
                out[hand, finger] = prof
        return out
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def check_profile(p):
    """True if every joint has a unit open quaternion, a unit axis and a range the driver accepts."""
    try:
        for j in p["C"]:
            o, u, c, s = p["o"][j], p["u"][j], p["C"][j], p["sigma"][j]
            if len(o) != 4 or len(u) != 3 or not all(map(math.isfinite, (*o, *u, c, s))):
                return False
            if abs(math.sqrt(sum(x * x for x in o)) - 1) > 1e-4 or abs(math.sqrt(sum(x * x for x in u)) - 1) > 1e-5:
                return False
            if not (C.MIN_C <= c < 150 and 0 < s <= 180):
                return False
        return len(p["C"]) == 3
    except (KeyError, TypeError, ValueError):
        return False


def target(profile):
    """Provisional target of 0.1 (not a verified game value): C + min(0.20 C, 10 deg) per joint."""
    return {j: c + min(.20 * c, 10.) for j, c in profile["C"].items()}


def axes_from(standard):
    """Calibrator axis data: the standard open reference and closing axis of each hand / finger (R1)."""
    return {(DEVICE, h, f, "1"): {"status": "standard", "version": p["version"],
                                  "joints": {j: {"o": p["o"][j], "u": p["u"][j]} for j in p["C"]}}
            for (h, f), p in standard.items()}


def change_text(finger, old, new, dead):
    """Result line for one finger: range and grip-side play of the shown joint, before -> after, at the current D."""
    j, name = SHOWN[finger]
    play = lambda c: GRIP * dead / 100 * c
    return (f"{name}（{j}）  握り幅 {old['C'][j]:.0f}° → {new['C'][j]:.0f}°   "
            f"握り側の遊び（D{dead}）{play(old['C'][j]):.1f}° → {play(new['C'][j]):.1f}°")


class SentCalibrator(C.Calibrator):
    """The 02H calibrator fed with raw and sent swapped, so that detection, endpoints and o / C come from sent and
    the inherited raw-side bookkeeping holds the raw pose for the diagnostic gap. Only _judge differs."""

    def feed(self, frames):
        super().feed([C.Frame(f.t, f.hand, f.rng, f.sent, f.raw, f.device, f.gen, f.serial) for f in frames])

    def _judge(self, key):
        hand, finger, r = key
        b = self.data[key]
        m = self.meta.get((hand, r), {})
        ax = self.axis.get((m.get("device"), hand, finger, r))
        base = {"ok": False, "device": m.get("device"), "gen": m.get("gen"), "cycles": 0, "used": 0}
        if m.get("changed"):
            return dict(base, why=["device"])
        if self.is_lost(hand, r):
            return dict(base, why=["disconnect"])
        if ax is None or b["no_axis"]:
            return dict(base, why=["no_axis"])
        if not b["s"]:
            return dict(base, why=["no_frames"])
        visits, cyc, info = C.detect(b["t"], b["s"], b["seg_of"])
        base.update(cycles=len(cyc))
        if info.get("range", 0) < C.MIN_C:
            return dict(base, why=["no_signal"])
        if len(cyc) < C.MIN_CYCLES:
            return dict(base, why=["few_cycles"])
        rep = lambda v: median(b["s"][i] for i in C.settled(v))
        amp = [rep(c[1]) - rep(c[0]) for c in cyc]
        mid_amp = median(amp)
        if mid_amp <= 0:
            return dict(base, why=["no_signal"])
        open_mid = median(rep(c[0]) for c in cyc)
        # drop trips whose amplitude or open end is an outlier (e.g. a hold that drifted or a shallow grip)
        keep = [c for c, a in zip(cyc, amp) if abs(a - mid_amp) <= C.MAX_REL * mid_amp
                and abs(rep(c[0]) - open_mid) <= C.MAX_REL * mid_amp]
        base.update(used=len(keep), dropped=len(cyc) - len(keep))
        if len(keep) < C.MIN_CYCLES:
            return dict(base, why=["repro"])
        opens = [c[0] for c in keep] + [keep[-1][2]]
        closes = [c[1] for c in keep]
        nL = sum(len(C.settled(v)) for v in opens)
        nH = sum(len(C.settled(v)) for v in closes)
        if min(nL, nH) < C.MIN_SAMPLES // 2:
            return dict(base, why=["few_samples"])
        why, o, u, Cs, sig, gap = [], {}, {}, {}, {}, {}
        for j in K.FINGER[finger]["joints"]:
            jd = ax["joints"][j]
            o[j] = A.center([A.center([b["q"][i][j] for i in C.settled(v)]) for v in opens])
            u[j] = tuple(jd["u"])
            th = lambda i: K.split(o[j], u[j], b["q"][i][j])
            o_th = [[th(i) for i in C.settled(v)] for v in opens]
            c_th = [[th(i) for i in C.settled(v)] for v in closes]
            if any(x is None for v in o_th + c_th for x in v):
                why.append("redecompose")
                continue
            o_rep = [median(x[0] for x in v) for v in o_th]
            c_rep = [median(x[0] for x in v) for v in c_th]
            Cs[j] = median(c_rep) - median(o_rep)
            mad_o = median(abs(x[0] - median(y[0] for y in v)) for v in o_th for x in v)
            mad_c = median(abs(x[0] - median(y[0] for y in v)) for v in c_th for x in v)
            sig[j] = max(.25, 1.4826 * max(mad_o, mad_c))
            # diagnostic: raw - sent endpoint difference (here ths holds the raw angle against the standard axis)
            gap[j] = max(abs(median(b["ths"][i][j] for i in C.settled(v)) - median(b["th"][i][j] for i in C.settled(v)))
                         for v in opens + closes)
            far_c = A.dist(jd["o"], A.center([b["q"][i][j] for v in closes for i in C.settled(v)]))
            if far_c <= A.dist(jd["o"], o[j]):
                why.append("inverted")
            elif Cs[j] < C.MIN_C:
                why.append("joint_c")
            elif Cs[j] / sig[j] < C.MIN_SNR:
                why.append("snr")
        release = (rep(opens[-1]) - open_mid) / mid_amp
        base.update(release=release, raw_gap=gap)
        if abs(release) > C.MAX_REL:
            why.append("release")
        if why:
            return dict(base, why=sorted(set(why), key=list(C.FAIL_TEXT).index))
        prof = {"method": METHOD, "standard": ax["version"], "model": MODEL[hand], "type": "frame_controller",
                "hand": hand, "finger": finger, "range": r,
                "o": {j: list(v) for j, v in o.items()}, "u": {j: list(v) for j, v in u.items()},
                "C": Cs, "sigma": sig}
        if not check_profile(prof) or max(target(prof).values()) > 180:
            return dict(base, why=["joint_c"])
        return dict(base, ok=True, why=[], profile=prof)
