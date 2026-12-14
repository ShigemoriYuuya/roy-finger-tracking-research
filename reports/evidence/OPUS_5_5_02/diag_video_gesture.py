# PINKY_WIP: read-only video reader for OPUS_5_5_02 (needs opencv-python-headless in a scratch venv)
# PINKY_WIP: read GestureLeft/Right value cells from the screen recording, per trial window (read-only)
import cv2, sys, numpy as np
src, offset, row, tag = sys.argv[1], float(sys.argv[2]), sys.argv[3], sys.argv[4]
Y = {"left": (254, 294), "right": (298, 338)}[row]
cap = cv2.VideoCapture(src); fps = cap.get(5)
protos = []  # list of (image, count)
def classify(cell):
    for k, (p, c) in enumerate(protos):
        if np.mean(cv2.absdiff(cell, p) > 60) < 0.01: protos[k] = (p, c+1); return k
    protos.append((cell, 1)); return len(protos)-1
res = {}
for w in [-2] + list(range(0, 21)):   # -2: physical hold 8-14 s, 20: replay off 54-57 s
    if w == -2: t0, t1 = 9.0, 13.5
    elif w == 20: t0, t1 = 54.5, 56.9
    else: t0, t1 = 14 + 2*w + .5, 14 + 2*w + 1.9
    ids = []
    f = int((offset + t0) * fps)
    cap.set(cv2.CAP_PROP_POS_FRAMES, f)
    while f < (offset + t1) * fps:
        ok, img = cap.read(); f += 1
        if not ok: break
        cell = cv2.cvtColor(img[Y[0]:Y[1], 720:800], cv2.COLOR_BGR2GRAY)
        ids.append(classify(cell))
    res[w] = ids
for w, ids in res.items():
    u = {k: ids.count(k) for k in sorted(set(ids))}
    print(f"{tag} window {w:3d}: frames {len(ids)} ids {u}")
tiles = [cv2.copyMakeBorder(cv2.resize(p, None, fx=2, fy=2), 4, 20, 4, 4, cv2.BORDER_CONSTANT, value=128) for p, c in protos]
for k, t in enumerate(tiles): cv2.putText(t, f"id{k} n={protos[k][1]}", (2, t.shape[0]-5), cv2.FONT_HERSHEY_SIMPLEX, .4, 255, 1)
cv2.imwrite(f"frames/{tag}_protos.png", np.hstack(tiles) if tiles else np.zeros((10,10)))
