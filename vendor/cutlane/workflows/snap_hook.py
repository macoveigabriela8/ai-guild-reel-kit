#!/usr/bin/env python3
"""snap_hook.py: THE opening hook of a video with no Jack Roberts intro (Nick plan P1.3, her note 2026-10-30 «if no Jack Roberts intro, use the
shutter, camera zoom, sound»): the camera snaps from 140 % to 100 % in 0.36 s (quart ease-out; 9 frames at 25 fps, 11 at 30) and the camera
shutter plays at 0 s at a -12 dBFS peak. ONE definition, shared by every lane that opens on it: skool-fast.py, community-screen-build.py,
the Nick lean lane's assemble (lean_build.assemble at 0 s, when the job has no Jack intro).

  uv run workflows/snap_hook.py <in.mp4> <out.mp4> [--fps 30]      the zoom on a clip's first 0.36 s (the rest of the frames untouched)"""
import subprocess, sys
from pathlib import Path

VAULT = (Path(__file__).resolve().parents[3] / "assets/sfx-approved")
SHUTTER = 'pack2__shutter-5dm4__bundled.mp3'      # her approved vault file (the Skool opening since 2026-10-15)
SHUTTER_PEAK_DB = -12.0
ZOOM_FROM, SNAP_S = 1.4, 0.36


def snap_expr(clock='t', fps=None):
    """the zoom factor as an ffmpeg expression: clock 't' (seconds: scale eval=frame) or 'on' (zoompan's output frame number, needs fps)"""
    x = 't' if clock == 't' else f'on/{fps}'
    return f"1+{ZOOM_FROM - 1:g}*pow(max(0,1-{x}/{SNAP_S:g}),4)"


def zoom_at(t):
    return 1 + (ZOOM_FROM - 1) * max(0.0, 1 - t / SNAP_S) ** 4


def video_filter(W, H, fps):
    """the whole-clip filter: the head scaled by the snap and centre-cropped back to W x H; from SNAP_S on the factor is 1 (frames unchanged)"""
    z = snap_expr('t')
    return f"fps={fps},scale=w='trunc(iw*({z})/2)*2':h='trunc(ih*({z})/2)*2':eval=frame:flags=lanczos,crop={W}:{H},setsar=1"


def apply(src, dst, W=1920, H=1080, fps=30, enc=('-c:v', 'libx264', '-preset', 'fast', '-crf', '16', '-pix_fmt', 'yuv420p')):
    """src -> dst with the snap-zoom on its head (same length, same grid, no audio: the lean pieces are picture only)"""
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-i', str(src), '-an', '-vf', video_filter(W, H, fps), *enc, '-r', str(fps), str(dst)], check=True)
    return Path(dst)


def shutter_wav(out):
    """the shutter cut to a wav whose peak is SHUTTER_PEAK_DB (as skool-finish.put(peak_db=-12)): mix it at gain 0"""
    out = Path(out)
    r = subprocess.run(['ffmpeg', '-nostdin', '-v', 'info', '-i', str(VAULT / SHUTTER), '-af', 'volumedetect', '-f', 'null', '-'], capture_output=True, text=True)
    mx = float(r.stderr.split('max_volume:')[1].split('dB')[0])
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-i', str(VAULT / SHUTTER), '-af', f'volume={SHUTTER_PEAK_DB - mx:.2f}dB', '-ar', '48000', '-ac', '2', str(out)], check=True)
    return out


def cue(out_dir, seg='hook'):
    """-> (t, wav, gain_db, cue-log row) for the lean mix; the row is what the PAIRS gate reads (class hook-shutter on 'opening snap-zoom')"""
    w = shutter_wav(Path(out_dir) / 'hook-shutter.wav')
    return 0.0, w, 0.0, {'t': 0.0, 'cls': 'hook-shutter', 'why': 'opening snap-zoom', 'vault': SHUTTER, 'seg': seg, 'file': str(w)}


if __name__ == '__main__':
    a = sys.argv[1:]
    if len(a) < 2: sys.exit(__doc__)
    apply(a[0], a[1], fps=int(a[a.index('--fps') + 1]) if '--fps' in a else 30)
