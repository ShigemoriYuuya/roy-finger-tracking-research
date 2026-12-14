"""PINKY_WIP 02G/02H/02I: synthetic scenarios for the prototype screen, the evaluation CLI and the tests.

Test data only. The targets T are the synthetic device's known values; they are never product presets and
nothing here imitates a real user, a real measurement or a VRChat result.
"""
import assist_calib as C
import assist_core as K

ALL = [(h, f) for h in K.HANDS for f in K.FINGERS]


def _cyc(t0, period=2500, phase=0, **kw):
    return C.cycles(period=period, start=t0 + 200, phase=phase, **kw)


def _fs(t0, deficit="linear", **over):
    """Default: every finger opens and closes ~4 times in 10 s with its own phase; ring and pinky differ."""
    out = {}
    for h, f in ALL:
        ph = (0 if f == "ring" else 170) + (0 if h == "right" else 90)
        out[(h, f)] = C.FingerSim(track=_cyc(t0, phase=ph), deficit=deficit)
    for k, v in over.items():
        h, f = k.split("_")
        out[(h, f)] = v
    return out


# name -> builder(t0) returning (fingers, stream kwargs). t0 = stream time where the 10 s measurement starts.
CALIBRATION = {
    "標準: 両手 4 指とも届かない（55%）": lambda t0: (_fs(t0), {}),
    "薬指だけ届かない": lambda t0: ({**_fs(t0, "none"), **{(h, "ring"): C.FingerSim(track=_cyc(t0), deficit="linear")
                                                        for h in K.HANDS}}, {}),
    "小指だけ届かない": lambda t0: ({**_fs(t0, "none"), **{(h, "pinky"): C.FingerSim(track=_cyc(t0, phase=170),
                                                                                    deficit="linear") for h in K.HANDS}}, {}),
    "片手失敗: 左手が動かない": lambda t0: (_fs(t0, left_ring=C.FingerSim(track=C.still()),
                                       left_pinky=C.FingerSim(track=C.still())), {}),
    "開始時から握っている": lambda t0: (_fs(t0, **{f"{h}_{f}": C.FingerSim(track=C.cycles(
        period=3600, start=t0 - 1500, shape=(.08, .12, .5, .12))) for h, f in ALL}), {}),
    "指ごとにタイミングがずれる": lambda t0: ({(h, f): C.FingerSim(track=_cyc(t0, period=2300 if f == "ring" else 2700,
                                                                         phase=0 if f == "ring" else 650))
                                       for h, f in ALL}, {}),
    "浅い 1 往復を含む": lambda t0: (_fs(t0, **{f"{h}_{f}": C.FingerSim(track=_shallow(t0)) for h, f in ALL}), {}),
    "ノイズが大きい": lambda t0: (_fs(t0, **{f"{h}_{f}": C.FingerSim(track=_cyc(t0), noise=4.) for h, f in ALL}), {}),
    "欠測あり（300 ms の途切れ 2 回）": lambda t0: (_fs(t0), {"drop": (("both", t0 + 3300, t0 + 3600),
                                                                ("both", t0 + 5800, t0 + 6100))}),
    "上下反転: 左小指": lambda t0: (_fs(t0, left_pinky=C.FingerSim(track=_cyc(t0, phase=170), inverted=True)), {}),
    "動かない指: 右薬指": lambda t0: (_fs(t0, right_ring=C.FingerSim(track=C.still())), {}),
    "薬指だけ動く（小指は静止）": lambda t0: (_fs(t0, **{f"{h}_pinky": C.FingerSim(track=C.still()) for h in K.HANDS}),
                                      {}),
    "入力不足: ゆっくり 1 往復半": lambda t0: (_fs(t0, **{f"{h}_{f}": C.FingerSim(track=_cyc(t0, period=6000))
                                                     for h, f in ALL}), {}),
}


def _shallow(t0):
    deep, shallow = _cyc(t0), _cyc(t0, depth=.45)
    return lambda t: shallow(t) if t0 + 200 + 2500 <= t < t0 + 200 + 5000 else deep(t)


# ---------------------------------------------------------------- grip and release (known truth)
def hold_track(t0, grips=4, open_ms=1400, up=250, hold=1600, down=250, depth=1., open_level=0., delay=0,
               sag=None, intent="grip", steps=None):
    """Truth for scoring: open hold, ramp, closed hold, ramp, repeated. Returns (track, phases).
    sag = (fraction of the hold, level): from that point of every hold the finger relaxes to `level` and stays
    there until the release (02H counterexample). intent: "grip", "shallow" (a deliberate partial grip whose
    intended curl is `depth`), "track" (continuous movement, no hold to score) or "loosen".
    steps (02I): levels the hold walks through in equal parts, e.g. (1, .9, .8, .7) = grip fully, then loosen a
    little at a time; each step's last part is scored against its level (phases["steps"])."""
    if steps:
        return _steps_track(t0, grips, open_ms, up, hold, down, depth, open_level, delay, steps)
    period = open_ms + up + hold + down
    shape = (open_ms / period, up / period, hold / period, down / period)
    base = C.cycles(period=period, start=t0 + delay, n=grips, depth=depth, open_level=open_level, shape=shape)
    phases = []
    for i in range(grips):
        s = t0 + delay + i * period
        phases.append({"open": (s, s + open_ms), "grip": (s + open_ms + up, s + open_ms + up + hold),
                       "release": s + open_ms + up + hold, "next_open": (s + period, s + period + open_ms),
                       "intent": intent, "target": depth})
    if sag is None:
        return base, phases
    frac, level = sag

    def tr(t):
        for p in phases:
            a, b = p["grip"]
            m = a + frac * (b - a)
            if m <= t < b + down:
                k = min(1., (t - m) / 150.)               # relax over 150 ms, then stay
                v = depth + (open_level + (depth - open_level) * level - depth) * C.smooth(k)
                return v if t < b else v * (1 - C.smooth((t - b) / down)) + open_level * C.smooth((t - b) / down)
        return base(t)
    return tr, phases


def _steps_track(t0, grips, open_ms, up, hold, down, depth, open_level, delay, steps):
    period = open_ms + up + hold + down
    part = hold / len(steps)
    ramp = 150.

    def tr(t):
        k = t - t0 - delay
        if k < 0:
            return open_level
        i, r = divmod(k, period)
        if i >= grips:
            return open_level
        top = lambda lv: open_level + (depth * lv - open_level)
        if r < open_ms:
            return open_level
        if r < open_ms + up:
            return open_level + (top(steps[0]) - open_level) * C.smooth((r - open_ms) / up)
        if r < open_ms + up + hold:
            q = r - open_ms - up
            n = min(len(steps) - 1, int(q // part))
            if n == 0 or q - n * part >= ramp:
                return top(steps[n])
            return top(steps[n - 1]) + (top(steps[n]) - top(steps[n - 1])) * C.smooth((q - n * part) / ramp)
        if r < period:
            return top(steps[-1]) + (open_level - top(steps[-1])) * C.smooth((r - open_ms - up - hold) / down)
        return open_level
    phases = []
    for i in range(grips):
        s = t0 + delay + i * period
        g0 = s + open_ms + up
        phases.append({"open": (s, s + open_ms), "grip": (g0, g0 + hold), "release": g0 + hold,
                       "next_open": (s + period, s + period + open_ms), "intent": "loosen", "target": depth,
                       "steps": [(depth * lv, g0 + n * part + ramp + 50, g0 + (n + 1) * part)
                                 for n, lv in enumerate(steps)]})
    return tr, phases


# 02I: each hand / finger has its own jitter phase (rad); fixed, not drawn from the seed
JITTER_PHASE = {("left", "ring"): 0., ("left", "pinky"): 1.9, ("right", "ring"): 3.7, ("right", "pinky"): 5.3}
# 02I: per-joint reach at y = 1 (the proximal joint reaches more than the distal ones); synthetic only
JOINT_DEFICIT = {"ring": {"17": .70, "18": .55, "19": .40}, "pinky": {"22": .65, "23": .50, "24": .40}}


def evaluation(name):
    """(calibration fingers, evaluation fingers builder(t0) -> {(hand, finger): (FingerSim, phases)})."""
    def ev(t0, **per):
        out = {}
        for h, f in ALL:
            spec = per.get(f, per.get("all", {}))
            sim_kw = {k: v for k, v in spec.items() if k in ("deficit", "noise", "open_shift", "jitter", "inverted")}
            if spec.get("jitter_phase"):
                sim_kw["jitter_phase"] = JITTER_PHASE[(h, f)]
            if spec.get("joint_deficit"):
                sim_kw["joint_deficit"] = JOINT_DEFICIT[f]
            tr_kw = {k: v for k, v in spec.items() if k in ("depth", "open_level", "delay", "hold", "open_ms", "sag",
                                                           "intent", "up", "down", "steps")}
            if "release_ms" in per:                     # 02I variant: a slower opening movement for every finger
                tr_kw["down"] = per["release_ms"]
            if spec.get("still"):
                out[(h, f)] = (C.FingerSim(track=C.still(), **sim_kw), [])
                continue
            tr, ph = hold_track(t0, **tr_kw)
            out[(h, f)] = (C.FingerSim(track=tr, **sim_kw), ph)
        return out
    specs = {
        "狭い入力域（40%）": ({"all": {"deficit": "narrow"}}, {"all": {"deficit": "narrow"}}),
        "正常（不足なし）": ({"all": {"deficit": "none"}}, {"all": {"deficit": "none"}}),
        "非線形の不足": ({"all": {"deficit": "curved"}}, {"all": {"deficit": "curved"}}),
        "握り終端付近で揺れる": ({"all": {"deficit": "linear"}}, {"all": {"deficit": "linear", "jitter": .06}}),
        "浅く握る（届く範囲の 80%）": ({"all": {"deficit": "linear"}}, {"all": {"deficit": "linear", "depth": .8}}),
        "開放時に残る（12%）": ({"all": {"deficit": "linear"}}, {"all": {"deficit": "linear", "open_level": .12}}),
        "開き基準のずれ（+6°）": ({"all": {"deficit": "linear"}}, {"all": {"deficit": "linear", "open_shift": 6.}}),
        "片指だけ不足（小指 55%、薬指は届く）": ({"ring": {"deficit": "none"}, "pinky": {"deficit": "linear"}},
                                      {"ring": {"deficit": "none"}, "pinky": {"deficit": "linear"}}),
        "両指不足": ({"all": {"deficit": "linear"}}, {"all": {"deficit": "linear"}}),
        "片指が無反応（小指が動かない）": ({"ring": {"deficit": "linear"}, "pinky": {"still": True}},
                                   {"ring": {"deficit": "linear"}, "pinky": {"still": True}}),
        "薬指を閉じて小指を開く": ({"all": {"deficit": "linear"}},
                         {"ring": {"deficit": "linear"}, "pinky": {"deficit": "linear", "still": True}}),
        "小指を閉じて薬指を開く": ({"all": {"deficit": "linear"}},
                         {"ring": {"deficit": "linear", "still": True}, "pinky": {"deficit": "linear"}}),
        "別々に離す（小指が 400 ms 遅れる）": ({"all": {"deficit": "linear"}},
                                  {"ring": {"deficit": "linear"}, "pinky": {"deficit": "linear", "delay": 0,
                                                                            "hold": 2000}}),
        # 02H (REVIEW_OPUS_5_5_02G 3 priority 1 and 4)
        "保持の途中で緩む（戻らない）": ({"all": {"deficit": "linear"}},
                              {"all": {"deficit": "linear", "sag": (.5, .75)}}),
        "そろえて握り小指だけ毎回 400 ms 遅く離す": ({"all": {"deficit": "linear"}},
                                       {"ring": {"deficit": "linear"},
                                        "pinky": {"deficit": "linear", "open_ms": 1000, "hold": 2000,
                                                  "delay": 400}}),
        "保持窓が重ならない（交互に握る）": ({"all": {"deficit": "linear"}},
                                {"ring": {"deficit": "linear"}, "pinky": {"deficit": "linear", "delay": 1750}}),
        "開き基準のずれ（+6°）と握りの揺れ": ({"all": {"deficit": "linear"}},
                                 {"all": {"deficit": "linear", "open_shift": 6., "jitter": .06}}),
        "意図的な浅握り（目標の 50%）": ({"all": {"deficit": "linear"}},
                              {"all": {"deficit": "linear", "depth": .5, "intent": "shallow"}}),
        # 02I (REVIEW_OPUS_5_5_02H 2.2)
        "開き基準のずれ（+9°）": ({"all": {"deficit": "linear"}}, {"all": {"deficit": "linear", "open_shift": 9.}}),
        "開き基準のずれ（+12°、限界の記録）": ({"all": {"deficit": "linear"}},
                                  {"all": {"deficit": "linear", "open_shift": 12.}}),
        "狭い入力域（40%）と開き基準のずれ（+6°）": ({"all": {"deficit": "narrow"}},
                                       {"all": {"deficit": "narrow", "open_shift": 6.}}),
        "揺れ（指ごとの位相、振幅が連続的に立ち上がる）": ({"all": {"deficit": "linear"}},
                                         {"all": {"deficit": "linear", "jitter": .06, "jitter_phase": True}}),
        "開き基準のずれ（+6°）と揺れ（指ごとの位相）": ({"all": {"deficit": "linear"}},
                                       {"all": {"deficit": "linear", "open_shift": 6., "jitter": .06,
                                                "jitter_phase": True}}),
        "意図的な浅握り（目標の 25%）": ({"all": {"deficit": "linear"}},
                              {"all": {"deficit": "linear", "depth": .25, "intent": "shallow"}}),
        "意図的な浅握り（目標の 75%）": ({"all": {"deficit": "linear"}},
                              {"all": {"deficit": "linear", "depth": .75, "intent": "shallow"}}),
        "意図的な浅握り（目標の 80%）": ({"all": {"deficit": "linear"}},
                              {"all": {"deficit": "linear", "depth": .8, "intent": "shallow"}}),
        "通常の連続開閉（保持なし）": ({"all": {"deficit": "linear"}},
                            {"all": {"deficit": "linear", "open_ms": 100, "up": 900, "hold": 100, "down": 900,
                                     "intent": "track"}}),
        "握り切りから少しずつ緩める（100→90→80→70%）": ({"all": {"deficit": "linear"}},
                                          {"all": {"deficit": "linear", "hold": 2000, "steps": (1., .9, .8, .7)}}),
        "関節ごとに不足量が違う（近位 70→遠位 40%）": ({"all": {"joint_deficit": True}},
                                         {"all": {"joint_deficit": True}}),
        "正常な指と不足の指（薬指は届く）と緩める動作": ({"ring": {"deficit": "none"}, "pinky": {"deficit": "linear"}},
                                       {"ring": {"deficit": "none", "hold": 2000, "steps": (1., .9, .8, .7)},
                                        "pinky": {"deficit": "linear", "hold": 2000, "steps": (1., .9, .8, .7)}}),
    }
    # 02J (REVIEW_OPUS_5_5_02I 4): an opening shift together with an intended shallow grip, for the 55 % person and
    # the 40 % person (the C2 control). The +0 deg rows of the 55 % person are the 02I shallow cases above.
    for d in (50, 75, 80):
        for sh in (0, 6, 9):
            if sh:
                specs[f"意図的な浅握り（目標の {d}%）と開き基準のずれ（+{sh}°）"] = (
                    {"all": {"deficit": "linear"}},
                    {"all": {"deficit": "linear", "depth": d / 100, "intent": "shallow", "open_shift": float(sh)}})
            specs[f"狭い入力域（40%）で意図的な浅握り（目標の {d}%）" + (f"と開き基準のずれ（+{sh}°）" if sh else "")] = (
                {"all": {"deficit": "narrow"}},
                {"all": {"deficit": "narrow", "depth": d / 100, "intent": "shallow", "open_shift": float(sh)}})
    # 02K (REVIEW_OPUS_5_5_02J 3.1): small shifts +3 / -3 deg for the 55 % person (full grips and shallow grips) and
    # a shift of one finger only. The calibration is the unshifted person, as in every shift case.
    for sh, tag in ((3., "+3°"), (-3., "−3°")):
        specs[f"開き基準のずれ（{tag}）"] = ({"all": {"deficit": "linear"}},
                                       {"all": {"deficit": "linear", "open_shift": sh}})
        for d in (50, 75, 80):
            specs[f"意図的な浅握り（目標の {d}%）と開き基準のずれ（{tag}）"] = (
                {"all": {"deficit": "linear"}},
                {"all": {"deficit": "linear", "depth": d / 100, "intent": "shallow", "open_shift": sh}})
    for fi, other, lab in (("pinky", "ring", "小指"), ("ring", "pinky", "薬指")):
        specs[f"片指だけ開き基準のずれ（{lab} +6°）"] = (
            {"all": {"deficit": "linear"}},
            {fi: {"deficit": "linear", "open_shift": 6.}, other: {"deficit": "linear"}})
    specs["片指だけ開き基準のずれ（小指 +6°）と意図的な浅握り（目標の 75%）"] = (
        {"all": {"deficit": "linear"}},
        {"pinky": {"deficit": "linear", "depth": .75, "intent": "shallow", "open_shift": 6.},
         "ring": {"deficit": "linear", "depth": .75, "intent": "shallow"}})
    cal, evs = specs[name]
    calib = {}
    for h, f in ALL:
        spec = cal.get(f, cal.get("all", {}))
        calib[(h, f)] = C.FingerSim(track=C.still() if spec.get("still") else None, deficit=spec.get("deficit", "linear"),
                                    joint_deficit=JOINT_DEFICIT[f] if spec.get("joint_deficit") else None)
    return calib, (lambda t0, release_ms=None: ev(t0, **evs, **({"release_ms": release_ms} if release_ms else {})))


EVALUATION = ["狭い入力域（40%）", "正常（不足なし）", "非線形の不足", "握り終端付近で揺れる", "浅く握る（届く範囲の 80%）",
              "開放時に残る（12%）", "開き基準のずれ（+6°）", "片指だけ不足（小指 55%、薬指は届く）", "両指不足",
              "片指が無反応（小指が動かない）", "薬指を閉じて小指を開く", "小指を閉じて薬指を開く", "別々に離す（小指が 400 ms 遅れる）"]
EVALUATION_02H = ["保持の途中で緩む（戻らない）", "そろえて握り小指だけ毎回 400 ms 遅く離す", "保持窓が重ならない（交互に握る）",
                  "開き基準のずれ（+6°）と握りの揺れ", "意図的な浅握り（目標の 50%）"]
EVALUATION_02I = ["開き基準のずれ（+9°）", "開き基準のずれ（+12°、限界の記録）", "狭い入力域（40%）と開き基準のずれ（+6°）",
                  "揺れ（指ごとの位相、振幅が連続的に立ち上がる）", "開き基準のずれ（+6°）と揺れ（指ごとの位相）",
                  "意図的な浅握り（目標の 25%）", "意図的な浅握り（目標の 75%）", "意図的な浅握り（目標の 80%）",
                  "通常の連続開閉（保持なし）", "握り切りから少しずつ緩める（100→90→80→70%）",
                  "関節ごとに不足量が違う（近位 70→遠位 40%）", "正常な指と不足の指（薬指は届く）と緩める動作"]
LIMIT_ONLY = {"開き基準のずれ（+12°、限界の記録）"}     # recorded, not part of the pass / fail population
# 02J (REVIEW_OPUS_5_5_02I 4): shift x shallow grid. Not part of the 02I population (a separate study).
SHALLOW_SHIFT_55 = [f"意図的な浅握り（目標の {d}%）" + (f"と開き基準のずれ（+{sh}°）" if sh else "")
                    for d in (50, 75, 80) for sh in (0, 6, 9)]
SHALLOW_SHIFT_40 = [f"狭い入力域（40%）で意図的な浅握り（目標の {d}%）" + (f"と開き基準のずれ（+{sh}°）" if sh else "")
                    for d in (50, 75, 80) for sh in (0, 6, 9)]
# 02K (REVIEW_OPUS_5_5_02J 3.1): new cases of the D / L comparison (separate study, not the 02I population)
SHIFT_SMALL_02K = ([f"開き基準のずれ（{t}）" for t in ("+3°", "−3°")] +
                   [f"意図的な浅握り（目標の {d}%）と開き基準のずれ（{t}）" for t in ("+3°", "−3°") for d in (50, 75, 80)])
SHIFT_ONE_02K = ["片指だけ開き基準のずれ（小指 +6°）", "片指だけ開き基準のずれ（薬指 +6°）",
                 "片指だけ開き基準のずれ（小指 +6°）と意図的な浅握り（目標の 75%）"]
