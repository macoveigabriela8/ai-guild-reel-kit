"""skool_names.py — what a lesson's resources are called, so a member who is not technical knows which file is which at a glance (her ask
2026-10-17: «names for word docs + name of the json for n8n import to be suggestive, so an untechnical student understands which file is
what by looking at the file name + lesson name»).

ONE pattern everywhere: «<lesson name> – <what it is>», the same words on the Skool resource label, the Google Doc's name and the
downloaded file's name:
    the prompt Doc          «Your third workflow – Prompt»        (several prompts in it: «… – Prompts»)
    the n8n workflow file   «Your third workflow – n8n import»    file: «Your third workflow – n8n import.json»
Skool cuts a resource label at 34 characters: a long lesson name is shortened at a word boundary with «…», so the «what» stays readable.
"""
import re

LABEL_MAX = 34                                               # Skool's resource-label limit (read 2026-10-15)
DASH = " – "                                            # « – »
PROMPT, PROMPTS, N8N = "Prompt", "Prompts", "n8n import"


def lesson_plain(lesson):
    """the lesson's name as members read it: no «(Draft)» prefix"""
    return re.sub(r"^\(draft\)\s*", "", (lesson or "").strip(), flags=re.I)


def full_name(lesson, what):
    """the untruncated name: the Google Doc's name and the n8n file's name (no length limit there)"""
    return f"{lesson_plain(lesson)}{DASH}{what}"


def label(lesson, what, limit=LABEL_MAX):
    """the Skool resource label: the full name when it fits, else the lesson shortened at a word boundary + «…», the «what» kept whole"""
    full = full_name(lesson, what)
    if len(full) <= limit:
        return full
    room = limit - len(DASH) - len(what) - 1                 # 1 = the «…»
    base = lesson_plain(lesson)[:room]
    base = (base[:base.rfind(" ")] if " " in base else base).rstrip(" ,:;-–—")
    return f"{base}…{DASH}{what}"


def prompt_what(n_blocks):
    return PROMPT if n_blocks <= 1 else PROMPTS


def n8n_filename(lesson):
    """the n8n workflow file's name: «<lesson> – n8n import.json», only characters every OS accepts"""
    return re.sub(r'[\\/:*?"<>|]+', "", full_name(lesson, N8N)).strip() + ".json"
