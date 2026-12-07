#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy", "soundfile"]
# ///
"""audio-pts-repair.py — a recording whose AUDIO lost slivers of sound keeps lip sync only through its timestamps.

Found 2026-10-12 on a Reel Studio take (`~/Movies/Reel Studio/Originals/*-take.mp4`): 442 of 3702 AAC packets were stamped
32 ms but carry 21.3 ms of sound, so the file holds 79.0 s of samples on 83.8 s of timestamps. Every tool that decodes
the samples back to back (WhisperX, ffmpeg filters, a speed change, a splice) slides the voice AHEAD of the lips, more
and more through the take (0 → 4.6 s by the end). Proof it is the samples, not the clock: with the audio placed on its
own timestamps the face-mesh lip sync reads +1 frame flat across the take (it read +0.8 s and drifting before).

The repair: every packet's samples go to their OWN timestamp, and each missing sliver is filled with the sound just
before it (its end joins the next packet exactly as the original decode did; its start fades in over 1.3 ms). The
picture is never touched. Run it on the raw BEFORE transcribing or speeding up; the output is a copy, the raw stays.

  uv run workflows/audio-pts-repair.py <take.mp4> --check            exit 1 when slivers are missing (prints the count), 2 = no readable audio
  uv run workflows/audio-pts-repair.py <take.mp4> <repaired.mp4>     video copied, audio rebuilt on its timestamps (ALAC)
"""
import json, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
import soundfile as sf


def probe(src):
    st = json.loads(subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries',
                                    'stream=sample_rate,channels,frame_size,codec_name', '-of', 'json', src], stdin=subprocess.DEVNULL,
                                   capture_output=True, text=True, check=True).stdout)['streams'][0]
    pk = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries', 'packet=pts_time,duration_time',
                         '-of', 'csv=p=0', src], stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True).stdout
    rows = np.array([[float(v) for v in l.split(',')[:2]] for l in pk.splitlines() if l.strip()])
    rows = rows[np.argsort(rows[:, 0])]
    return int(st['sample_rate']), int(st['channels']), int(st.get('frame_size') or 1024), st['codec_name'], rows


def main():
    a = sys.argv[1:]
    if not a or a[0] in ('-h', '--help'):
        sys.exit(__doc__)
    src = a[0]
    try:
        sr, ch, N, codec, pk = probe(src)
    except (subprocess.CalledProcessError, IndexError, KeyError, ValueError):
        print(f'{Path(src).name}: no readable audio stream (nothing to repair, nothing proved)')
        sys.exit(2)                                          # 2 = could not check; 1 = slivers missing, repair
    N = int(round(np.median(pk[:, 1]) * sr))                 # the typical packet (HE-AAC decodes 2048, not frame_size)
    g = np.round(pk[:, 1] * sr).astype(int) - N
    holes = int((g > 0).sum()); lost = g[g > 0].sum() / sr
    print(f'{Path(src).name}: {codec} {sr} Hz ×{ch}, {len(pk)} packets of {N} samples · {holes} slivers missing '
          f'({lost:.2f} s of sound) · timestamps {pk[-1, 0] + pk[-1, 1]:.2f} s vs samples {len(pk) * N / sr:.2f} s')
    if len(a) == 1 or a[1] == '--check':
        sys.exit(1 if lost > .05 else 0)
    out = a[1]
    with tempfile.TemporaryDirectory() as td:
        dec = Path(td) / 'dec.wav'
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-i', src, '-map', '0:a:0', '-c:a', 'pcm_f32le', str(dec)], check=True)
        x, _ = sf.read(dec, always_2d=True)
        if len(x) != len(pk) * N:
            sys.exit(f'✗ decoded {len(x)} samples, packets say {len(pk) * N}: not a fixed-frame codec this tool knows')
        total = int(round((pk[-1, 0] + pk[-1, 1]) * sr))
        y = np.zeros((total, x.shape[1]))
        slivers = []
        for k in range(len(pk)):
            d0 = int(round(pk[k, 0] * sr))
            seg = x[k * N:(k + 1) * N][:max(0, total - d0)]
            y[d0:d0 + len(seg)] = seg
            if g[k] > 0 and k + 1 < len(pk):
                slivers.append((d0 + N, int(g[k]), (k + 1) * N))
        X = 64
        fade = (np.sin(np.linspace(0, np.pi / 2, X)) ** 2)[:, None]
        for e0, gap, nxt in slivers:
            fill = x[nxt - gap:nxt].copy()                   # the sound just before the sliver …
            cont = x[nxt:nxt + X]                            # … faded in from the natural continuation
            m = min(X, gap, len(cont))
            fill[:m] = cont[:m] * (1 - fade[:m]) + fill[:m] * fade[:m]
            y[e0:e0 + gap] = fill[:max(0, min(gap, total - e0))]
        rep = Path(td) / 'rep.wav'
        sf.write(rep, y, sr, subtype='PCM_24')
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-i', src, '-i', str(rep), '-map', '0:v:0', '-map', '1:a:0',
                        '-c:v', 'copy', '-c:a', 'alac', '-movflags', '+faststart', out], check=True)
    print(f'✓ {out}: {len(slivers)} slivers filled, audio on its own timestamps ({total / sr:.2f} s). Prove lip sync next.')


if __name__ == '__main__':
    main()
