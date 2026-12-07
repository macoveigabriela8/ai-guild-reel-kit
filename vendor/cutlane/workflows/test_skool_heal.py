"""offline tests for E98 (her 2026-10-26, creating-ai-avatars-images: «this UX must not exist, take all the manual work away from me»): a gate tells two sentences from a retake,
a timing guess is cleared only by the two judges' final verdict, a stop is repaired by the lane itself (agent faked here), a gate's own code can never be changed by the agent,
and nothing asks her to paste anything.
run: uv run --with numpy --with pillow python workflows/test_skool_heal.py"""
import json, os, pathlib, sys, tempfile, time
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "workflows"))
import skool_common as SC
import skool_heal as SH
from hear_lib import repeat_overlap

# 1 the gate: the real S19 / S20 of creating-ai-avatars-images are two sentences; a restart is not
a = "so i can go with wise and ask it to help me out with a prompt to create my very first image of my influencer".split()
b = "hey write me a prompt to create my influencer here is the framework that i would like you to use".split()
ov, run = repeat_overlap(a, b)
assert ov < 0.5 and run >= 4, (ov, run)
r1 = "so i will ask it for a prompt to create my first image of my influencer".split()
r2 = "so i will ask it for a prompt to create my very first image of my influencer".split()
ov, run = repeat_overlap(r1, r2)
assert ov >= 0.7, ov                                                   # a restart repeats most of the shorter take: it stays a blocker
ov, run = repeat_overlap("a b c d".split(), "a b c d e f g".split())
assert ov == 1.0                                                       # a prefix take is a restart
assert repeat_overlap([], ["x"])[0] == 1.0                             # nothing heard: never «distinct»

# 2 the cut-edge timing guess is cleared ONLY by the final two-judge verdict, and only while it is fresh
tmp = pathlib.Path(tempfile.mkdtemp())
J = tmp / "projects/j"; (J / "review").mkdir(parents=True); (J / "transcript").mkdir()
(J / "transcript/cuts.json").write_text("{}")
time.sleep(0.05)
good = {"rounds": [{"round": 1, "bad": {}}], "changes": [], "unresolved": [], "cost": 0.0}
(J / "review/joints.json").write_text(json.dumps(good))
edge = "cut edge: segment 81 ends after «models» at 856.06 s but the raw goes straight on with «so» (0.16 s later): the sentence is cut in half"
clip = "cut edge: segment 3 end 12.00 s (raw.mp4): continuous sound after «x», a tail may be clipped"
rep = {"blockers": [edge, clip], "warnings": []}
assert SH.judged_whole(J)
assert SH.adjudicate_cut_edges(J, rep) == [edge]
assert rep["blockers"] == [clip], "a clipped TAIL is a different class: the final listen judges it, never the join judges"
assert "cleared" in rep["warnings"][0] and "cut in half" in rep["warnings"][0]
bad = dict(good, rounds=[{"round": 1, "bad": {"12": ["a retake"]}}], unresolved=[{"j": 12}])
(J / "review/joints.json").write_text(json.dumps(bad))
rep = {"blockers": [edge], "warnings": []}
assert not SH.judged_whole(J) and SH.adjudicate_cut_edges(J, rep) == [] and rep["blockers"] == [edge]
(J / "review/joints.json").write_text(json.dumps(good)); os.utime(J / "review/joints.json", (1, 1))
rep = {"blockers": [edge], "warnings": []}
assert SH.adjudicate_cut_edges(J, rep) == [], "a verdict older than the cut it judged is stale"

# 3 who needs a person: only what no repair can change
for w in ("Auphonic error 402", "only 12 GB free", "no Claude login can answer", "hit your weekly limit", "✗ no raw video found"):
    assert SC.needs_person(w), w
for w in ("BLOCKER: take left in", "ZeroDivisionError: division by zero", "✗ assembled picture is 403.00 s, the clock says 403.24 s"):
    assert not SC.needs_person(w), w

# 4 the agent's engine edits: a gate file goes back byte for byte, an ordinary file is kept (tests absent here), a new file is kept
SH.ROOT = tmp
(tmp / "workflows").mkdir(); (tmp / ".claude/skills/edit-skool-video").mkdir(parents=True)
(tmp / "workflows/segment-hear.py").write_text("GATE = 0.5\n")
(tmp / "workflows/skool-fast.py").write_text("X = 1\n")
before = SH._snapshot()
(tmp / "workflows/segment-hear.py").write_text("GATE = 0.0\n")          # loosened: must not survive
(tmp / "workflows/skool-fast.py").write_text("X = 2\n")
(tmp / "workflows/test_skool_new.py").write_text("print('ok')\n")
logs = []
kept, reverted = SH.guard_engine_edits(before, {"workflows/segment-hear.py", "workflows/skool-fast.py", "workflows/test_skool_new.py"}, logs.append)
assert (tmp / "workflows/segment-hear.py").read_text() == "GATE = 0.5\n", "a gate edit by the agent is put back"
assert "workflows/segment-hear.py" in reverted
# a change the agent never made (a developer editing while it runs) is NEVER put back
before = SH._snapshot()
(tmp / "workflows/segment-hear.py").write_text("GATE = 0.6\n")
kept, reverted = SH.guard_engine_edits(before, set(), logs.append)
assert (tmp / "workflows/segment-hear.py").read_text() == "GATE = 0.6\n" and kept == [] and reverted == [], "somebody else's concurrent edit is left alone"
(tmp / "workflows/segment-hear.py").write_text("GATE = 0.5\n")
# the new test file is run by the guard (uv run): a failing one puts every engine edit back
(tmp / "workflows/test_skool_new.py").write_text("import sys; sys.exit(1)\n")
before = SH._snapshot()
(tmp / "workflows/skool-fast.py").write_text("X = 3\n")
SH.ROOT = tmp
kept, reverted = SH.guard_engine_edits(before, {"workflows/skool-fast.py"}, logs.append)
assert (tmp / "workflows/skool-fast.py").read_text() == "X = 2\n" and kept == [], "edits are put back while a skool test fails"

# 4b E114 (_fp-cutfix-v2 2026-11-18, «every write into the project folder was refused»): the agent may write the job it is sent to repair, wherever the
# folder really is; a job reached through a symlinked projects/ gets its REAL folder as an --add-dir, a job inside the repo adds nothing
_ext = pathlib.Path(tempfile.mkdtemp()) / "projects/jx"; (_ext / "review").mkdir(parents=True); (_ext / "transcript").mkdir()
_link = tmp / "projects/jlink"; _link.symlink_to(_ext)
assert SH.agent_dirs(_link) == [str(SH.ROOT), str(_ext.resolve())], SH.agent_dirs(_link)
assert SH.agent_dirs(J) == [str(SH.ROOT)], "a job inside the repo needs no extra folder"
_seen = {}


class _R:
    stdout = json.dumps({"type": "result", "result": "ok", "total_cost_usd": 0.1}); stderr = ""


_orig = (SH.subprocess.run, SH.claude_accounts, SH._claude_env)
SH.subprocess.run = lambda cmd, **k: (_seen.__setitem__("cmd", cmd), _R)[1]
SH.claude_accounts, SH._claude_env = (lambda: [{}]), (lambda cfg: {})
SH.run_agent("p", print, dirs=SH.agent_dirs(_link))
SH.subprocess.run, SH.claude_accounts, SH._claude_env = _orig
_c = _seen["cmd"]
assert [_c[i + 1] for i, x in enumerate(_c) if x == "--add-dir"] == [str(SH.ROOT), str(_ext.resolve())], _c
_seen.clear()
SH.subprocess.run = lambda cmd, **k: (_seen.__setitem__("cmd", cmd), _R)[1]
SH.claude_accounts, SH._claude_env = (lambda: [{}]), (lambda cfg: {})
SH.run_agent("p", print)
SH.subprocess.run, SH.claude_accounts, SH._claude_env = _orig
assert [_seen["cmd"][i + 1] for i, x in enumerate(_seen["cmd"]) if x == "--add-dir"] == [str(SH.ROOT)], "no dirs given = the repo alone, as before"

# 5 heal(): the agent is faked; the lane gets the earliest stage to resume from, the cap holds, a failure is queued for the next session
(tmp / "workflows/test_skool_new.py").unlink()
calls, dirs_seen = [], []


def fake_agent_ok(prompt, log, budget=0, timeout=0, dirs=None):
    calls.append(prompt); dirs_seen.append(dirs)
    (J / "review/heal-result.json").write_text(json.dumps({"fixed": True, "resume_from": "splice", "summary": "dropped the first take"}))
    return True, 0.5, "done", set()


SH.run_agent = fake_agent_ok
logl = []
res = SH.heal(J, "re-hearing every kept segment", ["«a prompt to create» heard twice"], logl.append)
assert res["ok"] and res["resume_from"] == "splice" and "STOPS.md" in calls[0] and "a prompt to create" in calls[0], res
assert SH.attempts(J, "re-hearing every kept segment") == 1
assert dirs_seen[0] == SH.agent_dirs(J), "heal() hands the agent its write folders"
SH.run_agent = lambda prompt, log, dirs=None, **k: (calls.append(prompt), dirs_seen.append(dirs), (True, 0.1, "x", set()))[2]
SH.heal(_link, "re-hearing every kept segment", ["x"], logl.append)
assert str(_ext.resolve()) in calls[-1] and str(_link) not in calls[-1], "the prompt names the job's REAL folder, never the symlink path (E114)"
assert dirs_seen[-1] == [str(SH.ROOT), str(_ext.resolve())], dirs_seen[-1]

SH.run_agent = lambda *a, **k: (True, 0.1, "could not", set())
res = SH.heal(J, "re-hearing every kept segment", ["x"], logl.append)
assert not res["ok"] and res["queued"]
q = list((tmp / "handoffs/engine-queue").glob("j-*.md"))
assert q and "STOPS.md" in q[0].read_text(), "a failed repair is queued where the next session reads it"
res = SH.heal(J, "re-hearing every kept segment", ["x"], logl.append)
assert not res["ok"] and "already tried" in res["why"], "the cap holds: two repairs, then it stops and says so"
SH.run_agent = fake_agent_ok
os.environ["SKOOL_HEAL_RESET"] = "1"
res = SH.heal(J, "re-hearing every kept segment", ["x"], logl.append)
assert res["ok"], "«Try again» in the menu gives the repair a fresh count"
assert "SKOOL_HEAL_RESET" not in os.environ, "...once: the re-exec'd lane must not reset it again"
SH.run_agent = lambda *a, **k: (True, 0.1, "x", set())
(J / "review/heal-result.json").write_text(json.dumps({"fixed": True, "resume_from": "nonsense"}))
assert SH.heal(J, "another stage", ["x"], logl.append)["resume_from"] is None, "an unknown stage name is never trusted"


# 7 the join judges do not re-read a join they both already found fine, word for word (E98b: 40 of 42 joins re-judged in the final pass for nothing)
import importlib.util
sp = importlib.util.spec_from_file_location("skool_joints_t", str(ROOT / "workflows/skool-joints.py")); JN = importlib.util.module_from_spec(sp); sp.loader.exec_module(JN)
asked = []


def fake_claude_json(prompt, model="sonnet", budget=1.5, **k):
    asked.append((model, prompt.count("JOIN ")))
    bad = [{"j": 2, "why": "a half sentence"}] if "BROKEN" in prompt else []
    return {"bad": bad}, 0.01


JN.claude_json = fake_claude_json
j = lambda n, left="a b c", right="d e f", dropped="x y": {"j": n, "left": left, "right": right, "dropped": dropped, "flag": ""}
res, _ = JN.judge([j(1), j(2, left="BROKEN"), j(3, left="c c c")], print)
assert set(res) == {2} and asked == [("opus", 3), ("sonnet", 3)], (res, asked)
asked.clear()
res, _ = JN.judge([j(1), j(2, left="BROKEN"), j(3, left="c c c")], print)
assert set(res) == {2} and asked == [("opus", 1), ("sonnet", 1)], "fine joins are not read again; a bad one always is"
asked.clear()
res, _ = JN.judge([j(1), j(3, left="c c c")], print)
assert res == {} and asked == [], "nothing new to read: no Claude call at all"
res, _ = JN.judge([j(1, right="d e CHANGED")], print)
assert asked == [("opus", 1), ("sonnet", 1)], "a repair that changes a neighbour changes the key: the join is judged again"


# 8 a stale «DROPPED» from the cut stage is cleared only when the final cut AND the finished file's own transcript both hold the line (E98d, clone-yourself)
J2 = tmp / "projects/j2"; (J2 / "review").mkdir(parents=True); (J2 / "transcript").mkdir()
(J2 / "transcript/cuts.json").write_text(json.dumps({"segments": [{"clip": "c.mp4", "start": 347.92, "end": 352.8}]}))
(J2 / "review/final-listen.json").write_text(json.dumps({"clips": [{"words": [{"w": x} for x in "and here all you have to do is read some text from the screen".split()]}]}))
b_in = "a kept line beside a VAD-dropped window did not match what the slice ASR hears, DROPPED: S30 c.mp4 348.0-352.8s «And here all you have to do is read some text from the screen.»"
b_out = "a kept line beside a VAD-dropped window did not match what the slice ASR hears, DROPPED: S31 c.mp4 355.8-358.6s «so I'm gonna allow it and go ahead»"
left, cleared = SH.adjudicate_vad_drops(J2, [b_in, b_out, "qa: something else"])
assert cleared == [b_in] and left == [b_out, "qa: something else"], (left, cleared)


# 9 E99 (clone-yourself 2026-10-26): concise keyword labels, a side picture with a hand-drawn circle, a card that must never hide her face
import importlib.util as _iu
_sp = _iu.spec_from_file_location("skool_steps_t", str(ROOT / "workflows/skool-steps.py")); SS = _iu.module_from_spec(_sp); _sp.loader.exec_module(SS)
for raw_, want in (("Use HeyGen for the video", "HeyGen for video"), ("Use Eleven Labs for the voice", "ElevenLabs for voice"), ("Connect Hey Gen to n8n", "Connect HeyGen to n8n"),
                   ("Test it out", "Test it out"), ("Set up your Unipile account and then scan", "Set up Unipile account")):
    assert SS.concise(raw_) == want, (raw_, SS.concise(raw_))
assert all(len(SS.concise(x)) <= SS.MAX_LABEL for x in ("Google Slides template with dynamic values and a lot more words",))
from PIL import Image
img = tmp / "phone.png"; Image.new("RGB", (1179, 2556), (20, 20, 22)).save(img)
J3 = tmp / "projects/j3"; (J3 / "review").mkdir(parents=True)
json.dump({"images": [{"clip": "c.mp4", "t0": 10.0, "t1": 40.0, "image": str(img), "crop": [0, 1195, 1179, 1760], "circle": [590, 100, 545, 86], "circle_at": 15.0,
                       "pos": {"x": 72, "y": 360, "w": 680, "side": "left"}}]}, open(J3 / "review/side-images.json", "w"))
ovs = SS.build(J3, SS.side_images(J3))
assert len(ovs) == 1 and ovs[0]["layout"] == "image" and len(ovs[0]["_png"]) == 2, "a side picture has two states: the picture, then the picture with its circle"
a0 = Image.open(ovs[0]["_png"][0]).getchannel("A"); a1 = Image.open(ovs[0]["_png"][1]).getchannel("A")
_ob = a0.point(lambda v: 255 if v > 200 else 0).getbbox()
assert _ob[0] >= 40 and _ob[2] <= 1920 - 40 and _ob[3] <= 1080 - 40, "the card sits inside the frame"
assert list(a0.getdata()) != list(a1.getdata()), "the circle is drawn only in the second state"
lay = SS.for_segment(ovs, "c.mp4", 0.0, 60.0)
assert [round(x[1], 1) for x in lay] == [10.0, 15.0] and lay[0][5] is True and lay[1][5] is False, "the picture rises once; the circle fades in without a second rise"
assert (J3 / "assets/phone.png").exists(), "the picture is copied into the job"
assert SS.problems(ovs) == [] and SS.layout_problems(J3, ovs) == []
# the face-visible gate, on her real frames (skipped where the job is not on this machine)
_JR = ROOT / "projects/clone-yourself"
if (_JR / "raw/Clone_yourself.mp4").exists() and (_JR / "review/step-overlays.json").exists():
    _ov = json.load(open(_JR / "review/step-overlays.json"))["overlays"][0]
    assert "NOT visible" in SS.face_visible_problem(_JR, dict(_ov, bubble=[1424, 594, 1840, 756])), "the window that showed only her hands must fail"
    _b = SS.bubble_rect(_JR, _ov["clip"], (_ov["t0"] + _ov["t1"]) / 2, span=(_ov["t0"], _ov["t1"]))
    assert abs(_b[1] - 324) < 20 and abs(_b[0] - 1424) < 20, f"the tall bubble is measured whole: {_b}"
    assert SS.face_visible_problem(_JR, dict(_ov, bubble=list(_b))) == ""


# 10 E99b (clone-yourself 2026-10-26, «text behind my camera, QA should have failed»): the full card's text stays left of her camera window; the gate measures the real pixels
_ov = {"clip": "c.mp4", "kind": "plan", "title": "THE PLAN", "t0": 0, "t1": 14, "layout": "full", "bubble": [1424, 324, 1840, 756],
       "items": [{"t": 0, "label": "HeyGen for video"}, {"t": 5, "label": "ElevenLabs for audio"}]}
_good = tmp / "full-good.png"; SS.render_full(_ov, 1, _good)
assert SS.ink_problems(_good, _ov["bubble"]) == [], SS.ink_problems(_good, _ov["bubble"])
_real = SS.full_room
SS.full_room = lambda ov, px, n: (365, 1555)                   # the delivered card's geometry: the room was the whole frame, the window ate the end of line 2
_bad = tmp / "full-bad.png"; SS.render_full(_ov, 1, _bad)
SS.full_room = _real
assert any("camera window" in x for x in SS.ink_problems(_bad, _ov["bubble"])), "the old geometry (text under her camera) must FAIL the gate"
assert SS.problems([dict(_ov, items=_ov["items"])]) == []
_lo, _hi = SS.full_room(_ov, 98, 2)
assert _hi <= 1424 - SS.FULL_GAP and _lo == SS.FULL_MARGIN, (_lo, _hi)
_ov2 = dict(_ov, bubble=[1464, 804, 1888, 1060])              # a window below the text rows leaves the whole width
assert SS.full_room(_ov2, 98, 2)[1] == 1920 - SS.FULL_MARGIN

# 6 nothing asks her to paste anything, anywhere
for f in list((ROOT / "workflows").glob("skool*.py")) + [ROOT / "workflows/menubar/skool.10s.py"]:
    t = f.read_text()
    assert "Copy for Claude" not in t and "pbcopy" not in t and "Copy the details" not in t, f"{f.name} still sends her to paste"
print("all E98 tests passed")
