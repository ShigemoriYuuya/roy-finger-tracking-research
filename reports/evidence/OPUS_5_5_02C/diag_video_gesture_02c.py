# PINKY_WIP 02C: read-only reader of GestureLeft/GestureRight from the OBS recording, revised after
# REVIEW_OPUS_5_5_02B 4 (scratch venv with opencv-python-headless; not part of the repository).
# Changes from diag_video_gesture_02b.py:
#  - each take is read once, sequentially, from its first frame whose start time is at or after take t = 0;
#    the frame index after the seek is checked, so a seek that lands elsewhere is reported, not silently used;
#  - windows are half-open [t0, t1) on the frame start time (frame k starts at k / fps in the recording);
#  - every window reports expected frames, read failures, frames never read, label mismatches and unknown digits;
#  - the label check (the panel's "GestureLeft" template) is applied to the transition trace too;
#  - digits come from the fixed 02B prototypes (gesture_protos.png, mapping in diag_gesture_summary.py);
#    a shape that matches none is counted as unknown instead of becoming a new prototype.
# Sync: take t = 0 is (take file mtime - end record t) - recording start, recording start = recording mtime -
# frame count / fps. The switch lag therefore includes this sync error (file time stamps, OBS start estimate).
# Usage: python -I diag_video_gesture_02c.py <recording> <label png> <02B protos png> <recording mtime ISO>
#        name=hand=take mtime ISO=end t ...
import cv2, sys, math, statistics, numpy as np
from datetime import datetime

video, label_png, protos_png, rec_mtime = sys.argv[1:5]
takes = [a.split("=") for a in sys.argv[5:]]
DIGIT = {0: 2, 1: 0, 2: 1, 3: 0, 4: 3, 5: 3, 6: 5, 7: 6, 8: 2, 9: 5, 10: 2}   # 02B prototype id -> digit
CELL = {"left": (645, 673), "right": (674, 702)}
END = 57.0

cap = cv2.VideoCapture(video)
fps, count = cap.get(cv2.CAP_PROP_FPS), int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
rec_start = datetime.fromisoformat(rec_mtime).timestamp() - count / fps
tpl = cv2.imread(label_png, cv2.IMREAD_GRAYSCALE)
sheet = cv2.imread(protos_png, cv2.IMREAD_GRAYSCALE)
protos = [cv2.resize(sheet[4:76, 4 + 56*k:52 + 56*k], (12, 18), interpolation=cv2.INTER_NEAREST)
          for k in range(sheet.shape[1] // 56)]
assert len(protos) == len(DIGIT), len(protos)


def shape(cell):
    m = (cell > 110).astype(np.uint8)
    ys, xs = np.nonzero(m)
    if len(xs) < 8:
        return None
    return cv2.resize(m[ys.min():ys.max()+1, xs.min():xs.max()+1] * 255, (12, 18), interpolation=cv2.INTER_AREA)


def digit(cell):
    s = shape(cell)
    if s is None:
        return "blank"
    for k, p in enumerate(protos):
        if np.mean(cv2.absdiff(s, p) > 100) < 0.08:
            return DIGIT[k]
    return "unknown"


def windows():
    yield "open", 1.0, 3.5
    yield "fist", 5.0, 7.5
    yield "hold", 9.0, 13.5
    for w in range(20):
        yield f"window {w:2d}", 14 + 2*w + .5, 14 + 2*w + 1.9
    yield "off", 54.5, 56.9


letter = lambda w: "A" if w % 4 in (0, 3) else "B"
print(f"recording fps {fps} frames {count} ({count / fps:.3f} s); windows half-open on frame start time")
for name, hand, mtime, end_ms in takes:
    off = datetime.fromisoformat(mtime).timestamp() - int(end_ms) / 1000 - rec_start
    k0, k1 = math.ceil(off * fps), math.ceil((off + END) * fps)       # frames whose start lies in [0, 57) s
    cap.set(cv2.CAP_PROP_POS_FRAMES, k0)
    landed = int(cap.get(cv2.CAP_PROP_POS_FRAMES))
    frames, failures = {}, 0                                         # k -> digit, or "label" if the panel is off
    for k in range(k0, k1):
        ok, img = cap.read()
        if not ok:
            failures += 1
            continue
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        if cv2.matchTemplate(g[640:690, 60:262], tpl, cv2.TM_CCOEFF_NORMED).max() < .95:
            frames[k] = "label"
            continue
        y0, y1 = CELL[hand]
        frames[k] = digit(g[y0:y1, 555:595])
    fist = name.endswith(("56767421", "56891921"))
    want = {"A": 0 if fist else 5, "B": 1 if fist else 3}
    print(f"\n{name} ({hand}{', fist take' if fist else ''}) take t 0 at {off:.3f} s in the recording; "
          f"frames {k0}..{k1 - 1}, seek landed on {landed} ({'as asked' if landed == k0 else 'DIFFERENT'}), "
          f"read failures {failures}")
    ok_n = {"A": 0, "B": 0}
    for label, t0, t1 in windows():
        ks = [k for k in range(k0, k1) if t0 <= k / fps - off < t1]
        got = [frames[k] for k in ks if k in frames]
        missing = len(ks) - len(got)
        bad = sum(v == "label" for v in got)
        unknown = sum(v in ("unknown", "blank") for v in got)
        digits = {}
        for v in got:
            if isinstance(v, int):
                digits[v] = digits.get(v, 0) + 1
        line = (f"  {label} [{t0:.1f}, {t1:.1f}) s: expected {len(ks)} frames, digits {dict(sorted(digits.items()))}, "
                f"label mismatch {bad}, unknown {unknown}, not read {missing}")
        if label.startswith("window"):
            L = letter(int(label.split()[1]))
            good = digits.get(want[L], 0) == len(ks)
            ok_n[L] += good
            line += f" -> {L} {'all ' + str(want[L]) if good else 'NOT all ' + str(want[L])}"
        print(line)
    print(f"  windows where every expected frame shows the expected value: A {ok_n['A']}/10 (value {want['A']}), "
          f"B {ok_n['B']}/10 (value {want['B']})")
    lags, skipped = [], 0
    for w in range(1, 20):
        if letter(w) == letter(w - 1):
            continue
        b, target = 14 + 2*w, want[letter(w)]
        ks = [k for k in range(k0, k1) if b - .5 <= k / fps - off < b + .9]
        trace = [(k / fps - off, frames.get(k, "not read")) for k in ks]
        if any(v in ("label", "unknown", "blank", "not read") for _, v in trace):
            skipped += 1                                             # no lag from a trace with unreadable frames
            continue
        first = next((t for t, v in trace if t >= b and v == target), None)
        if first is not None:
            lags.append(first - b)
    if lags:
        print(f"  replay switch lag (first frame start showing the new value minus the nominal boundary; includes "
              f"sync error), {len(lags)} switches, {skipped} skipped for unreadable frames: median "
              f"{statistics.median(lags):.3f} s, min {min(lags):.3f}, max {max(lags):.3f}")
    else:
        print(f"  replay switch lag: none measured ({skipped} skipped for unreadable frames)")
