"""STEP 2 AS ONE COMMAND: the shared cut lane with her pause rule INSIDE it, before the read-back (SPEED-PLAN § 6 row 7).
WHY: on grok-bot-7 the pause rule ran after the storyboard was built: 9 re-cuts, the board remapped (remap_rows.py) and checked again, ~30 min. Here the cut that reaches
the read-back and the board already obeys it, so the board is written once.
  1. SKOOL_QUIET=1 skool-fast.py --raw <raw> <job> --stop-after rehear      (two transcripts, segment-hear: her rules, untouched)
  2. pauses.py; on a red: pauses.py --apply, then skool-fast --from splice --stop-after rehear (the rehear runs again on the new cut), then pauses.py once more
  3. a pause red left, or a lane stop (review/FAILURE.json) = a CUT blocker: one fix round by hand at the source, never a loop
The cutting code is not changed (her rule 2026-10-31: a cut-code change needs two reviewers); this only runs the lane and the pause tool in order.

R1 DETACH (board plan 2026-11-04, elevenlabs-voices-body lost 62 min): the lane runs in ITS OWN process group (start_new_session), so it lives when the
Claude process that started it dies; it writes review/stamps/cut-lane.pid.json (pid, args, start) and a heartbeat (review/stamps/cut-lane.heartbeat.json,
every 10 s: stage, seconds in it). The job name is the job folder's own name (it used to pass «.», which ran the lane in projects/ itself), and the
command refuses unless the cwd IS ROOT/projects/<name>. A «stopped» / «finished» notification = `cut.py --status`, never idle.
usage (job folder):
  python3 build/kit/cut.py --raw raw/<file> [more skool-fast args]   starts the detached lane and follows it; exit = the lane's (0 green, 1 blocker)
  python3 build/kit/cut.py --detach --raw raw/<file> ...              starts it and returns at once (then --status)
  python3 build/kit/cut.py --status                                   running / finished / dead: exit 0 green, 1 blocker, 2 running, 3 dead with no result, 4 never started
times in review/stamps/cut-lane.json, log in review/cut-lane.log"""
import json, os, subprocess, sys, threading, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[4]; T = {}; STAGE = ['start', time.time()]
ST = Path('review/stamps'); PIDF, BEATF, OUTF, LOGF = ST / 'cut-lane.pid.json', ST / 'cut-lane.heartbeat.json', ST / 'cut-lane.json', Path('review/cut-lane.log')
BEAT_S, DEAD_AFTER_S = 10, 60


def job_name():
    """the job folder's own name; refuses anywhere but ROOT/projects/<name> (the «.» bug ran the lane in projects/ for 12 min)"""
    cwd = Path.cwd().resolve(); name = cwd.name
    if not name or name in ('.', 'projects') or cwd != (ROOT / 'projects' / name).resolve():
        sys.exit(f'cut.py: run it from the job folder ROOT/projects/<job> (cwd is {cwd}, ROOT is {ROOT}); nothing was started')
    return name


def alive(pid):
    try:
        os.kill(pid, 0); return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def jread(p):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return None


def status():
    """what the lane is doing now; exit 0 green, 1 blocker, 2 running, 3 dead with no result, 4 never started"""
    pid, out, beat = jread(PIDF), jread(OUTF), jread(BEATF)
    if not pid:
        print('cut lane: never started in this job (no review/stamps/cut-lane.pid.json)'); return 4
    started = pid.get('started', 0)
    fresh = out if out and out.get('started') == started else None     # a result from an EARLIER run never answers for this one
    if fresh:
        red = fresh.get('red') or []
        print(f"cut lane FINISHED {fresh.get('at')}: {'0 blockers, pause rule held' if not red else str(len(red)) + ' blocker(s)'}; times {fresh.get('times')}")
        for r in red:
            print('  ' + r)
        return 1 if red else 0
    age = time.time() - (beat or {}).get('t', started)
    if alive(pid['pid']) and age < DEAD_AFTER_S:
        print(f"cut lane RUNNING pid {pid['pid']}: stage {(beat or {}).get('stage', '?')} for {int((beat or {}).get('in_stage_s', 0))} s, "
              f"heartbeat {int(age)} s ago, started {time.strftime('%H:%M', time.localtime(started))}; log {LOGF}")
        return 2
    tail = LOGF.read_text()[-600:] if LOGF.exists() else ''
    print(f"cut lane DEAD: pid {pid['pid']} {'alive but silent' if alive(pid['pid']) else 'gone'}, last heartbeat {int(age)} s ago at stage "
          f"{(beat or {}).get('stage', '?')}, no result written. Read {LOGF} and review/FAILURE.json, then start it again.\n{tail}")
    return 3


def beat(started):
    ST.mkdir(parents=True, exist_ok=True); tmp = BEATF.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(pid=os.getpid(), started=started, stage=STAGE[0], in_stage_s=round(time.time() - STAGE[1], 1), t=time.time())))
    tmp.replace(BEATF)


def beat_loop(started):
    while True:
        beat(started); time.sleep(BEAT_S)


def run(name, cmd, env=None):
    STAGE[:] = [name, time.time()]; t = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, env=dict(os.environ, SKOOL_QUIET='1', **(env or {})))
    T[name] = round(time.time() - t, 1); print(f'{name}: exit {r.returncode}, {T[name]} s', flush=True); return r.returncode, (r.stdout + r.stderr)[-1500:]


def child(job, a, started):
    threading.Thread(target=beat_loop, args=(started,), daemon=True).start()
    def done(red):
        STAGE[:] = ['done', time.time()]; beat(started)
        json.dump(dict(times=T, red=red, job=job, started=started, at=time.strftime('%Y-%m-%d %H:%M')), open(OUTF, 'w'), indent=1)
        print('\n'.join(red) or 'cut lane: 0 blockers, pause rule held', flush=True); sys.exit(1 if red else 0)
    lane = ['uv', 'run', str(ROOT / 'workflows/skool-fast.py'), *a, job, '--stop-after', 'rehear']
    rc, o = run('lane', lane)
    if rc: done([f'CUT the lane stopped: {o[-300:]}', 'read review/FAILURE.json'])
    rc, o = run('pauses', [sys.executable, 'build/kit/pauses.py'])
    if rc:
        rc, o = run('pauses-apply', [sys.executable, 'build/kit/pauses.py', '--apply'])
        rc, o = run('resplice', lane + ['--from', 'splice'])
        if rc: done([f'CUT the re-splice stopped: {o[-300:]}'])
        rc, o = run('pauses-2', [sys.executable, 'build/kit/pauses.py'])
        if rc: done(['CUT ' + l for l in o.splitlines() if l.startswith(('PAUSE', 'JOINTLEAK', 'DEMOPOINT'))][:20] or [f'CUT pauses: {o[-200:]}'])
    done([])


def main():
    a = sys.argv[1:]
    if '--status' in a:
        job_name(); sys.exit(status())
    job = job_name()
    if '--child' in a:
        i = a.index('--child'); started = float(a[i + 1]); child(job, a[:i] + a[i + 2:], started); return
    detach = '--detach' in a; a = [x for x in a if x != '--detach']
    old = jread(PIDF)
    if old and alive(old['pid']) and not (jread(OUTF) or {}).get('started') == old.get('started'):
        sys.exit(f"cut.py: a cut lane is already running in this job (pid {old['pid']}): `cut.py --status`; nothing was started")
    started = time.time(); ST.mkdir(parents=True, exist_ok=True)
    p = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), *a, '--child', repr(started)], stdin=subprocess.DEVNULL,
                         stdout=open(LOGF, 'w'), stderr=subprocess.STDOUT, start_new_session=True, cwd=str(Path.cwd()))
    PIDF.write_text(json.dumps(dict(pid=p.pid, job=job, args=a, started=started, at=time.strftime('%Y-%m-%d %H:%M')), indent=1))
    print(f'cut lane started detached: pid {p.pid}, job {job}, log {LOGF}; it lives if this process dies; `cut.py --status` any time', flush=True)
    if detach:
        return
    p.wait(); sys.exit(status())


if __name__ == '__main__':
    main()
