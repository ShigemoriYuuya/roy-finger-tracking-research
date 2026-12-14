"""PINKY_WIP 02G/02H: 10 s calibration of both hands' ring and pinky together (CALIBRATION.md section 3), and the
input streams it reads: a synthetic 31-bone hand and a replay of existing JSONL logs. Offline only.

Both streams produce the same Frame and pass through the same Calibrator. Times are the source's monotonic
milliseconds. The Calibrator's clock runs on the same source time (02H, REVIEW_OPUS_5_5_02G 3): the 10 s are the
samples whose own source time lies in [start of measurement, start + 10 s), whatever batch they arrive in.
Nothing here writes a file; saving is assist_store's job.
"""
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median

import analyze as A
import assist_core as K

PREP_MS, MEASURE_MS = 1500, 10000
GAP_MS, STABLE_MS = 100, 100              # a gap over 100 ms breaks a round trip; an endpoint must hold ~100 ms
LOST_MS = 500                              # 02I: no sample of one hand / Range for > 500 ms of source time = lost
ZONE = .20                                # endpoint zones: lower / upper 20 % of the provisional range
MIN_CYCLES, MIN_SAMPLES = 3, 30
MIN_C, MIN_SNR, MAX_REL = 5., 8., .20     # DESIGN 4.1 provisional gates, reused (not optimized)
METHOD = "02H-10s-v2"                     # 02H: sample-time window, endpoint samples, per-end sigma
METHODS = ("02G-10s-v1", METHOD)           # files written by 02G stay readable
PARENT = [-1, 0, 1, 2, 3, 4, 1, 6, 7, 8, 9, 1, 11, 12, 13, 14, 1, 16, 17, 18, 19, 1, 21, 22, 23, 24, 0, 0, 0, 0, 0]


@dataclass
class Frame:
    t: float                 # source monotonic ms
    hand: str
    rng: str                 # "0" with controller, "1" without
    raw: dict                # uncorrected skeleton (bone -> [x,y,z,w,qx,qy,qz])
    sent: dict               # uncorrected, smoothed (the adopted output)
    device: str = "unknown"
    gen: object = None       # connection generation; None = not logged (old format)
    serial: int = 0
    truth: dict = field(default_factory=dict)   # synthetic only: finger -> y_true (never read by the calibrator)
    epoch: int = 0           # replay pass of a looping file (a new pass is not continuous with the last one)
    piece: int = 0           # file only: monotonic piece in file order (a time reversal starts a new piece)


class Clock:
    """Monotonic test clock in ms. The GUI uses the real one; tests advance this by hand."""
    def __init__(self, t=0.):
        self.t = float(t)

    def now(self):
        return self.t

    def advance(self, ms):
        self.t += ms
        return self.t


class SourceClock:
    """Reads the input's source time from a function (the screen's stream time)."""
    def __init__(self, fn):
        self.fn = fn

    def now(self):
        return self.fn()


class RealClock:
    def __init__(self, speed=1.):
        import time
        self._m, self.speed, self._t0 = time.monotonic, speed, time.monotonic()

    def now(self):
        return (self._m() - self._t0) * 1000 * self.speed


# ---------------------------------------------------------------- synthetic 31-bone hand (test data only)
def _q(w, x, y, z):
    return A.unit((w, x, y, z))


def _ortho(u):
    """A unit vector orthogonal to u (the splay axis)."""
    a = (1., 0., 0.) if abs(u[0]) < .9 else (0., 1., 0.)
    c = (u[1] * a[2] - u[2] * a[1], u[2] * a[0] - u[0] * a[2], u[0] * a[1] - u[1] * a[0])
    n = math.sqrt(sum(v * v for v in c))
    return tuple(v / n for v in c)


def _unitv(*v):
    n = math.sqrt(sum(c * c for c in v))
    return tuple(c / n for c in v)


SYN_DEVICE = "synthetic-02G"
SYN_DATA_VERSION = "02G-synthetic-1"
# Per hand / finger / joint: open pose o, closing axis u (local) and the known target T (test data, never shipped).
SYN = {
    "right": {"ring": {"o": {"17": _q(.83, -.12, -.13, .53), "18": _q(.95, 0., 0., .31), "19": _q(.92, .01, .01, .39)},
                       "u": {"17": _unitv(.08, .05, 1.), "18": _unitv(0., .02, 1.), "19": _unitv(-.03, 0., 1.)},
                       "T": {"17": 62., "18": 80., "19": 58.}},
              "pinky": {"o": {"22": _q(.97, -.10, -.05, .22), "23": _q(.99, .01, 0., -.12), "24": _q(.96, -.04, -.07, .25)},
                        "u": {"22": _unitv(.1, -.05, 1.), "23": _unitv(0., .03, 1.), "24": _unitv(.05, 0., 1.)},
                        "T": {"22": 60., "23": 75., "24": 55.}}},
}
SYN["left"] = {f: {"o": {j: (q[0], -q[1], q[2], -q[3]) for j, q in d["o"].items()},      # mirrored hand
                   "u": {j: (-u[0], u[1], -u[2]) for j, u in d["u"].items()}, "T": dict(d["T"])}
               for f, d in SYN["right"].items()}
SYN_POS = {"16": (-.0005, -.0065, .0163), "17": (-.066, -.002, -.0007), "18": (-.041, 0., 0.),
           "19": (-.029, 0., 0.), "20": (-.022, 0., 0.), "21": (.0025, -.019, .015), "22": (-.063, -.003, 0.),
           "23": (-.031, 0., 0.), "24": (-.019, 0., 0.), "25": (-.018, 0., 0.)}
AUX_OFF = {"26": (.01, .02, .03, _q(.5, .5, .5, .5)), "27": (.0, .01, .02, _q(.2, .9, .3, .2)),
           "28": (.0, .01, .02, _q(.3, .8, .4, .1)), "29": (.01, 0., .02, _q(.1, .9, .3, .2)),
           "30": (.005, .01, .02, _q(.2, -.9, -.4, -.1))}
OTHER = {"2": 1, "6": 2, "11": 3}          # thumb, index, middle chain starts (never corrected)


def synth_pose(hand, angles, swing=None, wrist_turn=0.):
    """Whole 31-bone pose. angles: {joint: flexion deg} for 17-19 and 22-24; swing: {joint: deg} splay."""
    swing = swing or {}
    sgn = 1 if hand == "right" else -1
    p = {str(i): [0., 0., 0., 1., 0., 0., 0.] for i in range(31)}
    p["1"] = [.04 * sgn, .04, .16, *A.unit(A.mul(_q(-.08, -.09, .91 * sgn, -.40), K.axis_angle((0, 0, 1), wrist_turn)))]
    for start, k in OTHER.items():          # thumb / index / middle: fixed, plausible chains
        s = int(start)
        for i in range(s, s + (4 if s == 2 else 5)):
            p[str(i)] = [-.03 if i > s else .01 * k, .01 * k if i == s else 0., 0., *_q(.97, 0., 0., .2 * (i - s) / 4)]
    for finger in K.FINGERS:
        f = K.FINGER[finger]
        d = SYN[hand][finger]
        for b in f["chain"]:
            p[b] = [*SYN_POS[b], *([1., 0., 0., 0.] if b not in f["joints"] else [0.] * 4)]
        p[f["chain"][0]][3:] = list(_q(.53, -.51 * sgn, .45, .51 * sgn) if finger == "ring" else
                                    _q(.46, -.47 * sgn, .38, .65 * sgn))
        for j in f["joints"]:
            q = A.mul(A.mul(d["o"][j], K.axis_angle(_ortho(d["u"][j]), swing.get(j, 0.))),
                      K.axis_angle(d["u"][j], angles[j]))
            p[j] = [*SYN_POS[j], *A.unit(q)]
    for aux, start in (("26", "2"), ("27", "6"), ("28", "11")):
        t = p["1"]
        s = int(start)
        for i in range(s, s + (4 if s == 2 else 5)):
            t = A.compose(t, p[str(i)])
        off = AUX_OFF[aux]
        p[aux] = list(A.compose(t, (*off[:3], *off[3])))
    for finger in K.FINGERS:
        aux = K.FINGER[finger]["aux"]
        off = AUX_OFF[aux]
        p[aux] = list(A.compose(K.fk(p, finger), (*off[:3], *off[3])))
    return p


def smooth(t):
    t = min(1., max(0., t))
    return t * t * (3 - 2 * t)


def cycles(period=2800, start=0, phase=0, n=99, depth=1., open_level=0., shape=(.2, .15, .4, .15)):
    """Truth y(t) for repeated open -> close -> open: open hold, ramp, closed hold, ramp, open rest."""
    o_h, up, c_h, down = shape

    def y(t):
        k = t - start - phase
        if k < 0:
            return open_level
        i, r = divmod(k, period)
        if i >= n:
            return open_level
        r /= period
        if r < o_h:
            v = 0.
        elif r < o_h + up:
            v = smooth((r - o_h) / up)
        elif r < o_h + up + c_h:
            v = 1.
        elif r < o_h + up + c_h + down:
            v = 1 - smooth((r - o_h - up - c_h) / down)
        else:
            v = 0.
        return open_level + (depth - open_level) * v
    return y


def still(level=0.):
    return lambda t: level


DEFICITS = {"none": lambda y: y, "linear": lambda y: .55 * y, "curved": lambda y: .55 * y ** 1.3,
            "narrow": lambda y: .40 * y}


@dataclass
class FingerSim:
    track: object = None                  # y_true(t)
    deficit: str = "linear"
    noise: float = .15
    inverted: bool = False                # the signal runs against the stored axis
    open_shift: float = 0.                # deg added to every joint (open reference drift)
    jitter: float = 0.                    # extra oscillation amplitude (fraction of T) while y > .85
    # 02I (REVIEW_OPUS_5_5_02H 2.2): None = the 02H jitter (sin(t / 37), same phase for every finger, only while
    # y > .85). A number = this finger's own phase (rad), and the amplitude rises continuously with y
    # (smoothstep over y .70 -> 1.00) instead of switching on at .85.
    jitter_phase: object = None
    joint_deficit: object = None          # 02I: {joint: fraction of T reached at y = 1} (overrides `deficit`)


class SyntheticStream:
    """Frames for both hands at ~90 Hz from per-finger tracks. Each finger has its own axis, target, noise and
    timing; ring and pinky never share a track unless a scenario asks for it."""
    def __init__(self, fingers, hands=("left", "right"), seed=1, period=11, lag=0., drop=(), rng=("1",),
                 gen=None, device=SYN_DEVICE, start=0.):
        self.fingers, self.hands, self.rand = fingers, hands, random.Random(seed)
        self.period, self.lag, self.drop, self.rngs = period, lag, drop, rng
        self.gen, self.device, self.t, self.serial = gen or {}, device, float(start), 0
        self.prev = {}

    def frames_until(self, t_end):
        out = []
        while self.t <= t_end:
            out += self.frame_at(self.t)
            self.t += self.period
        return out

    def frame_at(self, t):
        out = []
        self.serial += 1
        for hand in self.hands:
            # drop: (hand|"both", from, to) for every Range, or (hand|"both", from, to, rng) for one Range (02I)
            if any(d[0] in (hand, "both") and d[1] <= t < d[2] and len(d) == 3 for d in self.drop):
                continue
            angles, truth = {}, {}
            for finger in K.FINGERS:
                sim = self.fingers.get((hand, finger)) or FingerSim(track=still())
                y = sim.track(t)
                truth[finger] = y
                d = SYN[hand][finger]
                for j in K.FINGER[finger]["joints"]:
                    reach = (sim.joint_deficit[j] * y if sim.joint_deficit else DEFICITS[sim.deficit](y))
                    a = d["T"][j] * reach + sim.open_shift + self.rand.gauss(0, sim.noise)
                    if sim.jitter and sim.jitter_phase is None and y > .85:
                        a += sim.jitter * d["T"][j] * math.sin(t / 37.)
                    elif sim.jitter and sim.jitter_phase is not None:
                        a += sim.jitter * d["T"][j] * smooth((y - .70) / .30) * math.sin(t / 37. + sim.jitter_phase)
                    angles[j] = -a if sim.inverted else a
            raw = synth_pose(hand, angles)
            for r in self.rngs:
                if any(len(d) == 4 and d[0] in (hand, "both") and d[1] <= t < d[2] and d[3] == r for d in self.drop):
                    continue
                key = (hand, r)
                sent = raw
                if self.lag:
                    prev = self.prev.get(key)
                    if prev is not None:
                        sent = {b: _nlerp(prev[b], raw[b], 1 - self.lag) for b in raw}
                    self.prev[key] = sent
                out.append(Frame(t, hand, r, raw, sent, self.device, self.gen.get(hand, 1), self.serial, truth))
        return out


def _nlerp(a, b, w):
    q0, q1 = a[3:], b[3:]
    if sum(x * y for x, y in zip(q0, q1)) < 0:
        q1 = [-v for v in q1]
    return [a[i] + (b[i] - a[i]) * w for i in range(3)] + list(A.unit([q0[i] + (q1[i] - q0[i]) * w for i in range(4)]))


def syn_axis_data():
    """Axis data of the synthetic device: verified by construction (test data, never a product preset)."""
    return {(SYN_DEVICE, hand, finger, r): {"status": "verified", "version": SYN_DATA_VERSION,
                                           "joints": {j: {"u": SYN[hand][finger]["u"][j], "o": SYN[hand][finger]["o"][j]}
                                                      for j in K.FINGER[finger]["joints"]}}
            for hand in K.HANDS for finger in K.FINGERS for r in ("0", "1")}


def syn_targets():
    return {(hand, finger, r): dict(SYN[hand][finger]["T"]) for hand in K.HANDS for finger in K.FINGERS
            for r in ("0", "1")}


# ---------------------------------------------------------------- replay of existing logs
LOG_DEVICE = "roy-log"


class FileStream:
    """Replay of one JSONL take by the driver's ms. Rows are checked like REVIEW_OPUS_5_5_02F 1.1: a missing
    `applied` is never assumed uncorrected, applied != 0 is not uncorrected, and invalid bones are passed on as
    they are (the calibrator separates shared and per-finger faults). The old format logs no generation."""
    def __init__(self, path, rngs=("1",), start_ms=0., loop=False):
        meta, rows, end, problem = A.load(Path(path))
        self.name, self.problem, self.meta = Path(path).stem, problem, meta or {}
        self.hand = self.meta.get("hand")
        self.counts = {"rows": len(rows), "used": 0, "applied_unknown": 0, "applied": 0, "missing_range": 0,
                       "duplicate": 0, "no_serial": 0, "reversed": 0}
        self.frames = []
        if problem or self.hand not in K.HANDS:
            self.problem = problem or f"hand {self.hand} unknown"
            return
        seen = set()
        last, piece = {}, {}
        for x in rows:
            for r in rngs:
                d = x.get(f"driver{r}")
                if not d:
                    self.counts["missing_range"] += 1
                    continue
                if not isinstance(d.get("serial"), int) or not isinstance(d.get("ms"), (int, float)):
                    self.counts["no_serial"] += 1
                    continue
                if (r, d["serial"]) in seen:
                    self.counts["duplicate"] += 1
                    continue
                seen.add((r, d["serial"]))
                if "applied" not in d:
                    self.counts["applied_unknown"] += 1
                    continue
                if d["applied"] != 0:
                    self.counts["applied"] += 1
                    continue
                if d["ms"] < start_ms:
                    continue
                # time reversal in file order, found before the frames are sorted (02H): a new piece starts and
                # no round trip may span it
                if r in last and d["ms"] < last[r]:
                    self.counts["reversed"] += 1
                    piece[r] = piece.get(r, 0) + 1
                last[r] = d["ms"]
                self.counts["used"] += 1
                self.frames.append(Frame(float(d["ms"]) - start_ms, self.hand, r, d.get("raw") or {},
                                         d.get("sent") or {}, LOG_DEVICE, None, d["serial"], piece=piece.get(r, 0)))
        self.frames.sort(key=lambda f: (f.t, f.rng))
        self.i, self.loop, self.offset, self.epoch = 0, loop, 0., 0

    def frames_until(self, t_end):
        out = []
        while self.frames:
            if self.i >= len(self.frames):
                if not self.loop:
                    break
                self.offset += self.frames[-1].t + 11
                self.i, self.epoch = 0, self.epoch + 1
            f = self.frames[self.i]
            if f.t + self.offset > t_end:
                break
            out.append(Frame(f.t + self.offset, f.hand, f.rng, f.raw, f.sent, f.device, f.gen, f.serial,
                             epoch=self.epoch, piece=f.piece))
            self.i += 1
        return out

    def remaining(self, t_now):
        """Source ms of this replay pass left after t_now (a calibration must not run across the loop)."""
        if not self.frames:
            return 0.
        return self.frames[-1].t + self.offset - t_now

    def length(self):
        return self.frames[-1].t - self.frames[0].t if self.frames else 0.


def log_axis_data(runs, sources=None):
    """Exploration axes for the logs: open -> close of each hand's first record take, cycle 1, per Range and
    joint (02F method, now also for the ring). Status "exploration": not validated product data."""
    sources = sources or {"left": "record_left_3_50233093", "right": "record_right_3_50359859"}
    out = {}
    for hand, name in sources.items():
        if not (Path(runs) / f"{name}.jsonl").is_file():
            continue                              # 02H: a runs folder without these takes has no log axes
        meta, rows, _, problem = A.load(Path(runs) / f"{name}.jsonl")
        if problem or not meta or meta.get("hand") != hand or meta.get("op") != "record":
            continue
        for r in ("0", "1"):
            key = f"driver{r}"
            h = A.holds(rows, key)
            a = [x[key]["raw"] for x in h[0] if x[key].get("applied") == 0]
            b = [x[key]["raw"] for x in h[1] if x[key].get("applied") == 0]
            if min(len(a), len(b)) < MIN_SAMPLES:
                continue
            for finger in K.FINGERS:
                joints = {}
                for j in K.FINGER[finger]["joints"]:
                    o = A.center([f[j][3:] for f in a])
                    q = A.mul(A.inv(o), A.center([f[j][3:] for f in b]))
                    n = math.hypot(*q[1:])
                    if n < 1e-9:
                        break
                    joints[j] = {"u": tuple((1 if q[0] >= 0 else -1) * v / n for v in q[1:]), "o": o}
                else:
                    out[(LOG_DEVICE, hand, finger, r)] = {"status": "exploration", "version": f"02F-axes:{name}",
                                                          "joints": joints}
    return out


# ---------------------------------------------------------------- the 10 s calibration
FAIL_TEXT = {"no_frames": "未受信", "no_signal": "開閉不足（動きが小さい）", "few_cycles": "開閉不足（往復が足りない）",
             "few_samples": "端点のサンプル不足", "repro": "繰り返し不良", "release": "開放の再現不良",
             "joint_c": "関節の開閉幅不足", "snr": "ノイズに対して開閉が小さい", "inverted": "上下反転（軸不確定）",
             "device": "装置・接続世代の変更", "no_axis": "軸データなし（未対応）", "sent": "raw と sent の端点不一致",
             "cancel": "中止", "disconnect": "切断", "loop": "ファイルの繰り返し境界をまたいだ",
             "redecompose": "開き姿勢の更新後に関節を分解できない"}


def detect(ts, s, seg):
    """Round trips open -> close -> open in one finger signal. Returns (visits, cycles, info).

    visits: (kind 'L'|'H', i0, i1, parts). i0..i1 spans the whole stay at one end (round-trip recognition);
    parts are the index ranges that are really inside the endpoint zone for >= ~100 ms of source time. Endpoint
    samples are taken from the parts only, so a shallow trip between two visits to the same end is never an
    endpoint sample (02H). cycles: (L, H, L) visit triples inside one unbroken segment. A leading closed fragment
    and a trailing incomplete trip are not counted."""
    info = {}
    if len(s) < 2:
        return [], [], info
    srt = sorted(s)
    p10, p90 = srt[int(.10 * (len(s) - 1))], srt[int(.90 * (len(s) - 1))]
    rng = p90 - p10
    info.update(p10=p10, p90=p90, range=rng)
    if rng < MIN_C:
        return [], [], info
    lo, hi = p10 + ZONE * rng, p90 - ZONE * rng
    kind = ["L" if v <= lo else "H" if v >= hi else "M" for v in s]
    runs, i = [], 0
    while i < len(s):
        j = i
        while j + 1 < len(s) and kind[j + 1] == kind[i] and seg[j + 1] == seg[i]:
            j += 1
        runs.append((kind[i], i, j))
        i = j + 1
    visits = [(k, a, b) for k, a, b in runs if k != "M" and ts[b] - ts[a] >= STABLE_MS]
    merged = []                                   # same-kind visits with no opposite visit between them
    info["partial"] = 0                           # shallow trips: left the open zone, never reached the closed one
    for k, a, b in visits:
        if merged and merged[-1][0] == k and seg[merged[-1][1]] == seg[a]:
            between = s[merged[-1][2] + 1:a]
            if k == "L" and between and max(between) > lo + .2 * (hi - lo):
                info["partial"] += 1
            merged[-1] = (k, merged[-1][1], b, merged[-1][3] + [(a, b)])
        else:
            merged.append((k, a, b, [(a, b)]))
    cyc = []
    for k in range(len(merged) - 2):
        a, b, c = merged[k:k + 3]
        if (a[0], b[0], c[0]) == ("L", "H", "L") and seg[a[1]] == seg[c[2]]:
            cyc.append((a, b, c))
    return merged, cyc, info


def idx(v):
    """Indices of the endpoint samples of one visit (its parts only)."""
    return [i for a, b in v[3] for i in range(a, b + 1)]


def settled(v):
    """Second half of every part of a visit (the smoothed sent may still be arriving at a part's start)."""
    return [i for a, b in v[3] for i in range((a + b + 1) // 2, b + 1)]


class Calibrator:
    """One explicit calibration: preparation, then 10 s in which both hands' ring and pinky are measured
    together. Every hand / finger / Range is judged on its own; a failure never discards another's success.

    `clock` must read the same source time as the frames' t (a test Clock driven with the stream, or
    SourceClock(stream_time) on the screen). Only samples with t_measure <= t < t_end are used, so the adopted
    samples do not depend on how the frames were batched or how often the screen draws."""
    def __init__(self, hands, axis_data, clock, prep_ms=PREP_MS, measure_ms=MEASURE_MS):
        self.hands, self.axis, self.clock = tuple(hands), axis_data, clock
        self.prep_ms, self.measure_ms = prep_ms, measure_ms
        self.state, self.data, self.meta, self.results = "idle", {}, {}, None

    def start(self):
        now = self.clock.now()
        self.t0, self.t_measure, self.t_end = now, now + self.prep_ms, now + self.prep_ms + self.measure_ms
        self.state, self.data, self.meta, self.results, self.lost = "prep", {}, {}, None, set()
        self.used, self.outside = None, 0              # (first, last) adopted sample time; samples outside the 10 s
        self.seen = {}                                 # (hand, rng) -> last source time of any sample (02I)
        return self

    def elapsed(self):
        """Measured seconds (0 during preparation)."""
        return max(0., min(self.measure_ms, self.clock.now() - self.t_measure)) / 1000

    def disconnect(self, hand, rng=None):
        """Mark one hand (every Range) or one hand / Range as lost. 02I: the calibrator finds lost input itself
        from the samples' own times (see feed / evaluate); this stays for an explicit user action."""
        self.lost = getattr(self, "lost", set()) | {(hand, rng)}

    def is_lost(self, hand, rng):
        return (hand, None) in self.lost or (hand, rng) in self.lost

    def stale(self, hand, rng):
        """No sample of this hand / Range for more than LOST_MS of source time (for the live gauge)."""
        last = self.seen.get((hand, rng))
        return last is not None and self.clock.now() - last > LOST_MS

    def cancel(self):
        if self.state in ("prep", "measuring"):
            self.state, self.results = "cancelled", None

    def feed(self, frames):
        now = self.clock.now()
        if self.state == "prep" and now >= self.t_measure:
            self.state = "measuring"
        if self.state not in ("prep", "measuring"):
            return
        for f in frames:
            if f.hand not in self.hands:
                continue
            hk = (f.hand, f.rng)
            if self.t0 <= f.t < self.t_end:
                self.seen[hk] = max(self.seen.get(hk, f.t), f.t)
            if not self.t_measure <= f.t < self.t_end:
                self.outside += 1                 # by the sample's own time, not by when the batch arrived
                continue
            m = self.meta.setdefault(hk, {"device": f.device, "gen": f.gen, "changed": False, "last_t": None,
                                          "epoch": f.epoch, "looped": False, "piece": f.piece, "first_t": f.t})
            # 02I: a hole of > 500 ms in one hand / Range's own sample times is a loss of that hand / Range,
            # whatever the batching or the screen's drawing interval (REVIEW_OPUS_5_5_02H 3.1)
            prev = m["last_t"] if m["last_t"] is not None else self.t_measure
            if f.t - prev > LOST_MS:
                self.lost.add(hk)
            if (f.device, f.gen) != (m["device"], m["gen"]):
                m["changed"] = True
                continue
            if f.epoch != m["epoch"]:
                m["looped"] = True                # a looping replay started again: not one continuous input
                continue
            if m["last_t"] is not None and f.t == m["last_t"]:
                continue                          # one source time counts once
            reverse = m["last_t"] is not None and f.t < m["last_t"]
            gapped = m["last_t"] is not None and f.t - m["last_t"] > GAP_MS
            if f.piece != m["piece"]:             # a reversal in file order: no round trip across it
                gapped, m["piece"] = True, f.piece
            m["last_t"] = f.t if not reverse else m["last_t"]
            if reverse:
                for finger in K.FINGERS:
                    self._buf(f, finger)["seg"] += 1
                continue
            shared = K.common_ok(f.raw) and K.common_ok(f.sent)
            for finger in K.FINGERS:
                b = self._buf(f, finger)
                if gapped or not shared:
                    b["seg"] += 1
                if not shared:
                    b["bad_common"] += 1
                    continue
                ax = self.axis.get((f.device, f.hand, finger, f.rng))
                if ax is None:
                    b["no_axis"] = True
                    continue
                if not (K.finger_ok(f.raw, finger) and K.finger_ok(f.sent, finger)):
                    b["bad_finger"] += 1
                    b["seg"] += 1
                    continue
                th, ts, qs = {}, {}, {}
                for j, jd in ax["joints"].items():
                    r1, r2 = K.split(jd["o"], jd["u"], f.raw[j][3:]), K.split(jd["o"], jd["u"], f.sent[j][3:])
                    if r1 is None or r2 is None:
                        break
                    th[j], ts[j], qs[j] = r1[0], r2[0], tuple(f.raw[j][3:])
                else:
                    cons = K.FINGER[finger]["consensus"]
                    self.used = (f.t, f.t) if self.used is None else (min(self.used[0], f.t), max(self.used[1], f.t))
                    b["t"].append(f.t)
                    b["s"].append(sum(th[j] for j in cons) / len(cons))
                    b["seg_of"].append(b["seg"])
                    b["th"].append(th)
                    b["ths"].append(ts)
                    b["q"].append(qs)
                    continue
                b["bad_finger"] += 1
                b["seg"] += 1

    def _buf(self, f, finger):
        return self.data.setdefault((f.hand, finger, f.rng), {"t": [], "s": [], "seg_of": [], "th": [], "ths": [],
                                                              "q": [], "seg": 0, "bad_common": 0, "bad_finger": 0,
                                                              "no_axis": False})

    def tick(self):
        """Advance the phases by the clock; returns True when the measurement has just finished."""
        now = self.clock.now()
        if self.state == "prep" and now >= self.t_measure:
            self.state = "measuring"
        if self.state == "measuring" and now >= self.t_end:
            self.results = self.evaluate()
            self.state = "done"
            return True
        return False

    def live(self):
        """Per hand / finger / Range: received?, completed round trips so far, provisional gauge (0-1 or None),
        lost. 02I: a hand / Range without samples for > 500 ms of source time shows no gauge (no stale value)."""
        out = {}
        for (hand, finger, r), b in self.data.items():
            _, cyc, info = detect(b["t"], b["s"], b["seg_of"])
            lost = self.stale(hand, r) or self.is_lost(hand, r)
            g = None
            if b["s"] and info.get("range", 0) > 0 and not self.stale(hand, r):
                g = min(1., max(0., (b["s"][-1] - info["p10"]) / info["range"]))
            out[(hand, finger, r)] = {"received": bool(b["s"]) and not self.stale(hand, r), "cycles": len(cyc),
                                      "gauge": g, "lost": lost}
        return out

    def _final_losses(self):
        """At the end of the 10 s: the last sample of each hand / Range must be within 500 ms of the end; a hand
        seen during the preparation that sent nothing in the 10 s is lost too."""
        for hk, m in self.meta.items():
            if m["last_t"] is not None and self.t_end - m["last_t"] > LOST_MS:
                self.lost.add(hk)
        for hk in self.seen:
            if hk not in self.meta:
                self.lost.add(hk)

    def evaluate(self):
        self._final_losses()
        res = {}
        for hand in self.hands:
            for finger in K.FINGERS:
                keys = [k for k in self.data if k[0] == hand and k[1] == finger]
                lost_r = sorted({r for h, r in self.lost if h == hand and r is not None} - {k[2] for k in keys})
                for r in lost_r:                  # seen, then nothing in the 10 s: lost, not 'never received'
                    res[(hand, finger, r)] = {"ok": False, "why": ["disconnect"], "detail": "10 秒の間に入力が途切れた",
                                              "device": None, "gen": None, "cycles": 0, "excluded": {}}
                if not keys and not lost_r:
                    why = ["disconnect"] if (hand, None) in self.lost else ["no_frames"]
                    res[(hand, finger, "1")] = {"ok": False, "why": why, "detail": "この手の入力がない",
                                                "device": None, "gen": None, "cycles": 0, "excluded": {}}
                for k in keys:
                    res[k] = self._judge(k)
        return res

    def _judge(self, key):
        hand, finger, r = key
        b = self.data[key]
        m = self.meta.get((hand, r), {})
        ax = self.axis.get((m.get("device"), hand, finger, r))
        base = {"ok": False, "device": m.get("device"), "gen": m.get("gen"), "cycles": 0,
                "excluded": {"shared input": b["bad_common"], "finger input": b["bad_finger"]}}
        if m.get("changed"):
            return dict(base, why=["device"])
        if m.get("looped"):
            return dict(base, why=["loop"])
        if self.is_lost(hand, r):
            return dict(base, why=["disconnect"], cycles=len(detect(b["t"], b["s"], b["seg_of"])[1]))
        if ax is None or b["no_axis"]:
            return dict(base, why=["no_axis"])
        if not b["s"]:
            return dict(base, why=["no_frames"])
        visits, cyc, info = detect(b["t"], b["s"], b["seg_of"])
        base.update(cycles=len(cyc), range=info.get("range"), partial=info.get("partial", 0))
        if info.get("range", 0) < MIN_C:
            return dict(base, why=["no_signal"])
        if len(cyc) < MIN_CYCLES:
            return dict(base, why=["few_cycles"])
        joints = K.FINGER[finger]["joints"]
        rep = lambda lst, v: median(lst[i] for i in idx(v))
        opens = [c[0] for c in cyc] + [cyc[-1][2]]
        nL = sum(len(idx(v)) for v in opens)
        nH = sum(len(idx(c[1])) for c in cyc)
        base.update(samples_open=nL, samples_closed=nH)
        if min(nL, nH) < MIN_SAMPLES:
            return dict(base, why=["few_samples"])
        why = []
        amp = [rep(b["s"], c[1]) - rep(b["s"], c[0]) for c in cyc]
        prov_amp = sum(amp[:2]) / 2
        prov_open = sum(rep(b["s"], c[0]) for c in cyc[:2]) / 2
        rel = abs(amp[-1] - prov_amp) / prov_amp if prov_amp > 0 else math.inf
        # signed return of the last open end (+ = stayed more closed, - = opened further); judged on |value| (02H)
        release = (rep(b["s"], cyc[-1][2]) - prov_open) / prov_amp if prov_amp > 0 else math.inf
        base.update(amplitudes=amp, repro=rel, release=release)
        if prov_amp <= 0 or rel > MAX_REL:
            why.append("repro")
        if not abs(release) <= MAX_REL:
            why.append("release")
        # endpoint quaternions: one representative per visit, every round trip weighted equally
        o, u, C, sig, csent, jinfo = {}, {}, {}, {}, {}, {}
        for j in joints:
            jd = ax["joints"][j]
            ov = [A.center([b["q"][i][j] for i in idx(v)]) for v in opens]
            o[j] = A.center(ov)
            u[j] = jd["u"]
            th = lambda i: K.split(o[j], u[j], b["q"][i][j])
            closes = [[th(i) for i in idx(c[1])] for c in cyc]
            open_th = [[th(i) for i in idx(v)] for v in opens]
            if any(x is None for cl in closes + open_th for x in cl):
                why.append("redecompose")         # this finger only; the other fingers keep their results
                continue
            closes = [[x[0] for x in cl] for cl in closes]
            open_th = [[x[0] for x in v] for v in open_th]
            close_rep = [median(cl) for cl in closes]
            open_rep = [median(v) for v in open_th]
            C[j] = sum(close_rep) / len(close_rep) - sum(open_rep) / len(open_rep)
            # sigma: MAD inside the open visits and inside the closed visits, the larger one (CALIBRATION.md 3.5)
            mad_o = median(abs(x - median(v)) for v in open_th for x in v)
            mad_c = median(abs(x - median(cl)) for cl in closes for x in cl)
            sig[j] = max(.25, 1.4826 * max(mad_o, mad_c))
            # raw / sent endpoints must agree (calibration from raw, current angle from sent)
            dsent = [median(b["ths"][i][j] for i in settled(v)) - median(b["th"][i][j] for i in settled(v))
                     for v in [c[1] for c in cyc] + opens]
            csent[j] = max(abs(v) for v in dsent)
            # inversion: the closed end must be farther from the stored open reference than the open end
            far_c = A.dist(jd["o"], A.center([b["q"][i][j] for c in cyc for i in idx(c[1])]))
            far_o = A.dist(jd["o"], o[j])
            jamp = [cr - orp for cr, orp in zip(close_rep, open_rep)]
            jrel = abs(jamp[-1] - sum(jamp[:2]) / 2) / (sum(jamp[:2]) / 2) if sum(jamp[:2]) > 0 else math.inf
            jinfo[j] = {"C": C[j], "sigma": sig[j], "sigma_open": max(.25, 1.4826 * mad_o),
                        "sigma_closed": max(.25, 1.4826 * mad_c), "snr": C[j] / sig[j], "repro": jrel,
                        "sent_gap": csent[j], "inverted": far_c <= far_o}
            if far_c <= far_o:
                why.append("inverted")
            if C[j] < MIN_C:
                why.append("joint_c")
            elif C[j] / sig[j] < MIN_SNR:
                why.append("snr")
            elif jrel > MAX_REL:
                why.append("repro")
            if csent[j] > MAX_REL * max(C[j], MIN_C):
                why.append("sent")
        base["joints"] = jinfo
        why = sorted(set(why), key=list(FAIL_TEXT).index)
        if why:
            return dict(base, why=why)
        prof = {"method": METHOD, "dataVersion": ax["version"], "axisStatus": ax["status"],
                "device": m["device"], "hand": hand, "finger": finger, "range": r, "generation": m["gen"],
                "o": {j: list(o[j]) for j in joints}, "u": {j: list(u[j]) for j in joints},
                "C": C, "sigma": sig, "quality": {"cycles": len(cyc), "partial": info.get("partial", 0), "repro": rel,
                                                    "release": release, "samples_open": nL, "samples_closed": nH,
                                                    "joints": {j: {k: v for k, v in jinfo[j].items()
                                                                   if k != "inverted"} for j in joints}}}
        return dict(base, ok=True, why=[], profile=prof)


def summary(results, hands, before=()):
    """Japanese end message. before: (hand, finger, rng) keys that had a saved calibration before this run.
    A finger that failed keeps its previous value only if it had one; otherwise it stays uncalibrated. When one
    Range of a finger succeeded and another failed, both are named."""
    saved, kept = [], []
    before = set(before)
    for hand in hands:
        for finger in K.FINGERS:
            rs = {k: v for k, v in results.items() if k[0] == hand and k[1] == finger}
            name = K.HAND_LABEL[hand] + K.FINGER[finger]["label"]
            ok = sorted(k[2] for k, v in rs.items() if v["ok"])
            bad = {k: v for k, v in rs.items() if not v["ok"]}
            if ok and not bad:
                saved.append(name)
                continue
            if ok:
                saved.append(name + "（" + "・".join(f"R{r}" for r in ok) + "）")
            for k, v in sorted(bad.items()):
                why = "・".join(FAIL_TEXT[w] for w in sorted(set(v["why"]), key=list(FAIL_TEXT).index)) or "不明"
                who = name + (f" R{k[2]}" if ok or len(rs) > 1 else "")
                tail = "前回の値を維持しました" if k in before else "未校正のままです"
                kept.append(f"{who}は{why}のため{tail}")
    text = ("・".join(saved) + "を保存しました。") if saved else "保存した指はありません（書き込みなし）。"
    return text + ("".join(k + "。" for k in kept))
