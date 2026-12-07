"""look.py: HER LOOK IS LOCKED (her rule 2026-11-19, after reel 2 "t4-agent-browser" shipped a storyboard with none of her design
while the screen gates passed: "critical bug, how to make the skill consistent every reel"). Rules: skill/LOOK-LOCK.md.

Reel 1 (jobs/weknora-v3, her approved look) got its look from HAND settings in beats.json that no skill file taught. They are now
engine defaults that beats.json cannot turn off, and a gate checks every screen against them:

  lock(P)            called by reel.py compile_job on the beats plan (in memory; beats.json itself is left as written)
  gate(job, J, mp4)  called by reel.py qa: "her look = reel 1"; any problem = FAIL = no storyboard

Locked (theme v2 only; older themes are untouched):
  her camera card + neon ring on every screen with her head  ("head_card": false only with "replica": true, and then the gate FAILS)
  real picture on A / C            -> full-bleed 1080x860 (reel 1: every demo, brand, PDF screen)
  the stars card                   -> framed 880x575 in layout A (reel 1), the locked GitHub key moment
  real picture on B                -> FULL-SCREEN 1080x1920 (reel 1: the generated photos); B is never a text card
                                      (theme v2 since her pick 2026-11-19 "Dark, like the reference": reel.py's rhythm turns every B picture into D)
  D (navy no-camera screen)        -> the real picture as a window card on the navy stage, no camera card, never full-bleed
                                      (her picks 2026-11-19 "Dark, like the reference" + navy = the sting's colour; reel.py REF RHYTHM)
  the CTA (cta2 / cta)             -> layout A, her camera card under it; the comment word in a brand purple #631FF8 box, white letters
  stage                            -> dots
"""
import io, json, subprocess
from pathlib import Path

RING_MIN = 0.08          # share of ring-purple pixels at the camera card's side edges: reel 1 = 0.14-0.33 on every card screen, t4 = 0.00


def _pic(m):
    its = m.get("items") or []
    return its[0] if m.get("type") == "stack" and its and its[0].get("k") in ("frames", "image") else None


def lock(P):
    """Force reel 1's look onto the plan. Returns one note per thing it changed (printed by the build, so nothing is silent)."""
    notes = []
    if P.get("theme") != "v2":
        return notes
    if P.get("stage", "dots") != "dots":
        notes.append(f"stage '{P['stage']}' -> dots"); P["stage"] = "dots"
    if P.get("head_card") is False and not P.get("replica"):
        P.pop("head_card"); notes.append('"head_card": false ignored: her camera card + ring are locked on (replica tests: "replica": true)')
    for i, b in enumerate(P.get("beats", []), 1):
        m, lay = b.get("media") or {}, b.get("layout", "A")
        it = _pic(m)
        if m.get("type") in ("cta2", "cta") and lay != "A":
            b["layout"] = "A"; notes.append(f"beat {i}: CTA layout {lay} -> A (her camera card under the CTA)")
        elif it and lay in ("A", "C"):
            if "stars-card" in str(it.get("dir", "")):
                if m.get("bleed") or (it.get("wd"), it.get("h")) != (880, 575):
                    m.pop("bleed", None); it.update(wd=880, h=575); notes.append(f"beat {i}: stars card -> framed 880x575 (locked screen)")
            elif not m.get("bleed"):
                m["bleed"] = True; it.update(wd=1080, h=860); notes.append(f"beat {i}: real picture -> full-bleed 1080x860")
            m.setdefault("zoom", 1)
        elif it and lay == "B":
            if not m.get("bleed") or m.get("bleedH") != 1920:
                m["bleed"] = True; m["bleedH"] = 1920; it.update(wd=1080, h=1920); notes.append(f"beat {i}: B picture -> full screen 1080x1920")
            m.setdefault("zoom", 1)
        elif it and lay == "AT":
            m.setdefault("zoom", 1)
    return notes


def _frame(video, t):
    from PIL import Image
    png = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0, t):.2f}", "-i", str(video), "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
                         capture_output=True).stdout
    return Image.open(io.BytesIO(png)).convert("HSV") if png else None


def _ring_share(img, card):
    import numpy as np
    x, y, w, h = card
    def purple(box):
        a = np.asarray(img.crop(box), dtype=np.float32) / 255
        hh, s, v = a[..., 0] * 360, a[..., 1], a[..., 2]
        return float(((hh > 245) & (hh < 295) & (s > 0.35) & (v > 0.35)).mean())
    return max(purple((x - 20, y - 70, x + 24, y + h - 90)), purple((x + w - 24, y - 70, x + w + 20, y + h - 90)))


def _brand_box(img, box=(100, 340, 980, 640)):
    """True when the CTA word band is mostly her saturated brand purple (#631FF8: hue ~262, s 0.87). The old lavender #E4D8FF (s 0.15) says no."""
    import numpy as np
    a = np.asarray(img.crop(box), dtype=np.float32) / 255
    hh, s, v = a[..., 0] * 360, a[..., 1], a[..., 2]
    return float(((hh > 245) & (hh < 285) & (s > 0.6) & (v > 0.75)).mean()) > 0.25


def _first_frame_size(job, d):
    from PIL import Image
    p = Path(str(d).replace("file://", ""))
    p = p if p.is_absolute() else job / p
    fs = sorted(p.glob("*.jpg")) + sorted(p.glob("*.png")) if p.is_dir() else []
    return Image.open(fs[0]).size if fs else None


def gate(job, J, video):
    """Every screen against reel 1's look. Returns the problems (empty = PASS); also writes <job>/qa-look.json."""
    P = []
    if J.get("theme") != "v2":
        return P
    plan = json.loads((job / "beats.json").read_text()) if (job / "beats.json").exists() else {}
    card = (J.get("head") or {}).get("card")
    if plan.get("replica"):
        P.append("replica footage: her camera card is off by design: a b-roll benchmark, never shown to her as a reel")
    elif not card:
        P.append("her camera card is off (no card in the head layer)")
    if J.get("stage", "dots") != "dots":
        P.append(f"stage '{J.get('stage')}' (locked: dots)")
    for b in J.get("beats", []):
        m, lay, bid = b.get("media") or {}, b.get("layout"), b.get("id")
        it = _pic(m)
        if m.get("type") in ("cta2", "cta") and lay != "A":
            P.append(f"beat {bid}: CTA in layout {lay}, without her camera card (locked: A)")
        if bid == 1 and it:                  # SKILL "the hook is the product in motion, never a logo" (t4: a Vercel logo card on frame 1, judges 0/3)
            sc = job / (str(it.get("dir", "")).replace("file://", "").split(str(job) + "/")[-1] + ".sfx.json")
            if sc.exists() and any(c.get("why") in ("brand card in", "message types") for c in json.loads(sc.read_text())):
                P.append("beat 1: the hook is a logo card (brandcard.mjs); the hook is the product in motion, with the brand's mark in it")
        if lay == "B" and m.get("type") not in ("cta2", "cta") and not (it and m.get("bleed") and m.get("bleedH") == 1920):
            P.append(f"beat {bid}: B that is not a full-screen picture (reel 1: B = a 1080x1920 photo; a claim is her face F, the rest A)")
        if lay == "D" and (not it or m.get("bleed")):
            P.append(f"beat {bid}: navy screen D without a real picture card (her pick: the real page as a card on navy, like the reference)")
        if it and lay in ("A", "C") and "stars-card" not in str(it.get("dir", "")) and not m.get("bleed"):
            P.append(f"beat {bid}: real picture framed small (locked: full-bleed 1080x860)")
        # a photo survives a cover-crop (reel 1's 4:3 photos run full screen); a real PAGE does not: its ring and words get cut
        page = it and (job / (str(it.get("dir", "")).replace("file://", "").split(str(job) + "/")[-1] + ".qa.json")).exists()
        if it and page and m.get("bleed") and it.get("k") == "frames":
            sz, H = _first_frame_size(job, it.get("dir", "")), m.get("bleedH") or 860
            if sz and abs((sz[0] / sz[1]) / (1080 / H) - 1) > 0.10:
                P.append(f"beat {bid}: picture {sz[0]}x{sz[1]} gets cover-cropped into 1080x{H}: render it at that shape (webfx --layout full, gen 9:16)")
        if m.get("type") == "cta2":            # the comment word in her brand purple box (her note 2026-11-20: the same purple as the title pill)
            img = _frame(video, b["t1"] - 0.3)
            if img is not None and not _brand_box(img):
                P.append(f"beat {bid}: the CTA word is not in her brand purple box (#631FF8, white letters, like the title pill)")
        if card and lay in ("A", "AT", "C") and b.get("head", True) is not False:
            img = _frame(video, (b["t0"] + b["t1"]) / 2)
            if img is not None and _ring_share(img, card) < RING_MIN:
                P.append(f"beat {bid}: no neon ring around her camera card")
    from PIL import Image as _Im                 # NEGATIVE TEST of the CTA colour measure: a lavender band must say no
    if _brand_box(_Im.new("RGB", (1080, 1920), "#E4D8FF").convert("HSV")) or not _brand_box(_Im.new("RGB", (1080, 1920), "#631FF8").convert("HSV")):
        P.append("CTA colour check broken: it cannot tell her purple from lavender")
    (job / "qa-look.json").write_text(json.dumps(P, indent=1))
    return P


if __name__ == "__main__":                   # python3 engine/look.py <job> : the lock notes the plan would get + the gate on its video
    import sys
    job = Path(sys.argv[1]); P_ = json.loads((job / "beats.json").read_text())
    for n in lock(P_):
        print("  lock:", n)
    J_ = json.loads((job / "job.json").read_text())
    v = job / ("final.mp4" if (job / "final.mp4").exists() else "review.mp4")
    pr = gate(job, J_, v)
    print(f"her look = reel 1: {'PASS' if not pr else 'FAIL'} ({len(pr)} problem(s))")
    for p in pr:
        print("  -", p)
