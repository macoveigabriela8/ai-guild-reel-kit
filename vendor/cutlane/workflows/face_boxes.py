# /// script
# requires-python = ">=3.10"
# dependencies = ["opencv-python-headless", "numpy"]
# ///
"""face_boxes.py: the faces in some images, with the repo's YuNet model (assets/models/, the one face-frame.py uses). Prints ONE JSON list, one entry per image:
[[x, y, w, h, score], ...] (score >= 0.6, biggest first). For the lane's picture checks (E99): is her face really visible where the card leaves a window?

    uv run workflows/face_boxes.py a.png b.png          # -> [[[x,y,w,h,s],...], [...]]
"""
import json, sys
from pathlib import Path

MODEL = str(Path(__file__).resolve().parents[1] / "assets/models/face_detection_yunet_2023mar.onnx")


def detect(paths, score=0.6):
    import cv2
    out = []
    for p in paths:
        img = cv2.imread(str(p))
        if img is None:
            out.append([]); continue
        h, w = img.shape[:2]
        det = cv2.FaceDetectorYN_create(MODEL, "", (w, h), score_threshold=score)
        _, d = det.detect(img)
        rows = [] if d is None else sorted(([float(v[0]), float(v[1]), float(v[2]), float(v[3]), float(v[14])] for v in d), key=lambda r: -r[2] * r[3])
        out.append(rows)
    return out


if __name__ == "__main__" and (len(sys.argv) < 2 or sys.argv[1] != "--bubble"):
    print(json.dumps(detect(sys.argv[1:])))


def bubble(paths):
    """her camera bubble on a screen recording, from SEVERAL frames of the same stretch: the live face (a face that moves, in a corner column) seeds it, the pixels that change
    from frame to frame grow it, and its true edges are the strongest straight edges just outside that. -> {"bubble": [x0,y0,x1,y1], "face": [x,y,w,h]} or None.
    (E99, clone-yourself 2026-10-26: the old light-page measure searched only the lower 45 % of the frame, clipped this tall bubble's top and the card covered her face)"""
    import cv2
    import numpy as np
    imgs = [cv2.imread(str(p)) for p in paths]
    imgs = [i for i in imgs if i is not None]
    if len(imgs) < 3:
        return None
    h, w = imgs[0].shape[:2]
    faces = detect(paths)
    cand = [f for fl in faces for f in fl if (f[0] + f[2] / 2 > 0.62 * w or f[0] + f[2] / 2 < 0.38 * w) and f[2] > 0.025 * w]
    if not cand:
        return None
    grays = np.stack([cv2.cvtColor(i, cv2.COLOR_BGR2GRAY).astype(np.float32) for i in imgs])
    std = grays.std(axis=0)
    best = None
    for f in cand:                                              # the candidate whose surroundings move the most is the LIVE camera (a face printed on the page does not)
        x, y, bw, bh = [int(v) for v in f[:4]]
        live = float(std[max(0, y):y + bh, max(0, x):x + bw].mean())
        if live > 2.0 and (best is None or live > best[0]):
            best = (live, f)
    if best is None:
        return None
    fx, fy, fw, fh = [int(v) for v in best[1][:4]]
    mask = (std > 1.5).astype(np.uint8)
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (31, 31))
    mask = cv2.morphologyEx(cv2.dilate(mask, np.ones((5, 5), np.uint8)), cv2.MORPH_CLOSE, k)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask)
    cx, cy = fx + fw // 2, fy + fh // 2
    comp = int(lab[min(h - 1, cy), min(w - 1, cx)])
    if comp == 0:
        return None
    x0, y0 = int(stats[comp, 0]), int(stats[comp, 1]); x1, y1 = x0 + int(stats[comp, 2]), y0 + int(stats[comp, 3])
    mean = grays.mean(axis=0)
    gx = np.abs(np.diff(mean, axis=1)); gy = np.abs(np.diff(mean, axis=0))

    def edge(profile, lo, hi, want_first=True):                 # the strongest step of the profile inside [lo, hi)
        lo, hi = max(0, lo), min(len(profile), hi)
        return int(lo + np.argmax(profile[lo:hi])) if hi > lo else None
    ys, ye = y0 + (y1 - y0) // 5, y1 - (y1 - y0) // 5
    xs, xe = x0 + (x1 - x0) // 5, x1 - (x1 - x0) // 5
    colp, rowp = gx[ys:ye, :].mean(axis=0), gy[:, xs:xe].mean(axis=1)
    nx0, nx1 = edge(colp, x0 - 90, x0 + 25), edge(colp, x1 - 25, x1 + 90)
    ny0, ny1 = edge(rowp, y0 - 90, y0 + 25), edge(rowp, y1 - 25, y1 + 90)
    if None in (nx0, nx1, ny0, ny1):
        return None
    x0, x1, y0, y1 = nx0 + 1, nx1 + 1, ny0 + 1, ny1 + 1
    area = (x1 - x0) * (y1 - y0) / float(w * h)
    if not (0.02 <= area <= 0.30) or not (x0 - 4 <= fx and fx + fw <= x1 + 4 and y0 - 4 <= fy):
        return None
    return {"bubble": [x0, y0, x1, y1], "face": [fx, fy, fw, fh]}


if __name__ == "__main__" and len(sys.argv) > 2 and sys.argv[1] == "--bubble":
    print(json.dumps(bubble(sys.argv[2:])))
