"""PINKY_WIP 02G/02H/02I: ring and pinky assist, per-finger correction (CALIBRATION.md section 4). Offline only.

No VR API, no IPC, no shared memory, nothing is sent anywhere. The adopted output of every frame is the
original sent pose (`adopted`); the corrected joints and Aux are diagnostics for the prototype screen.

The same function corrects each finger from the same uncorrected sent pose. One finger's settings, input or
result never feed the other finger. Thumb, index, middle, buttons and triggers are never touched.
"""
import math

import analyze as A

HANDS = ("left", "right")
FINGERS = ("ring", "pinky")
FINGER = {
    "ring": {"joints": ("17", "18", "19"), "consensus": ("18", "19"), "aux": "29",
             "chain": ("16", "17", "18", "19", "20"), "label": "薬指"},
    "pinky": {"joints": ("22", "23", "24"), "consensus": ("23", "24"), "aux": "30",
              "chain": ("21", "22", "23", "24", "25"), "label": "小指"},
}
HAND_LABEL = {"left": "左", "right": "右"}
COMMON = ("0", "1")                       # root and wrist: shared by both fingers

DEFAULT_CONTROL = {"enabled": True, "deadZone": 25, "level": 50, "openOverride": None}   # CALIBRATION.md 2
OPEN_MAX, GRIP_MAX = .04, .16             # dead zone widths at 100 (fraction of C)
# 02H comparison (REVIEW_OPUS_5_5_02G 2.1). A = the 02G map. B = A whose added bend fades out near the open end.
# C = B with the cap of the added bend raised from 1 to 1.25 (synthetic comparison only, not a screen setting).
# 02I (REVIEW_OPUS_5_5_02H 2.2): B2 / C2 = B / C with one more limit on the added bend near the open end,
#   p = min(0.40 C, 0.20 T), delta2 = min(delta, 2.5 max(0, x - p)), F2 = x + L/100 delta2.
#   Synthetic comparison only; the screen uses B. C / C2 raise the cap and stay separate synthetic experiments.
FORMULAS = {"A": {"fade": False, "gcap": 1., "clip": False}, "B": {"fade": True, "gcap": 1., "clip": False},
            "C": {"fade": True, "gcap": 1.25, "clip": False}, "B2": {"fade": True, "gcap": 1., "clip": True},
            "C2": {"fade": True, "gcap": 1.25, "clip": True}}
FADE_LO, FADE_SPAN = .20, .40             # B / C: no added bend below 20 % of C, full from 60 % of C
CLIP_C, CLIP_T, CLIP_SLOPE = .40, .20, 2.5     # B2 / C2: p = min(.40 C, .20 T), slope 2.5 above p
SCREEN_FORMULA = "B2"                     # 02J: the prototype screen's synthetic preview (REVIEW_OPUS_5_5_02I 4)


# ---------------------------------------------------------------- quaternion helpers
def finite_pose(p, n=7):
    return (isinstance(p, (list, tuple)) and len(p) == n and all(isinstance(v, (int, float)) for v in p)
            and all(math.isfinite(v) for v in p) and .98 < math.hypot(*p[3:]) < 1.02)


def neg(q):
    return tuple(-c for c in q)


def axis_angle(u, deg):
    h = math.radians(deg) / 2
    return (math.cos(h), *(c * math.sin(h) for c in u))


def split(o, u, q):
    """(theta deg, swing) of q against open o and closing axis u (DESIGN 4.1), or None near the singular case."""
    d = A.mul(A.inv(o), A.unit(q))
    if d[0] < 0:
        d = neg(d)
    v = sum(a * b for a, b in zip(d[1:], u))
    n = math.hypot(d[0], v)
    if n < 1e-6:
        return None
    twist = (d[0] / n, *(c * v / n for c in u))
    return math.degrees(2 * math.atan2(v, d[0])), A.unit(A.mul(d, A.inv(twist)))


def inverse(p):
    q = A.inv(A.unit(p[3:]))
    v = A.mul(A.mul(q, (0, *[-c for c in p[:3]])), A.inv(q))
    return tuple(v[1:]) + q


def fk(pose, finger):
    t = pose["1"]
    for b in FINGER[finger]["chain"]:
        t = A.compose(t, pose[b])
    return t


def gap(a, b):
    return 1000 * math.dist(a[:3], b[:3]), A.dist(a[3:], b[3:])


# ---------------------------------------------------------------- settings
def check_control(c):
    """A validated copy of one finger's control, or ValueError. Values are integers 0-100."""
    if not isinstance(c, dict):
        raise ValueError("control must be an object")
    out = {}
    if not isinstance(c.get("enabled"), bool):
        raise ValueError("enabled must be true/false")
    out["enabled"] = c["enabled"]
    for k in ("deadZone", "level"):
        v = c.get(k)
        if not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 100:
            raise ValueError(f"{k} must be an integer 0-100")
        out[k] = v
    v = c.get("openOverride")
    if v is not None and (not isinstance(v, int) or isinstance(v, bool) or not 0 <= v <= 100):
        raise ValueError("openOverride must be null or an integer 0-100")
    out["openOverride"] = v
    return out


def widths(c):
    """(open side %, grip side %) of the range of motion, as shown on the screen."""
    do = c["deadZone"] if c["openOverride"] is None else c["openOverride"]
    return OPEN_MAX * do / 100, GRIP_MAX * c["deadZone"] / 100


def no_effect(c):
    """Both effects are zero: no dead zone on either side and level 0 -> the original output, no arithmetic."""
    return c["deadZone"] == 0 and c["level"] == 0 and not c["openOverride"]


def describe(finger, c):
    o, g = widths(c)
    name = FINGER[finger]["label"]
    # 02I (REVIEW_OPUS_5_5_02H 3.3): the level sets the largest amount added, not a share added everywhere
    lines = [f"{name}の幅   開き側 {100 * o:.1f}%   握り側 {100 * g:.1f}%",
             f"補正レベル {c['level']}: 最大の補正量を調整します（開き付近では補正を弱めます）"]
    if c["openOverride"] is not None:
        lines.append(f"開き側は個別指定 {c['openOverride']}（デッドゾーンを変えても固定）")
    return lines


# ---------------------------------------------------------------- the per-joint map (CALIBRATION.md 4)
def map_angle(theta, C, sigma, T, dead, level, open_override=None, formula="A"):
    """Corrected angle F for one joint. Degrees from the calibrated open pose.
    Returns (F, x, delta) where x is the dead-zone stage and delta the added bend before the level
    (for B and C, delta already includes the fade h near the open end; for B2 and C2 also the limit near the
    open end)."""
    if not all(math.isfinite(v) for v in (theta, C, sigma, T)) or C <= 0 or sigma <= 0:
        raise ValueError("map_angle needs finite theta, T and C > 0, sigma > 0")
    fm = FORMULAS[formula]
    d = dead / 100
    do = (dead if open_override is None else open_override) / 100
    a = OPEN_MAX * do * C
    b = GRIP_MAX * d * C
    x = theta
    if 0 < theta < 3 * a:
        x = max(0., 1.5 * (theta - a))
    elif C - 3 * b < theta < C:
        x = C - max(0., 1.5 * (C - theta - b))
    n = 2 * sigma
    u = min(1., max(0., (x - n) / n))
    w = u * u * (3 - 2 * u)
    g = min(fm["gcap"], max(0., T / C - 1))
    delta = 0. if T - C <= n else w * min(max(0., T - x), max(0., x) * g)
    if fm["fade"] and delta:
        v = min(1., max(0., (x / C - FADE_LO) / FADE_SPAN))
        delta *= v * v * (3 - 2 * v)
    if fm["clip"] and delta:
        p = min(CLIP_C * C, CLIP_T * T)
        delta = min(delta, CLIP_SLOPE * max(0., x - p))
    return x + level / 100 * delta, x, delta


# ---------------------------------------------------------------- one finger, one frame
def common_ok(pose):
    return isinstance(pose, dict) and all(finite_pose(pose.get(b)) for b in COMMON)


def finger_ok(pose, finger):
    f = FINGER[finger]
    return all(finite_pose(pose.get(b)) for b in (*f["chain"], f["aux"]))


def correct_finger(pose, finger, control, profile, target, master=True, formula="A", aux=True):
    """Diagnostic candidate for one finger from the uncorrected sent pose. Never modifies `pose`.

    profile: {"o": {j: q}, "u": {j: axis}, "C": {j: deg}, "sigma": {j: deg}} for this hand/finger/Range.
    target:  {j: deg} verified target for the same key, or None (unsupported).
    formula: "A" (02G), "B" (02I: the screen's synthetic preview), or the comparison maps "C", "B2", "C2"
    (evaluation only).
    aux=False skips the diagnostic Aux (evaluation speed); the joints are the same.
    Returns {"status": "pass"|"skip"|"ok", "why", "joints": {j: q'}, "theta", "x", "F", "delta", "aux"}."""
    if not master:
        return {"status": "pass", "why": "全体 OFF"}
    if not control["enabled"]:
        return {"status": "pass", "why": "指 OFF"}
    if no_effect(control):
        return {"status": "pass", "why": "デッドゾーン 0・補正レベル 0（演算なし）"}
    if profile is None:
        return {"status": "skip", "why": "未校正"}
    if target is None:
        return {"status": "skip", "why": "検証済みの目標なし（未対応）"}
    if not common_ok(pose):
        return {"status": "skip", "why": "手首・共通入力の不正"}
    if not finger_ok(pose, finger):
        return {"status": "skip", "why": "この指の入力の不正"}
    f = FINGER[finger]
    out = {"status": "ok", "why": "", "theta": {}, "x": {}, "F": {}, "delta": {}, "joints": {}}
    for j in f["joints"]:
        try:
            C, sig, T = profile["C"][j], profile["sigma"][j], float(target[j])
            o, u = profile["o"][j], profile["u"][j]
        except (KeyError, TypeError, ValueError):
            return {"status": "skip", "why": f"校正・目標の欠落 {j}"}
        if not (math.isfinite(T) and 0 < T < 180 and math.isfinite(C) and C > 0 and sig > 0):
            return {"status": "skip", "why": f"校正・目標の不正 {j}"}
        r = split(o, u, pose[j][3:])
        if r is None or abs(r[0]) > 170:
            return {"status": "skip", "why": f"関節 {j} を分解できない"}
        th, sw = r
        F, x, dl = map_angle(th, C, sig, T, control["deadZone"], control["level"], control["openOverride"], formula)
        out["theta"][j], out["x"][j], out["F"][j], out["delta"][j] = th, x, F, dl
        if F == th:
            out["joints"][j] = tuple(pose[j][3:])               # zero change: no renormalization
            continue
        q = A.unit(A.mul(A.mul(o, sw), axis_angle(u, F)))
        if sum(a * b for a, b in zip(q, pose[j][3:])) < 0:
            q = neg(q)
        out["joints"][j] = q
    if not aux:
        return out
    virt = dict(pose)
    for j, q in out["joints"].items():
        virt[j] = list(pose[j][:3]) + list(q)
    out["aux"] = A.compose(A.compose(fk(virt, finger), inverse(fk(pose, finger))), pose[f["aux"]])
    return out


def correct_hand(pose, hand, rng, controls, profiles, targets, master=True, order=FINGERS, formula="A"):
    """Both fingers of one hand from the same sent pose. Returns the adopted output (always `pose` itself),
    per-finger diagnostics and a diagnostic virtual pose in which only the corrected fingers differ."""
    res = {}
    for finger in order:
        key = (hand, finger, rng)
        res[finger] = correct_finger(pose, finger, controls[hand][finger], profiles.get(key), targets.get(key),
                                     master, formula)
    virt = dict(pose)
    for finger in FINGERS:
        r = res[finger]
        if r["status"] == "ok":
            for j, q in r["joints"].items():
                virt[j] = list(pose[j][:3]) + list(q)
            virt[FINGER[finger]["aux"]] = list(r["aux"])
    return {"adopted": adopted(pose), "fingers": res, "virtual": virt}


def adopted(sent):
    """The output this prototype adopts: always the original sent pose (REVIEW_OPUS_5_5_02F 3)."""
    return sent


def curl(F, T):
    """Test-only finger curl: mean over the joints of clamp(F/T, 0, 1). Not a SteamVR or VRChat value."""
    return sum(min(1., max(0., F[j] / T[j])) for j in F) / len(F)
