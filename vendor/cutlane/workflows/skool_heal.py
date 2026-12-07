#!/usr/bin/env python3
"""skool_heal.py: a stop is repaired by the lane itself, never by her pasting a sentence into Claude Code (her 2026-10-26, creating-ai-avatars-images: «this UX
must not exist, take all the manual work away from me, 0 friction»).

Three layers, in this order (the SOP is .claude/skills/edit-skool-video/STOPS.md):
 1. A gate does not cry wolf. Timing heuristics are cleared by the later, better-informed check (`adjudicate_cut_edges`: the two cut judges' final verdict),
    and segment-hear itself tells «announce, then dictate» from a retake (hear_lib.repeat_overlap). These need no Claude call.
 2. What is still blocked goes to a REPAIR AGENT: a headless `claude -p` that reads STOPS.md and the evidence (the raw, listened to with cut-audit --say),
    repairs the DATA (words.json by re-alignment, cuts.json, an acknowledgement with what it heard) and writes review/heal-result.json. The lane then re-checks
    with the same gate and resumes by itself. Engine files may be edited too, but never a gate's own code (PROTECTED), only with the skool tests green, and
    every edit is kept as a git commit; a protected / failing edit is put back byte for byte.
 3. Only when two repairs failed does it stop, and the stop says so in plain words and queues the case in handoffs/engine-queue/ (the next Claude Code session
    reads it at start by itself: nothing to paste).

    uv run workflows/skool_heal.py <job> --stage "<plain stage>" --blocker "<text>" [--blocker ...]     # run the repair agent by hand
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from skool_common import ROOT, claude_accounts, _claude_env, LIMIT_RE, AUTH_RE, session_kept, norm_word  # noqa: E402

MAX_HEALS = 2                    # repair attempts per job and stage before it stops («Try again» in the menu resets the count)
BUDGET_USD = 4.0                 # per repair attempt (`--max-budget-usd`)
TIMEOUT_S = 30 * 60
RESUME_STAGES = ("cut", "splice", "readback", "rehear", "voice", "picture", "assemble", "deliver")
TIMING_FLAGS = ("the sentence is cut in half", "ends mid-sentence")       # skool-edges' timing guesses; the two judges hear what the viewer hears
# a gate is never edited by the agent: loosening it is how a bad cut would reach her (BAD CUTS = CRITICAL, her rule 2026-10-24)
PROTECTED = ("workflows/segment-hear.py", "workflows/two-transcripts.py", "workflows/hear_lib.py", "workflows/cut-audit.py", "workflows/skool-joints.py",
             "workflows/skool-edges.py", "workflows/skool-takes.py", "workflows/skool_heal.py", "workflows/test_skool_heal.py")
ENGINE_DIRS = ("workflows", ".claude/skills/edit-skool-video")
WHISPERX_PY = os.environ.get("VIDEO_EDITOR_WHISPERX_VENV") or str(Path.home() / ".cache/video-editor/whisperx-venv")      # realign-spans.py runs in this venv (E98c: the agent could not use it and re-aligned by hand)
ALLOWED_TOOLS = [f"Bash({WHISPERX_PY}/bin/python:*)", "Read", "Grep", "Glob", "Edit", "Write", "Bash(uv run:*)", "Bash(python3:*)", "Bash(ffmpeg:*)", "Bash(ffprobe:*)", "Bash(git diff:*)", "Bash(git status:*)",
                 "Bash(ls:*)", "Bash(cat:*)", "Bash(head:*)", "Bash(tail:*)", "Bash(grep:*)", "Bash(wc:*)"]


# ------------------------------------------------------------------ layer 1: evidence clears a timing guess

def judged_whole(J):
    """True when the FINAL two-judge pass (review/joints.json) read every join and none was bad, and no later edit changed the cut"""
    J = Path(J)
    try:
        r = json.loads((J / "review/joints.json").read_text())
    except Exception:
        return False
    if r.get("unresolved") or not r.get("rounds") or r["rounds"][-1].get("bad"):
        return False
    try:
        return (J / "review/joints.json").stat().st_mtime >= (J / "transcript/cuts.json").stat().st_mtime - 5
    except Exception:
        return False


def adjudicate_cut_edges(J, rep):
    """skool-edges flags «the sentence is cut in half» / «ends mid-sentence» from word times alone (hard-gated audio smears them: «so» for «maybe», 0.16 s for 0.30 s).
    The two judges (opus + sonnet) read every join as the viewer hears it; when the final pass found none bad, the timing guess is a warning, with the reason kept.
    -> the blockers moved"""
    if not judged_whole(J):
        return []
    moved = []
    for b in list(rep["blockers"]):
        if b.startswith("cut edge: ") and any(k in b for k in TIMING_FLAGS):
            rep["blockers"].remove(b)
            rep["warnings"].append(b + " [cleared: both cut judges read the final cut's joins as natural speech, E98]")
            moved.append(b)
    return moved


_VAD_DROP = re.compile(r"DROPPED: S(\d+) (.+?) ([\d.]+)-([\d.]+)s «(.*?)»")


def adjudicate_vad_drops(J, blockers):
    """E98d (clone-yourself, 2026-10-26): the cut stage records «a kept line beside a VAD-dropped window … DROPPED» and that stamped result is carried into every later report,
    even after the repair put the line back. The FINAL truth is the delivered file: when the final cut still covers the line's raw span AND the finished file's own
    transcript (review/final-listen.json) holds the line, the blocker is stale. -> (still blockers, cleared ones)"""
    J = Path(J)
    try:
        segs = json.loads((J / "transcript/cuts.json").read_text())["segments"]
        heard = [re.sub(r"[^\w']", "", x["w"].lower()) for x in json.loads((J / "review/final-listen.json").read_text())["clips"][0]["words"]]
    except Exception:
        return list(blockers), []
    from difflib import SequenceMatcher
    keep, cleared = [], []
    for b in blockers:
        m = _VAD_DROP.search(b)
        if not m:
            keep.append(b); continue
        clip, t0, t1, text = m.group(2), float(m.group(3)), float(m.group(4)), m.group(5)
        span = sum(max(0.0, min(t1, float(g["end"])) - max(t0, float(g["start"]))) for g in segs if g.get("clip") == clip)
        words = [w for w in (re.sub(r"[^\w']", "", x.lower()) for x in text.split()) if w]
        found = 0
        if words:                                           # the line's words in order inside the finished file's words around its best anchor (an ASR spelling slip «gonna to» is not a missing line)
            anchor = SequenceMatcher(None, words, heard, autojunk=False).find_longest_match(0, len(words), 0, len(heard))
            lo = max(0, anchor.b - anchor.a - 3)
            window = heard[lo:lo + len(words) + 6]
            found = sum(m.size for m in SequenceMatcher(None, words, window, autojunk=False).get_matching_blocks())
        (cleared if span >= 0.8 * (t1 - t0) and found >= 0.8 * len(words) else keep).append(b)
    return keep, cleared


# ------------------------------------------------------------------ layer 2: the repair agent

def _log_path(J):
    return Path(J) / "review/heal-log.json"


def read_log(J):
    try:
        return json.loads(_log_path(J).read_text())
    except Exception:
        return []


def attempts(J, stage):
    return sum(1 for r in read_log(J) if r.get("stage") == stage)


def _snapshot():
    """bytes of every engine file now, so an edit the agent makes can be judged and, if it must go, put back exactly (the tree also holds other sessions' unsaved work)"""
    snap = {}
    for d in ENGINE_DIRS:
        for p in (ROOT / d).rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix in (".py", ".md", ".json", ".sh") and p.stat().st_size < 3_000_000:
                snap[str(p.relative_to(ROOT))] = p.read_bytes()
    return snap


def _restore(snap, rel):
    p = ROOT / rel
    if rel in snap:
        p.write_bytes(snap[rel])
    else:
        p.unlink(missing_ok=True)


def guard_engine_edits(before, touched, log):
    """-> (kept files, reverted files). Only a file the AGENT itself edited (its own Edit / Write tool calls: `touched`) is judged: a protected one goes back byte for byte, and
    every edit goes back while a skool test fails; the rest is committed. A file that changed while the agent ran but that it never touched is somebody else's work
    (another session, her): it is left alone and only named (2026-10-26: the first version put back a developer's concurrent edits)."""
    after = _snapshot()
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    mine = [k for k in changed if k in touched]
    for k in changed:
        if k not in touched:
            log(f"heal: {k} changed while the agent ran but not by it: left alone")
    if not mine:
        return [], []
    reverted = [k for k in mine if k in PROTECTED]
    for k in reverted:
        _restore(before, k); log(f"heal: the agent's edit to the protected gate file {k} put back")
    keep = [k for k in mine if k not in reverted]
    if keep:
        bad = []
        for t in sorted((ROOT / "workflows").glob("test_skool_*.py")):
            r = subprocess.run(["uv", "run", "--with", "numpy", "--with", "pillow", str(t)], capture_output=True, text=True, cwd=str(ROOT), env=dict(os.environ), timeout=600)
            if r.returncode:
                bad.append(t.name)
        if bad:
            for k in keep:
                _restore(before, k)
            log(f"heal: the agent's engine edits put back, tests failing: {', '.join(bad)}")
            return [], reverted + keep
        try:                                                           # kept as a commit of EXACTLY these files (never sweeps another session's staged work)
            subprocess.run(["git", "add", "--"] + keep, cwd=str(ROOT), capture_output=True, timeout=60)
            subprocess.run(["git", "commit", "-q", "-m", "auto-heal: " + ", ".join(keep)[:140] + "\n\nCo-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>", "--"] + keep,
                           cwd=str(ROOT), capture_output=True, timeout=60)
        except Exception:
            pass
    return keep, reverted


def _key(s):
    return (s.get("clip"), round(float(s["start"]), 3), round(float(s["end"]), 3))


def settle_keeps(J, before, log, blockers=(), words=None):
    """after the agent, in code, whatever it wrote: a keep it added is its own (keep_by «heal»), and a segment a person kept comes back exactly as it was, in its place («here the response» went from
    a hand-kept line, Grok Bot 2026-10-31). The one exception: a blocker that names the segment's own raw span. That is a gate's proof about that very segment (S68 held an abandoned take), and the
    agent's repair of it stands; a warning never reaches here. Its list neighbour may stand too (S67 was the other half of that repair: put back, the line played twice), only when the edge facing the
    named segment moved, within 5 s of it in the raw, and every word cut off is one the blocker says it heard (words = the clip's words BEFORE the agent: its re-align empties the span it repaired).
    -> the segments put back"""
    cj = Path(J) / "transcript/cuts.json"
    try:
        cd = json.loads(cj.read_text()); segs = cd["segments"]
    except Exception:
        return []
    was = json.dumps(segs, sort_keys=True)
    old = {_key(s) for s in before if s.get("keep")}
    for s in segs:
        if s.get("keep") and not s.get("keep_by") and _key(s) not in old:
            s["keep_by"] = "heal"
    proofs = [(float(a), float(b), str(t)) for t in blockers for a, b in re.findall(r"\braw (\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)", str(t))]
    named = {n_: t for n_, b in enumerate(before) if session_kept(b)                                  # the exact span: a blocker's text has no clip, and an overlap names nothing
             for x, y, t in proofs if abs(float(b["start"]) - x) <= 0.011 and abs(float(b["end"]) - y) <= 0.011}

    def beside_repair(n_, b):
        """the current pieces of b, when the agent's change to it is the other half of the repair of a named neighbour; else None"""
        for k, side in ((n_ + 1, "end"), (n_ - 1, "start")):
            if k not in named or before[k].get("clip") != b.get("clip"):
                continue
            nb = before[k]
            if abs(float(nb["start"] if side == "end" else nb["end"]) - float(b[side])) > 5:
                continue
            now = [s for s in segs if s.get("clip") == b.get("clip") and float(s["end"]) > float(b["start"]) and float(s["start"]) < float(b["end"])]
            if len(now) != 1 or (side == "end" and (abs(float(now[0]["start"]) - float(b["start"])) > 0.01 or float(now[0]["end"]) > float(b["end"]))) \
                    or (side == "start" and (abs(float(now[0]["end"]) - float(b["end"])) > 0.01 or float(now[0]["start"]) < float(b["start"]))):
                continue
            lo, hi = (float(now[0]["end"]), float(b["end"])) if side == "end" else (float(b["start"]), float(now[0]["start"]))
            quoted = {norm_word(w) for q in re.findall(r"heard[^«]{0,20}«([^»]*)»", named[k]) for w in q.split()}     # only what was HEARD: «its last words «and iphone» are not heard» is the opposite of a proof
            gone = [norm_word(w.get("w", "")) for w in (words or {}).get(b.get("clip"), [])
                    if w.get("start") is not None and w.get("end") is not None and float(w["end"]) > lo and float(w["start"]) < hi]      # a word the trim slices is cut too
            if gone and all(w in quoted for w in gone if w):                # nothing known in the cut span is no proof: it may be speech the aligner dropped
                return now
        return None
    back = []
    for n_, b in enumerate(before):
        if not session_kept(b):
            continue
        same = next((s for s in segs if _key(s) == _key(b)), None)
        if same is not None:
            if not session_kept(same):                 # same times, the mark gone
                same["keep"] = True; same.pop("keep_by", None)
            continue
        if n_ in named:
            log(f"heal: a blocker names the hand-kept segment {b.get('clip')} {b['start']}-{b['end']} s: the repair of it stands")
            continue
        now = beside_repair(n_, b)
        if now:
            for s in now:                              # still hers: only trimmed
                s["keep"] = True; s.pop("keep_by", None)
            log(f"heal: the hand-kept segment {b.get('clip')} {b['start']}-{b['end']} s lost only words the blocker quotes, beside the segment it names: the trim stands")
            continue
        out, at = [], None
        for s in segs:
            if s.get("clip") != b.get("clip") or float(s["end"]) <= float(b["start"]) or float(s["start"]) >= float(b["end"]):
                out.append(s); continue
            if float(b["start"]) - float(s["start"]) >= 0.15:
                out.append(dict(s, end=b["start"]))
            at = len(out) if at is None else at
            if float(s["end"]) - float(b["end"]) >= 0.15:
                out.append(dict(s, start=b["end"]))
        if at is None:                                 # nothing there now: back beside the neighbour it had, never by sorting (a job's clips can interleave: 3-body, 4-broll, 3-body)
            pv = next((_key(q) for q in reversed(before[:n_]) if _key(q) in {_key(s) for s in out}), None)
            at = next((k + 1 for k, s in enumerate(out) if _key(s) == pv), 0)
        out.insert(at, b)
        segs = out; back.append(b)
        log(f"heal: the agent changed a hand-kept segment ({b.get('clip')} {b['start']}-{b['end']} s): put back")
    if json.dumps(segs, sort_keys=True) != was:        # a repair that changed nothing leaves the file's bytes alone: the lane reads any new bytes as a new cut (C5)
        cd["segments"] = segs
        cj.write_text(json.dumps(cd, indent=1))
    return back


def build_prompt(J, stage, blockers, argv_hint=""):
    rec = {}
    try:
        rec = json.loads((Path(J) / "review/FAILURE.json").read_text())
    except Exception:
        pass
    tail = ""
    try:
        tail = "".join((Path(J) / "run.log").read_text().splitlines(True)[-40:])
    except Exception:
        pass
    result = Path(J) / "review/heal-result.json"
    return f"""You are the repair agent of Gabriela's Skool video lane. The run of job `{Path(J).name}` stopped while «{stage}». Nobody will answer questions: decide with
evidence, repair, and finish. FIRST read {ROOT}/.claude/skills/edit-skool-video/STOPS.md and follow the procedure for this kind of stop. Work in {ROOT} (absolute paths).

BLOCKERS the lane could not clear by itself:
{chr(10).join('- ' + b for b in blockers)}

Last lines of {J}/run.log:
{tail}

Rules (STOPS.md has the full text): LISTEN before you decide (`uv run {ROOT}/workflows/cut-audit.py {J} --say <t0> <t1>` hears the raw); a take she restarted is never acknowledged, the
LAST take stays; repair the data at its source (words.json by `scripts/realign-spans.py`, transcript/cuts.json with "keep": true (no "hand": true unless the lane restored what you dropped: it also switches pacing off), review/segment-hear-ack.json with what you HEARD);
never remove words to clear a warning: only a blocker is repaired; a segment with "keep": true and no "keep_by": "heal" is a person's decision: leave it as it is and repair the other side of the join, unless a blocker names its raw span (the lane puts any other change back in code);
never loosen or edit a gate (segment-hear, two-transcripts, hear_lib, cut-audit, skool-joints, skool-edges, skool-takes); an engine bug elsewhere may be fixed in workflows/ only with
a test in workflows/test_skool_*.py; never publish, never delete her raw. Prove the repair by re-running the failing gate (cached hearing, seconds) before you finish.

Finish by writing {result} as ONE JSON object:
{{"fixed": true|false, "resume_from": "<one of {', '.join(RESUME_STAGES)}, or null when only an acknowledgement was written>", "summary": "<2-3 plain sentences: what was wrong, what you heard, what you changed>", "engine_note": "<only when the cause is a bug the data cannot fix: what a developer must change>"}}
`resume_from` is the EARLIEST stage whose output your change affects (cuts.json or words.json changed: "splice"; only an ack or a gate verdict: "rehear")."""


def agent_dirs(J):
    """the folders the repair agent may write in: the repo, plus the job's REAL folder when it lies outside it. _fp-cutfix-v2 (2026-11-18): the run came from a
    copy whose projects/ is a symlink into this repo; the agent was handed the symlink path, the CLI resolved it outside every --add-dir and refused each write,
    so a repair it had found and heard was never applied (E114)"""
    root, jr = Path(ROOT).resolve(), Path(J).resolve()
    return [str(ROOT)] + ([] if jr == root or root in jr.parents else [str(jr)])


def run_agent(prompt, log, budget=BUDGET_USD, timeout=TIMEOUT_S, dirs=None):
    """one headless `claude -p` with a bounded tool list, on whichever signed-in login answers (stream-json: every Edit / Write it makes is recorded).
    dirs = the folders it may write in (agent_dirs(J); the repo alone when not given).
    -> (ok, cost, text, touched): touched = repo-relative paths of the files its own Edit / Write calls named"""
    last = ""
    deny = [f"{t}(/{ROOT / rel})" for rel in PROTECTED for t in ("Edit", "Write")] + [f"{t}(/{ROOT / '.env'})" for t in ("Edit", "Write")]   # «//abs»: a deny rule the CLI enforces
    add = [x for d in (dirs or [str(ROOT)]) for x in ("--add-dir", str(d))]
    for cfg in claude_accounts():
        cmd = ["claude", "-p", prompt, "--model", "opus", "--output-format", "stream-json", "--verbose", "--permission-mode", "acceptEdits", "--allowedTools", *ALLOWED_TOOLS,
               "--disallowedTools", *deny, *add, "--strict-mcp-config", "--disable-slash-commands", "--setting-sources", "", "--max-budget-usd", str(budget)]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=tempfile.gettempdir(), env=_claude_env(cfg), timeout=timeout)
        except subprocess.TimeoutExpired:
            return False, 0.0, f"the repair agent ran over {timeout // 60} min and was stopped", set()
        touched, final = set(), None
        for line in r.stdout.splitlines():
            try:
                j = json.loads(line)
            except Exception:
                continue
            if j.get("type") == "assistant":
                for c in (j.get("message") or {}).get("content") or []:
                    if c.get("type") == "tool_use" and c.get("name") in ("Edit", "Write", "NotebookEdit"):
                        fp = str((c.get("input") or {}).get("file_path") or "")
                        try:
                            touched.add(str(Path(fp).resolve().relative_to(ROOT)))
                        except Exception:
                            pass
            elif j.get("type") == "result":
                final = j
        if final is None:
            last = (r.stdout or r.stderr)[-300:]
            continue
        txt = final.get("result") or ""
        if LIMIT_RE.search(txt[:300]) or AUTH_RE.search(txt[:300]) or final.get("is_error"):
            last = txt[:300]; continue
        return True, float(final.get("total_cost_usd") or 0), txt, touched
    return False, 0.0, "no signed-in Claude login could run the repair agent: " + last.strip(), set()


def heal(J, stage, blockers, log, status=None, reset=False):
    """repair what a gate stopped on. -> {"ok": bool, "resume_from": stage|None, "summary": str, "cost": float, "queued": bool, "why": str}
    ok means «the agent says it fixed it»: the CALLER re-runs the gate that stopped and decides; nothing here marks anything as passed."""
    J = Path(J).resolve()                                  # the agent is told the job's REAL folder, never a symlink path its CLI would refuse (E114)
    if reset or os.environ.get("SKOOL_HEAL_RESET"):
        _log_path(J).unlink(missing_ok=True)
        os.environ.pop("SKOOL_HEAL_RESET", None)                      # «Try again» resets the count ONCE: the re-exec'd lane inherits the environment and must not reset it again
    n = attempts(J, stage)
    if n >= MAX_HEALS:
        queue_engine_note(J, stage, blockers, f"{n} repairs of «{stage}» were already tried: review/heal-log.json")
        return {"ok": False, "why": f"{n} repairs of «{stage}» already tried", "queued": True, "resume_from": None, "summary": "", "cost": 0.0}
    if status:
        status(f"RETRYING: the quality check found a problem at «{stage}»; the editor is repairing the cut by itself (attempt {n + 1}/{MAX_HEALS}). Nothing for you to do.")
    result = J / "review/heal-result.json"
    result.unlink(missing_ok=True)
    before = _snapshot()
    try:                                                   # its re-align rewrites the very span a keep is judged on
        words_before = {c["clip"]: c["words"] for c in json.loads((J / "transcript/words.json").read_text())["clips"]}
    except Exception:
        words_before = None
    try:
        cuts_before = json.loads((J / "transcript/cuts.json").read_text())["segments"]
    except Exception:
        cuts_before = []
    t0 = time.time()
    log(f"heal: repair agent started for «{stage}» (attempt {n + 1}/{MAX_HEALS}): {blockers[0][:120]}")
    ok, cost, txt, touched = run_agent(build_prompt(J, stage, blockers), log, dirs=agent_dirs(J))
    kept, reverted = guard_engine_edits(before, touched, log)
    settle_keeps(J, cuts_before, log, blockers, words_before)
    res = {}
    try:
        res = json.loads(result.read_text())
    except Exception:
        pass
    entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "stage": stage, "blockers": blockers[:6], "agent_ok": ok, "cost": round(cost, 2), "seconds": round(time.time() - t0),
             "result": res, "engine_kept": kept, "engine_reverted": reverted, "tail": (txt or "")[-400:]}
    _log_path(J).write_text(json.dumps(read_log(J) + [entry], indent=1, ensure_ascii=False))
    fixed = bool(ok and res.get("fixed"))
    rf = res.get("resume_from") if res.get("resume_from") in RESUME_STAGES else None
    log(f"heal: agent {'says fixed' if fixed else 'did not fix it'} in {time.time() - t0:.0f} s, ${cost:.2f}: {str(res.get('summary') or txt)[:200]}; resume from {rf or 'the gate'}")
    if not fixed:
        queue_engine_note(J, stage, blockers, res.get("engine_note") or res.get("summary") or txt)
    return {"ok": fixed, "resume_from": rf, "summary": res.get("summary", ""), "cost": cost, "queued": not fixed, "why": "" if fixed else (res.get("summary") or txt or "")[:300]}


# ------------------------------------------------------------------ layer 3: the case is queued where the next session reads it

def queue_engine_note(J, stage, blockers, note):
    d = ROOT / "handoffs/engine-queue"
    try:
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{Path(J).name}-{time.strftime('%Y%m%d-%H%M%S')}.md"
        p.write_text("\n".join([f"# Engine case: {Path(J).name} stopped at «{stage}»", "",
                                "The repair agent could not fix this from the data. Read `.claude/skills/edit-skool-video/STOPS.md`, fix the cause AT ITS SOURCE (engine code + a test),",
                                f"then resume: `uv run workflows/skool-retry.py {Path(J).name}`. Delete this file when done and add the lesson to LESSONS.md.", "",
                                "## Blockers"] + [f"- {b}" for b in blockers] + ["", "## What the agent found", str(note)[:3000], "",
                                f"Full record: projects/{Path(J).name}/review/heal-log.json, run.log, review/FAILURE.json"]) + "\n")
        return p
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--stage", default="re-hearing every kept segment")
    ap.add_argument("--blocker", action="append", default=[])
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()
    J = Path(a.job) if Path(a.job).exists() else ROOT / "projects" / a.job
    print(json.dumps(heal(J, a.stage, a.blocker or ["(none given: read review/FAILURE.json)"], print, reset=a.reset), indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
