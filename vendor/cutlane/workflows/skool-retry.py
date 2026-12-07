#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# ///
"""skool-retry.py — pick a stopped Skool run up where it stopped (her 2026-10-26: «no idea why or what to do»).

  uv run workflows/skool-retry.py <job>             run it again from its stamps (finished stages are not redone), detached
  uv run workflows/skool-retry.py <job> --dialog    the window shown when a run stopped: what happened, what is safe, [Try again] [Close]
  uv run workflows/skool-retry.py <job> --copy      put the details for Claude on the clipboard
  uv run workflows/skool-retry.py --latest [...]    the job of the newest stopped run

Reads projects/<job>/review/FAILURE.json (written by skool-fast.py when it stops). The menu-bar item and the dialog both call this, so there is ONE way back.
It never touches a cut, a gate or a judge: a retry is the same run resumed, the stamps decide what is still to do.
"""
import argparse, os, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from skool_common import ROOT, read_failure, strip_resume_args, lock_alive, job_status  # noqa: E402

PATH = os.path.expanduser("~/.local/bin") + ":/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"


def newest_stopped():
    best = None
    for f in (ROOT / "projects").glob("*/review/FAILURE.json"):
        if best is None or f.stat().st_mtime > best[0]:
            best = (f.stat().st_mtime, f.parent.parent.name)
    return best[1] if best else None


def notify(text, title="Edit for Skool"):
    text = text.replace('"', "'").replace("\\", "/")
    try:
        subprocess.run(["osascript", "-e", f'display notification "{text}" with title "{title}"'], capture_output=True, timeout=10)
    except Exception:
        pass


def changed_since_splice(J):
    """True when transcript/cuts.json is not the cut the last splice made (transcript/cuts.splice.sha1, written by splice.sh at every splice): a repair changed
    the data after the run stopped, so resuming from the stamps would replay the OLD splice, read-back and voice (camera-moves 2026-10-27: the edges of 29
    segments were reset after the fix, the retry printed «splice: resumed from stamp» and would have shipped the same held audio)"""
    import hashlib
    cuts, sha = Path(J) / "transcript/cuts.json", Path(J) / "transcript/cuts.splice.sha1"
    try:
        return hashlib.sha1(cuts.read_bytes()).hexdigest() != sha.read_text().split()[0]
    except (OSError, IndexError):
        return False


def retry(job, rec):
    pid = lock_alive(job)
    if pid:
        notify(f"{job} is already being built (pid {pid}): nothing started twice")
        print(f"already running (pid {pid})"); return 0
    argv = strip_resume_args(rec.get("argv") or [job])
    if job not in argv and not any(a == "--raw" for a in argv):
        argv = [job] + argv
    env = dict(os.environ, PATH=PATH + ":" + os.environ.get("PATH", ""))
    env.pop("SKOOL_ATTEMPT", None)                                 # a retry she asks for gets its own automatic tries again
    env.pop("SKOOL_HEALED", None); env["SKOOL_HEAL_RESET"] = "1"   # E98: and its own repair attempts (skool_heal.MAX_HEALS)
    cmd = ["uv", "run", str(ROOT / "workflows/skool-fast.py"), *argv, "--detach"]
    r = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip().splitlines()
    print(out[-1] if out else "")
    if r.returncode:
        notify("could not start the retry: see /tmp/edit-for-skool.log")
        open("/tmp/edit-for-skool.log", "a").write(r.stdout + r.stderr)
        return 1
    os.environ["SKOOL_JOB"] = job
    job_status(f"RETRY: started again from where it stopped ({rec.get('stage_plain', 'the stopped stage')}); finished steps are kept")
    return 0


def dialog(job, rec):
    what = rec.get("what") or "The run stopped."
    todo = rec.get("todo") or "Click Try again."
    stage = rec.get("stage_plain") or "a stage"
    msg = (f"Stopped while: {stage}\\n\\n{what}\\n\\n{todo}\\n\\n"
           f"Your recording and every finished step are safe. Try again carries on from where it stopped.").replace('"', "'")
    script = (f'display dialog "{msg}" with title "Edit for Skool stopped" buttons {{"Close", "Try again"}} '
              f'default button "Try again" with icon caution giving up after 3600')
    try:
        out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=3700).stdout
    except Exception:
        return 0
    if "Try again" in out:
        return retry(job, rec)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job", nargs="?")
    ap.add_argument("--latest", action="store_true")
    ap.add_argument("--dialog", action="store_true")
    a = ap.parse_args()
    job = a.job or (newest_stopped() if a.latest or not a.job else None)
    if not job:
        print("no stopped run found"); return 1
    rec = read_failure(job)
    if not rec:
        print(f"{job}: no FAILURE.json: nothing recorded as stopped; running it again from its stamps anyway")
        rec = {"argv": [job]}
    if a.dialog:
        return dialog(job, rec)
    return retry(job, rec)


if __name__ == "__main__":
    sys.exit(main())
