# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy", "pillow", "pyobjc-framework-Vision; sys_platform == 'darwin'", "pyobjc-framework-Quartz; sys_platform == 'darwin'"]
# ///
"""qa_text.py <img> [<img> ...] -> JSON {img: {"words": n, "line_px": median text height}} (Apple Vision OCR, local).
skill/BROLL-SOP.md rule 3 (her notes: "walls of text with some yellow highlight" = bad; a tight crop of big highlighted lines = "ok if
relevant and readable"): text >= 24 px tall at 1080 wide; > 90 words = a true wall. reel.py broll_sop() fails a beat over either limit."""
import json, sys
import numpy as np
from PIL import Image
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from qa_effects import ocr
out = {}
for p in sys.argv[1:]:
    im = np.asarray(Image.open(p).convert("RGB"))
    r = [x for x in ocr(im) if x[1] >= 0.5]
    words = sum(len(x[0].split()) for x in r)
    hs = sorted(x[5] - x[3] for x in r)
    out[p] = {"words": words, "line_px": round(hs[len(hs) // 2], 1) if hs else 0}
print(json.dumps(out))
