"""Story game: the server plays one story together, Kurisu narrates. One
chapter per day, members vote on how it goes on. Design: docs/story-design.md.

This file so far holds the rules of the game as pure functions over the stored
data (schedule, votes, proposals, cast, chapter acceptance) and the cog's
skeleton. Commands, buttons, the timer and the model requests build on them."""
import logging
import random
import re
import unicodedata
from datetime import datetime, time as clock, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from discord.ext import commands

from .management import _toggle_membership, cog_enabled
from .storage import backfill_defaults, data_path, load_json, save_json_atomic

logger = logging.getLogger(__name__)

STORY_FILE = data_path("story.json")

try:
    STORY_TZ = ZoneInfo("Europe/Berlin")
except ZoneInfoNotFoundError:
    # Same fallback as reminders: wall-clock times as UTC rather than no cog.
    logger.warning("Story: Europe/Berlin timezone unavailable, round times fall back to UTC")
    STORY_TZ = timezone.utc

# Deferred-config convention: module constants, no live config command.
ROUNDS_DEFAULT = 8
ROUNDS_MIN = 3
ROUNDS_MAX = 10
POST_TIME = clock(12, 0)
PROPOSAL_TIME = clock(16, 0)
CLOSE_TIME = clock(22, 0)
# A round is only posted while this much voting time is left before
# CLOSE_TIME, and a round resumed after a pause is extended to have it. A bot
# that comes back at 21:50 must not open and close a round nobody saw: two
# rounds without votes pause the season.
MIN_VOTING_SECONDS = 4 * 60 * 60
NARRATOR_STREAK_PAUSE = 2

VOTE_BITS = 20
PROPOSALS_ENABLED = True
PROPOSAL_MAX_CHARS = 120

CAST_SIZE = 6
CAST_MAX = 10

OPTION_KEYS = ("A", "B", "C")
PROPOSAL_KEY = "D"
RISK_TENSION = {"low": 0, "mid": 1, "high": 2}
RISKS = tuple(RISK_TENSION)
# A member's proposal carries no risk of the model's; it counts as the middle.
PROPOSAL_RISK = "mid"
TENSION_MAX = 10

CHAPTER_MIN_WORDS = 100
CHAPTER_MAX_WORDS = 400
CHAPTER_MAX_CHARS = 4000  # an embed description holds 4096
OPTION_TITLE_MAX = 60     # a button label holds 80
OPTION_TEXT_MAX = 200
CHANGE_FIELDS = ("add_items", "remove_items", "add_characters", "add_flags", "remove_flags")
STATE_CHANGE_MAX = 5
STATE_ENTRY_CHARS = 60
STATE_LIST_MAX = 12
NAME_MIN_CHARS = 3


# --- Stored data ---------------------------------------------------------------

# A guild's stored fields: what makes the default (None for a field that
# starts out empty, as null) and the type a value must have.
_GUILD_FIELDS = {
    "channel_id": (None, int), "season": (None, dict), "next_draft": (None, dict),
    "optout": (list, list), "optin_override": (list, list), "seasons": (int, int),
}


def _default_guild() -> dict:
    # Built anew each time: backfill_defaults assigns by reference, and two
    # guilds must not share one list.
    return {key: make() if make else None for key, (make, _) in _GUILD_FIELDS.items()}


def guild_story(store: dict, guild_id) -> dict:
    """The guild's entry in the store, created or completed as needed. A
    value of the wrong type (a hand-edited file) is reset, not kept."""
    entry = store.setdefault(str(guild_id), {})
    if not isinstance(entry, dict):
        entry = store[str(guild_id)] = {}
    for key, (make, kind) in _GUILD_FIELDS.items():
        if key in entry and type(entry[key]) is not kind and not (entry[key] is None and make is None):
            del entry[key]
    return backfill_defaults(entry, _default_guild())


def empty_state() -> dict:
    return {"items": [], "characters": [], "flags": [], "tension": 0}


def new_season(guild_data: dict, *, rounds: int = ROUNDS_DEFAULT, tone: str | None = None) -> dict:
    """A season waiting for its bible ("setup"); it replaces the guild's last
    one. `rounds` counts the rounds with a vote: the chapter after the last
    vote is the ending."""
    guild_data["seasons"] += 1
    season = {
        "id": guild_data["seasons"],
        "status": "setup",
        "pause_reason": None,
        "rounds_total": max(ROUNDS_MIN, min(ROUNDS_MAX, rounds)),
        "tone": tone,
        "cast": {},
        "bible": None,
        "current_node": None,
        "next_node": 1,
        "nodes": {},
    }
    guild_data["season"] = season
    guild_data["next_draft"] = None
    return season


def current_node(season: dict) -> dict | None:
    return season["nodes"].get(season["current_node"]) if season["current_node"] else None


def path_nodes(season: dict) -> list:
    """The chapters of the current path, first to newest. v1 walks one path;
    the parent links are what a later rewind needs."""
    path, node = [], current_node(season)
    while node is not None:
        path.append(node)
        node = season["nodes"].get(node["parent"]) if node["parent"] else None
    return path[::-1]


def next_round(season: dict) -> int:
    node = current_node(season)
    return 1 if node is None else node["round"] + 1


def is_final_round(season: dict, round_no: int) -> bool:
    """The ending: the chapter after the last vote, posted without options."""
    return round_no > season["rounds_total"]


# --- Schedule --------------------------------------------------------------------

def _local(ts: float, tz) -> datetime:
    return datetime.fromtimestamp(ts, tz)


def _at(day, at: clock, tz) -> float:
    return datetime.combine(day, at, tzinfo=tz).timestamp()


def _voting_close(now: float, tz) -> float | None:
    """Today's CLOSE_TIME if it leaves MIN_VOTING_SECONDS from now, else None."""
    closes = _at(_local(now, tz).date(), CLOSE_TIME, tz)
    return closes if closes - now >= MIN_VOTING_SECONDS else None


def can_post(now: float, *, last_day: str | None, final: bool = False, tz=STORY_TZ) -> bool:
    """Whether the next chapter may be posted now: on a later day than the
    last round closed (`last_day`, ISO date, None before the first chapter),
    from POST_TIME on, and with MIN_VOTING_SECONDS left before CLOSE_TIME. The
    ending has no vote and needs no voting time."""
    local = _local(now, tz)
    if last_day is not None and local.date().isoformat() <= last_day:
        return False
    if local.time() < POST_TIME:
        return False
    return final or _voting_close(now, tz) is not None


def round_times(now: float, tz=STORY_TZ) -> dict:
    """The deadlines of a round posted now. Posted after PROPOSAL_TIME, the
    round has no proposal window and so no option D."""
    day = _local(now, tz).date()
    return {
        "opens_at": now,
        "proposal_at": max(now, _at(day, PROPOSAL_TIME, tz)),
        "closes_at": _at(day, CLOSE_TIME, tz),
    }


def extend_deadline(node: dict, now: float, tz=STORY_TZ) -> bool:
    """After a pause: gives an open round its voting time back if less than
    MIN_VOTING_SECONDS is left, by closing at the next CLOSE_TIME that leaves
    that much. Votes stay. True if the deadline moved."""
    if node["phase"] != "open" or node["closes_at"] - now >= MIN_VOTING_SECONDS:
        return False
    tomorrow = _local(now, tz).date() + timedelta(days=1)
    node["closes_at"] = _voting_close(now, tz) or _at(tomorrow, CLOSE_TIME, tz)
    return True


def due_step(guild_data: dict, now: float, tz=STORY_TZ) -> str | None:
    """The one step the timer should take for this guild now, or None:
    "generate" (write the next chapter into next_draft), "post", "proposal"
    (draw option D), "close", "choose", "resolve", "finish". Every step is
    saved before the next one is due, so a restart continues where it was."""
    season = guild_data.get("season")
    if not season or season["status"] != "running":
        return None
    node, draft = current_node(season), guild_data.get("next_draft")
    if node is not None:
        if node["phase"] == "open":
            if now >= node["closes_at"]:
                return "close"
            if not node["proposal_done"] and now >= node["proposal_at"]:
                return "proposal"
            return None
        if node["phase"] == "closed":
            if node["chosen"] is None:
                return "choose"
            return "generate" if draft is None else "resolve"
        if not node["options"]:
            return "finish"
    if draft is None:
        return "generate"
    # The day the round really closed, which after downtime is later than planned.
    last_day = None if node is None else _local(node["closed_at"], tz).date().isoformat()
    return "post" if can_post(now, last_day=last_day, final=not draft["options"], tz=tz) else None


# --- Chapters ----------------------------------------------------------------------

# Mentions (<@id>, <@&id>, <#id>), custom emoji, @everyone/@here.
_MENTION = re.compile(r"<(?:[@#]|a?:)|@everyone|@here", re.IGNORECASE)
_LINK = re.compile(r"https?://|www\.|discord\.gg/", re.IGNORECASE)


def _plain(text: str) -> str:
    """NFKC-normalised, without invisible format characters and lone
    surrogates (as chat._plain), so a rule can't be dodged with look-alikes."""
    text = unicodedata.normalize("NFKC", text or "")
    return "".join(ch for ch in text if unicodedata.category(ch) not in ("Cf", "Cs"))


def _one_line(text: str) -> str:
    return " ".join(_plain(text).split())


# Too common in prose to be told from a name: a member called "Der" must not
# block every chapter (two refused chapters pause the season).
_COMMON_WORDS = frozenset(
    "der die das den dem des und oder aber ein eine einen einem einer ist war sind nicht mit von für auf "
    "aus bei nach sie ich wir ihr man sich auch noch nur wie was wer als the and you not for are".split()
)


def name_hits(text: str, names) -> list:
    """The `names` that `text` contains as a whole word, case folded, also
    with a genitive s ("Rins Hut"). A name is compared without decoration
    around it ("✨Rin✨", "@Rin") and with single spaces, as the text is.
    Ignored: names shorter than NAME_MIN_CHARS and the commonest words."""
    folded = _one_line(text).casefold()
    hits = []
    for name in names:
        if not isinstance(name, str):
            continue
        key = re.sub(r"^\W+|\W+$", "", _one_line(name).casefold())
        if len(key) < NAME_MIN_CHARS or key in _COMMON_WORDS:
            continue
        if re.search(r"(?<!\w)" + re.escape(key) + r"(?:['’]?s)?(?!\w)", folded):
            hits.append(name)
    return hits


def scrub_state(state: dict, names) -> dict:
    """`state` without the entries that name one of `names`: a member who
    left must not be carried on in the snapshot the next prompt is built on."""
    cleaned = dict(state)
    for field in ("items", "characters", "flags"):
        cleaned[field] = [entry for entry in state[field] if not name_hits(entry, names)]
    return cleaned


def _accept_changes(raw) -> dict | None:
    """The model's state changes with every list clipped, or None when a
    field is missing or not a list of strings. Over-long lists and entries
    are cut, not refused: a retry costs a whole chapter."""
    changes = {}
    for field in CHANGE_FIELDS:
        values = getattr(raw, field, None)
        if not isinstance(values, (list, tuple)) or not all(isinstance(v, str) for v in values):
            return None
        cleaned = [_one_line(v)[:STATE_ENTRY_CHARS] for v in values]
        changes[field] = [v for v in cleaned if v][:STATE_CHANGE_MAX]
    return changes


def accept_chapter(result, *, final: bool = False, blocked_names=()) -> tuple[dict | None, str]:
    """The model's chapter as ({"chapter", "options", "changes"}, "ok"), or
    (None, why): "shape", "length", "options", "state", "markup" (a mention or
    link) or "names" (a name from `blocked_names`: members who opted out or
    were taken out of the cast). The shape is checked here too, not left to
    the schema. `final`: the ending, which must come without options."""
    chapter = getattr(result, "chapter", None)
    raw_options = getattr(result, "options", None)
    if not isinstance(chapter, str) or not isinstance(raw_options, (list, tuple)):
        return None, "shape"
    chapter = chapter.strip()
    if not CHAPTER_MIN_WORDS <= len(chapter.split()) <= CHAPTER_MAX_WORDS or len(chapter) > CHAPTER_MAX_CHARS:
        return None, "length"
    if len(raw_options) != (0 if final else len(OPTION_KEYS)):
        return None, "options"
    options, titles = [], set()
    for key, raw in zip(OPTION_KEYS, raw_options):
        title, text, risk = (getattr(raw, name, None) for name in ("title", "text", "risk"))
        if not isinstance(title, str) or not isinstance(text, str) or risk not in RISKS:
            return None, "options"
        title, text = _one_line(title), _one_line(text)
        if not title or not text or len(title) > OPTION_TITLE_MAX or len(text) > OPTION_TEXT_MAX:
            return None, "options"
        if title.casefold() in titles:
            return None, "options"
        titles.add(title.casefold())
        options.append({"key": key, "title": title, "text": text, "risk": risk})
    changes = _accept_changes(getattr(result, "state_changes", None))
    if changes is None:
        return None, "state"
    shown = "\n".join([chapter] + [f"{o['title']}\n{o['text']}" for o in options])
    if _MENTION.search(shown) or _LINK.search(shown):
        return None, "markup"
    carried = "\n".join(entry for values in changes.values() for entry in values)
    if name_hits(shown + "\n" + carried, blocked_names):
        return None, "names"
    return {"chapter": chapter, "options": options, "changes": changes}, "ok"


def next_state(state: dict, changes: dict, risk: str | None = None) -> dict:
    """The snapshot for the next chapter: `state` with the model's changes,
    and the tension raised by the risk of the option that led here. Code
    keeps the tension, the model only names a risk per option."""
    def merged(current, add, remove=()):
        gone = {entry.casefold() for entry in remove}
        kept = [entry for entry in current if entry.casefold() not in gone]
        known = {entry.casefold() for entry in kept}
        for entry in add:
            if entry.casefold() not in known:
                kept.append(entry)
                known.add(entry.casefold())
        return kept[-STATE_LIST_MAX:]

    return {
        "items": merged(state["items"], changes["add_items"], changes["remove_items"]),
        "characters": merged(state["characters"], changes["add_characters"]),
        "flags": merged(state["flags"], changes["add_flags"], changes["remove_flags"]),
        "tension": min(TENSION_MAX, state["tension"] + RISK_TENSION.get(risk, 0)),
    }


def make_draft(season: dict, accepted: dict, *, served_by: str | None = None, blocked_names=()) -> dict:
    """The next chapter as a node, not yet part of the tree (it waits in the
    guild's next_draft until it is posted). `accepted` comes from
    accept_chapter; `blocked_names` are scrubbed from the inherited state."""
    parent = current_node(season)
    risk, before = None, empty_state()
    if parent is not None:
        risk = next((o["risk"] for o in parent["options"] if o["key"] == parent["chosen"]), None)
        before = scrub_state(parent["state"], blocked_names)
    node_id = f"n{season['next_node']}"
    season["next_node"] += 1
    return {
        "id": node_id,
        "parent": None if parent is None else parent["id"],
        "round": next_round(season),
        "chapter": accepted["chapter"],
        "options": [dict(option) for option in accepted["options"]],
        "state": next_state(before, accepted["changes"], risk),
        "served_by": served_by,
        "phase": "draft",
        "opens_at": None, "proposal_at": None, "closes_at": None, "closed_at": None,
        "proposals": {}, "proposal": None, "proposal_done": False,
        "votes": {}, "paid": [], "tally": None, "voters": None,
        "chosen": None, "chosen_by": None,
        "message_id": None,
    }


def post_draft(guild_data: dict, now: float, tz=STORY_TZ) -> dict:
    """Makes next_draft the current chapter and opens its vote. The ending
    has no vote: it is resolved at once."""
    season, node = guild_data["season"], guild_data["next_draft"]
    node.update(round_times(now, tz))
    if node["options"]:
        node["phase"] = "open"
    else:
        node.update(phase="resolved", proposal_done=True, closes_at=now, closed_at=now)
    season["nodes"][node["id"]] = node
    season["current_node"] = node["id"]
    guild_data["next_draft"] = None
    return node


# --- Votes -----------------------------------------------------------------------

def votable_node(guild_data: dict, now: float) -> dict | None:
    """The round members may vote and propose in right now, or None: the
    season must be running (a pause holds the round) and the round open and
    before its deadline. The one gate for buttons and /story vorschlag."""
    season = guild_data.get("season")
    if not season or season["status"] != "running":
        return None
    node = current_node(season)
    return node if node is not None and _accepts(node, now) else None


def _accepts(node: dict, now: float, until: str = "closes_at") -> bool:
    """Whether the round still takes votes (or, with until="proposal_at",
    proposals) at `now`: open and before that deadline. The deadline counts
    even while the timer has not acted on it yet."""
    return node["phase"] == "open" and now < node[until]


def cast_vote(node: dict, user_id: int, key: str, now: float) -> str:
    """Records a vote; the last one counts. "ok", "changed", "same", "closed"
    or "unknown" (no such option, e.g. a removed option D)."""
    if not _accepts(node, now):
        return "closed"
    if key not in {option["key"] for option in node["options"]}:
        return "unknown"
    before = node["votes"].get(str(user_id))
    if before == key:
        return "same"
    node["votes"][str(user_id)] = key
    return "changed" if before else "ok"


def pay_once(node: dict, user_id: int, now: float) -> bool:
    """True the first time a member takes part in this round, and never
    again: who was paid is kept apart from the votes, which can be voided
    (option D removed) and cast anew. Never after the deadline, even while
    the timer has not closed the round yet."""
    if not _accepts(node, now) or user_id in node["paid"]:
        return False
    node["paid"].append(user_id)
    return True


def tally(node: dict) -> dict:
    """Votes per option the round still has."""
    if node["votes"] is None:
        return dict(node["tally"])
    counts = {option["key"]: 0 for option in node["options"]}
    for key in node["votes"].values():
        if key in counts:
            counts[key] += 1
    return counts


def choose(node: dict, seed: str) -> tuple[str, str]:
    """The round's outcome as (option key, how): "vote"; "tie", drawn among
    the leaders with `seed` so the log can reproduce it; "narrator" when
    nobody voted (the first low-risk option, else the first)."""
    counts = tally(node)
    top = max(counts.values())
    if top == 0:
        calm = next((o["key"] for o in node["options"] if o["risk"] == "low"), node["options"][0]["key"])
        return calm, "narrator"
    leaders = [key for key, count in counts.items() if count == top]
    if len(leaders) == 1:
        return leaders[0], "vote"
    return random.Random(seed).choice(leaders), "tie"


def close_round(node: dict, now: float) -> None:
    node["phase"], node["closed_at"] = "closed", now
    node["proposals"] = {}


def set_chosen(node: dict, seed: str) -> None:
    node["chosen"], node["chosen_by"] = choose(node, seed)


def choose_round(season: dict, seed: str) -> bool:
    """Decides the current round. True if that paused the season: the
    narrator had to choose for the NARRATOR_STREAK_PAUSE-th round in a row.
    Asked only here, once per round, so resuming does not pause again; a
    further round without votes does."""
    node = current_node(season)
    set_chosen(node, seed)
    if node["chosen_by"] == "narrator" and narrator_streak(season) >= NARRATOR_STREAK_PAUSE:
        pause(season, "no_votes")
        return True
    return False


def pause(season: dict, reason: str) -> None:
    season["status"], season["pause_reason"] = "paused", reason


def resume(season: dict, now: float, tz=STORY_TZ) -> bool:
    """Continues a paused season; an open round gets its voting time back
    (extend_deadline). False if the season was not paused."""
    if season["status"] != "paused":
        return False
    season["status"], season["pause_reason"] = "running", None
    node = current_node(season)
    if node is not None:
        extend_deadline(node, now, tz)
    return True


def resolve_round(node: dict) -> None:
    """The round is done once the next chapter is written and waits."""
    node["phase"] = "resolved"


def narrator_streak(season: dict) -> int:
    """How many rounds in a row, up to the newest decided one, nobody voted."""
    streak = 0
    for node in reversed(path_nodes(season)):
        if node["chosen_by"] is None:
            continue
        if node["chosen_by"] != "narrator":
            break
        streak += 1
    return streak


def reduce_votes(season: dict) -> None:
    """At the end of a season, or when it is cut short: who voted for what
    goes, the count per option and the list of who took part stay."""
    for node in season["nodes"].values():
        if node["votes"] is None:
            continue
        node["tally"] = tally(node)
        node["voters"] = sorted({int(uid) for uid in node["votes"]} | set(node["paid"]))
        node["votes"], node["paid"], node["proposals"] = None, None, {}


def finish_season(guild_data: dict, now: float) -> None:
    """The season's end, also when a mod cuts it short: a round still open
    is closed without a choice, so its buttons and proposals stop working,
    and a chapter written but not posted is dropped."""
    season = guild_data["season"]
    guild_data["next_draft"] = None
    for node in season["nodes"].values():
        if node["phase"] == "open":
            close_round(node, now)
    season["status"], season["pause_reason"] = "finished", None
    reduce_votes(season)


# --- Proposals -------------------------------------------------------------------

_PROPOSAL_MARKUP = re.compile(r"[*_~`|>#\[\]\\]")


def proposal_error(text: str, blocked_names=()) -> str | None:
    """Why a proposal breaks the hard rules, or None: "empty", "long",
    "mention", "link", "markup", "names" (it names a member who must not
    appear: option D is as public as a chapter). Checked on the text as
    clean_proposal returns it."""
    if not text:
        return "empty"
    if len(text) > PROPOSAL_MAX_CHARS:
        return "long"
    if _MENTION.search(text):
        return "mention"
    if _LINK.search(text):
        return "link"
    if _PROPOSAL_MARKUP.search(text):
        return "markup"
    if name_hits(text, blocked_names):
        return "names"
    return None


def clean_proposal(text: str) -> str:
    return _one_line(text)


def _clip_title(text: str) -> str:
    """A proposal as an option's title: a button label has little room."""
    return text if len(text) <= OPTION_TITLE_MAX else text[:OPTION_TITLE_MAX - 1].rstrip() + "…"


def submit_proposal(node: dict, user_id: int, text: str, now: float) -> str:
    """Keeps a proposal that passed the hard rules until it is judged. "ok",
    "closed" (no window any more) or "twice": one per member and round, a
    refused one included, so the check can't be probed."""
    if not PROPOSALS_ENABLED or node["proposal_done"] or not _accepts(node, now, "proposal_at"):
        return "closed"
    if str(user_id) in node["proposals"]:
        return "twice"
    node["proposals"][str(user_id)] = {"text": text, "ok": None}
    return "ok"


def judge_proposal(node: dict, user_id: int, ok: bool, now: float) -> bool:
    """Records the check's verdict. False if it came too late: the window
    closed while the check ran (the proposal is dropped then, also when the
    timer has not drawn option D yet)."""
    entry = node["proposals"].get(str(user_id))
    if entry is None:
        return False
    if now >= node["proposal_at"]:
        del node["proposals"][str(user_id)]
        return False
    entry["ok"] = bool(ok)
    return True


def withdraw_proposal(node: dict, user_id: int) -> None:
    """Forgets a proposal whose check failed to run, so the member can
    send it again."""
    node["proposals"].pop(str(user_id), None)


def draw_proposal(node: dict, seed: str) -> dict | None:
    """Ends the proposal window: one approved proposal, drawn with `seed`,
    becomes option D. The others are dropped. None if there is none. A
    proposal that reads like an option the round already has is left out:
    two buttons with one label can't be told apart."""
    taken = {option["title"].casefold() for option in node["options"]}
    approved = sorted(
        (uid, entry["text"], _clip_title(entry["text"]))
        for uid, entry in node["proposals"].items() if entry["ok"] is True
    )
    approved = [row for row in approved if row[2].casefold() not in taken]
    node["proposal_done"], node["proposals"] = True, {}
    if not PROPOSALS_ENABLED or not approved:
        return None
    uid, text, title = random.Random(seed).choice(approved)
    node["proposal"] = {"by": int(uid), "text": text}
    node["options"].append({"key": PROPOSAL_KEY, "title": title, "text": text, "risk": PROPOSAL_RISK})
    return node["proposal"]


def remove_proposal(node: dict) -> bool:
    """A mod strikes option D; the votes for it lapse (those members may vote
    again, without being paid twice). Only while the round is open: later
    the option may already be the outcome."""
    if node["phase"] != "open" or node["proposal"] is None:
        return False
    node["proposal"] = None
    node["options"] = [option for option in node["options"] if option["key"] != PROPOSAL_KEY]
    node["votes"] = {uid: key for uid, key in node["votes"].items() if key != PROPOSAL_KEY}
    return True


# --- Cast and voting rights ------------------------------------------------------

def may_vote(role_ids, target_role_id) -> bool:
    """Only verified members vote and propose: those with the verification
    cog's target role. A server without one lets everyone vote."""
    return target_role_id is None or target_role_id in role_ids


def excluded_ids(guild_data: dict, chat_optout=()) -> set:
    """Members who must not appear in the story: opted out here, or opted
    out of chat's memory without opting back in for the story."""
    override = set(guild_data["optin_override"])
    return set(guild_data["optout"]) | {uid for uid in chat_optout if uid not in override}


def set_optout(guild_data: dict, user_id: int, out: bool, *, chat_out: bool = False) -> None:
    """A member's own choice. Opting in while opted out of chat's memory
    needs the override, which lifts that opt-out for the story only."""
    _toggle_membership(guild_data["optout"], user_id, out)
    _toggle_membership(guild_data["optin_override"], user_id, not out and chat_out)


def pick_cast(members, *, active=(), excluded=(), size: int = CAST_SIZE, seed: str) -> list:
    """The cast at the start of a season: `active` members first (most
    active first), the rest drawn with `seed`. `members` is [(user id,
    is_bot)] of the current members; bots and `excluded` never play."""
    pool = {uid for uid, is_bot in members if not is_bot and uid not in excluded}
    chosen = list(dict.fromkeys(uid for uid in active if uid in pool))
    rest = sorted(pool.difference(chosen))
    random.Random(seed).shuffle(rest)
    return (chosen + rest)[:size]


def add_cast(season: dict, user_id: int, name: str, round_no: int) -> bool:
    """Adds a member with the next free role of the bible. False if they
    are (or were) in the cast, the cast is full, or no role is left. A role
    is never handed on, and nobody returns under a second one."""
    cast = season["cast"]
    if str(user_id) in cast or sum(1 for entry in cast.values() if entry["left"] is None) >= CAST_MAX:
        return False
    taken = {entry["role"] for entry in cast.values()}
    role = next((r for r in (season["bible"] or {}).get("roles", ()) if r not in taken), None)
    if role is None:
        return False
    cast[str(user_id)] = {"name": name, "role": role, "since": round_no, "left": None}
    return True


def leave_cast(season: dict, user_id: int, round_no: int) -> bool:
    """Marks a member as leaving after `round_no`, the newest chapter
    posted: `left` is the round whose chapter writes the character out,
    later ones never mention it. Use take_out, which also handles a chapter
    already written."""
    entry = season["cast"].get(str(user_id))
    if entry is None or entry["left"] is not None:
        return False
    entry["left"] = round_no + 1
    return True


def take_out(guild_data: dict, user_id: int) -> bool:
    """Takes a member out of the running story (their opt-out or a mod).
    False if they are not playing. A chapter that is written but not posted
    is thrown away and written again, since it still uses the character as
    if nothing happened; the timer does that on its next step. Before the
    first chapter is posted the member simply was never in the cast. A
    request for a chapter that is under way while this runs must be checked
    again when it returns."""
    season = guild_data["season"]
    if not season or season["status"] == "finished":
        return False
    node = current_node(season)
    if node is None:
        if season["cast"].pop(str(user_id), None) is None:
            return False
    elif not leave_cast(season, user_id, node["round"]):
        return False
    guild_data["next_draft"] = None
    return True


def cast_view(season: dict, round_no: int) -> tuple[list, list]:
    """Who the chapter of `round_no` may use, and who leaves in it: two lists
    of (user id, name, role)."""
    playing, leaving = [], []
    for uid, entry in season["cast"].items():
        row = (int(uid), entry["name"], entry["role"])
        if entry["left"] is None:
            playing.append(row)
        elif entry["left"] == round_no:
            leaving.append(row)
    return playing, leaving


# --- Cog -------------------------------------------------------------------------

class Story(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.data = load_json(STORY_FILE)

    def _save(self):
        save_json_atomic(STORY_FILE, self.data)

    def _guild(self, guild_id) -> dict:
        return guild_story(self.data, guild_id)

    async def cog_check(self, ctx):
        return ctx.guild is None or cog_enabled(self.bot, ctx.guild.id, "story")


async def setup(bot):
    await bot.add_cog(Story(bot))
