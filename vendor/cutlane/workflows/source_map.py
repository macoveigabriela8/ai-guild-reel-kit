#!/usr/bin/env python3
"""source_map.py: where the finished picture IS one of her source files played straight, and what that source does there.

WHY (google-flow-jessica, 2026-11-10, the «QA update» report § Part 2). The finished-file gates read every change in the picture:
flash-scan (FLASH / DOUBLE CUT) and sync_report (SYNCCHANGE, «every change on a word or in a pause»). Inside one piece of her own
recording (her screen as filmed, her camera, an example clip) a change is HER content: Flow reflowing its page, her click, her
movement. It is never an edit of ours, and her screen as filmed stays bare (CLAUDE.md lock). On Jessica the double cut at 81.335 s
was Flow's reflow, also in raw part2 at 396.495 s (25.0 / 11.3 / 23.6 / 12.6 there), and the SYNCCHANGE rows at 127.40, 242.44 and
418.36 s were her screen and camera. Each was excused by hand.

So the gates ask one question: is this change ALSO in the source, at the same moment? Yes = the source's own change, reported and
never a red. No = judged as before (an overlay of ours, a layer a frame off). A change within EDGE of a piece's edge is OUR cut and
is always judged; every jump cut inside one shot is a piece edge, because raw shots are split at every cut of the cut list.

Where the pieces come from (first found wins):
  build/passthrough.json        [{start, end, src, t0, rate, also?}] on the final's clock: the contract any builder can write
                                (also = {src, t0, rate}: a second source on screen in that piece, e.g. her camera card)
  build/jb/plan.json            the job-local builder (Jessica): raw shots through the cut clock of transcript/cuts.json, split at
                                each cut; clip shots by their src / t0 / rate; cam shots and the camera card through
                                build/jb/camsync.json onto assets/cam/<one file>
  neither                       [] : the gates judge every change, exactly as before
The final's clock = the plan's clock + offset (an intro in front of the body).

usage: python3 workflows/source_map.py projects/<job> [--offset S] [--at T ...]   (prints the pieces, or the source at T)
"""
import argparse, json, subprocess, sys
from pathlib import Path
import numpy as np

EDGE = 0.12          # s: a change this close to a piece's edge is our cut, always judged


def _cut_clock(segments):
    """[(cut_a, cut_b, clip, raw_start)] for every segment, in order: the cut clock is the cut's speech laid end to end. Every
    segment renders (splice.sh); `keep` marks a HAND-kept one, never a dropped one (cut reviewer A, 2026-11-10)"""
    out, t = [], 0.0
    for s in segments:
        L = float(s['end']) - float(s['start'])
        out.append((t, t + L, s['clip'], float(s['start'])))
        t += L
    return out


def _cam(job):
    sync = job / 'build/jb/camsync.json'
    cams = sorted((job / 'assets/cam').glob('*.mp4')) if (job / 'assets/cam').is_dir() else []
    if not sync.exists() or len(cams) != 1:
        return None
    return cams[0], json.loads(sync.read_text())


def _cam_offset(cs, clip, raw_t):
    """the camera's time minus the raw file's time near raw_t: the nearest measured local offset, else the file's offset"""
    key = f'raw/{clip}'
    loc = [(float(k.split('@')[1]), v) for k, v in (cs.get('local') or {}).items() if k.split('@')[0] == key]
    if loc:
        return min(loc, key=lambda kv: abs(kv[0] - raw_t))[1]
    return (cs.get(key) or {}).get('offset')


def _from_jb_plan(job):
    plan = json.loads((job / 'build/jb/plan.json').read_text())
    cuts = job / 'transcript/cuts.json'
    clock = _cut_clock(json.loads(cuts.read_text())['segments']) if cuts.exists() else []
    cam = _cam(job)
    spans = []
    specs = plan.get('specs', {})

    def geom(sid):                                       # the source window -> the picture box (MARKSYNC's SOURCE rule reads a region)
        sp = specs.get(sid) or {}
        if sp.get('crop') and sp.get('pic'):
            x, y, w, h = sp['crop']; return {'view': [x, y, x + w, y + h], 'pic': list(sp['pic'])}
        if sp.get('rect') and sp.get('pic'):
            return {'view': list(sp['rect']), 'pic': list(sp['pic'])}
        if sp.get('src') and not sp.get('still'):          # a clip drawn whole: jb resizes the full source frame into its box (float) or 1920x1080 (full)
            if sp.get('pic'): return {'view': None, 'pic': list(sp['pic'])}
            if sp.get('mode') == 'full': return {'view': None, 'pic': [0, 0, 1920, 1080]}
        return None
    for s in plan.get('shots', []):
        r = s.get('row') or {}
        pic = r.get('pic')
        if not isinstance(pic, list) or not pic:
            continue
        out0, dur = float(s['out0']), float(s['dur'])
        kind = pic[0]
        if kind == 'clip' and len(pic) >= 4:
            g = geom(s.get('id'))
            spans.append(dict(start=out0, end=out0 + dur, src=str(pic[1]), t0=float(pic[2]), rate=float(pic[3]), kind='clip', id=s.get('id'),
                              **({'geom': g} if g else {})))
            continue
        sp = specs.get(s.get('id')) or {}
        if kind == 'tall' and sp.get('src') and sp.get('t0') is not None:   # her tall b-roll clip played straight, floated at full height
            g = geom(s.get('id'))                         # (Jessica loop 4: the sneaker clip's own motion at 339.91 s read as the tile's onset)
            spans.append(dict(start=out0, end=out0 + dur, src=str(sp['src']), t0=float(sp['t0']), rate=float(sp.get('rate') or 1.0), kind='clip',
                              id=s.get('id'), **({'geom': g} if g else {})))
            continue
        if kind not in ('raw', 'cam') or r.get('a') is None or not clock:
            continue                                     # drawn scenes, logos, stills: our own picture, never a source
        a, b = float(r['a']), float(r['b'])
        for ca, cb, clip, raw0 in clock:                 # split at every cut: each piece is one stretch of the raw
            lo, hi = max(a, ca), min(b, cb)
            if hi - lo <= 1e-6:
                continue
            start, raw_t = out0 + (lo - a), raw0 + (lo - ca)
            card = None
            if cam and (kind == 'cam' or r.get('card')):
                off = _cam_offset(cam[1], clip, raw_t)
                card = None if off is None else dict(src=str(cam[0]), t0=raw_t + off, rate=1.0)
            if kind == 'raw':
                if Path(str(pic[1])).name != clip:       # the picture is another file than the speech: no claim
                    continue
                g = geom(s.get('id'))
                spans.append(dict(start=start, end=start + hi - lo, src=str(pic[1]), t0=raw_t, rate=1.0, kind='raw',
                                  id=s.get('id'), **({'also': card} if card else {}), **({'geom': g} if g else {})))
            elif card:
                spans.append(dict(start=start, end=start + hi - lo, src=card['src'], t0=card['t0'], rate=1.0, kind='cam', id=s.get('id')))
    return spans


def spans(job, offset=0.0):
    """the pieces of the final where the picture is a source file played straight, on the final's clock (see the module doc)"""
    if not job:
        return []
    job = Path(job)
    contract = job / 'build/passthrough.json'
    if contract.exists():
        sp = json.loads(contract.read_text())
    elif (job / 'build/jb/plan.json').exists():
        sp = _from_jb_plan(job)
    else:
        return []
    return [dict(x, start=float(x['start']) + offset, end=float(x['end']) + offset) for x in sp]


def job_for(sources, video):
    """a gate's --sources value: a job folder, or 'auto' = projects/<job>/ from the video's own path (None outside a job)"""
    if sources != 'auto':
        return sources
    parts = Path(video).resolve().parts
    return str(Path(*parts[:parts.index('projects') + 2])) if 'projects' in parts[:-2] else None


def fps_of(video):
    r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=avg_frame_rate', '-of', 'csv=p=0',
                        str(video)], capture_output=True, text=True).stdout.strip()
    n, _, d = r.partition('/')
    return float(n) / float(d or 1) if n else 25.0


def piece_at(sp, t0, t1=None, edge=EDGE):
    """the piece holding [t0, t1] with at least `edge` to spare on both sides, else None (an edge = our cut: always judged)"""
    t1 = t0 if t1 is None else t1
    return next((p for p in sp if p['start'] + edge <= t0 and t1 <= p['end'] - edge), None)


def source_time(src, t, piece):
    return src['t0'] + (t - piece['start']) * src.get('rate', 1.0)


def sources_of(piece):
    return [piece] + ([piece['also']] if piece.get('also') else [])


def thumbs(src, a, b, fps, w=160, h=90):
    """grey w x h frames of src from a to b seconds, resampled to the final's fps (so a frame of the final = a frame here)"""
    a = max(0.0, a)
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-ss', f'{a:.3f}', '-t', f'{max(.05, b - a):.3f}', '-i', str(src), '-map', '0:v:0',
           '-vf', f'fps={fps},scale={w}:{h}:flags=area,format=gray', '-f', 'rawvideo', '-pix_fmt', 'gray', '-']
    raw = subprocess.run(cmd, capture_output=True, timeout=300).stdout
    n = len(raw) // (w * h)
    return a, np.frombuffer(raw[:n * w * h], np.uint8).reshape(n, h, w).astype(np.int16)


def diffs(frames):
    """(D, M) like flash-scan's measure: D[i] = mean |f[i] - f[i-1]| (D[0] = 0), M[i] = mean |f[i+1] - f[i-1]| (0 at the ends)"""
    n = len(frames)
    D = np.zeros(n)
    M = np.zeros(n)
    if n > 1:
        D[1:] = np.abs(frames[1:] - frames[:-1]).mean(axis=(1, 2))
    if n > 2:
        M[1:-1] = np.abs(frames[2:] - frames[:-2]).mean(axis=(1, 2))
    return D, M


def change_in_source(piece, t, fps, window=EDGE, threshold=2.0, at_least=0.0):
    """{src, src_t, max_diff} when one of the piece's sources changes by >= threshold (the change-events threshold) and by >=
    at_least (the gate passes half the change it saw in the export: a big overlay of ours over a gently moving clip stays ours)
    within `window` of the moment t maps to; None when none does (then the change is ours and stays judged)"""
    for src in sources_of(piece):
        st = source_time(src, t, piece)
        a, fr = thumbs(src['src'], st - .5, st + .5, fps)
        if len(fr) < 3:
            continue
        D, _ = diffs(fr)
        ts = a + np.arange(len(D)) / fps
        near = D[np.abs(ts - st) <= window + .5 / fps]
        if len(near) and near.max() >= max(threshold, at_least):
            return dict(src=src['src'], src_t=round(st, 3), max_diff=round(float(near.max()), 2))
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('job'); ap.add_argument('--offset', type=float, default=0.0); ap.add_argument('--at', type=float, nargs='*')
    a = ap.parse_args(argv)
    sp = spans(a.job, a.offset)
    if a.at:
        for t in a.at:
            p = piece_at(sp, t, edge=0)
            print(f'{t:.3f} s: ' + ('our own picture (no source piece)' if not p else
                  ' + '.join(f"{Path(s['src']).name} {source_time(s, t, p):.3f} s" for s in sources_of(p)) + f"  (piece {p['start']:.2f}-{p['end']:.2f}, shot {p.get('id')})"))
        return 0
    for p in sp:
        print(f"{p['start']:8.2f} {p['end']:8.2f}  {p['kind']:<4} {Path(p['src']).name} @ {p['t0']:.3f}" + (f"  + card {p['also']['t0']:.3f}" if p.get('also') else ''))
    print(f'{len(sp)} source pieces')
    return 0


if __name__ == '__main__':
    sys.exit(main())
