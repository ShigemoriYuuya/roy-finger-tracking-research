# PINKY_WIP 02B: read-only reader of GestureLeft/GestureRight from the OBS recording (scratch venv with
# opencv-python-headless). The debug panel is fixed in this recording; each frame is checked against the
# "GestureLeft" label template and frames that do not match are counted as indeterminate.
# Sync: video t = (take file mtime - end t) - recording start, recording start = recording mtime - duration.
import cv2, sys, json, numpy as np
from datetime import datetime
video, label_png, out_dir = sys.argv[1], sys.argv[2], sys.argv[3]
rec_end = datetime.fromisoformat(sys.argv[4])          # recording file mtime (local)
takes = [a.split("=") for a in sys.argv[5:]]           # name=hand=mtime(local ISO)=end_ms
cap = cv2.VideoCapture(video); fps = cap.get(5); dur = cap.get(7) / fps
rec_start = rec_end.timestamp() - dur
tpl = cv2.imread(label_png, cv2.IMREAD_GRAYSCALE)
CELL = {"left": (645, 673), "right": (674, 702)}
protos = []
def shape(cell):
    m = (cell > 110).astype(np.uint8)
    ys, xs = np.nonzero(m)
    if len(xs) < 8: return None
    return cv2.resize(m[ys.min():ys.max()+1, xs.min():xs.max()+1] * 255, (12, 18), interpolation=cv2.INTER_AREA)
def classify(cell):
    s = shape(cell)
    if s is None: return -1
    for k, (p, c) in enumerate(protos):
        if np.mean(cv2.absdiff(s, p) > 100) < 0.08: protos[k] = (p, c + 1); return k
    protos.append((s, 1)); return len(protos) - 1
def windows():
    yield "open 1-3.5 s", 1.0, 3.5
    yield "fist 5-7.5 s", 5.0, 7.5
    yield "hold 9-13.5 s", 9.0, 13.5
    for w in range(20): yield f"window {w:2d}", 14 + 2*w + .5, 14 + 2*w + 1.9
    yield "off 54.5-56.9 s", 54.5, 56.9
result = {"fps": fps, "duration": dur, "rec_start_epoch": rec_start, "takes": {}}
for name, hand, mtime, end_ms in takes:
    off = datetime.fromisoformat(mtime).timestamp() - int(end_ms) / 1000 - rec_start
    rows, trace = [], []
    for label, t0, t1 in windows():
        ids, bad = [], 0
        f = int((off + t0) * fps); cap.set(cv2.CAP_PROP_POS_FRAMES, f)
        while f < (off + t1) * fps:
            ok, img = cap.read(); f += 1
            if not ok: break
            g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            if cv2.matchTemplate(g[640:690, 60:262], tpl, cv2.TM_CCOEFF_NORMED).max() < .95: bad += 1; continue
            y0, y1 = CELL[hand]; ids.append(classify(g[y0:y1, 555:595]))
        rows.append((label, {k: ids.count(k) for k in sorted(set(ids))}, bad))
    # continuous trace 13-55 s every frame, for the replay transition times
    f = int((off + 13) * fps); cap.set(cv2.CAP_PROP_POS_FRAMES, f)
    while f < (off + 55) * fps:
        ok, img = cap.read(); f += 1
        if not ok: break
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY); y0, y1 = CELL[hand]
        trace.append((round(f / fps - off, 4), classify(g[y0:y1, 555:595])))
    result["takes"][name] = {"hand": hand, "offset_s": off, "windows": rows, "trace": trace}
tiles = [cv2.copyMakeBorder(cv2.resize(p, (48, 72), interpolation=cv2.INTER_NEAREST), 4, 20, 4, 4,
                            cv2.BORDER_CONSTANT, value=128) for p, c in protos]
for k, t in enumerate(tiles): cv2.putText(t, f"id{k}", (2, t.shape[0] - 5), cv2.FONT_HERSHEY_SIMPLEX, .4, 255, 1)
cv2.imwrite(f"{out_dir}/gesture_protos.png", np.hstack(tiles))
result["protos"] = [c for p, c in protos]
json.dump(result, open(f"{out_dir}/gesture_raw.json", "w"))
for name, d in result["takes"].items():
    print(f"{name} {d['hand']} offset {d['offset_s']:.3f} s")
    for label, ids, bad in d["windows"]: print(f"  {label}: ids {ids} indeterminate {bad}")
