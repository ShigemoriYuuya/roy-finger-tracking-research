# PINKY_WIP: read-only video reader for OPUS_5_5_02 (needs opencv-python-headless in a scratch venv)
import cv2, sys, numpy as np
cap = cv2.VideoCapture(sys.argv[1]); fps = cap.get(5)
prev=None; i=0; events=[]
while True:
    ok, img = cap.read()
    if not ok: break
    # terminal text area (right half, rows 10..1010 px in full res)
    roi = cv2.cvtColor(img[20:1010, 960:1920], cv2.COLOR_BGR2GRAY)
    if prev is not None:
        d = np.mean(cv2.absdiff(roi, prev) > 40)
        if d > 0.002: events.append((i/fps, d))
    prev = roi; i += 1
# collapse events closer than 0.3 s
out=[]
for t,d in events:
    if not out or t-out[-1][0] > .3: out.append((t,d))
print(" ".join(f"{t:.3f}" for t,d in out))
