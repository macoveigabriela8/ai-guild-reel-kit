# /// script
# requires-python = ">=3.10"
# dependencies = ["opencv-python-headless", "numpy", "pyobjc-framework-Vision; sys_platform == 'darwin'", "pyobjc-framework-Quartz; sys_platform == 'darwin'"]
# ///
"""matte.py <video> <outdir> [--crop x,y,w,h] [--at t] [--frames N]
Her head cut out of the talking-head video with Apple Vision's person matte (free, on this Mac), framed for the reel:
  head_rgb.mp4 + head_a.mp4   1080x1000, the person scaled so the head top sits at HEAD_TOP and the head is HEAD_W wide
  head.json                   {src crop, scale, panel rect for the composition}
--at t writes ONE still (head.png, RGBA) instead: the look check.
--v2  look v2 (2026-11-19): the footage card is fixed at 880x640, x 100, y 1240 on the stage, her head breaks out of its top; the
      matte is Apple Vision's FOREGROUND INSTANCE mask at full frame resolution, choked 0.12-0.88 and de-fringed (research/look-v2/cutout.py).
The framing is fixed for the whole clip from the median face position, so the head never drifts or jitters."""
import json, os, subprocess, sys
from pathlib import Path
import cv2, numpy as np

OUT_W, OUT_H = 1080, 1000          # the head layer; sits at the bottom of the 1080x1920 stage (y = 920)
V2 = '--v2' in sys.argv
CARD_V2 = (100, 1370, 880, 600)    # stage rect of her camera card in look v2, the reference split (INTRO-SOP.md): top crosses at her eyes, bleeds off the bottom
FACE_TOP, FACE_W = int(os.environ.get('REEL_FACE_TOP', 236 if V2 else 262)), int(os.environ.get('REEL_FACE_W', 392 if V2 else 350))        # her face box (Vision): top at stage y = 1195, 285 px wide (the reference: face ~27 % of the frame width)


def person_mask(rgb):
    import objc, Vision, Quartz
    h, w, _ = rgb.shape
    with objc.autorelease_pool():
        data = np.ascontiguousarray(rgb).tobytes()
        prov = Quartz.CGDataProviderCreateWithData(None, data, len(data), None)
        cg = Quartz.CGImageCreate(w, h, 8, 24, w * 3, Quartz.CGColorSpaceCreateDeviceRGB(), Quartz.kCGImageAlphaNone, prov, None, False, Quartz.kCGRenderingIntentDefault)
        req = Vision.VNGeneratePersonSegmentationRequest.alloc().initWithCompletionHandler_(None)
        req.setQualityLevel_(Vision.VNGeneratePersonSegmentationRequestQualityLevelAccurate)
        req.setOutputPixelFormat_(1278226488)
        Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg, None).performRequests_error_([req], None)
        res = req.results()
        if not res:
            return np.zeros((h, w), np.float32)
        pb = res[0].pixelBuffer()
        Quartz.CVPixelBufferLockBaseAddress(pb, 0)
        try:
            mw, mh, bpr = Quartz.CVPixelBufferGetWidth(pb), Quartz.CVPixelBufferGetHeight(pb), Quartz.CVPixelBufferGetBytesPerRow(pb)
            m = np.frombuffer(Quartz.CVPixelBufferGetBaseAddress(pb).as_buffer(bpr * mh), np.uint8).reshape(mh, bpr)[:, :mw].copy()
        finally:
            Quartz.CVPixelBufferUnlockBaseAddress(pb, 0)
    return cv2.resize(m, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255


def fg_mask(rgb):
    """look v2: Vision's foreground instance mask (lift subject), scaled to the FULL frame by Vision itself (sharp hair), choked 0.12-0.88"""
    import objc, Vision, Quartz
    h, w, _ = rgb.shape
    with objc.autorelease_pool():
        data = np.ascontiguousarray(rgb).tobytes()
        prov = Quartz.CGDataProviderCreateWithData(None, data, len(data), None)
        cg = Quartz.CGImageCreate(w, h, 8, 24, w * 3, Quartz.CGColorSpaceCreateDeviceRGB(), Quartz.kCGImageAlphaNone, prov, None, False, Quartz.kCGRenderingIntentDefault)
        hd = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg, None)
        r = Vision.VNGenerateForegroundInstanceMaskRequest.alloc().init()
        hd.performRequests_error_([r], None)
        res = r.results()
        if not res:
            return np.zeros((h, w), np.float32)
        obs = res[0]
        pb, _ = obs.generateScaledMaskForImageForInstances_fromRequestHandler_error_(obs.allInstances(), hd, None)
        Quartz.CVPixelBufferLockBaseAddress(pb, 0)
        try:
            mw, mh, bpr = Quartz.CVPixelBufferGetWidth(pb), Quartz.CVPixelBufferGetHeight(pb), Quartz.CVPixelBufferGetBytesPerRow(pb)
            m = np.frombuffer(Quartz.CVPixelBufferGetBaseAddress(pb).as_buffer(bpr * mh), np.float32).reshape(mh, bpr // 4)[:, :mw].copy()
        finally:
            Quartz.CVPixelBufferUnlockBaseAddress(pb, 0)
    if m.shape != (h, w):
        m = cv2.resize(m, (w, h), interpolation=cv2.INTER_LINEAR)
    return np.clip((m - 0.12) / 0.76, 0, 1)


def defringe(rgb, m, rows):
    """pull the edge pixels' colour toward the inner hair colour so the old wall does not glow through (cutout.py), only in `rows`
    (a 0..1 weight per row: the part of her above the card; inside the card the footage stays untouched)"""
    inner = cv2.erode((m > 0.95).astype(np.uint8), np.ones((5, 5), np.uint8))
    f = rgb.astype(np.float32)
    blur = cv2.GaussianBlur(f * inner[..., None], (0, 0), 6); wgt = cv2.GaussianBlur(inner.astype(np.float32), (0, 0), 6)[..., None]
    fill = np.where(wgt > 1e-3, blur / np.maximum(wgt, 1e-3), f)
    edge = ((m > 0.02) & (m < 0.9)).astype(np.float32)[..., None] * rows[:, None, None]
    return (f * (1 - 0.65 * edge) + fill * 0.65 * edge).astype(np.uint8)


def face_box(rgb):
    """the largest face (Vision), as top, x0, x1 in pixels; None when no face"""
    import objc, Vision, Quartz
    h, w, _ = rgb.shape
    with objc.autorelease_pool():
        data = np.ascontiguousarray(rgb).tobytes()
        prov = Quartz.CGDataProviderCreateWithData(None, data, len(data), None)
        cg = Quartz.CGImageCreate(w, h, 8, 24, w * 3, Quartz.CGColorSpaceCreateDeviceRGB(), Quartz.kCGImageAlphaNone, prov, None, False, Quartz.kCGRenderingIntentDefault)
        req = Vision.VNDetectFaceRectanglesRequest.alloc().init()
        Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(cg, None).performRequests_error_([req], None)
        res = req.results() or []
        if not res:
            return None
        b = max(res, key=lambda r: r.boundingBox().size.width).boundingBox()
        return (1 - b.origin.y - b.size.height) * h, b.origin.x * w, (b.origin.x + b.size.width) * w


def head_box(mask):
    """head top + head width from the matte: the top row with matte, and the widest run in the first 22 % of the person's height"""
    ys = np.where(mask.max(axis=1) > 0.5)[0]
    if len(ys) < 20:
        return None
    top, ph = ys[0], ys[-1] - ys[0]
    band = mask[top:top + max(20, int(ph * 0.22))] > 0.5
    xs = np.where(band.any(axis=0))[0]
    return top, xs[0], xs[-1]


def frames(src, w, h, start=None, n=None):
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error"] + (["-ss", str(start)] if start else []) + ["-i", src] + (["-frames:v", str(n)] if n else []) + \
          ["-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    while True:
        b = p.stdout.read(w * h * 3)
        if len(b) < w * h * 3:
            break
        yield np.frombuffer(b, np.uint8).reshape(h, w, 3)


def probe(src):
    o = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate:stream_side_data=rotation", "-of", "json", src],
                       capture_output=True, text=True).stdout
    s = json.loads(o)["streams"][0]
    w, h = s["width"], s["height"]
    rot = abs(int((s.get("side_data_list") or [{}])[0].get("rotation", 0)))
    if rot in (90, 270):
        w, h = h, w
    a, b = s["r_frame_rate"].split("/")
    return w, h, float(a) / float(b)


def main():
    a = sys.argv[1:]
    if a and a[0] == '--face':          # matte.py --face <png>...: the largest face box per picture (top, x0, x1 in pixels), for reel.py qa
        for f in a[1:]:
            print(json.dumps(face_box(cv2.cvtColor(cv2.imread(f), cv2.COLOR_BGR2RGB))))
        return
    src, out = a[0], Path(a[1]); out.mkdir(parents=True, exist_ok=True)
    opt = lambda n: a[a.index(n) + 1] if n in a else None
    sw, sh, fps = probe(src)
    crop = [int(v) for v in opt("--crop").split(",")] if opt("--crop") else None
    # work size: 1080 wide (or the source if smaller)
    k = min(1.0, 1080 / sw); ww, wh = int(sw * k) // 2 * 2, int(sh * k) // 2 * 2
    cut = (lambda f: f[int(crop[1] * k):int((crop[1] + crop[3]) * k), int(crop[0] * k):int((crop[0] + crop[2]) * k)]) if crop else (lambda f: f)
    # 1) framing from ~12 sampled frames
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", src], capture_output=True, text=True).stdout)
    boxes = []
    for i in range(12):
        f = next(frames(src, ww, wh, start=dur * (i + 0.5) / 12, n=1), None)
        if f is None: continue
        hb = face_box(cut(f))
        if hb: boxes.append(hb)
    top, x0, x1 = (float(np.median([b[i] for b in boxes])) for i in range(3))
    s = FACE_W / max(1.0, x1 - x0)
    cx = (x0 + x1) / 2
    M = np.float32([[s, 0, OUT_W / 2 - cx * s], [0, s, FACE_TOP - top * s]])
    cw = CARD_V2[2] if V2 else 860
    # the footage must COVER the card (her note 2026-11-19: stripes at the bottom-left where the footage ran out): grow / slide the
    # placement until the card rect [110..970] x [card top..1000] lies fully inside the real picture. Never an invented edge.
    cwk, chk = ((crop[2] * k, crop[3] * k) if crop else (ww, wh))
    for _ in range(40):
        sc, tx, ty = M[0, 0], M[0, 2], M[1, 2]
        if cwk * sc < cw + 8 or ty + chk * sc < OUT_H + 2 or (V2 and ty > CARD_V2[1] - 920 - 2):
            f = 1.03; fx, fy = OUT_W / 2, FACE_TOP          # grow about her face
            M[0, 0] = M[1, 1] = sc * f; M[0, 2] = fx - (fx - tx) * f; M[1, 2] = fy - (fy - ty) * f
            continue
        cx0 = CARD_V2[0] if V2 else (OUT_W - cw) / 2
        lo, hi = cx0 + cw + 4 - cwk * sc, cx0 - 4
        M[0, 2] = min(max(tx, lo), hi)
        break
    s = float(M[0, 0])
    # her hair (a bun, a raised hand) never reaches the caption line: the HIGHEST point the matte reaches in 16 sampled frames
    # stays at or below stage y 1100 (layer y 180); captions sit at y 985
    tops = []
    for i in range(16):
        f0 = next(frames(src, ww, wh, start=dur * (i + 0.5) / 16, n=1), None)
        if f0 is None: continue
        m0 = (fg_mask if V2 else person_mask)(cut(f0)); ys0 = np.where((m0 > 0.5).sum(axis=1) > 12)[0]
        if len(ys0): tops.append(M[1, 2] + ys0[0] * s)
    lim = 95 if V2 else 180          # v2: the caption ends at stage ~1005; her highest point (bun, a raised hand) stays at or below stage 1015
    if tops and min(tops) < lim:
        M[1, 2] += min(lim - min(tops), 120)
    # the picture: where the placed footage ends, its edge pixels run on (her wall simply continues), so the footage card can be wide
    place = lambda im, interp=cv2.INTER_LINEAR: cv2.warpAffine(im, M, (OUT_W, OUT_H), flags=interp, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    py = int(1920 - OUT_H + M[1, 2] + top * s + 60)
    # the footage card (clean look): her real background inside a rounded card, as wide as the placed footage allows
    meta = {"layer": [0, 1920 - OUT_H, OUT_W, OUT_H], "scale": s, "fps": fps, "panel": [120, py, 840, 700], "card": [(OUT_W - cw) // 2, py + 30, cw, 1920 - py - 30 - 36]}
    if V2:
        meta.update(card=list(CARD_V2), look="v2")
    ct = CARD_V2[1] - 920
    rows = np.clip((ct + 60 - np.arange(OUT_H)) / 40.0, 0, 1).astype(np.float32)   # de-fringe above the card top, fading out 20..60 px into it
    (out / "head.json").write_text(json.dumps(meta))

    def one(f):
        f = cut(f)
        if V2:
            m = fg_mask(f)
            rgb, al = place(f), place(m)
            return defringe(rgb, al, rows), np.clip(al * 255 + 0.5, 0, 255).astype(np.uint8)
        m = person_mask(f)
        m = cv2.GaussianBlur(np.clip((m - 0.35) / 0.4, 0, 1), (0, 0), 1.2)
        return place(f), (place(m) * 255).astype(np.uint8)

    if opt("--at"):
        f = next(frames(src, ww, wh, start=float(opt("--at")), n=1))
        rgb, al = one(f)
        cv2.imwrite(str(out / "head.png"), np.dstack([rgb[:, :, ::-1], al]))
        print("matte: still ->", out / "head.png", meta); return
    enc = lambda name, pix: subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", pix, "-s", f"{OUT_W}x{OUT_H}", "-r", f"{fps}", "-i", "-",
                                              "-c:v", "libx264", "-preset", "veryfast", "-crf", "8" if V2 else "14", "-pix_fmt", "yuv420p", str(out / name)], stdin=subprocess.PIPE)
    e1, e2 = enc("head_rgb.mp4", "rgb24"), enc("head_a.mp4", "gray")
    n = 0
    for f in frames(src, ww, wh, n=int(opt("--frames")) if opt("--frames") else None):
        rgb, al = one(f)
        e1.stdin.write(rgb.tobytes()); e2.stdin.write(al.tobytes()); n += 1
    for e in (e1, e2):
        e.stdin.close(); e.wait()
    print(f"matte: {n} frames -> {out}/head_rgb.mp4 + head_a.mp4", meta)


main()
