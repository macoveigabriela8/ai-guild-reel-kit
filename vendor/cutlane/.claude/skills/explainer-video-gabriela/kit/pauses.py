"""HER PAUSE RULE, on the cut before the voice (her notes 2026-11-02, grok-bot-7 scene 51 «below [1.3 s] 1299»): «pauses > 0.3 s are allowed when I am waiting for a tool to finish or similar»;
«if it's a phrase and I'm just thinking because I'm not a native English speaker, but it is inside the phrase, then it's 0.3. It's not a natural pause there. Use your judgment».
  MID       a silence inside a phrase (the word before carries no . ? !): at most 0.3 s. A comma is inside the phrase
  SENTENCE  a silence after . ? !: at most 0.5 s (a natural breath between two sentences)
  WAIT      longer only while a tool works: the SCREEN changes during the kept silence (her face bubble masked), or the segment says `"wait": "<why>"`
  PLAYBACK  never trimmed: a silence inside a demo sample she plays, or between two samples (transcript/samples.json, C2
            2026-11-04: the pauses of an app's voice are the app's, and the beat between two voices she compares is part of the demo)
WHY: the shared lane (skool-edges) kept up to 1.4 s after an «action» sentence whenever its motion test fired, and its face-bubble mask missed her OBS frame: on grok-bot-7 nine of twelve long pauses
had a still screen. The lane stays the Skool lane's; this lane measures the silence and the screen itself.
usage (job folder): python3 build/kit/pauses.py            check: reds on stdout, review/pauses.json, exit 1 on a red (board_check.py runs it)
                    python3 build/kit/pauses.py --apply    trims transcript/cuts.json at the source (both sides of a joint kept, `keep: true`), then re-splice: skool-fast.py ... --from splice
The silence is read on audio/voice-pre.wav (the spliced cut, cut clock); a voice older than cuts.json is a red, never a pass.
The same run checks DEMOPOINT / DEMOINSERT (demo_points): a line that points at the screen keeps the screen action the cut dropped, as a silent sped-up insert of <= 5 s labelled with its real speed (an insert naming its `point` plays that span 1.0x and holds the result >= 1.5 s, the cap lifted: her G6 2026-11-03)."""
import json, os, re, subprocess, sys
from pathlib import Path
import numpy as np

MID, SENT, WAIT_STEP, LONG = 0.30, 0.50, 5.0, 1.8      # s, s, mean grey step between two frames 0.1 s apart on the 192 px screen, longest tool wait
SR = 16000
RELEASE_TAIL = 0.12                                     # s a pause may grow past her limit when the end before it was moved to keep a final t / k / p release
_EA, _PCM = [], {}

def edge_audit():
    """workflows/cut-edge-audit.py, the one place the release-aware end lives (this kit is symlinked into build/kit: resolve() finds the repo)"""
    if not _EA:
        import importlib.util
        spec = importlib.util.spec_from_file_location('cut_edge_audit', Path(__file__).resolve().parents[4] / 'workflows/cut-edge-audit.py')
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); _EA.append(m)
    return _EA[0]

def release_ok(J, segs, s, end):
    """her rule's end for piece s, moved later only to keep its last word's t / k / p release whole (cut-edge-audit.release_verdict, the gate's own question,
    asked of the end at the frame splice.sh will snap it to): -> the end, and release_end / release_from / release_db set on s when it moved (cut-edge-audit
    .release_tag: skool-edges keeps the end, find() allows the pause that move and at most RELEASE_TAIL, leaks() excuses only that burst). claude-code-daily-uses 2026-11-05: «interviews», «it», «countries» pinned at word end + T/2 lost their release on every re-splice"""
    for k in ('release_end', 'release_from', 'release_db'): s.pop(k, None)
    try:
        E = edge_audit(); clip = s['clip']; key = (str(Path(J).resolve()), clip)
        if key not in _PCM: _PCM[key] = (E.load_pcm(J / 'raw' / clip), E.words_of(J, clip), E.clip_fps(J / 'raw' / clip))
        x, words, fps = _PCM[key]
        rv = E.release_verdict(x, dict(s, end=end), [t for t in segs if t is not s], words, presnap=True, fps=fps)
    except Exception as e:                                                   # no raw / no ffmpeg: her rule's end stands, the gate still hears it
        print(f'  release check skipped ({str(e)[:80]})'); return end
    if not rv: return end
    kind, r, bound = rv
    if kind != 'cut' or r - end > RELEASE_TAIL + 1e-6:
        print(f'  {clip} end {end:.2f}: a release runs to {r:.2f}' + (f', past the next word / piece at {bound:.2f}' if bound else f', over {RELEASE_TAIL:g} s past her limit') + ': left for the ear (segment-hear)')
        return end
    E.release_tag(x, s, end, r); print(f'  {clip} end {end:.2f} -> {r:.2f}: keeps the release of its last word'); return r

def decode(path, a=None, d=None):
    cmd = ['ffmpeg', '-nostdin', '-v', 'error'] + (['-ss', f'{a:.3f}', '-t', f'{d:.3f}'] if a is not None else []) + ['-i', str(path), '-vn', '-ac', '1', '-ar', str(SR), '-f', 'f32le', '-']
    return np.frombuffer(subprocess.run(cmd, capture_output=True).stdout, np.float32)

def silences(x, min_len=0.25):
    """the same measure as workflows/final-fluency.py: 10 ms frames under speech level - 33 dB (floor -52 dB)"""
    st = int(SR * .01); n = len(x) // st
    db = 20 * np.log10(np.sqrt((x[:n * st].reshape(n, st) ** 2).mean(axis=1)) + 1e-9)
    thr = max(-52.0, (float(np.percentile(db[db > -50], 75)) if (db > -50).any() else -20.0) - 33.0); q = db < thr; out, i = [], 0
    while i < n:
        if q[i]:
            j = i
            while j < n and q[j]: j += 1
            if (j - i) * .01 >= min_len: out.append((i * .01, j * .01))
            i = j
        else: i += 1
    return out

def screen_step(clip, a, b, face_x=0.77):
    """the largest change between two frames 0.1 s apart, her face bubble (the right 23 % of her OBS frame) masked: a page loading is 9-60, her cursor or typing 1-4"""
    if b - a < 0.15: return 0.0
    r = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-ss', f'{a:.3f}', '-t', f'{b - a:.3f}', '-i', f'raw/{clip}', '-vf', 'scale=192:108,fps=10,format=gray', '-f', 'rawvideo', '-'], capture_output=True)
    f = np.frombuffer(r.stdout, np.uint8).reshape(-1, 108, 192)[:, :, :int(192 * face_x)].astype(float)
    return float(np.abs(np.diff(f, axis=0)).mean(axis=(1, 2)).max()) if len(f) > 1 else 0.0

def playback_spans(J):
    """{clip: [(a, b)]} confirmed demo samples of transcript/samples.json (workflows/playback.py)"""
    p = Path(J) / 'transcript/samples.json'
    out = {}
    if p.exists():
        for s in json.load(open(p)).get('spans', []):
            if s.get('class') == 'playback' and s.get('status', 'confirmed') == 'confirmed' \
                    and float(s['end']) - float(s['start']) >= 1.0:           # playback.SAMPLE_MIN: a shorter span is her own word
                out.setdefault(os.path.basename(s.get('clip') or ''), []).append((float(s['start']), float(s['end'])))
    return out

def in_play(play, clip, t, margin=0.3):
    return any(a - margin <= t <= b + margin for a, b in play.get(os.path.basename(clip), []))

def find(job='.'):
    """-> (pauses over her limits with their verdict, reds). Each: at (cut clock), len, kind, limit, k (segment before), tail / head (silence on each side), step, wait"""
    J = Path(job); C = json.load(open(J / 'transcript/cuts.json')); segs = C['segments']
    if not (J / 'audio/voice-pre.wav').exists() or os.path.getmtime(J / 'audio/voice-pre.wav') < os.path.getmtime(J / 'transcript/cuts.json'):
        return [], ['PAUSE audio/voice-pre.wav is older than transcript/cuts.json: re-splice first (skool-fast.py ... --from splice --stop-after rehear), then measure']
    words = [w for w in json.load(open(J / f'outputs/{J.resolve().name}.transcript.json'))['words'] if 'start' in w]
    text = lambda w: (w.get('text') or w.get('w') or w.get('word') or '').strip()
    B, t = [], 0.0
    for s in segs: B.append(t); t += s['end'] - s['start']
    seg_at = lambda x: max(i for i, b in enumerate(B) if b <= x + 1e-6)
    out, red = [], []; play = playback_spans(J)
    for a, b in silences(decode(J / 'audio/voice-pre.wav')):
        prev = [w for w in words if w['end'] <= a + .05]; nxt = [w for w in words if w['start'] >= b - .05]
        if not prev or not nxt or a < .3: continue
        kind = 'SENTENCE' if re.search(r'[.?!]["»]?$', text(prev[-1])) else 'MID'; lim = SENT if kind == 'SENTENCE' else MID
        k, j = seg_at(a + .005), seg_at(b - .005); sk, sj = segs[k], segs[j]
        rel = min(RELEASE_TAIL, sk['release_end'] - sk['release_from']) if k != j and sk.get('release_end') and sk.get('release_from') is not None \
            and abs(sk['end'] - sk['release_end']) <= .05 else 0.0               # an end moved past its release: the pause may grow by that move, at most RELEASE_TAIL
        if b - a <= lim + .02 + rel: continue
        if k == j: tail, head = b - a, 0.0                                       # a silence inside one segment: split there on --apply
        else: tail, head = B[j] - a, b - B[j]
        r0 = sk['start'] + (a - B[k]); r1 = (r0 + tail) if k == j else sj['start'] + head
        if in_play(play, sk['clip'], r0) and in_play(play, sj['clip'], r1):      # C2: inside a demo sample, or the beat between two samples
            out.append(dict(at=round(a, 2), len=round(b - a, 2), kind=kind, limit=lim, k=k, j=j, tail=round(tail, 3), head=round(head, 3), step=0.0, wait='a demo sample she plays (transcript/samples.json)',
                            verdict='playback, kept', words=f"…{' '.join(text(w) for w in prev[-4:])} | {' '.join(text(w) for w in nxt[:4])}…"))
            continue
        step = max(screen_step(sk['clip'], r0, r0 + tail), screen_step(sj['clip'], sj['start'], sj['start'] + head) if k != j else 0.0)
        why = sk.get('wait') or sj.get('wait') or (f'the screen changes ({step:.0f})' if step >= WAIT_STEP else '')
        p = dict(at=round(a, 2), len=round(b - a, 2), kind=kind, limit=lim, k=k, j=j, tail=round(tail, 3), head=round(head, 3), step=round(step, 1), wait=why,
                 words=f"…{' '.join(text(w) for w in prev[-4:])} | {' '.join(text(w) for w in nxt[:4])}…")
        if why and b - a <= LONG + .02: p['verdict'] = 'tool wait, kept'
        else:
            p['verdict'] = f'trim to {LONG if why else lim:g} s'
            red.append(f"PAUSE {a / 1.0:.2f} s cut clock: {b - a:.2f} s {kind.lower()} pause {p['words']} ({'a wait over ' + str(LONG) + ' s' if why else 'no tool working, the screen is still (' + str(round(step, 1)) + ')'}): python3 build/kit/pauses.py --apply")
        out.append(p)
    return out, red

def leaks(job='.'):
    """JOINTLEAK (grok-bot-7, 2026-11-02: «and work for you» ended 10 ms before «in», the 15 ms join fade carried a -22 dB «i» after the silence, the hearing only warned): at each join of
    audio/voice-pre.wav, a burst of sound in the last 40 ms after >= 20 ms of silence (a dropped word starting), or in the first 40 ms before >= 20 ms of silence (a dropped word ending)"""
    J = Path(job); segs = json.load(open(J / 'transcript/cuts.json'))['segments']; x = decode(J / 'audio/voice-pre.wav'); st = int(SR * .01)
    db = lambda a, b: [20 * np.log10(np.sqrt((x[i:i + st] ** 2).mean()) + 1e-9) for i in range(int(a * SR), int(b * SR) - st + 1, st)]
    red, t = [], 0.0
    for k, s in enumerate(segs[:-1]):
        t += s['end'] - s['start']; tail, head = db(t - .07, t), db(t, t + .07)
        for side, run, cut in (('end', tail, lambda r: r[-4:]), ('start', head, lambda r: r[:4])):
            if len(run) < 7: continue
            if side == 'end' and s.get('release_end') and s.get('release_from') is not None and abs(s['end'] - s['release_end']) <= .05:
                r0, lo, hi, cap = s['end'] - .07, s['release_from'] - .005, s['release_end'] - .03 + .005, s.get('release_db', -180.0) + 1.0
                run = [-180.0 if lo <= r0 + .01 * q and r0 + .01 * q + .01 <= hi and v <= cap else v for q, v in enumerate(run)]   # only the burst the end was moved over
                                                                                    # (raw release_from .. release_end - 30 ms, at its own level) is her word; louder or later still leaks
            edge = cut(run); rest = run[:-4] if side == 'end' else run[4:]
            quiet = sum(1 for v in (rest[-2:] if side == 'end' else rest[:2]) if v < -48) >= 2
            if quiet and max(edge) > -35:
                red.append(f"JOINTLEAK {t:.2f} s cut clock, the {side} of piece {k if side == 'end' else k + 1} ({(s if side == 'end' else segs[k + 1]).get('transcript', '')[-40:]}): {max(edge):.0f} dB of a dropped word right at the join, after silence: move the edge into the silence (keep + no_refine)")
    return red

POINT = re.compile(r"\b(as you can see|you can see|by itself|on its own|watch|look at (this|that|it)|let's see|here it (is|goes)|now it'?s|it'?s (now )?(browsing|searching|clicking|opening|scrolling|typing|navigating|going))\b", re.I)
ACT, ACT_PAIRS, ACT_WIN, INS_MAX, HOLD_MIN = 8.0, 4, 60.0, 5.0, 1.5     # page change between two frames 0.5 s apart; >= 4 of them (2 s of action); looked for in the 60 s after the line; an insert lasts <= 5 s, unless it names its `point` (1.0x through it, the result held >= 1.5 s, her G6 2026-11-03)

def action_pairs(clip, a, b, face_x=0.77, J=Path('.')):
    """how many 0.5 s steps of the dropped raw stretch change the screen (her face bubble masked): an agent opening page after page is 9-16 a step, a still screen 0-1"""
    if b - a < 1.0: return 0
    r = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-hwaccel', 'videotoolbox', '-ss', f'{a:.3f}', '-t', f'{b - a:.3f}', '-i', str(J / 'raw' / clip), '-an', '-vf', 'fps=2,scale=192:108,format=gray', '-f', 'rawvideo', '-'], capture_output=True)
    f = np.frombuffer(r.stdout, np.uint8); f = f[:len(f) // 20736 * 20736].reshape(-1, 108, 192)[:, :, :int(192 * face_x)].astype(float)
    return int((np.abs(np.diff(f, axis=0)).mean(axis=(1, 2)) >= ACT).sum()) if len(f) > 1 else 0

def demo_points(job='.'):
    """DEMOPOINT (her note 2026-11-02, grok-bot-7: «as you can see, it's browsing by itself» and the cut jumped 215 s to the result; «is she trying to talk with something on the screen? then yes, show it,
    a couple of clicks ... leave it silent, speed it up, say on screen 200x ... not more than 5 seconds»): a kept line that POINTS at the screen, followed by a dropped raw stretch where the screen really acts,
    needs a sped-up silent insert of that stretch right after the line (build/job.json inserts: `src` [clip, a, b], `speed`, `label` "N×", `dur` <= 5 s), or the line's own `action_why` (why it is not shown).
    DEMOINSERT: an insert that runs past 5 s, has no speed label or a label that is not its real speed, carries sound, or does not sit right after its line.
    THE POINT (her note 2026-11-03 G6, grok-bot-7 Upwork «take control» squeezed to 17x in 3.8 s, the viewer never saw her take control): an insert may name the moment that IS the point,
    `point` [pa, pb] = raw seconds of its src (pa: the action starts, e.g. she clicks Take control; pb: its result is visible, the browser shows her in control) and `hold` = seconds the frame at pb is held.
    It plays src[a]-pa at `speed`, pa-pb at 1.0x, holds pb `hold` s, then pb-src[b] at `speed`: dur = (b - a - (pb - pa)) / speed + (pb - pa) + hold. The 5 s cap does not apply to it;
    red when the point is outside src, dur does not give the point its 1.0x span, hold < 1.5 s, or the sped parts' label is not their real speed. An insert without `point` keeps the 5 s cap (an agent browsing by itself, her 2026-11-02 rule)."""
    J = Path(job); segs = json.load(open(J / 'transcript/cuts.json'))['segments']; jj = J / 'build/job.json'
    job_ = json.load(open(jj)) if jj.exists() else {}; speed = job_.get('speed', 1.0); ins = [i for i in (job_.get('inserts') or []) if i.get('src')]
    red, t = [], 0.0
    for i in ins:
        n = i['src'][2] - i['src'][1]; real = n / max(i.get('dur', 0), 1e-6); lab = str(i.get('label') or '')
        m = re.match(r'(\d+(?:\.\d+)?)\s*[×x]$', lab)
        if i.get('point'):                                                          # her note 2026-11-03 G6: the point plays 1.0x and its result stays readable; the cap is for the browsing around it
            nm = f"{i['src'][0]} {i['src'][1]:.1f}-{i['src'][2]:.1f} s"; pa, pb = i['point'][:2]; a, b = i['src'][1], i['src'][2]; hold = float(i.get('hold') or 0); one = pb - pa; rest = (b - a) - one; sp = float(i.get('speed') or 1)
            if not a - .01 <= pa < pb <= b + .01: red.append(f"DEMOINSERT the insert of {nm} names its point {pa:.1f}-{pb:.1f} s outside its src: the point is raw seconds inside it"); continue
            if hold < HOLD_MIN - 1e-6: red.append(f"DEMOINSERT the insert of {nm} holds the result of its point {hold:.2f} s: at least {HOLD_MIN:g} s (her G6: the viewer understands she took control)")
            want = rest / sp + one + hold
            if abs(i.get('dur', 0) - want) > .1: red.append(f"DEMOINSERT the insert of {nm} lasts {i.get('dur', 0):.2f} s but its point {pa:.1f}-{pb:.1f} s at 1.0x + {hold:g} s hold + the rest at {sp:g}× is {want:.2f} s: the point plays at 1.0x (her G6)")
            if rest > .05 and sp > 1.0 and (not m or abs(float(m.group(1)) - sp) > .15 * sp): red.append(f"DEMOINSERT the insert of {nm} plays its browsing {sp:.0f}× but its label says «{lab}»: the screen says its real speed")
            if i.get('audio') and not i.get('audio_why'): red.append(f"DEMOINSERT the insert of {nm} carries sound: a demo insert is silent (her note), or say why in `audio_why`")
            continue
        if i.get('dur', 0) > INS_MAX + .01: red.append(f"DEMOINSERT the insert of {i['src'][0]} {i['src'][1]:.1f}-{i['src'][2]:.1f} s lasts {i['dur']:.2f} s: at most {INS_MAX:g} s (her «not more than 5 seconds»): speed it up")
        if not m or abs(float(m.group(1)) - real) > .15 * real: red.append(f"DEMOINSERT the insert of {i['src'][0]} {i['src'][1]:.1f}-{i['src'][2]:.1f} s plays {real:.0f}× but its label says «{lab}»: the screen says its real speed")
        if i.get('audio') and not i.get('audio_why'): red.append(f"DEMOINSERT the insert of {i['src'][0]} {i['src'][1]:.1f}-{i['src'][2]:.1f} s carries sound: a sped-up demo is silent (her note), or say why in `audio_why`")
    for k, s in enumerate(segs):
        t += s['end'] - s['start']
        if not POINT.search(s.get('transcript', '')): continue
        nxt = segs[k + 1] if k + 1 < len(segs) else None
        b = nxt['start'] if nxt and nxt['clip'] == s['clip'] and nxt['start'] > s['end'] else s['end'] + ACT_WIN
        a, b = s['end'], min(b, s['end'] + ACT_WIN)
        cover = [i for i in ins if i['src'][0] == s['clip'] and min(i['src'][2], b) - max(i['src'][1], a) > 1.0]
        if s.get('action_why') or (cover and all(abs(i['at'] - t / speed) <= .5 for i in cover)): continue
        if cover: red.append(f"DEMOINSERT the insert of {s['clip']} {a:.1f} s sits at {cover[0]['at']:.2f} s but its line «{s.get('transcript', '')[-50:]}» ends at {t / speed:.2f} s: put it right after the line"); continue
        n = action_pairs(s['clip'], a, b, J=J)
        if n >= ACT_PAIRS:
            red.append(f"DEMOPOINT piece {k} «{s.get('transcript', '')[-60:]}» points at the screen and the cut drops {s['clip']} {a:.1f}-{b:.1f} s where the screen acts ({n * .5:.1f} s of page changes): "
                       f"show it: a silent insert sped up to <= {INS_MAX:g} s with its real speed on screen (build/job.json inserts src/speed/label/dur, frames in build/clips/<name>), or `action_why` on the piece")
    return red

def apply(job='.'):
    """trims each red pause at the source. A joint keeps head <= half the limit and the rest as the tail; a silence inside one segment splits it. Both pieces become `keep: true` + `no_refine: true` (the lane never re-paces them, the boundary polish keeps the pin)"""
    J = Path(job); P, red = find(job); C = json.load(open(J / 'transcript/cuts.json')); segs = C['segments']; done = []
    if red and not P: print('\n'.join(red)); return 1
    for p in sorted([p for p in P if p['verdict'].startswith('trim')], key=lambda p: -p['at']):     # from the end backwards: a split never shifts a piece still to trim (grok-bot-7: two pauses in one piece, the second trim hit the wrong piece)
        T = LONG if p['wait'] else p['limit']; sk = segs[p['k']]
        if p['k'] == p['j']:                                                       # inside one segment: [start, silence + T/2] [silence end - T/2, end]
            r0 = sk['start'] + p['at'] - sum(s['end'] - s['start'] for s in segs[:p['k']]); r1 = r0 + p['len']
            left = dict(sk, end=round(r0 + T / 2, 3), keep=True, no_refine=True, paced='her pause rule'); right = dict(sk, start=round(r1 - T / 2, 3), keep=True, no_refine=True, paced='her pause rule')
            segs[p['k']:p['k'] + 1] = [left, right]
            left['end'] = release_ok(J, segs, left, left['end'])
        else:
            sj = segs[p['j']]; hk = min(p['head'], T / 2); tk = min(p['tail'], T - hk)
            sk['end'] = round(sk['end'] - (p['tail'] - tk), 3); sj['start'] = round(sj['start'] + (p['head'] - hk), 3)
            sk['end'] = release_ok(J, segs, sk, sk['end'])
            for s in (sk, sj): s['keep'] = True; s['no_refine'] = True; s['paced'] = 'her pause rule'      # no_refine: polish-boundaries keeps a hand-pinned edge (a «beat» line would get its 0.25 s tail back)
        done.append(f"{p['at']:.2f} s: {p['len']:.2f} -> {T:g} s {p['words']}")
    json.dump(C, open(J / 'transcript/cuts.json', 'w'), indent=1)
    rp = J / 'review/cut-report.json'
    if rp.exists():
        r = json.load(open(rp)); r['hand'] = True; r['hand_why'] = (r.get('hand_why') or '') + f' | pauses.py: {len(done)} pauses trimmed to her rule (0.3 s mid-phrase, 0.5 s sentence)'; json.dump(r, open(rp, 'w'), indent=1)
    print(f'{len(done)} pauses trimmed:'); print('\n'.join(done)); print('now re-splice: skool-fast.py <job> --raw ... --stop-after rehear --no-hook --no-sting --from splice'); return 0

if __name__ == '__main__':
    if '--apply' in sys.argv: sys.exit(apply())
    P, red = find(); red += ([] if red and not P else leaks()) + demo_points(); os.makedirs('review', exist_ok=True); json.dump(dict(pauses=P, reds=red), open('review/pauses.json', 'w'), indent=1)
    print('\n'.join(x for x in red if x.startswith(('JOINTLEAK', 'DEMOPOINT', 'DEMOINSERT'))))
    for p in P: print(f"{p['at']:7.2f} {p['len']:.2f} {p['kind']:8} step {p['step']:4.1f}  {p['verdict']:16} {p['words']}")
    print(len(red), 'reds'); sys.exit(1 if red else 0)
