"""skool_common.py — shared helpers of the edit-skool-video pipeline (skool-cut.py, skool-spec.py, skool-finish.py, skool-edit.py).

Keep this file dependency-light (stdlib only): the scripts import it with `sys.path.insert(0, <workflows>)`.
"""
import json, os, re, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FPS = 25
VAULT = (Path(__file__).resolve().parents[3] / "assets/sfx-approved")
FONTS = ROOT / "assets/fonts"
LOGOS = ROOT / "assets/logos"
# Skool music bed, LU under her voice. ONE place (her notes 2026-10-16: 2 % lower -> 21.87; 2026-10-17: 1 % louder -> 21.78,
# 1 % amplitude = 0.086 dB). skool-fast.py and skool-finish.py both read it; never hard-code the number again.
BED_UNDER_LU = "21.78"
SKOOL_MUSIC = False          # her rule 2026-10-23: «remove music, they might listen sped up» (Loom recommends 1.2×): no bed under a Skool lesson; --bed brings it back for one video


def _tree(pid):
    """pid + every descendant, with its ps state letter"""
    rows = subprocess.run(["ps", "-axo", "pid=,ppid=,stat="], capture_output=True, text=True).stdout.split("\n")
    kids, state = {}, {}
    for l in rows:
        p = l.split(None, 2)
        if len(p) == 3 and p[0].isdigit() and p[1].isdigit():
            kids.setdefault(int(p[1]), []).append(int(p[0])); state[int(p[0])] = p[2]
    out, todo = [], [pid]
    while todo:
        x = todo.pop(); out.append((x, state.get(x, "?"))); todo += kids.get(x, [])
    return out


def run(*a, check=True, cwd=None, env=None, watch=5):
    """run a command, return stdout+stderr; on failure raise SystemExit with the tail of stderr (never a silent pass).

    WATCHDOG (2026-10-15: a WhisperX child sat in state `T` = stopped, 0 % CPU, for 27 min and nothing noticed; a SIGCONT fixed it
    at once): the child runs in its OWN session (a stop sent to the launcher's process group cannot reach it), every `watch` s any
    stopped process in its tree gets SIGCONT and a line on stderr, and a long command prints a heartbeat each minute so a stall shows."""
    import signal
    t0, beat = time.time(), 60
    p = subprocess.Popen([str(x) for x in a], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         stdin=subprocess.DEVNULL, cwd=cwd, env=env, start_new_session=True)
    while True:
        try:
            so, se = p.communicate(timeout=watch)
            break
        except subprocess.TimeoutExpired:
            for pid, st in _tree(p.pid):
                if st.startswith("T"):
                    try:
                        os.kill(pid, signal.SIGCONT)
                        print(f"  [watchdog] {Path(str(a[0])).name}: pid {pid} was STOPPED, sent SIGCONT", file=sys.stderr, flush=True)
                    except OSError:
                        pass
            if time.time() - t0 >= beat:
                print(f"  … {Path(str(a[0])).name} still running ({(time.time() - t0) / 60:.1f} min)", file=sys.stderr, flush=True)
                beat += 60
    if p.returncode and check:
        raise SystemExit(f"✗ {Path(str(a[0])).name} failed (exit {p.returncode})\n{(se or so)[-1800:]}")
    return so + se


def probe(path, entries, stream="v:0"):
    out = run("ffprobe", "-v", "error", "-select_streams", stream, "-show_entries", f"stream={entries}", "-of", "json", path)
    return json.loads(out)["streams"][0]


def duration(path):
    return float(run("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path).strip())


def usable_end(path, fps=25):
    """the last second of a raw that BOTH its streams can serve, floored to the frame grid. A cut that ends later than this cannot be rendered to its planned
    length (2026-10-26, influencer-studio: the last segment was given 0.5 s of tail past a 589.40 s file, the picture came out 6 frames short, the run stopped)"""
    ends = []
    for st in ("v:0", "a:0"):
        try:
            d = float(probe(path, "duration", st).get("duration"))
            if d > 0:
                ends.append(d)
        except Exception:
            pass
    end = min(ends) if ends else duration(path)
    return int(end * fps + 1e-6) / fps


def job_dir(name_or_path):
    p = Path(name_or_path)
    if not p.exists():
        p = ROOT / "projects" / name_or_path
    if not p.exists():
        raise SystemExit(f"no such job folder: {name_or_path}")
    return p.resolve()


# ------------------------------------------------------------------ the ONE headless Claude call (a stripped session: no MCP, no skills, no tools)
class ClaudeError(RuntimeError):
    pass


LIMIT_RE = re.compile(r"hit your (weekly |daily |session |usage )?limit|usage limit|limit · resets|limit reached|out of (extra )?usage|credit balance is too low", re.I)


AUTH_RE = re.compile(r"not logged in|please run /login|invalid api key|oauth token (has )?expired|authentication_error|failed to authenticate", re.I)   # «Failed to authenticate: this login reached its time limit» (2026-11-13: a signed-out default login stopped every judge instead of handing over)
ACCOUNT_DIRS = ".claude-account-*"                              # her other subscriptions, one signed-in config folder each (workflows/claude-accounts.py)
LAST_ACCOUNT = Path.home() / ".cache/video-editor/claude-account"


class _AccountDown(Exception):
    """this login cannot answer now (usage limit, signed out): the next one is tried"""


def claude_accounts():
    """the terminal logins the lane may use, in the order to try them (her ask 2026-10-17: «the skill must work the same way for me in both
    Claude Code subscriptions, just right click»): the default login (~/.claude) and every ~/.claude-account-<name> folder she signed in
    once with `uv run workflows/claude-accounts.py add <name>`; the one that answered last goes first."""
    dirs = [None] + sorted(str(p) for p in Path.home().glob(ACCOUNT_DIRS) if p.is_dir())
    try:
        last = LAST_ACCOUNT.read_text().strip()
    except Exception:
        last = ""
    # her rule 2026-10-30, «only 1 Claude account on 1 Mac at a time»: the account she works in goes first (the caller's
    # CLAUDE_CONFIG_DIR, else the one live interactive account); the last-answered login only breaks a tie; the others are tried
    # only when that one is at its limit or signed out.
    active = active_account()
    def rank(d):
        k = d or "default"
        return (0 if active and k == active else 1, 0 if k == last else 1)
    return sorted(dirs, key=rank)


def active_account():
    """the config folder of the account she is working in now: the caller's CLAUDE_CONFIG_DIR, else the only account with a live
    interactive (non `-p`) claude process; "" when unknown or when two are live (workflows/one-account-check.sh says so)."""
    org = os.environ.get("CLAUDE_CODE_ORGANIZATION_UUID", "")          # a Desktop-app session: its subscription is the one she works in, whatever
    if org:                                                            # CLAUDE_CONFIG_DIR the app hands it (2026-11-05: account-max folder, Ultra org)
        for cfg in [None] + sorted(str(p) for p in Path.home().glob(ACCOUNT_DIRS) if p.is_dir()):
            try:
                acct = json.loads((Path(cfg) / ".claude.json" if cfg else Path.home() / ".claude.json").read_text()).get("oauthAccount") or {}
            except Exception:
                continue
            if acct.get("organizationUuid") == org:
                return cfg or "default"
    env = os.environ.get("CLAUDE_CONFIG_DIR", "").rstrip("/")
    if env:
        return "default" if env == str(Path.home() / ".claude") else env
    try:
        pids = subprocess.run(["pgrep", "-f", "claude"], capture_output=True, text=True, timeout=5).stdout.split()
    except Exception:
        return ""
    seen = set()
    for pid in pids:
        try:
            bare = subprocess.run(["ps", "-ww", "-o", "command=", "-p", pid], capture_output=True, text=True, timeout=5).stdout
            cmd = subprocess.run(["ps", "eww", "-o", "command=", "-p", pid], capture_output=True, text=True, timeout=5).stdout
        except Exception:
            continue
        if not re.match(r"^(.*?/MacOS/claude|\S*/claude|claude)(\s|$)", bare) or re.search(r"\s-p(\s|$)", bare):
            continue
        m = re.search(r"CLAUDE_CONFIG_DIR=(\S+)", cmd)
        cfg = (m.group(1).rstrip("/") if m else "") or "default"
        seen.add("default" if cfg == str(Path.home() / ".claude") else cfg)
    return seen.pop() if len(seen) == 1 else ""


def _claude_env(cfg):
    env = dict(os.environ)
    env.pop("CLAUDE_CONFIG_DIR", None)
    if cfg:
        env["CLAUDE_CONFIG_DIR"] = cfg
    return env


LIMIT_WAIT_H = float(os.environ.get("SKOOL_LIMIT_WAIT_H", "6"))     # a session limit resets within 5 h: the run waits for it; a weekly one further away stops, named
_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def limit_reset_epoch(txt, now=None):
    """when a limit message says it resets, as a local epoch, or None. Reads «resets 10pm», «resets 10:00 PM (Europe/Bucharest)»,
    «resets Wed 10:00 PM», «resets Oct 28, 10pm», «resets in 1 hr 13 min», «will reset at 22:00»."""
    import datetime as _dt
    now = now or time.time()
    m = re.search(r"reset\w*\s+in\s+(?:(\d+)\s*h\w*)?\s*(?:(\d+)\s*m\w*)?", txt, re.I)
    if m and (m.group(1) or m.group(2)):
        return now + int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60
    m = re.search(r"reset\w*\s+(?:at\s+|on\s+)?(?:([a-z]{3})[a-z]*\.?\s+(?:(\d{1,2}),?\s+(?:at\s+)?)?)?(\d{1,2})(?::(\d\d))?\s*([ap]\.?m\.?)?", txt, re.I)
    if not m:
        return None
    word, day, hh, mm, ap = m.group(1), m.group(2), int(m.group(3)), int(m.group(4) or 0), (m.group(5) or "").lower().replace(".", "")
    if ap == "pm" and hh < 12:
        hh += 12
    if ap == "am" and hh == 12:
        hh = 0
    if hh > 23 or mm > 59:
        return None
    base = _dt.datetime.fromtimestamp(now)
    t = base.replace(hour=hh, minute=mm, second=0, microsecond=0)
    w = (word or "").lower()
    if w in _MONTHS and day:
        t = t.replace(month=_MONTHS.index(w) + 1, day=int(day))
        if t.timestamp() <= now:
            t = t.replace(year=t.year + 1)
    elif w in _DAYS:
        t += _dt.timedelta(days=(_DAYS.index(w) - t.weekday()) % 7)
        if t.timestamp() <= now:
            t += _dt.timedelta(days=7)
    elif t.timestamp() <= now:
        t += _dt.timedelta(days=1)
    return t.timestamp()


def job_status(text):
    """one line into the running job's STATUS.txt (the menu bar reads it); the job comes from SKOOL_JOB, set by skool-fast for every child"""
    job = os.environ.get("SKOOL_JOB")
    if not job:
        return
    try:
        line = time.strftime("%H:%M:%S") + "  " + text
        for f in (ROOT / "projects" / job / "STATUS.txt", Path("/tmp/skool-status.txt")):
            old = f.read_text().splitlines() if f.exists() and f.name == "STATUS.txt" else []
            f.write_text("\n".join((old + [line])[-40:]) + "\n")
    except Exception:
        pass


def claude_json(prompt, model="sonnet", budget=1.5, retries=2, log=None):
    """One pass through `claude -p`, stripped to the bare model (no tools, MCP, skills or settings: ~$0.01 of overhead, measured
    2026-10-14). The answer must be ONE JSON object (fenced or bare). Returns (obj, cost_usd). Retries on a malformed answer.
    Either of her subscriptions answers: a login that hit its usage limit or is signed out hands over to the next (claude_accounts).
    EVERY login at its usage limit is a PAUSE, not a stop (her 2026-10-23: an 80-min «Edit for Skool + publish» died mid-run at 99 % of the session): the
    run writes «PAUSED … restarts at HH:MM» for the menu bar, sleeps until the earliest reset it reads from Claude's own message (else 20 min), and asks
    again, the same step, nothing redone. A reset more than LIMIT_WAIT_H away (a weekly limit) stops the run, with the reset time named."""
    t_first, paused = time.time(), False
    while True:
        down = []
        for cfg in claude_accounts():
            try:
                out = _claude_json_on(cfg, prompt, model, budget, retries, log)
            except _AccountDown as e:
                down.append(f"{os.path.basename(cfg) if cfg else 'default login'}: {str(e)[:160]}")
                continue
            try:
                LAST_ACCOUNT.parent.mkdir(parents=True, exist_ok=True); LAST_ACCOUNT.write_text(cfg or "default")
            except Exception:
                pass
            if paused:
                job_status("RESUMED: Claude's limit reset, the edit goes on")
            return out
        if not any(LIMIT_RE.search(d) for d in down):
            raise ClaudeError("no Claude login can answer: " + " | ".join(down))
        resets = [r for r in (limit_reset_epoch(d) for d in down) if r]
        wake = (min(resets) if resets else time.time() + 20 * 60) + 90          # 90 s after the reset: the counter is really fresh
        when = time.strftime("%H:%M", time.localtime(wake))
        if wake - t_first > LIMIT_WAIT_H * 3600:
            raise ClaudeError(f"Claude usage limit reached on every signed-in subscription (resets {time.strftime('%a %H:%M', time.localtime(wake))}): " + " | ".join(down))
        paused = True
        job_status(f"PAUSED: Claude's usage limit is reached; the run waits and restarts by itself at {when}")
        print(f"claude: usage limit on every login ({' | '.join(down)[:200]}): waiting until {when}", file=sys.stderr, flush=True)
        while time.time() < wake:
            time.sleep(min(60, max(1, wake - time.time())))


def _claude_json_on(cfg, prompt, model, budget, retries, log):
    last = ""
    cost = 0.0
    for attempt in range(retries + 1):
        p = prompt if attempt == 0 else prompt + f"\n\n(Your previous answer was not valid JSON: {last[:200]!r}. Answer with ONE JSON object only.)"
        r = subprocess.run(["claude", "-p", p, "--model", model, "--output-format", "json", "--tools", "", "--strict-mcp-config",
                            "--disable-slash-commands", "--setting-sources", "", "--max-budget-usd", str(budget)],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=tempfile.gettempdir(), env=_claude_env(cfg))
        try:
            j = json.loads(r.stdout)
        except Exception:
            last = (r.stdout or r.stderr)[-300:]
            if LIMIT_RE.search(last) or AUTH_RE.search(last):
                raise _AccountDown(last.strip())
            continue
        cost += float(j.get("total_cost_usd") or 0)
        txt = j.get("result") or ""
        if (LIMIT_RE.search(txt[:300]) or AUTH_RE.search(txt[:300])) and extract_json(txt) is None:   # «You've hit your weekly limit · resets …» / «Not logged in» come back as the RESULT: this login cannot answer, the next one is tried
            raise _AccountDown(txt.strip())
        if log:
            Path(log).write_text(f"--- PROMPT ---\n{prompt}\n--- RESULT ---\n{txt}\n")
        obj = extract_json(txt)
        if obj is not None:
            return obj, cost
        last = txt[-300:]
    raise ClaudeError(f"claude -p returned no valid JSON after {retries + 1} tries: {last!r}")


DOWN_FILE = Path.home() / ".cache/video-editor/claude-down.json"    # login -> epoch it said it resets: a login known to be at its limit is tried LAST, not first


def _down_read():
    try:
        d = json.loads(DOWN_FILE.read_text())
        return {k: v for k, v in d.items() if float(v) > time.time()}
    except Exception:
        return {}


def _down_mark(cfg, until):
    try:
        d = _down_read(); d[cfg or "default"] = until
        DOWN_FILE.parent.mkdir(parents=True, exist_ok=True); DOWN_FILE.write_text(json.dumps(d))
    except Exception:
        pass


def _down_clear(cfg):
    try:
        d = _down_read()
        if d.pop(cfg or "default", None) is not None:
            DOWN_FILE.write_text(json.dumps(d))
    except Exception:
        pass


def _run_output(r, kw, pos):
    """what this run printed, wherever the caller sent it: the captured text, or the new tail of the log file it wrote to"""
    parts = []
    for name, val in (("stdout", r.stdout), ("stderr", r.stderr)):
        if isinstance(val, bytes):
            val = val.decode("utf-8", "replace")
        if isinstance(val, str):
            parts.append(val)
        elif name in pos:
            try:
                kw[name].flush()
                with open(kw[name].name, "rb") as f:
                    f.seek(pos[name]); parts.append(f.read().decode("utf-8", "replace"))
            except Exception:
                pass
    return "\n".join(parts)


def _is_down(r, out):
    """True when this login could not answer (usage limit, signed out) rather than the model answering. The limit text comes back as a
    short stdout, an exit 1, or a JSON/stream-json result with is_error; a long real answer that merely mentions «usage limit» is an answer."""
    head = out[:500] + "\n" + out[-800:]
    if not (LIMIT_RE.search(head) or AUTH_RE.search(head)):
        return False
    return r.returncode != 0 or len(out.strip()) < 600 or re.search(r'"is_error"\s*:\s*true', out[-4000:]) is not None


def active_slice(job):
    """the slice workflows/stopwatch.py started for this job ('' when none): every claude -p and every finish stage is tagged with it"""
    try:
        a = json.loads((Path.home() / ".cache/video-editor/active-slice.json").read_text())
        return a.get("slice", "") if a.get("job") == job else ""
    except Exception:
        return ""


def _log_usage(cmd, r, out, t_call, cfg, env, ok=True, cached=False):
    """F1 (handoffs/PLAN-time-fixes-2026-11-09.md): THE ONE owner of the usage line: one line per `claude -p` ATTEMPT on every login, the ones
    that hit a limit included (ok false), in ~/.cache/video-editor/claude-runs.jsonl: ts, t0, s, ok, who, job, run, slice, model, login,
    in, out, usd. who / job / run / slice come from the caller's env (VE_WHO, VE_JOB, VE_RUN, VE_SLICE), else argv[0], the cwd's name and
    the stopwatch's active slice. A reply with no JSON usage (text output, a crash) logs in / out / usd as null (unknown), never as 0.
    A logging failure never stops or changes a run."""
    try:
        s = r.stdout.decode("utf-8", "replace") if isinstance(r.stdout, bytes) else r.stdout if isinstance(r.stdout, str) else (out or "")
        d = None
        if isinstance(cmd, (list, tuple)) and "--output-format" in cmd and cmd[cmd.index("--output-format") + 1] == "json":
            for cand in [s.strip()] + [l for l in reversed(s.splitlines()) if l.strip().startswith("{")]:
                try:
                    d = json.loads(cand); break
                except Exception:
                    continue
        u = d.get("usage") if isinstance(d, dict) and isinstance(d.get("usage"), dict) else None
        job = env.get("VE_JOB") or os.path.basename(os.getcwd())
        line = {"ts": round(time.time(), 1), "t0": round(t_call, 1), "s": round(time.time() - t_call, 1), "ok": bool(ok),
                "who": env.get("VE_WHO") or os.path.basename(sys.argv[0] or "?"), "job": job,
                "run": env.get("VE_RUN", ""), "slice": env.get("VE_SLICE") or active_slice(job),
                "model": cmd[cmd.index("--model") + 1] if isinstance(cmd, (list, tuple)) and "--model" in cmd else "",
                "login": os.path.basename(cfg) if cfg else "default",
                "in": u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0) if u else None,
                "out": u.get("output_tokens", 0) if u else None, "usd": d.get("total_cost_usd", 0) if u else None}
        if cached:
            line["cached"] = True
        p = Path.home() / ".cache/video-editor/claude-runs.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a") as f:
            f.write(json.dumps(line) + "\n")
    except Exception:
        pass


def log_cache_hit(model, who, env=None):
    """F4 (kit/judge_cache.py): the usage line for a judge reply served from the reply cache: the same owner and fields as a call, login
    «cache», 0 tokens, $0, "cached": true; so the F1 log counts asked vs cached per stage"""
    env = dict(env or os.environ); env.setdefault("VE_WHO", who)
    _log_usage(["claude", "--model", model, "--output-format", "json"], subprocess.CompletedProcess([], 0, json.dumps({"usage": {"input_tokens": 0, "output_tokens": 0}, "total_cost_usd": 0}), ""),
               "", time.time(), "cache", env, ok=True, cached=True)


def claude_run(cmd, **kw):
    """subprocess.run(cmd, **kw) for a `claude -p …` command, on EVERY signed-in subscription (her ask 2026-11-05: «make all skills work on
    all subscriptions no blocking, use all limits»). Same arguments and same CompletedProcess as subprocess.run, so a caller changes
    `subprocess.run(` to `claude_run(` and nothing else. The logins come from claude_accounts() (the one she works in first, her rule ONE
    CLAUDE ACCOUNT AT A TIME); a login whose answer is a usage limit or «not logged in» hands over to the next, and is remembered as down
    until the reset it named, so the next call goes straight to a login that answers. Every login at its limit: a reset within
    LIMIT_WAIT_H (a session limit) WAITS and asks again; a later one (a weekly limit) raises ClaudeError naming each login and its reset."""
    base_env = dict(kw.pop("env", None) or os.environ)
    t_first, paused = time.time(), False
    while True:
        down, known = [], _down_read()
        accts = claude_accounts()
        accts = [a for a in accts if (a or "default") not in known] + [a for a in accts if (a or "default") in known]
        for cfg in accts:
            env = dict(base_env); env.pop("CLAUDE_CONFIG_DIR", None)
            if cfg:
                env["CLAUDE_CONFIG_DIR"] = cfg
            pos = {}
            for name in ("stdout", "stderr"):
                f = kw.get(name)
                if hasattr(f, "name") and hasattr(f, "tell"):
                    try:
                        f.flush(); pos[name] = os.path.getsize(f.name)
                    except Exception:
                        pass
            t_call = time.time()
            try:
                r = subprocess.run(cmd, env=env, **kw)
            except BaseException as e:                                     # a timed-out paid call is still an attempt (Sol F1 r2 #5)
                if not isinstance(e, KeyboardInterrupt):
                    part = getattr(e, "stdout", None) or getattr(e, "output", None) or ""
                    _log_usage(cmd, subprocess.CompletedProcess(cmd, -1, part, ""), part if isinstance(part, str) else "", t_call, cfg, base_env, ok=False)
                raise
            out = _run_output(r, kw, pos)
            is_down = _is_down(r, out)
            _log_usage(cmd, r, out, t_call, cfg, base_env, ok=not is_down)     # every attempt is counted, a limited login's included
            if is_down:
                msg = " ".join(out.strip().split())[:200]
                down.append(f"{os.path.basename(cfg) if cfg else 'default login'}: {msg}")
                reset = limit_reset_epoch(msg) if LIMIT_RE.search(msg) else None
                _down_mark(cfg, reset or time.time() + 20 * 60)
                print(f"claude: {down[-1]} -> trying the next login", file=sys.stderr, flush=True)
                continue
            _down_clear(cfg)
            try:
                LAST_ACCOUNT.parent.mkdir(parents=True, exist_ok=True); LAST_ACCOUNT.write_text(cfg or "default")
            except Exception:
                pass
            if paused:
                job_status("RESUMED: Claude's limit reset, the run goes on")
            return r
        if not any(LIMIT_RE.search(d) for d in down):
            raise ClaudeError("no Claude login can answer (run `uv run workflows/claude-accounts.py status`): " + " | ".join(down))
        resets = [x for x in (limit_reset_epoch(d) for d in down) if x]
        wake = (min(resets) if resets else time.time() + 20 * 60) + 90
        if wake - t_first > LIMIT_WAIT_H * 3600:
            raise ClaudeError(f"Claude usage limit reached on every signed-in subscription (first reset {time.strftime('%a %d %b %H:%M', time.localtime(wake))}): " + " | ".join(down))
        paused = True
        when = time.strftime("%H:%M", time.localtime(wake))
        job_status(f"PAUSED: Claude's usage limit is reached on every login; the run waits and restarts by itself at {when}")
        print(f"claude: usage limit on every login: waiting until {when}", file=sys.stderr, flush=True)
        while time.time() < wake:
            time.sleep(min(60, max(1, wake - time.time())))


def extract_json(txt):
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", txt, re.S)
    cand = [m.group(1)] if m else []
    i, j = txt.find("{"), txt.rfind("}")
    if i >= 0 and j > i:
        cand.append(txt[i:j + 1])
    for c in cand:
        try:
            return json.loads(c)
        except Exception:
            continue
    return None


# ------------------------------------------------------------------ the transcript
def norm_word(w):
    return re.sub(r"[^a-z0-9']+", "", (w or "").lower())


def load_words(job):
    """words.json -> {clip: [word dicts {w,start,end}]} in raw time, plus clip order"""
    d = json.load(open(Path(job) / "transcript/words.json"))
    order = [c["clip"] for c in d["clips"]]
    return {c["clip"]: c["words"] for c in d["clips"]}, order, d


def stamp(job, name, data=None):
    """resumable stages: a stage writes review/stamps/<name>.json when done; read it back to skip"""
    p = Path(job) / "review/stamps" / f"{name}.json"
    if data is None:
        return json.load(open(p)) if p.exists() else None
    p.parent.mkdir(parents=True, exist_ok=True)
    json.dump(data, open(p, "w"), indent=1)
    return data


class Log:
    """progress file she can read: review/progress.log (one line per event, timestamped from the start of the run)"""

    def __init__(self, job):
        self.path = Path(job) / "review/progress.log"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.t0 = time.time()

    def __call__(self, msg):
        line = f"[{(time.time() - self.t0) / 60:5.1f} min] {msg}"
        print(line, flush=True)
        with open(self.path, "a") as f:
            f.write(line + "\n")


# ------------------------------------------------------------------ a stopped run: what it records, when it retries itself, how she resumes it (2026-10-26)
# her 2026-10-26, influencer-studio: the menu bar said «Stuck at: Voice + mix · An internal error in the edit» and nothing else («no idea why or what to do»).
# A stop now leaves review/FAILURE.json (stage, plain words, technical line, the command that resumes it), retries itself when a retry can help, and the menu
# bar offers «Try again». Nothing here changes a cut, a gate or a judge: a retry is the same run resumed from its stamps.
NEEDS_HER = ("auphonic", "gb free", "disk", "battery", "ac power", "credit", "usage limit", "rate limit", "quota", "insufficient", "billing", "weekly limit",
             "hit your", "no claude login", "no raw", "no such file", "did not start", "blocker")   # a retry cannot fix these: a person, a reset or the cut itself has to change first
MAX_AUTO_RETRIES = 2


PERSON_ONLY = ("auphonic", "gb free", "disk", "battery", "ac power", "credit", "usage limit", "rate limit", "quota", "insufficient", "billing", "weekly limit", "hit your",
               "no claude login", "no raw", "no such file", "did not start")


def needs_person(why):
    """E98: True only for what no repair can change (credits, a signed-out Claude, a full disk, a missing file); everything else the lane repairs itself"""
    low = str(why).lower()
    return any(k in low for k in PERSON_ONLY)


def is_retryable(why):
    """True when running the same stage again could plausibly work (a dropped connection, a killed encoder, a busy disk); False for what needs her or is a gate's verdict"""
    low = str(why).lower()
    return not any(k in low for k in NEEDS_HER)


def failure_signature(stage, why):
    """the same stage failing with the same words twice is a bug, not bad luck: no third try"""
    return f"{stage}|{re.sub(r'[0-9.]+', '#', str(why))[:120]}"


def two_finished_lines(seg, r1, r2, far=12.0):
    """a phrase said twice is no restart when the first copy's line was finished and the second sits far away in the raw: «…share it with someone.» 72 s before «if you want to share it with a friend»
    (Grok Bot: the read-back cut across the joint, the join judges brought it back, on every run). Real retakes sit 4-10 s apart (16 read-back hits over all jobs). The join judges own that line."""
    return r2 - r1 > far and str(seg.get("transcript") or "").rstrip().endswith((".", "?", "!"))


def clamp_overlaps(segs):
    """two neighbours of one clip that overlap get ONE boundary (393.8-395.04 + 394.96-395.38 played a word twice, and splice.sh aborts on it): a person's segment keeps its edge against a plain one,
    else the next one's start wins (two of hers share that audio: the union is the same, every sample plays once, and an abort would stop the run for nothing). One inside the other is left: the
    splice's abort names it. -> how many were clamped"""
    n = 0
    for a, b in zip(segs, segs[1:]):
        if a.get("clip") != b.get("clip") or float(b["start"]) >= float(a["end"]):
            continue
        if float(b["start"]) <= float(a["start"]) or float(b["end"]) <= float(a["end"]):
            continue
        if session_kept(a) and not session_kept(b):
            b["start"] = a["end"]
        else:
            a["end"] = b["start"]
        n += 1
    return n


def session_kept(seg):
    """a keep is a person's or a session's decision unless the repair agent wrote it (keep_by «heal», set by skool_heal in code): no stage changes a person's segment, the other side of a join gives way.
    A keep the agent wrote is its guess (E98b, E92, E37) and stays editable"""
    return bool(seg.get("keep")) and seg.get("keep_by") != "heal"


# a reminder to the VIEWER to cancel a free trial (her rule 2026-10-16, E66), never a sentence where a THING cancels it: Grok Bot's «This template will remind you and it will cancel the trial
# before you get billed» is the lesson, and the bare «cancel … trial» cut it out of the video whatever the editor and the judges kept (2026-10-31)
TRIAL_RE = re.compile(r"\b(cancel\w*\b.{0,40}\btrial|trial\b.{0,40}\bcancel\w*|(don't|do not|not) get charged|before (you|it) (get|gets) charged)", re.I)
_THING = r"\b(?:it|template|agent\w*|\w*bot|app|tool|workflow|automation|system)"
THING_CANCELS = re.compile(_THING + r"(?:'ll|\s+(?:will|would|can|could))(?:\s+(?:\w+ly|then|also|just|go|ahead|and))*\s+cancel\w*|" + _THING + r"(?:\s+(?:\w+ly|then))*\s+cancels\b", re.I)


def is_trial_reminder(text):
    return bool(TRIAL_RE.search(text)) and not THING_CANCELS.search(text)


def strip_resume_args(argv):
    """argv of a run -> the argv that RESUMES it from its stamps: no --from (that would redo finished stages) and no --detach (the caller decides)"""
    out, skip = [], False
    for x in argv:
        if skip:
            skip = False; continue
        if x == "--from":
            skip = True; continue
        if x.startswith("--from=") or x == "--detach":
            continue
        out.append(x)
    return out


def failure_path(job):
    return ROOT / "projects" / str(job) / "review" / "FAILURE.json"


def read_failure(job):
    try:
        return json.loads(failure_path(job).read_text())
    except Exception:
        return {}


def write_failure(job, rec):
    try:
        p = failure_path(job); p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rec, indent=1, ensure_ascii=False))
    except Exception:
        pass


def clear_failure(job):
    try:
        failure_path(job).unlink(missing_ok=True)
    except Exception:
        pass


def lock_alive(job):
    """pid of a build of this job that is still running, else None"""
    try:
        pid = int((ROOT / "projects" / str(job) / ".build.lock").read_text().split()[0])
    except (FileNotFoundError, ValueError, IndexError):
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:
        pass                                                      # it exists, it is just not ours
    return pid
