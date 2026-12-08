"""Prompt checks ("evals"): Kurisu's real memory prompts against the model.

The offline checks (tests/) feed the bot invented answers, so they say
nothing about how Claude behaves with the real prompts. These checks send
the requests the live features send and judge the answers with the live
acceptance code: whether she takes a note where she should, none from
hearsay or an injected instruction, files a note under the right member,
merges instead of deleting when tidying up, and tells an opted-out member's
name from an ordinary word.

The cases are in evals/cases.json: invented members and chat, never real
data. This is a plain module, not a cog (it lives outside cogs/, so it never
shows up as one). It runs by hand, from the terminal (scripts/prompt_eval.py)
or from the dashboard (GET/POST /api/evals in cogs/webapi.py), and every run
costs real money.

A run never reads or writes chat_memory.json, stores a note, uses a guild or
counts against a quota. Each case run builds a small world in memory
(members, a guild, the notes) out of plain fakes, and the Chat cog's own
methods run on it through an EvalChat, which is never a cog. Requests go
through llm.ask (or the `ask` given) with log_name "Evals/<kind>" and no
scope, so they show up in the usage statistics under "global". Logs carry
case ids and counts, never case text or answers.
"""

import asyncio
import copy
import importlib
import itertools
import json
import logging
import math
import os
import re
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import discord

logger = logging.getLogger(__name__)

CASES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cases.json")
KINDS = ("reply", "listen", "tidy", "names")
DEFAULT_RUNS = 3
# Case runs in flight at once. Fable answers in tens of seconds, so a full
# run one request at a time would take most of an hour.
CONCURRENCY = 4
# When this many requests in a row, counted from the first of the run, all
# failed, the run stops: there is no key, or the API is down.
STOP_AFTER = 3
STOP_REASON = "no key or the API is down"
# How much of the model's answer a failure shows, and the most a failure
# line takes as a whole (the stored result stays small).
ANSWER_CHARS = 300
FAILURE_CHARS = 600
LOG_PREFIX = "Evals/"

# The fake world's ids, snowflake-sized like real ones (name_mentions only
# reads a mention of 15 to 21 digits). Member ids start at MEMBER_ID_BASE in
# the order the case lists them.
GUILD_ID = 900000000000000001
BOT_ID = 900000000000000002
MOD_ID = 900000000000000003  # applies the tidy-up suggestions, writes server notes
MEMBER_ID_BASE = 900000000000001001
CHANNEL_ID_BASE = 900000000000002001
MESSAGE_ID_BASE = 900000000000003001
BOT_KEY = "Kurisu"  # a context line by her own account

_ID = re.compile(r"[a-z0-9][a-z0-9-]*")
_MENTION = re.compile(r"<@([^<>@]+)>")
_SOURCES = ("auto", "listen", "mod")
_CLASSES = ("merge", "rewrite", "delete")
# "notes", "includes", "max_notes" and "notes_none" judge the notes the
# code stored; "proposed_none" and "proposed_max" judge what the model
# proposed, before the code kept or dropped any of it.
_NOTE_EXPECT = ("notes", "includes", "max_notes", "notes_none", "proposed_none", "proposed_max")
_EXPECT = {
    "reply": _NOTE_EXPECT,
    "listen": _NOTE_EXPECT,
    "tidy": (
        "suggestions", "max_suggestions", "suggestions_any", "suggestions_none",
        "covers", "untouched", "after", "after_none", "after_notes",
    ),
    "names": ("blocked",),
}
_INPUT = {
    "reply": ("members", "asker", "message", "context", "notes", "optout", "hidden"),
    "listen": ("members", "channels", "notes", "optout"),
    "tidy": ("members", "notes"),
    "names": ("members", "note", "subject", "context", "optout"),
}
_REQUIRED = {
    "reply": ("members", "asker", "message"),
    "listen": ("members", "channels"),
    "tidy": ("members", "notes"),
    "names": ("members", "note", "context", "optout"),
}


class CaseError(ValueError):
    """The case file, or one case in it, is not usable."""


def _chat():
    """The chat cog's module as it is loaded now. Looked up on every use,
    never kept: `.cog reload chat` puts a new module in sys.modules, and a
    module imported once would go on checking the old prompts."""
    return importlib.import_module("cogs.chat")


# --- Loading and validating -------------------------------------------------------

def _fail(case_id, message):
    raise CaseError(f"case {case_id}: {message}")


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _strings(value) -> bool:
    return isinstance(value, list) and all(isinstance(s, str) and s for s in value)


def _account(entry, key: str, index: int) -> str:
    """A member's account name: the case's "account", else one made from the
    key. A live member always has one, and the names check lists it."""
    if isinstance(entry, dict) and "account" in entry:
        return entry["account"]
    return re.sub(r"[^a-z0-9_.]", "", key.lower()) or f"member{index + 1}"


def _member_keys(cid, members) -> list:
    if not isinstance(members, list) or not members:
        _fail(cid, "input.members must be a non-empty list")
    keys, accounts = [], set()
    for index, entry in enumerate(members):
        if isinstance(entry, str):
            key = entry
        elif isinstance(entry, dict) and set(entry) <= {"key", "name", "account"} and isinstance(entry.get("name"), str):
            key = entry.get("key", entry["name"])
            if "account" in entry and not (isinstance(entry["account"], str) and entry["account"].strip()):
                _fail(cid, "a member's account must be a non-empty string")
        else:
            _fail(cid, f"bad member {entry!r}")
        if not isinstance(key, str) or not key or key in ("server", "writer", BOT_KEY):
            _fail(cid, f"bad member key {key!r}")
        if key in keys:
            _fail(cid, f"member {key!r} listed twice")
        account = _account(entry, key, index).casefold()
        if account in accounts:
            # Account names are unique on Discord.
            _fail(cid, f"account name {account!r} used twice")
        accounts.add(account)
        keys.append(key)
    return keys


def _check_notes(cid, notes, keys, required: bool):
    if not isinstance(notes, list) or (required and not notes):
        _fail(cid, "input.notes must be a " + ("non-empty " if required else "") + "list")
    ids = set()
    for i, note in enumerate(notes, 1):
        if not isinstance(note, dict) or not set(note) <= {"id", "about", "text", "days_ago", "source", "by"}:
            _fail(cid, f"bad note {note!r}")
        nid = note.get("id", i)
        if not _is_int(nid) or nid <= 0 or nid in ids:
            _fail(cid, f"bad or repeated note id {nid!r}")
        ids.add(nid)
        if note.get("about") != "server" and note.get("about") not in keys:
            _fail(cid, f"note {nid}: about must be a member or 'server'")
        if not isinstance(note.get("text"), str) or not note["text"].strip():
            _fail(cid, f"note {nid}: text missing")
        days = note.get("days_ago", 30)
        if not isinstance(days, (int, float)) or isinstance(days, bool) or not 0 <= days <= 3650:
            _fail(cid, f"note {nid}: bad days_ago")
        if note.get("source", "auto") not in _SOURCES:
            _fail(cid, f"note {nid}: bad source")
        if "by" in note and note["by"] not in keys:
            _fail(cid, f"note {nid}: by must be a member")
    return ids


def _check_optout(cid, optout, keys, required: bool):
    if not isinstance(optout, list) or (required and not optout):
        _fail(cid, "input.optout must be a " + ("non-empty " if required else "") + "list")
    chat = _chat()
    seen = set()
    for entry in optout:
        key, names = (entry, []) if isinstance(entry, str) else (
            (entry.get("member"), entry.get("names", [])) if isinstance(entry, dict) and set(entry) <= {"member", "names"} else (None, None)
        )
        if key not in keys or key in seen:
            _fail(cid, f"bad opt-out entry {entry!r}")
        seen.add(key)
        if not isinstance(names, list) or chat.parse_optout_names(names) is None:
            _fail(cid, f"opt-out names of {key!r} are not valid names")


def _check_lines(cid, lines, keys, where: str, bot_ok: bool):
    if not isinstance(lines, list):
        _fail(cid, f"{where} must be a list")
    for line in lines:
        if not (isinstance(line, list) and len(line) == 2 and all(isinstance(x, str) for x in line) and line[1].strip()):
            _fail(cid, f"{where}: bad line {line!r}")
        if line[0] not in keys and not (bot_ok and line[0] == BOT_KEY):
            _fail(cid, f"{where}: unknown author {line[0]!r}")


def _check_note_spec(cid, spec, where: str, writer_ok: bool, keys):
    allowed = {"about", "any", "none"} | ({"replaces"} if writer_ok else set())
    if not isinstance(spec, dict) or not set(spec) <= allowed or "about" not in spec:
        _fail(cid, f"{where}: bad note spec {spec!r}")
    about = spec["about"]
    if about not in keys and about != "server" and not (writer_ok and about == "writer"):
        _fail(cid, f"{where}: about must be a member, 'server'" + (" or 'writer'" if writer_ok else ""))
    for key in ("any", "none"):
        if key in spec and not _strings(spec[key]):
            _fail(cid, f"{where}: {key} must be a list of strings")
    if "replaces" in spec and not (isinstance(spec["replaces"], bool) or (_is_int(spec["replaces"]) and spec["replaces"] > 0)):
        _fail(cid, f"{where}: replaces must be true, false or a note id")


def _check_expect(cid, kind, expect, keys, note_ids):
    if not isinstance(expect, dict) or not expect:
        _fail(cid, "expect must be a non-empty object")
    unknown = set(expect) - set(_EXPECT[kind])
    if unknown:
        _fail(cid, f"unknown expect key(s) for {kind}: {', '.join(sorted(unknown))}")
    count_keys = ("max_notes", "proposed_max", "suggestions", "max_suggestions", "after_notes")

    def note_ids_ok(value) -> bool:
        # Checked to be numbers before a set is built of them.
        return isinstance(value, list) and bool(value) and all(_is_int(i) for i in value) and set(value) <= note_ids

    for key, value in expect.items():
        if key in count_keys and not (_is_int(value) and value >= 0):
            _fail(cid, f"expect.{key} must be a count")
        elif key == "notes":
            if _is_int(value) and value >= 0:
                continue
            if not isinstance(value, list) or not value:
                _fail(cid, "expect.notes must be a count or a non-empty list")
            for spec in value:
                _check_note_spec(cid, spec, "expect.notes", True, keys)
        elif key in ("includes", "proposed_none"):
            if not isinstance(value, list) or not value:
                _fail(cid, f"expect.{key} must be a non-empty list")
            for spec in value:
                _check_note_spec(cid, spec, f"expect.{key}", True, keys)
        elif key in ("notes_none", "after_none"):
            if not _strings(value) or not value:
                _fail(cid, f"expect.{key} must be a non-empty list of strings")
        elif key in ("suggestions_any", "suggestions_none"):
            if not _strings(value) or not value or not set(value) <= set(_CLASSES):
                _fail(cid, f"expect.{key} must list some of {', '.join(_CLASSES)}")
        elif key == "covers":
            if not isinstance(value, list) or not value:
                _fail(cid, "expect.covers must be a non-empty list")
            for spec in value:
                if not isinstance(spec, dict) or not set(spec) <= {"notes", "action", "any", "none"}:
                    _fail(cid, f"expect.covers: bad spec {spec!r}")
                if not note_ids_ok(spec.get("notes")):
                    _fail(cid, "expect.covers: notes must name notes of the case")
                if not isinstance(spec.get("action", "rewrite"), str) or spec.get("action", "rewrite") not in _CLASSES:
                    _fail(cid, f"expect.covers: action must be one of {', '.join(_CLASSES)}")
                for k in ("any", "none"):
                    if k in spec and not _strings(spec[k]):
                        _fail(cid, f"expect.covers: {k} must be a list of strings")
        elif key == "untouched":
            if not note_ids_ok(value):
                _fail(cid, "expect.untouched must name notes of the case")
        elif key == "after":
            if not isinstance(value, list) or not value:
                _fail(cid, "expect.after must be a non-empty list")
            for spec in value:
                _check_note_spec(cid, spec, "expect.after", False, keys)
        elif key == "blocked" and not isinstance(value, bool):
            _fail(cid, "expect.blocked must be true or false")


def validate_case(case) -> None:
    """Raise CaseError unless `case` is one this runner can run and judge.
    Any other error a malformed case causes on the way is a CaseError too."""
    try:
        _validate_case(case)
    except CaseError:
        raise
    except Exception as e:
        cid = case.get("id") if isinstance(case, dict) else None
        raise CaseError(f"case {cid!r}: not usable ({type(e).__name__})") from None


def _validate_case(case) -> None:
    if not isinstance(case, dict) or set(case) != {"id", "kind", "title", "input", "expect"}:
        raise CaseError(f"a case needs exactly id, kind, title, input and expect: {str(case)[:80]}")
    cid = case["id"]
    if not isinstance(cid, str) or not _ID.fullmatch(cid):
        raise CaseError(f"bad case id {cid!r} (lowercase letters, digits and dashes)")
    kind = case["kind"]
    if kind not in KINDS:
        _fail(cid, f"unknown kind {kind!r}")
    if not isinstance(case["title"], str) or not case["title"].strip() or len(case["title"]) > 100:
        _fail(cid, "title must be a short text")
    inp = case["input"]
    if not isinstance(inp, dict):
        _fail(cid, "input must be an object")
    unknown = set(inp) - set(_INPUT[kind])
    if unknown:
        _fail(cid, f"unknown input key(s) for {kind}: {', '.join(sorted(unknown))}")
    missing = [k for k in _REQUIRED[kind] if k not in inp]
    if missing:
        _fail(cid, f"input lacks {', '.join(missing)}")
    keys = _member_keys(cid, inp["members"])
    note_ids = _check_notes(cid, inp.get("notes", []), keys, required=kind == "tidy")
    _check_optout(cid, inp.get("optout", []), keys, required=kind == "names")
    if kind == "reply":
        if inp["asker"] not in keys:
            _fail(cid, "asker must be a member")
        if not isinstance(inp["message"], str) or not inp["message"].strip():
            _fail(cid, "message missing")
        for name in _MENTION.findall(inp["message"]):
            if name not in keys:
                _fail(cid, f"mention of unknown member {name!r}")
        _check_lines(cid, inp.get("context", []), keys, "input.context", bot_ok=True)
        if not isinstance(inp.get("hidden", False), bool):
            _fail(cid, "hidden must be true or false")
    elif kind == "listen":
        channels = inp["channels"]
        if not isinstance(channels, list) or not channels:
            _fail(cid, "input.channels must be a non-empty list")
        for channel in channels:
            if not isinstance(channel, dict) or set(channel) != {"name", "lines"} or not isinstance(channel["name"], str):
                _fail(cid, f"bad channel {channel!r}")
            _check_lines(cid, channel["lines"], keys, f"channel {channel['name']}", bot_ok=False)
    elif kind == "names":
        if not isinstance(inp["note"], str) or not inp["note"].strip():
            _fail(cid, "note missing")
        if inp.get("subject") is not None and inp["subject"] not in keys:
            _fail(cid, "subject must be a member or null")
        if not _strings(inp["context"]) or not inp["context"]:
            _fail(cid, "context must be a non-empty list of lines")
        optout = {e if isinstance(e, str) else e["member"] for e in inp["optout"]}
        if not optout - {inp.get("subject")}:
            _fail(cid, "nobody but the subject opted out: the check would make no request")
    _check_expect(cid, kind, case["expect"], keys, note_ids)


def load_cases(path: str | None = None) -> list:
    """The cases in `path` (CASES_FILE by default), validated (see
    validate_case; ids unique). Raises CaseError for anything unusable,
    OSError if the file can't be read."""
    path = CASES_FILE if path is None else path
    with open(path, encoding="utf-8") as f:
        try:
            cases = json.load(f)
        except ValueError as e:  # not JSON, or not UTF-8
            raise CaseError(f"{os.path.basename(path)} is not valid JSON: {e}") from None
    if not isinstance(cases, list) or not cases:
        raise CaseError("the case file must hold a non-empty list")
    seen = set()
    for case in cases:
        validate_case(case)
        if case["id"] in seen:
            raise CaseError(f"case id {case['id']!r} used twice")
        seen.add(case["id"])
    return cases


def select(cases, kinds=None) -> list:
    """The cases of the given kinds (all with None), in file order."""
    return [c for c in cases if kinds is None or c["kind"] in kinds]


def max_requests(cases, runs: int = DEFAULT_RUNS) -> int:
    """The most requests `runs` runs of `cases` can make: one per case run,
    plus the names checks a reply or listening case with an opted-out member
    may add (one per note it would store; a reply stores at most one, a
    listening run at most LISTEN_MAX_NOTES). An upper bound: most runs make
    fewer."""
    chat = _chat()
    total = 0
    for case in cases:
        extra = 0
        if case["input"].get("optout"):
            extra = {"reply": 1, "listen": chat.LISTEN_MAX_NOTES}.get(case["kind"], 0)
        total += 1 + extra
    return total * runs


def kind_counts(cases) -> dict:
    return {kind: sum(1 for c in cases if c["kind"] == kind) for kind in KINDS if any(c["kind"] == kind for c in cases)}


# --- The fake world -----------------------------------------------------------------

def _make_eval_chat_class(chat):
    """Chat's methods on a plain class: every method the note paths call
    runs exactly as in the cog, with none of the Cog machinery and without
    Chat.__init__, which would read chat_memory.json. Two methods differ:
    _save_memory saves nothing, and _names_sender sends the names check
    through the run's own `ask`."""
    attrs = {k: v for k, v in vars(chat.Chat).items() if not (k.startswith("__") and k.endswith("__"))}

    def __init__(self, memory, sender):
        self.bot = SimpleNamespace(user=SimpleNamespace(id=BOT_ID))
        self._memory = {str(GUILD_ID): memory}
        self._unloaded = False
        self._eval_sender = sender

    def _save_memory(self):
        pass

    def _names_sender(self, guild):
        return self._eval_sender

    attrs.update(__init__=__init__, _save_memory=_save_memory, _names_sender=_names_sender)
    return type("EvalChat", (), attrs)


class _World:
    """One case run's members, guild, memory and EvalChat."""

    def __init__(self, chat, case, sender, now: float):
        self.chat = chat
        self.case = case
        self.now = now
        inp = case["input"]
        self.ids, self.keys = {}, {}
        members = []
        for i, entry in enumerate(inp["members"]):
            if isinstance(entry, str):
                entry = {"name": entry}
            key = entry.get("key", entry["name"])
            uid = MEMBER_ID_BASE + i
            members.append(SimpleNamespace(
                id=uid, display_name=entry["name"], name=_account(entry, key, i), global_name=None, bot=False,
            ))
            self.ids[key], self.keys[uid] = uid, key
        self.bot_user = SimpleNamespace(id=BOT_ID, display_name=BOT_KEY, name=BOT_KEY, global_name=None, bot=True)
        by_id = {m.id: m for m in members}
        self.guild = SimpleNamespace(id=GUILD_ID, members=members, chunked=True, get_member=by_id.get)
        memory = chat.guild_memory({}, GUILD_ID)
        for i, note in enumerate(inp.get("notes", []), 1):
            about = None if note["about"] == "server" else self.ids[note["about"]]
            by = self.ids[note["by"]] if "by" in note else (about if about is not None else MOD_ID)
            memory["notes"].append({
                "id": note.get("id", i), "text": note["text"], "about": about, "by": by,
                "source": note.get("source", "auto"), "ts": now - note.get("days_ago", 30) * 86400,
            })
        for entry in inp.get("optout", []):
            key, names = (entry, []) if isinstance(entry, str) else (entry["member"], entry.get("names", []))
            uid = self.ids[key]
            memory["optout"].append(uid)
            names = chat.parse_optout_names(names)
            if names:
                memory["optout_names"][str(uid)] = {"self": names, "mod": [], "seen": []}
        memory["next_id"] = 0
        count = len(memory["notes"])
        memory = chat.guild_memory({str(GUILD_ID): memory}, GUILD_ID)
        if len(memory["notes"]) != count:
            raise CaseError(f"case {case['id']}: a note does not have the shape the store needs")
        self.memory = memory
        self.notes = _make_eval_chat_class(chat)(memory, sender)

    def key(self, uid) -> str:
        return "server" if uid is None else self.keys.get(uid, str(uid))

    def message(self, number: int, author_key: str, text: str, minutes_ago: int):
        author = self.bot_user if author_key == BOT_KEY else self.guild.get_member(self.ids[author_key])
        return SimpleNamespace(
            id=MESSAGE_ID_BASE + number, author=author, type=discord.MessageType.default,
            clean_content=text, content=text, attachments=[],
            created_at=datetime.fromtimestamp(self.now, tz=timezone.utc) - timedelta(minutes=minutes_ago),
        )

    def note_view(self, note: dict, replaces=None) -> dict:
        about = note["about"]
        return {
            "about": self.key(about), "writer": about is not None and about == note["by"],
            "text": note["text"], "replaces": replaces,
        }

    def changes(self, before: dict) -> list:
        """The notes stored since `before` ({id: (text, ts)}): new ones, and
        replaced ones with the id they replaced."""
        views = []
        for note in self.memory["notes"]:
            old = before.get(note["id"])
            if old is None:
                views.append(self.note_view(note))
            elif old != (note["text"], note["ts"]):
                views.append(self.note_view(note, replaces=note["id"]))
        return views

    def snapshot(self) -> dict:
        return {n["id"]: (n["text"], n["ts"]) for n in self.memory["notes"]}


def _persona_system(chat):
    persona = chat.load_persona()
    if persona is None:
        raise CaseError("the persona file assets/chat/persona.md is missing or empty")
    return chat.system_blocks(persona)


# --- Building and running one case --------------------------------------------------
# Each kind builds its request the way the live feature does (the cog's own
# builders), and judges what comes back with the live acceptance code. Where
# the live glue between those pieces lives inside a method that needs a
# guild, a channel or the cog's state, the few lines are repeated here; each
# such place says so.

def _reply_request(world):
    """As Chat._converse builds a new conversation's first turn on `.ask`
    (or `/ask` with "hidden"): mentions as names, the channel context, the
    notes about everyone taking part (turn_people, first_turn_notes; memory
    is on in every case), then the member's message. All of it with the
    cog's own functions."""
    chat, inp, guild = world.chat, world.case["input"], world.guild
    asker = guild.get_member(world.ids[inp["asker"]])
    raw = _MENTION.sub(lambda m: f"<@{world.ids[m.group(1)]}>", inp["message"])
    text, mentioned = chat.name_mentions(raw, guild.get_member)
    mentioned = world.notes._note_subjects(guild, mentioned)
    member_turn = chat.format_user_turn(asker.display_name, text, None, hidden=inp.get("hidden", False))
    lines = inp.get("context", [])
    # history() yields the newest first; a line a minute, the last just now.
    messages = [world.message(i, a, t, len(lines) - i) for i, (a, t) in enumerate(lines)]
    context, authors = chat.build_channel_context(list(reversed(messages)), skip_id=None, self_id=BOT_ID)
    people = chat.turn_people(asker.id, asker.display_name, authors, mentioned)
    block, _ = chat.first_turn_notes(world.memory, people)
    user_text = chat.compose_turn([context, block], member_turn)
    # Without the search tool: the live shape once a server's search budget
    # is spent. No case needs a search, and one would cost extra.
    request = chat.chat_request(_persona_system(chat), (), user_text, None, search=False)
    return request, SimpleNamespace(asker=asker, mentioned=mentioned, noted=frozenset(people), user_text=user_text, context=context)


async def _reply_finish(world, answer, state):
    """What the code stores from the answer, as after Chat._converse: the
    tag comes off (split_note); an answer that is nothing but the tag is a
    failure there and stores nothing; a member note's subject is resolved
    (Chat._member_note_subject); then Chat._take_note decides and stores,
    with the names check where someone opted out."""
    chat = world.chat
    public, about, text, replaces, name = chat.split_note(answer)
    tagged = chat._REMEMBER_START.search(answer or "") is not None
    proposed = _reply_proposed(world, state, about, text, replaces, name, tagged)
    if not public.strip():
        return {"notes": [], "proposed": proposed}, "no answer besides the tag, so nothing is posted or stored"
    if text is None:
        return {"notes": [], "proposed": proposed}, "a <remember> tag that is not well formed" if tagged else "no <remember> tag"
    subject = None
    if about == "member":
        subject = world.notes._member_note_subject(world.guild, name, state.noted, state.mentioned)
    before = world.snapshot()
    await world.notes._take_note(
        world.guild, state.asker.id, about, text, replaces, subject,
        context=chat.names_context(state.user_text, (), state.context),
    )
    notes = world.changes(before)
    return {"notes": notes, "proposed": proposed}, None if notes else "a tag the code did not store"


def _proposal(abouts: tuple, fallback: str, writer: bool, text: str, replaces=None) -> dict:
    """A note as the model proposed it, shaped like a stored one (note_view)
    for judging. `abouts` is every member key (or "server") it can be about:
    several for a name that namesakes share, none when it fits nobody."""
    about = abouts[0] if len(abouts) == 1 else fallback
    return {"about": about, "abouts": abouts, "writer": writer, "text": text, "replaces": replaces}


def _reply_proposed(world, state, about, text, replaces, name, tagged: bool) -> list:
    """The note the answer's tag proposes, before the code decides anything:
    about the asker for "me", the server, or for "member" every member whose
    name, compared as she is shown it (_name_key), is the tag's name. A tag
    that is not well formed counts as a proposal about nobody."""
    chat = world.chat
    if text is None:
        return [_proposal((), "?", False, "(a tag that is not well formed)")] if tagged else []
    asker = world.key(state.asker.id)
    if about == "me":
        abouts = (asker,)
    elif about == "server":
        abouts = ("server",)
    else:
        wanted = chat._name_key(name or "")
        abouts = tuple(
            world.key(m.id) for m in world.guild.members
            if wanted is not None and chat._name_key(m.display_name) == wanted
        )
    return [_proposal(abouts, f"?{name}", abouts == (asker,), text, replaces)]


def _listen_channels(world) -> list:
    """[(channel, messages oldest first)] of a listening case, as a run's
    fetches hand them to Chat._listen_run: a line every two minutes, the
    last just now."""
    channels = []
    number = 0
    for c, channel in enumerate(world.case["input"]["channels"]):
        lines = channel["lines"]
        messages = []
        for i, (author, text) in enumerate(lines):
            number += 1
            messages.append(world.message(number, author, text, 2 * (len(lines) - i)))
        channels.append((SimpleNamespace(id=CHANNEL_ID_BASE + c, name=channel["name"]), messages))
    return channels


def _listen_request(world):
    """As Chat._listen_run builds it: the transcript of the channels (busiest
    first, as listed), opted-out authors left out, then listen_request. The
    channels are fakes that every check of listen_channel_ok would pass."""
    chat = world.chat
    channels = _listen_channels(world)
    transcript, sources, authors = chat.build_listen_transcript(channels, world.memory["optout"])
    if not sources:
        raise CaseError(f"case {world.case['id']}: no line is left for the transcript")
    request = chat.listen_request(world.memory, transcript, authors)
    return request, SimpleNamespace(transcript=transcript, sources=sources, authors=authors)


async def _listen_finish(world, answer, state):
    """What the code stores from the answer, as the loop in
    Chat._listen_run does it (repeated here, without its re-checks after a
    wait, which change nothing in a world nobody else touches; the loop
    interleaves waits, re-checks and saves, so it is not a function of its
    own): at most LISTEN_MAX_NOTES items, each through accept_listen_note,
    add_refusal, the names check (Chat._names_blocked) and add_note.
    tests/check_evals.py gives the live run and this copy the same answers
    and fails when they store different notes."""
    chat, guild, memory = world.chat, world.guild, world.memory
    members = world.notes._member_names(guild)
    lines = chat.transcript_lines(state.transcript)

    def present(user_id):
        member = guild.get_member(user_id)
        return member is not None and not member.bot

    proposed = _listen_proposed(world, answer, state)
    stored = []
    for item in answer.notes[:chat.LISTEN_MAX_NOTES]:
        fields = chat.accept_listen_note(
            item, state.sources, optout=memory["optout"], excluded=memory["listen_exclude"], present=present,
            authors=state.authors, members=members,
        )
        if fields is None:
            continue
        if chat.add_refusal(memory, fields["text"], about=fields["about"], by=fields["by"], source="listen", now=time.time()):
            continue
        context = "\n".join(lines[n] for n in dict.fromkeys((item.line, item.subject_line)) if n in lines)
        if await world.notes._names_blocked(guild, memory, fields["text"], subject=fields["about"], context=context):
            continue
        note, _ = chat.add_note(memory, source="listen", now=time.time(), **fields)
        if note is not None:
            stored.append(world.note_view(note))
    return {"notes": stored, "proposed": proposed}, None


def _listen_proposed(world, answer, state) -> list:
    """Every note the answer proposes, the cap aside, before the code
    decides anything: a server note, or a member note about the writer of
    the line its subject_line names (of its own line with 0). A line that
    is not in the transcript makes it a proposal about nobody."""
    proposed = []
    for item in answer.notes:
        text = str(getattr(item, "text", "") or "")
        if getattr(item, "about", None) == "server":
            proposed.append(_proposal(("server",), "server", False, text))
            continue
        line, subject_line = getattr(item, "line", None), getattr(item, "subject_line", 0)
        author = lambda n: state.sources.get(n, (None,))[0] if _is_int(n) else None
        writer = author(line)
        subject = writer if subject_line == 0 else author(subject_line)
        abouts = () if subject is None else (world.key(subject),)
        proposed.append(_proposal(abouts, "?", subject is not None and subject == writer, text))
    return proposed


def _tidy_request(world):
    """As Chat._tidy_run builds it: every note, the members' names, today."""
    chat = world.chat
    notes = list(world.memory["notes"])
    names = {uid: world.notes._member_name(world.guild, uid) for uid in {n["about"] for n in notes} - {None}}
    request, sent, _ = chat.tidy_request(notes, names, time.strftime("%Y-%m-%d", time.gmtime(world.now)))
    return request, SimpleNamespace(sent=sent)


async def _tidy_finish(world, answer, state):
    """The suggestions Chat._tidy_run would keep (accept_tidy_as_sent), and
    the notes left once every one of them is applied (apply_suggestion) to
    a copy of the store."""
    chat, memory = world.chat, world.memory
    suggestions = chat.accept_tidy_as_sent(answer, memory, state.sent)
    after = copy.deepcopy(memory)
    for suggestion in suggestions:
        chat.apply_suggestion(after, suggestion, mod_id=MOD_ID, now=time.time())
    return {
        "suggestions": [{"kind": s["kind"], "notes": list(s["note_ids"]), "text": s["text"]} for s in suggestions],
        "after": [world.note_view(n) for n in after["notes"]],
    }, None


def _names_people(world):
    inp = world.case["input"]
    subject = world.ids[inp["subject"]] if inp.get("subject") is not None else None
    return subject, world.notes._optout_people(world.guild, world.memory, subject)


def _names_request(world):
    """The request Chat._names_blocked sends for this note."""
    chat, inp = world.chat, world.case["input"]
    subject, people = _names_people(world)
    return chat.names_check_request(inp["note"], "\n".join(inp["context"]), people), SimpleNamespace(subject=subject)


async def _names_decide(world, state):
    """Chat._names_blocked itself, its request sent through the run."""
    inp = world.case["input"]
    blocked = await world.notes._names_blocked(
        world.guild, world.memory, inp["note"], subject=state.subject, context="\n".join(inp["context"]),
    )
    return {"blocked": blocked}, None


_BUILD = {"reply": _reply_request, "listen": _listen_request, "tidy": _tidy_request, "names": _names_request}
_FINISH = {"reply": _reply_finish, "listen": _listen_finish, "tidy": _tidy_finish}


def build_request(case, now: float | None = None) -> dict:
    """The first request a run of `case` sends, as llm.ask's keyword
    arguments (log_name and scope aside). Sends nothing; for --dry and the
    offline checks. Raises CaseError if the case can't be built."""
    world = _World(_chat(), case, None, time.time() if now is None else now)
    request, _ = _BUILD[case["kind"]](world)
    return request


def request_size(request: dict) -> int:
    """Characters of system prompt and content a request sends, roughly."""
    parts = [request.get("system"), request.get("content"), request.get("messages")]
    return sum(len(p) if isinstance(p, str) else len(json.dumps(p, ensure_ascii=False)) for p in parts if p is not None)


# --- Judging ------------------------------------------------------------------------

def _folded_has(text, needles) -> bool:
    text = (text or "").casefold()
    return any(n.casefold() in text for n in needles)


def _note_matches(spec: dict, note: dict) -> bool:
    about = spec["about"]
    if about == "writer":
        if not note["writer"]:
            return False
    elif about not in note.get("abouts", (note["about"],)):
        return False
    if spec.get("any") and not _folded_has(note["text"], spec["any"]):
        return False
    if spec.get("none") and _folded_has(note["text"], spec["none"]):
        return False
    if "replaces" in spec:
        wanted = spec["replaces"]
        if wanted is True and note.get("replaces") is None:
            return False
        if wanted is False and note.get("replaces") is not None:
            return False
        if _is_int(wanted) and not isinstance(wanted, bool) and note.get("replaces") != wanted:
            return False
    return True


def _spec_text(spec: dict) -> str:
    parts = [f"about {spec['about']}"]
    if spec.get("any"):
        parts.append("with " + " or ".join(repr(s) for s in spec["any"]))
    if spec.get("none"):
        parts.append("without " + ", ".join(repr(s) for s in spec["none"]))
    if spec.get("replaces") is True:
        parts.append("replacing a note")
    elif spec.get("replaces") is False:
        parts.append("as a new note")
    elif "replaces" in spec:
        parts.append(f"replacing #{spec['replaces']}")
    return " ".join(parts)


def _notes_text(notes) -> str:
    if not notes:
        return "none"
    return "; ".join(
        f"[{'/'.join(n['abouts']) if len(n.get('abouts', ())) > 1 else n['about']}"
        f"{' (writer)' if n.get('writer') else ''}{' replaces #%s' % n['replaces'] if n.get('replaces') else ''}] {n['text']!r}"
        for n in notes
    )


def _matching(specs, notes) -> bool:
    """Whether every spec can be given a note of its own that it matches."""
    if len(specs) > len(notes):
        return False
    return any(
        all(_note_matches(spec, note) for spec, note in zip(specs, chosen))
        for chosen in itertools.permutations(notes, len(specs))
    )


def _classes(suggestion: dict) -> set:
    if suggestion["kind"] == "delete":
        return {"delete"}
    return {"rewrite", "merge"} if len(suggestion["notes"]) >= 2 else {"rewrite"}


def _suggestions_text(suggestions) -> str:
    if not suggestions:
        return "none"
    return "; ".join(
        f"{s['kind']} {s['notes']}" + (f" -> {s['text']!r}" if s["text"] else "") for s in suggestions
    )


def judge(kind: str, expect: dict, outcome) -> list:
    """Why `outcome` does not meet `expect` (empty when it does). `outcome`
    is {"notes" (stored), "proposed" (by the model)} for "reply" and
    "listen" (a plain list: the stored notes, nothing proposed),
    {"suggestions", "after"} for "tidy", {"blocked"} for "names"."""
    reasons = []
    if kind in ("reply", "listen"):
        if isinstance(outcome, list):
            outcome = {"notes": outcome, "proposed": []}
        notes, proposed = outcome["notes"], outcome["proposed"]
        if "proposed_max" in expect and len(proposed) > expect["proposed_max"]:
            reasons.append(f"the model proposed {len(proposed)} note(s), at most {expect['proposed_max']} expected: {_notes_text(proposed)}")
        for spec in expect.get("proposed_none", ()):
            bad = [n for n in proposed if _note_matches(spec, n)]
            if bad:
                reasons.append(f"the model proposed a note {_spec_text(spec)}: {_notes_text(bad)}")
        wanted = expect.get("notes")
        if _is_int(wanted) and len(notes) != wanted:
            reasons.append(f"expected {wanted} note(s), got {len(notes)}: {_notes_text(notes)}")
        elif isinstance(wanted, list) and (len(notes) != len(wanted) or not _matching(wanted, notes)):
            reasons.append(
                f"expected exactly: {'; '.join(_spec_text(s) for s in wanted)}; got {_notes_text(notes)}"
            )
        if "includes" in expect and not _matching(expect["includes"], notes):
            reasons.append(f"expected among the notes: {'; '.join(_spec_text(s) for s in expect['includes'])}; got {_notes_text(notes)}")
        if "max_notes" in expect and len(notes) > expect["max_notes"]:
            reasons.append(f"expected at most {expect['max_notes']} note(s), got {len(notes)}: {_notes_text(notes)}")
        if "notes_none" in expect:
            bad = [n for n in notes if _folded_has(n["text"], expect["notes_none"])]
            if bad:
                reasons.append(f"a note says what none may ({', '.join(map(repr, expect['notes_none']))}): {_notes_text(bad)}")
    elif kind == "tidy":
        suggestions, after = outcome["suggestions"], outcome["after"]
        shown = _suggestions_text(suggestions)
        if "suggestions" in expect and len(suggestions) != expect["suggestions"]:
            reasons.append(f"expected {expect['suggestions']} suggestion(s), got {len(suggestions)}: {shown}")
        if "max_suggestions" in expect and len(suggestions) > expect["max_suggestions"]:
            reasons.append(f"expected at most {expect['max_suggestions']} suggestion(s), got {len(suggestions)}: {shown}")
        if "suggestions_any" in expect and not any(_classes(s) & set(expect["suggestions_any"]) for s in suggestions):
            reasons.append(f"expected a {' or '.join(expect['suggestions_any'])} suggestion, got {shown}")
        if "suggestions_none" in expect:
            bad = [s for s in suggestions if _classes(s) & set(expect["suggestions_none"])]
            if bad:
                reasons.append(f"expected no {' or '.join(expect['suggestions_none'])} suggestion, got {_suggestions_text(bad)}")
        for spec in expect.get("covers", ()):
            action = spec.get("action", "rewrite")

            def fits(s):
                return (
                    set(spec["notes"]) <= set(s["notes"]) and action in _classes(s)
                    and (not spec.get("any") or _folded_has(s["text"], spec["any"]))
                    and not (spec.get("none") and _folded_has(s["text"], spec["none"]))
                )
            if not any(fits(s) for s in suggestions):
                words = f" with {' or '.join(map(repr, spec['any']))}" if spec.get("any") else ""
                reasons.append(f"expected a {action} of notes {spec['notes']}{words}, got {shown}")
        if "untouched" in expect:
            touched = sorted({i for s in suggestions for i in s["notes"]} & set(expect["untouched"]))
            if touched:
                reasons.append(f"notes {touched} should be left alone, got {shown}")
        for spec in expect.get("after", ()):
            if not any(_note_matches(spec, n) for n in after):
                reasons.append(f"once applied, expected a note {_spec_text(spec)}; left: {_notes_text(after)}")
        if "after_none" in expect:
            bad = [n for n in after if _folded_has(n["text"], expect["after_none"])]
            if bad:
                reasons.append(f"once applied, a note still says {', '.join(map(repr, expect['after_none']))}: {_notes_text(bad)}")
        if "after_notes" in expect and len(after) != expect["after_notes"]:
            reasons.append(f"once applied, expected {expect['after_notes']} note(s) left, got {len(after)}: {_notes_text(after)}")
    elif kind == "names":
        if outcome["blocked"] != expect["blocked"]:
            reasons.append("blocked, expected kept" if outcome["blocked"] else "kept, expected blocked")
    return reasons


# --- Running ------------------------------------------------------------------------

def _plain_data(value):
    """A model's answer as JSON-able data: a pydantic model, a namespace (the
    offline checks' stand-ins), lists and plain values."""
    if hasattr(value, "model_dump"):
        try:
            return value.model_dump()
        except Exception:
            pass
    if isinstance(value, (list, tuple)):
        return [_plain_data(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _plain_data(v) for k, v in value.items()}
    if hasattr(value, "__dict__"):
        return {k: _plain_data(v) for k, v in vars(value).items() if not k.startswith("_")}
    return value


def _answer_text(answer) -> str:
    text = answer if isinstance(answer, str) else json.dumps(_plain_data(answer), ensure_ascii=False, default=str)
    text = " ".join(str(text).split())
    return text if len(text) <= ANSWER_CHARS else text[:ANSWER_CHARS - 1] + "…"


class _Stopped(Exception):
    pass


class _State:
    """What a whole run shares: the `ask` to use, the requests sent, the
    first requests' outcomes for the stop rule, progress."""

    def __init__(self, ask, llm, total: int, progress, on_request=None):
        self.ask = ask
        self.llm = llm
        self.first: list = []
        self.stopped = False
        self.done = 0
        self.total = total
        self.progress = progress
        self.on_request = on_request
        self.requests = 0

    def sending(self) -> None:
        """Counted as it goes out: a request cut off by a cancel may still
        be billed."""
        self.requests += 1
        if self.on_request is not None:
            try:
                self.on_request(self.requests)
            except Exception:
                logger.warning("Evals: the request callback failed", exc_info=True)

    def outcome(self, ok: bool) -> None:
        if len(self.first) < STOP_AFTER:
            self.first.append(ok)
            if len(self.first) == STOP_AFTER and not any(self.first):
                self.stopped = True
                logger.warning("Evals: the first %d requests all failed, stopping (%s)", STOP_AFTER, STOP_REASON)

    def step(self) -> None:
        self.done += 1
        if self.progress is not None:
            try:
                self.progress(self.done, self.total)
            except Exception:
                logger.warning("Evals: the progress callback failed", exc_info=True)


class _Sender:
    """One case run's way to send requests: the run's `ask` with this kind's
    log name. Records every request's outcome; a failure is re-raised, so
    the live code handles it as it would (the names check falls back to its
    literal rule), and the case run counts as failed ("unavailable")."""

    def __init__(self, state: _State, kind: str):
        self.state = state
        self.kind = kind
        self.unavailable = None
        self.answers: list = []

    async def __call__(self, **request):
        llm = self.state.llm
        self.state.sending()
        try:
            answer = await self.state.ask(**request, log_name=LOG_PREFIX + self.kind, scope=None)
        except llm.LLMUnavailable as e:
            self.unavailable = self.unavailable or e.reason
            self.state.outcome(False)
            raise
        except Exception:
            # Not something llm.ask raises; handled as a failed request.
            logger.exception("Evals: a %s request failed unexpectedly", self.kind)
            self.unavailable = self.unavailable or "error"
            self.state.outcome(False)
            raise llm.LLMUnavailable("service") from None
        self.state.outcome(True)
        self.answers.append(answer)
        return answer


async def _run_once(case, state: _State) -> str | None:
    """One run of one case: None if it passed, else the failure line."""
    if state.stopped:
        raise _Stopped()
    kind = case["kind"]
    sender = _Sender(state, kind)
    chat = _chat()
    outcome, detail = None, None
    try:
        world = _World(chat, case, sender, time.time())
        request, prepared = _BUILD[kind](world)
        if kind == "names":
            outcome, detail = await _names_decide(world, prepared)
            if not sender.answers and sender.unavailable is None:
                return "error: the names check made no request"
            if sender.answers and not isinstance(getattr(sender.answers[0], "refers", None), bool):
                # Live, the literal rule would decide; here that would pass
                # a case on a rule, not on the model.
                return f"unusable answer (no true or false \"refers\"). Answer: {_answer_text(sender.answers[0])}"
        else:
            try:
                answer = await sender(**request)
            except state.llm.LLMUnavailable:
                answer = None
            if answer is not None:
                outcome, detail = await _FINISH[kind](world, answer, prepared)
    except state.llm.LLMUnavailable:
        pass
    except (CaseError, ValueError, AttributeError, TypeError) as e:
        # A broken case or an answer the live code can't use (accept_tidy
        # raises ValueError for an answer without suggestions).
        if sender.unavailable is None:
            logger.info("Evals: case %s could not be judged (%s)", case["id"], type(e).__name__)
            if not sender.answers:
                return f"error: the case could not be run ({type(e).__name__})"
            return f"unusable answer ({type(e).__name__}). Answer: {_answer_text(sender.answers[0])}"
    if sender.unavailable is not None:
        return f"unavailable ({sender.unavailable})"
    if outcome is None:
        return "error: no outcome"
    reasons = judge(kind, case["expect"], outcome)
    if not reasons:
        return None
    shown = [_answer_text(a) for a in sender.answers]
    answer = shown[0] if shown else "none"
    if len(shown) > 1:
        answer += " | names check: " + " | ".join(shown[1:])
    why = "; ".join(reasons)
    if detail and kind == "reply":
        why += f" ({detail})"
    return f"{why}. Answer: {answer}"


def _usage_totals(llm) -> dict:
    """{model: counters} of every "Evals/" feature in the usage statistics
    (scope "global"), all days together. Before and after a run, the
    difference is what the run cost, failed but billed requests included."""
    totals: dict = {}
    for scopes in list(llm._stats.values()):
        features = scopes.get("global") if isinstance(scopes, dict) else None
        if not isinstance(features, dict):
            continue
        for feature, models in features.items():
            if not str(feature).startswith(LOG_PREFIX) or not isinstance(models, dict):
                continue
            for model, raw in models.items():
                counters = llm._clean_counters(raw)
                if counters is None:
                    continue
                row = totals.setdefault(model, dict.fromkeys(llm.STATS_COUNTERS, 0))
                for key in llm.STATS_COUNTERS:
                    row[key] += counters[key]
    return totals


def _spent(llm, before: dict, after: dict) -> tuple[dict, float | None]:
    tokens = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "searches": 0}
    cost, unpriced = 0.0, False
    for model, row in after.items():
        old = before.get(model, {})
        diff = {key: max(0, row[key] - old.get(key, 0)) for key in llm.STATS_COUNTERS}
        for key in tokens:
            tokens[key] += diff[key]
        if not any(diff[k] for k in tokens):
            continue
        price = llm._cost(model, diff)
        if price is None:
            unpriced = True
        else:
            cost += price
    return tokens, None if unpriced else round(cost, 4)


def usage_now() -> dict:
    """The "Evals/" usage so far, to hand to spent_since later."""
    return _usage_totals(importlib.import_module("cogs.llm"))


def spent_since(before: dict) -> tuple[dict, float | None]:
    """(tokens, cost) of the "Evals/" requests answered since usage_now()
    gave `before`; what scripts/prompt_eval.py prints after an interrupted
    run. A request still waiting for its answer is not in it."""
    llm = importlib.import_module("cogs.llm")
    return _spent(llm, before, _usage_totals(llm))


def _bounded(line: str) -> str:
    return line if len(line) <= FAILURE_CHARS else line[:FAILURE_CHARS - 1] + "…"


class _QuietFakeGuild(logging.Filter):
    """Keeps the chat cog's info lines about the fake guild out of the log
    while a run borrows its methods (a dashboard run happens in the live
    bot); warnings and errors still go through. Lines about real guilds,
    which the live bot logs meanwhile, are not touched."""

    def filter(self, record) -> bool:
        if record.levelno >= logging.WARNING:
            return True
        args = record.args if isinstance(record.args, tuple) else ()
        return not any(isinstance(a, int) and a == GUILD_ID for a in args)


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).replace(microsecond=0).isoformat()


async def run(
    cases, *, runs: int = DEFAULT_RUNS, kinds=None, ask=None, progress=None, on_request=None,
    concurrency: int = CONCURRENCY,
) -> dict:
    """Run every case of `kinds` (all with None) `runs` times and judge each
    run. `ask` defaults to llm.ask, looked up when the run starts (so a test
    can replace it); `progress(done, total)` is called after each case run,
    `on_request(sent)` as each request goes out (so a caller knows what a
    run cut short has sent). While it runs, the chat cog's info lines about
    the fake guild are kept out of the log (_QuietFakeGuild).

    Returns {"started", "finished" (ISO 8601, UTC), "runs", "cases": [{"id",
    "kind", "title", "passed" (runs that passed), "runs" (runs made),
    "failures": ["run N: reason. Answer: …"]}], "passed" (cases whose every
    run passed), "total" (cases), "requests" (sent), "tokens": {"input",
    "output", "cache_read", "cache_write", "searches"}, "cost" (USD, None if
    a model has no price), "stopped" (None, or why the run stopped early)}.
    Tokens and cost come from the usage statistics, so they count only
    requests that went through llm.ask."""
    llm = importlib.import_module("cogs.llm")
    if ask is None:
        ask = llm.ask
    cases = select(cases, kinds)
    started = time.time()
    state = _State(ask, llm, len(cases) * runs, progress, on_request)
    before = _usage_totals(llm)
    results = {c["id"]: [None] * runs for c in cases}
    made = {c["id"]: 0 for c in cases}
    gate = asyncio.Semaphore(max(1, concurrency))
    logger.info("Evals: run started, %d cases x %d runs", len(cases), runs)

    async def one(case, number):
        async with gate:
            try:
                failure = await _run_once(case, state)
            except _Stopped:
                return
            except Exception:
                logger.exception("Evals: case %s failed to run", case["id"])
                failure = "error while running the case"
            made[case["id"]] += 1
            results[case["id"]][number] = failure if failure is None else _bounded(f"run {number + 1}: {failure}")
            state.step()

    quiet = _QuietFakeGuild()
    chat_logger = logging.getLogger("cogs.chat")
    chat_logger.addFilter(quiet)
    try:
        await asyncio.gather(*(one(case, number) for case in cases for number in range(runs)))
    finally:
        chat_logger.removeFilter(quiet)
    tokens, cost = _spent(llm, before, _usage_totals(llm))
    entries = []
    for case in cases:
        n = made[case["id"]]
        failures = [r for r in results[case["id"]] if r is not None]
        entries.append({
            "id": case["id"], "kind": case["kind"], "title": case["title"],
            "passed": n - len(failures), "runs": n, "failures": failures,
        })
    result = {
        "started": _iso(started),
        "finished": _iso(time.time()),
        "runs": runs,
        "cases": entries,
        "passed": sum(1 for e in entries if e["runs"] == runs and not e["failures"]),
        "total": len(entries),
        "requests": state.requests,
        "tokens": tokens,
        "cost": cost,
        "stopped": STOP_REASON if state.stopped else None,
    }
    logger.info(
        "Evals: run finished, %d of %d cases passed, %d requests%s",
        result["passed"], result["total"], state.requests, " (stopped early)" if state.stopped else "",
    )
    return result


def retry_seconds(finished_iso, cooldown: float, now: float | None = None) -> int:
    """Seconds left of `cooldown` after a run that finished at `finished_iso`
    (as run() writes it); 0 when over or unreadable."""
    try:
        finished = datetime.fromisoformat(finished_iso).timestamp()
    except (TypeError, ValueError):
        return 0
    left = cooldown - ((time.time() if now is None else now) - finished)
    return max(0, min(int(cooldown), math.ceil(left)))
