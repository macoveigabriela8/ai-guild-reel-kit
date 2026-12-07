#!/usr/bin/env python3
"""append-sting.py — her AI GUILD STING v2 (the one approved for her IG reels, "perfect, this rocks" 2026-10-13) as its HORIZONTAL twin, on the very end of a
FINISHED horizontal video (her rules 2026-10-14: "the AI Guild sting at the very end of each video, just when we finish it" and, after the first animation-only version
was "bad": "need identical as the vertical one, but for horizontal").

  uv run workflows/append-sting.py <in.mp4> <out.mp4> [--match-level]

The sting's sound is her APPROVED file at its own level (peaks -6 dBFS). --match-level (the Nick lane's N32, 2026-10-19: its sting sat under a loud mix) raises
it to the programme's level; every other lane leaves it as approved (her 2026-10-23 on a Skool video: «I think you changed the sound of it»: it played +3 dB, limited).

The sting is the 1080p TEMPLATE of workflows/build-sting-v2-16x9.py (same design, timing and sound as the vertical v2, STING-V2.md; transparent where the slash has not passed) laid over the
video's own frozen last frame and scaled to the video's size: the slash wipes the last frame to navy, one deep hit on the lockup, ends on the logo (2.4 s). Picture: the finished video is NOT re-encoded (stream-copy concat); the sting is
encoded like the build scripts do. Sound: the video's track is held to the picture's length, the sting's own sound follows, encoded once as AAC 320k.
Never on a part that is not the end of the video (her note on part 1 of a series: only when the whole video is finished).
"""
import json, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "workflows/build-sting-v2-16x9.py"
TPL_DIR = Path("~/editor_broll/library/her-brand/aig-sting-v2-16x9")     # the 1080p template (alpha .mov + .wav), rendered once per frame rate (11 s): her "1080p works, no need for 4K"


def run(*a):
    r = subprocess.run([str(x) for x in a], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise SystemExit(f"{a[0]} failed: {(r.stderr or r.stdout).strip()[-700:]}")
    return r.stdout


PROPS = "width,height,pix_fmt,color_range,color_space,color_primaries,color_transfer,r_frame_rate,avg_frame_rate,time_base,sample_aspect_ratio"


def frame_props(path):
    """-> the picture properties a stream-copy join must share, from the first video stream"""
    s = json.loads(run("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", f"stream={PROPS}", "-of", "json", path))["streams"][0]
    s["sample_aspect_ratio"] = s.get("sample_aspect_ratio") or "1:1"
    p = {k: s.get(k) or "unknown" for k in PROPS.split(",")}
    # an UNTAGGED field reads as what a player assumes for it (the other lanes' bodies carry no colour tags): range -> tv, an HD matrix / primaries / curve -> bt709.
    # A tag that is present is compared as written: pc, smpte170m or yuvj420p on one side only is a real difference
    if p["color_range"] == "unknown": p["color_range"] = "tv"
    for k in ("color_space", "color_primaries", "color_transfer"):
        if p[k] in ("unknown", "unspecified") and int(p["height"] or 0) >= 720: p[k] = "bt709"
    return p


def precheck(body, sting):
    """L7 (2026-11-03): the join is a stream copy, so the player decodes the sting with the BODY's headers. A body tagged yuvj420p / pc / bt601 played the tv / bt709
    sting brighter and shifted at the seam. Every property must be equal, else a red exit and no join: the body is fixed at its source (kit/render.py + assemble.py)."""
    a, b = frame_props(body), frame_props(sting)
    bad = [f"{k}: body {a[k]} vs sting {b[k]}" for k in PROPS.split(",") if a[k] != b[k] and k != "avg_frame_rate"]
    if bad:
        raise SystemExit("\033[31m✗ append-sting: body and sting differ, no join (fix the body's encode at its source, never tag it):\n  " + "\n  ".join(bad) + "\033[0m")
    return a


def main(src, out, match_level=False):
    v = json.loads(run("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate,duration,time_base", "-of", "json", src))["streams"][0]
    # the sting clip must carry the SOURCE's timescale: a stream-copy concat of 1/90000 footage with a 1/12800 sting gave "Non-monotonic DTS" and squeezed the sting's
    # 60 frames into the last tick (the video kept its length, no sting visible; found 2026-10-15 on the first skool-fast build)
    tscale = v.get("time_base", "1/12800").split("/")[-1]
    W, H = int(v["width"]), int(v["height"])
    num, den = (int(x) for x in v["r_frame_rate"].split("/"))
    fps = round(num / den)
    vdur = float(v["duration"])
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        last, sv = d / "last.png", d / "sting-v.mp4"
        tpl = TPL_DIR / f"aig-sting-v2-1080p-{fps}fps.mov"
        if not (tpl.exists() and tpl.with_suffix(".wav").exists()):          # once per frame rate; built under a temporary name and
            TPL_DIR.mkdir(parents=True, exist_ok=True)                       # renamed (sound first), so an interrupted build is never
            part = tpl.with_name(tpl.stem + ".part.mov")                     # taken for a finished template (2026-11-30, 2 AIs)
            run("uv", "run", BUILDER, part, "--fps", fps, "--size", "1920x1080")
            part.with_suffix(".wav").replace(tpl.with_suffix(".wav"))
            part.replace(tpl)
        run("ffmpeg", "-nostdin", "-v", "error", "-y", "-sseof", "-0.12", "-i", src, "-update", "1", "-frames:v", "1", last)
        run("ffmpeg", "-nostdin", "-v", "error", "-y", "-loop", "1", "-framerate", fps, "-t", "2.4", "-i", last, "-i", tpl,
            "-filter_complex", f"[0:v]scale={W}:{H},format=rgba[b];[1:v]scale={W}:{H}:flags=lanczos,format=rgba[s];[b][s]overlay=format=auto,scale=out_range=tv:out_color_matrix=bt709,format=yuv420p,setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709[v]",
            "-map", "[v]", "-an", "-c:v", "h264_videotoolbox", "-b:v", "50M", "-maxrate", "50M", "-pix_fmt", "yuv420p",
            "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-r", fps, "-video_track_timescale", tscale, sv)
        sting = tpl.with_suffix(".wav")
        sdur = float(run("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration", "-of", "csv=p=0", sv).strip().rstrip(","))
        precheck(src, sv)
        lst = d / "list.txt"
        lst.write_text(f"file '{Path(src).resolve()}'\nfile '{sv}'\n")
        vv = d / "joined-v.mp4"
        run("ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-an", "-c:v", "copy", vv)
        aud = d / "audio.m4a"
        def mean_db(*a):   # mean volume of a stretch, dBFS
            import re as _re
            o = subprocess.run(["ffmpeg", "-nostdin", "-v", "info", *a, "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True).stderr
            m = _re.search(r"mean_volume: (-?[\d.]+) dB", o); return float(m.group(1)) if m else None
        pv, ps = mean_db("-sseof", "-8", "-i", str(src)), mean_db("-i", str(sting))
        gain = max(0.0, min(12.0, (pv - ps))) if match_level and pv is not None and ps is not None else 0.0   # N32 (2026-10-19): the sting's track sat 7 dB under her voice in a loud mix: raise it (never cut) to the programme's level, cap +12 dB, limited
        lift = f"volume={gain:.2f}dB,alimiter=limit=0.89:attack=2:release=60:level=disabled," if gain > 0 else ""
        fc = (f"[0:a]aresample=48000,aformat=channel_layouts=stereo,apad,atrim=0:{vdur:.4f}[a0];"
              f"[1:a]aresample=48000,aformat=channel_layouts=stereo,{lift}apad,atrim=0:{sdur:.4f}[a1];[a0][a1]concat=n=2:v=0:a=1[a]")
        print(f"  sting level: programme {pv} dB, sting {ps} dB -> +{gain:.1f} dB")
        run("ffmpeg", "-nostdin", "-v", "error", "-y", "-i", src, "-i", sting, "-filter_complex", fc, "-map", "[a]", "-c:a", "aac", "-b:a", "320k", aud)
        run("ffmpeg", "-nostdin", "-v", "error", "-y", "-i", vv, "-i", aud, "-map", "0:v", "-map", "1:a", "-c", "copy", "-shortest", "-movflags", "+faststart", out)
    total = float(run("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out).strip())
    if total < vdur + sdur - 0.3:
        raise SystemExit(f"✗ append-sting: the joined file is {total:.2f} s, expected {vdur + sdur:.2f} s (the sting was not appended)")
    print(f"✓ {out}  {total:.2f} s  (video {vdur:.2f} s + sting v2 {sdur:.2f} s over its last frame)")


if __name__ == "__main__":
    args = [x for x in sys.argv[1:] if x != "--match-level"]
    if len(args) != 2:
        raise SystemExit(__doc__)
    main(args[0], args[1], match_level="--match-level" in sys.argv[1:])
