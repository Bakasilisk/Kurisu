"""Offline check of the story game's Discord side (cogs/story.py): the
messages, the vote button and its click, the timer and the pause notices,
with fake Discord objects and a fake model. No Discord, no model."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _setup import *
import datetime, json, logging
import discord
from discord.ext import tasks
logging.disable(logging.CRITICAL)  # the failures played through here are logged by design
from cogs import economy, llm, story
story.STORY_FILE = os.path.join(TMP, "story_discord_test.json")
story.STATS_DB = os.path.join(TMP, "stats_discord_test.db")
story.CHAT_MEMORY_FILE = os.path.join(TMP, "chat_memory_discord_test.json")
story.PERSONA_PATH = os.path.join(TMP, "no_persona.md")
story.VERIFICATION_FILE = os.path.join(TMP, "verification_test.json")
story.MODLOG_FILE = os.path.join(TMP, "mod_log_test.json")
economy.ECONOMY_FILE = os.path.join(TMP, "economy_story_test.json")
llm.QUOTA_FILE = os.path.join(TMP, "story_discord_usage_test.json"); llm._usage.clear(); llm.STATS_FILE = os.path.join(TMP, "story_discord_stats_test.json"); llm._stats.clear()
NS = types.SimpleNamespace
fails = 0
def ok(c, l):
    global fails
    if not c: fails += 1; print("FAIL", l)

def at(day, hour, minute=0):
    return datetime.datetime(2026, 12, day, hour, minute, tzinfo=story.STORY_TZ).timestamp()

# The cog reads the clock itself; here it stands still and is moved by hand.
NOW = at(10, 3)
story.time = NS(time=lambda: NOW, strftime=time.strftime, gmtime=time.gmtime)

WORDS = " ".join(["Wort"] * 150)
def opt(title, risk="mid", text="Was dann geschieht."): return NS(title=title, text=text, risk=risk)
def chapter(text=WORDS, options=None, final=False):
    if options is None: options = [] if final else [opt("Tür öffnen", "low"), opt("Warten"), opt("Fliehen", "high")]
    return NS(chapter=text, options=options, state_changes=NS(**{f: [] for f in story.CHANGE_FIELDS}))
ROLES = [f"die Rolle {i}" for i in range(story.BIBLE_ROLES)]
BIBLE = story.accept_bible(NS(premise="Eine Stadt.", beats=["Der Fund.", "Der Verrat.", "Die Flucht."], ending="Sie bleibt.", tone="Trocken.", roles=list(ROLES)))[0]

# The model: every request is recorded, the answers are queued. An answer may
# be a function, a coroutine (awaited while the request "waits") or an exception.
calls, answers = [], []
async def fake_ask(**kw):
    calls.append(kw); llm.last_usage.clear(); llm.last_usage.update(served_by="m", input_tokens=1, output_tokens=1)
    answer = answers.pop(0)
    if callable(answer): answer = answer()
    if asyncio.iscoroutine(answer): answer = await answer
    if isinstance(answer, Exception): raise answer
    return answer
llm.ask = fake_ask
def run(coro): return asyncio.run(coro)

def refused(cls=discord.HTTPException, status=500): return cls(NS(status=status, reason="x"), "refused")
NONE = discord.AllowedMentions.none().to_dict()
pinged = []  # every send or edit that could ping
def no_pings(kw):
    if kw.get("allowed_mentions") is None or kw["allowed_mentions"].to_dict() != NONE: pinged.append(kw)

# ---- fake Discord ----
class Chan(discord.TextChannel):
    """A text channel that records what is sent and edited; `fail` and
    `edit_fail` queue errors, `on_send` runs once while a send waits, and
    with `slow` a send gives the event loop a few turns, as a real one does."""
    def __init__(self, id, perms=True):
        self.id, self.perms, self.sent, self.edits, self.fail, self.edit_fail, self.on_send, self.next_id = id, perms, [], [], [], [], None, id * 1000
        self.slow = False
    def permissions_for(self, who):
        return NS(view_channel=self.perms, send_messages=self.perms, embed_links=self.perms, read_message_history=self.perms)
    async def send(self, content=None, **kw):
        no_pings(kw)
        if self.on_send: hook, self.on_send = self.on_send, None; hook()
        if self.slow:
            for _ in range(5): await asyncio.sleep(0)
        if self.fail: raise self.fail.pop(0)
        self.next_id += 1
        self.sent.append(dict(kw, content=content, id=self.next_id))
        return NS(id=self.next_id)
    def get_partial_message(self, mid): return Partial(self, mid)
class Partial:
    def __init__(self, channel, mid): self.channel, self.mid = channel, mid
    async def edit(self, **kw):
        no_pings(kw)
        if self.channel.edit_fail: raise self.channel.edit_fail.pop(0)
        self.channel.edits.append(dict(kw, id=self.mid))
    async def delete(self):
        if self.channel.edit_fail: raise self.channel.edit_fail.pop(0)
        self.channel.deleted = getattr(self.channel, "deleted", []) + [self.mid]
class Mem(discord.Member):
    id = roles = bot = display_name = name = global_name = None
    def __init__(self, id, name, roles=(), bot=False):
        self.id, self.display_name, self.name, self.roles, self.bot = id, name, name.lower(), [NS(id=r) for r in roles], bot
class Guild:
    def __init__(self, id, channels, members):
        self.id, self.channels, self.member_map, self.me = id, {c.id: c for c in channels}, members, NS(id=999)
    @property
    def members(self): return list(self.member_map.values())
    def get_channel(self, cid): return self.channels.get(cid)
    def get_member(self, uid): return self.member_map.get(uid)
class Bot:
    def __init__(self, guilds=(), **cogs): self.guilds, self.cogs, self.dynamic = list(guilds), cogs, []
    def get_cog(self, name): return self.cogs.get(name)
    def add_dynamic_items(self, *items): self.dynamic += items
    def remove_dynamic_items(self, *items): self.dynamic = [i for i in self.dynamic if i not in items]
    async def wait_until_ready(self): pass
def switched_off(*keys): return NS(is_cog_enabled=lambda gid, key: key not in keys)

def write(path, data):
    with open(path, "w") as f: f.write(data if isinstance(data, str) else json.dumps(data))
def clear(path):
    if os.path.exists(path): os.remove(path)
def stored(): return json.load(open(story.STORY_FILE))["1"]

def setup_cog(rounds=2, draft=False, modlog=False):
    clear(story.MODLOG_FILE); clear(story.VERIFICATION_FILE); clear(story.CHAT_MEMORY_FILE); clear(economy.ECONOMY_FILE)
    chan, log = Chan(30), Chan(40)
    members = {uid: Mem(uid, name) for uid, name in ((101, "Rin"), (102, "Max"), (103, "Kai"), (104, "Ida"), (105, "Ole"))}
    members[107] = Mem(107, "Robo", bot=True)
    guild = Guild(1, [chan, log], members)
    cog = story.Story(Bot([guild]))
    cog.data.clear()
    g = cog._guild(1); g["channel_id"] = 30
    s = story.new_season(g); s["rounds_total"] = rounds; story.set_bible(s, BIBLE); s["status"] = "running"
    story.add_cast(s, 101, "Rin", 1)
    if draft: story.keep_draft(g, story.accept_chapter(chapter())[0])
    if modlog: write(story.MODLOG_FILE, {"1": 40})
    return cog, guild, g, s, chan, log

def tick(cog, guild, day, hour, minute=0, *, before=None):
    """One timer step at that time, the chapter task it starts awaited."""
    global NOW
    NOW = at(day, hour, minute)
    async def go():
        if before: before()
        await cog._tick(guild, NOW)
        task = cog._tasks.get(guild.id)
        if task is not None: await task
    run(go())

def buttons(sent): return None if sent["view"] is None else [(b.item.label, b.custom_id) for b in sent["view"].children]
def footer(sent): return sent["embed"].footer.text

class Resp:
    def __init__(self): self.sent = []
    async def send_message(self, text, ephemeral=False, **kw):
        no_pings(kw)
        self.sent.append((text, ephemeral))
def click(cog, user, key, *, season_id=1, node_id="n1", guild=None, minute=0, hour=13, day=10):
    global NOW
    NOW = at(day, hour, minute)
    inter = NS(guild=guild if guild is not None else GUILD, user=user, client=cog.bot, response=Resp())
    run(cog.vote(inter, season_id, node_id, key))
    ok(len(inter.response.sent) == 1 and inter.response.sent[0][1] is True, "a click is answered once, ephemerally")
    return inter.response.sent[0][0]

# ---- a whole season, driven by the timer ----
cog, guild, g, s, chan, log = setup_cog(); GUILD = guild
def step(*when):
    """A tick that takes a step: what it changed is in the file too."""
    tick(cog, guild, *when)
    ok(stored() == json.loads(json.dumps(g)), "everything is saved after the tick at %r" % (when,))
answers[:] = [chapter()]; calls.clear()
step(10, 3)
ok(len(calls) == 1 and g["next_draft"]["phase"] == "draft" and not chan.sent and cog._tasks == {}, "03:00: the first chapter is written, nothing posted, the task is gone")
tick(cog, guild, 10, 11, 59)
ok(not chan.sent and g["next_draft"] is not None, "nothing is posted before 12:00")
step(10, 12)
n1 = story.current_node(s)
ok(n1["phase"] == "open" and n1["message_id"] == chan.sent[0]["id"] and stored()["season"]["nodes"]["n1"]["message_id"] == n1["message_id"], "12:00: posted, the message id stored")
ok(n1["channel_id"] == 30 and stored()["season"]["nodes"]["n1"]["channel_id"] == 30, "and the channel it went to")
first = chan.sent[0]
ok(first["embed"].title == "Kapitel 1" and first["embed"].description == WORDS and [f.name for f in first["embed"].fields] == ["A · Tür öffnen", "B · Warten", "C · Fliehen"], "the chapter as an embed with the options as fields")
ok(buttons(first) == [("A · Tür öffnen", "story:1:1:n1:A"), ("B · Warten", "story:1:1:n1:B"), ("C · Fliehen", "story:1:1:n1:C")] and first["view"].timeout is None, "one persistent button per option: %r" % buttons(first))
ok(footer(first) == "Abstimmung bis 22:00 · Vorschläge mit /story vorschlag bis 16:00", "the footer names the deadlines: %r" % footer(first))
ok(all(m["allowed_mentions"].to_dict() == NONE for m in chan.sent), "sent without pings")
ok(click(cog, Mem(102, "Max"), "B").startswith("Deine Stimme: B."), "a vote")
story.submit_proposal(n1, 103, "Den Turm besteigen", NOW); story.judge_proposal(n1, 103, True, NOW)
tick(cog, guild, 10, 15, 59)
ok(not chan.edits and not n1["proposal_done"], "nothing before 16:00")
step(10, 16)
ok(n1["proposal"] == {"by": 103, "text": "Den Turm besteigen"} and n1["proposal_done"] and n1["resync"] is False and len(chan.edits) == 1, "16:00: option D drawn, the message redrawn")
ok(buttons(chan.edits[0])[-1] == ("D · Den Turm besteigen", "story:1:1:n1:D") and footer(chan.edits[0]) == "Abstimmung bis 22:00" and chan.edits[0]["id"] == n1["message_id"], "with a D button, without the proposal window")
ok(chan.edits[0]["embed"].fields[3].value == "Vorschlag aus der Runde: Den Turm besteigen", "option D is marked as the members' proposal")
step(10, 22)
ok(n1["phase"] == "closed" and len(chan.edits) == 2 and chan.edits[1]["view"] is None and footer(chan.edits[1]) == "Abstimmung geschlossen" and n1["resync"] is False, "22:00: closed, the buttons gone")
ok(set(s["cast"]) == {"101", "102"} and s["cast"]["102"]["since"] == 2 and s["cast"]["102"]["name"] == "Max", "the voter moved up into the cast")
step(10, 22, 1)
result = chan.sent[-1]["embed"]
ok(n1["chosen"] == "B" and n1["chosen_by"] == "vote" and n1["result_id"] == chan.sent[-1]["id"] and len(chan.sent) == 2, "22:01: chosen, the result posted")
ok(n1["result_channel_id"] == 30, "the result knows its channel")
ok(result.title == "Ergebnis von Kapitel 1" and "B · Warten: 1 Stimme" in result.description and "A · Tür öffnen: 0 Stimmen" in result.description and "Gewählt: B · Warten" in result.description and "Die meisten Stimmen" in result.description, "the result: %r" % result.description)
answers[:] = [chapter()]
step(10, 22, 2)
ok(g["next_draft"]["round"] == 2 and n1["phase"] == "closed", "22:02: the next chapter is written")
step(10, 22, 3)
ok(n1["phase"] == "resolved" and len(chan.sent) == 2, "22:03: the round is resolved")
step(11, 12)
n2 = story.current_node(s)
ok(n2["id"] == "n2" and n2["phase"] == "open" and chan.sent[-1]["embed"].title == "Kapitel 2" and len(buttons(chan.sent[-1])) == 3, "next day 12:00: round 2")
step(11, 16)
ok(n2["proposal"] is None and len(buttons(chan.edits[-1])) == 3 and footer(chan.edits[-1]) == "Abstimmung bis 22:00", "16:00 without proposals: no D, the window line goes")
step(11, 22); step(11, 22, 1)
ok(n2["chosen_by"] == "narrator" and n2["chosen"] == "A" and "Niemand hat abgestimmt" in chan.sent[-1]["embed"].description and s["status"] == "running", "nobody voted: the narrator chose, once is no pause")
answers[:] = [chapter(final=True)]
step(11, 22, 2); step(11, 22, 3)
ok("This is the ending" in calls[-1]["content"] and n2["phase"] == "resolved", "the ending is written")
step(12, 12)
end = story.current_node(s)
ok(end["phase"] == "resolved" and not end["options"] and chan.sent[-1]["view"] is None and chan.sent[-1]["embed"].title == "Kapitel 3 · Das Ende" and chan.sent[-1]["embed"].footer.text is None and end["message_id"] == chan.sent[-1]["id"], "the ending, without buttons")
step(12, 12, 1)
ok(s["status"] == "finished" and chan.sent[-1]["content"] == "Staffel 1 ist zu Ende. Danke fürs Mitspielen." and stored()["season"]["status"] == "finished", "finished, with a closing message")
ok(s["nodes"]["n1"]["votes"] is None and s["nodes"]["n1"]["tally"]["B"] == 1, "the votes are reduced at the end")
count = (len(chan.sent), len(chan.edits))
tick(cog, guild, 12, 12, 2)
ok((len(chan.sent), len(chan.edits)) == count and not log.sent, "a finished season does nothing; no notices on the way")

# ---- what failed to send is made up for ----
cog, guild, g, s, chan, log = setup_cog(draft=True); GUILD = guild
chan.fail = [refused()]
tick(cog, guild, 10, 12)
n1 = story.current_node(s)
ok(n1["phase"] == "open" and n1["message_id"] is None and stored()["season"]["nodes"]["n1"]["phase"] == "open" and not chan.sent, "a refused post: saved as posted, no message id")
tick(cog, guild, 10, 12, 1)
ok(n1["message_id"] == chan.sent[0]["id"] and len(chan.sent) == 1 and len(buttons(chan.sent[0])) == 3, "the next tick posts it")
chan.edit_fail = [refused(discord.Forbidden, 403)]
tick(cog, guild, 10, 16)
ok(n1["proposal_done"] and n1["resync"] is True and stored()["season"]["nodes"]["n1"]["resync"] is True and not chan.edits, "a refused redraw leaves resync")
tick(cog, guild, 10, 16, 1)
ok(n1["resync"] is False and len(chan.edits) == 1, "the next tick redraws")
chan.edit_fail = [refused(discord.NotFound, 404)]
tick(cog, guild, 10, 22)
ok(n1["phase"] == "closed" and n1["resync"] is False and n1["message_id"] is not None and not chan.edits[1:], "a deleted message clears resync and keeps its id")
chan.fail = [refused()]
tick(cog, guild, 10, 22, 1)
ok(n1["chosen"] is not None and n1["result_id"] is None and len(chan.sent) == 1, "a refused result: no result id")
answers[:] = [chapter()]
tick(cog, guild, 10, 22, 2)
ok(n1["result_id"] == chan.sent[-1]["id"] and chan.sent[-1]["embed"].title == "Ergebnis von Kapitel 1" and g["next_draft"] is not None, "the next tick posts it, and the step due still runs")
# the ending must go out before the season ends
cog, guild, g, s, chan, log = setup_cog(rounds=2)
for day in (9, 10):
    story.keep_draft(g, story.accept_chapter(chapter())[0]); node = story.post_draft(g, at(day, 12)); story.cast_vote(node, 101, "B", at(day, 13))
    story.close_round(node, at(day, 22)); story.choose_round(s, "x"); story.resolve_round(node); node["message_id"] = node["result_id"] = day
story.keep_draft(g, story.accept_chapter(chapter(final=True), final=True)[0])
chan.fail = [refused()]
tick(cog, guild, 11, 12)
ok(story.current_node(s)["message_id"] is None and not chan.sent, "the ending was refused")
chan.fail = [refused()]
tick(cog, guild, 11, 12, 1)
ok(s["status"] == "running" and not chan.sent, "the season does not end without its ending")
tick(cog, guild, 11, 12, 2)
ok(len(chan.sent) == 2 and chan.sent[0]["embed"].title == "Kapitel 3 · Das Ende" and chan.sent[1]["content"].startswith("Staffel 1 ist zu Ende") and s["status"] == "finished", "once the ending went out, the season ends")

# ---- the story channel ----
for broken in ("missing", "rights"):
    cog, guild, g, s, chan, log = setup_cog(draft=True, modlog=True)
    if broken == "missing": g["channel_id"] = 77
    else: chan.perms = False
    tick(cog, guild, 10, 12)
    ok(s["status"] == "paused" and s["pause_reason"] == "channel" and g["next_draft"] is not None and stored()["season"]["pause_reason"] == "channel", f"channel {broken}: paused")
    ok(len(log.sent) == 1 and "Story-Kanal" in log.sent[0]["content"] and "/story weiter" in log.sent[0]["content"] and not chan.sent, f"channel {broken}: the mods are told in the mod log, nothing in the story channel")
    tick(cog, guild, 10, 12, 1)
    ok(len(log.sent) == 1, f"channel {broken}: told once")
ok(story.Story._channel_problem(guild, NS(id=5)) == "Der Story-Kanal muss ein Textkanal sein." and story.Story._channel_problem(guild, Chan(5)) is None, "only a text channel will do")
ok("Nachrichten senden" in story.Story._channel_problem(guild, Chan(5, perms=False)) and "nicht gesetzt" in story.Story._channel_problem(guild, None), "the missing rights are named")
cog, guild, g, s, chan, log = setup_cog(draft=True, modlog=True); write(story.MODLOG_FILE, "[40]")
chan.perms = False
tick(cog, guild, 10, 12)
ok(s["pause_reason"] == "channel" and not log.sent and chan.sent and "Story-Kanal" in chan.sent[0]["content"] and len(chan.sent) == 1, "a malformed mod-log file: the notice tries the story channel, no neutral line")

# ---- pauses ----
def silent_round(cog, g, s, day):
    story.keep_draft(g, story.accept_chapter(chapter())[0]); node = story.post_draft(g, at(day, 12)); node["message_id"] = 1
    story.close_round(node, at(day, 22)); story.choose_round(s, "x"); story.resolve_round(node); node["result_id"] = 2
for with_log in (True, False):
    cog, guild, g, s, chan, log = setup_cog(rounds=4, modlog=with_log)
    silent_round(cog, g, s, 9)
    story.keep_draft(g, story.accept_chapter(chapter())[0])
    tick(cog, guild, 10, 12); tick(cog, guild, 10, 16); tick(cog, guild, 10, 22); tick(cog, guild, 10, 22, 1)
    texts = [m["content"] for m in chan.sent if m["content"]]
    ok(s["status"] == "paused" and s["pause_reason"] == "no_votes" and chan.sent[1]["embed"].title == "Ergebnis von Kapitel 2", "two silent rounds: the result, then the pause")
    if with_log:
        ok(len(log.sent) == 1 and "Zwei Runden in Folge hat niemand abgestimmt." in log.sent[0]["content"] and texts == [story.PAUSE_LINE], "the mods are told, the story channel gets a neutral line: %r" % texts)
    else:
        ok(len(texts) == 1 and "Zwei Runden" in texts[0] and "/story weiter" in texts[0], "no mod log: the notice goes to the story channel, no second line: %r" % texts)
    tick(cog, guild, 10, 22, 2)
    ok(len(log.sent) == (1 if with_log else 0) and len([m for m in chan.sent if m["content"]]) == 1, "nothing more while paused")

cog, guild, g, s, chan, log = setup_cog(modlog=True)
answers[:] = [chapter(text="zu kurz"), chapter(text="zu kurz")]
tick(cog, guild, 10, 3)
ok(s["pause_reason"] == "chapter_length" and len(log.sent) == 1 and "zweimal durch die Prüfung" in log.sent[0]["content"] and "length" in log.sent[0]["content"], "a chapter refused twice: the mods are told the reason")
ok([m["content"] for m in chan.sent] == [story.PAUSE_LINE] and cog._tasks == {}, "and the story channel a neutral line, once")
tick(cog, guild, 10, 3, 1)
ok(len(log.sent) == 1 and len(chan.sent) == 1, "no second notice")
ok("Anfragen an das Modell" in story.pause_notice("api") and "interner Fehler" in story.pause_notice("error") and "Ein Mod hat sie angehalten." in story.pause_notice("mod") and "Grund: odd" in story.pause_notice("odd"), "the reasons in German")

# ---- the chapter task ----
async def asking():
    """Until the chapter task has sent its request (it reads stats.db in a
    thread first)."""
    for _ in range(500):
        if calls: return
        await asyncio.sleep(0.01)
cog, guild, g, s, chan, log = setup_cog()
async def one_task():
    global NOW
    NOW = at(10, 3)
    gate = asyncio.Event()
    async def waits(): await gate.wait(); return chapter()
    calls.clear(); answers[:] = [waits()]
    await cog._tick(guild, NOW)
    task = cog._tasks[1]
    await asking()
    await cog._tick(guild, NOW + 60)
    same = cog._tasks.get(1) is task and len(calls) == 1
    gate.set(); await task
    return same
ok(run(one_task()) and g["next_draft"] is not None and cog._tasks == {}, "a second tick while the chapter is written starts no second request")

calls.clear()
started = []
tasks.Loop.start = lambda self, *a, **k: started.append(self)
cog, guild, g, s, chan, log = setup_cog()
async def reload():
    global NOW
    NOW = at(10, 3)
    await cog.cog_load()
    loaded = cog.bot.dynamic == [story.VoteButton] and started == [cog._timer]
    gate = asyncio.Event()
    async def waits(): await gate.wait(); return chapter()
    answers[:] = [waits()]
    await cog._tick(guild, NOW)
    task = cog._tasks[1]
    await asking()
    await cog.cog_unload()
    for _ in range(5): await asyncio.sleep(0)
    return loaded, task
loaded, task = run(reload())
ok(loaded, "cog_load registers the button and starts the timer")
ok(cog.bot.dynamic == [] and task.cancelled() and cog._tasks == {} and cog._writing == set() and g["next_draft"] is None and len(calls) == 1, "cog_unload removes the button and cancels the chapter request")

# ---- the season changes while a message is sent ----
# Here the change bypasses the lock (a mod command waits for it: see the
# commands below); what went out for a season that moved on is deleted.
cog, guild, g, s, chan, log = setup_cog(draft=True)
chan.on_send = lambda: story.finish_season(g, NOW)
tick(cog, guild, 10, 12)
node = s["nodes"]["n1"]
ok(s["status"] == "finished" and node["phase"] == "closed" and stored()["season"]["status"] == "finished" and stored()["season"]["nodes"]["n1"]["phase"] == "closed", "the season ended during the send: that stands")
ok(node["message_id"] == chan.sent[0]["id"] and not getattr(chan, "deleted", []), "season and node are still the same: the message is known and stays (the known limit; a mod's ende waits for the lock)")
cog, guild, g, s, chan, log = setup_cog(draft=True)
taken = []
chan.on_send = lambda: taken.append(story.retract_round(g))
tick(cog, guild, 10, 12)
ok(s["nodes"] == {} and s["current_node"] is None and taken[0]["message_id"] is None and stored()["season"]["nodes"]["n1"]["message_id"] is None, "the chapter was taken back during the send: nothing is written back")
ok(len(chan.sent) == 1 and getattr(chan, "deleted", []) == [chan.sent[0]["id"]], "and the stray message is deleted")
cog, guild, g, s, chan, log = setup_cog(draft=True)
tick(cog, guild, 10, 12); tick(cog, guild, 10, 22)
taken = []
chan.on_send = lambda: taken.append(story.retract_round(g))
tick(cog, guild, 10, 22, 1)
ok(taken[0]["result_id"] is None and chan.sent[-1]["embed"].title == "Ergebnis von Kapitel 1" and getattr(chan, "deleted", []) == [chan.sent[-1]["id"]], "a result sent while its round was taken back is deleted too")
cog, guild, g, s, chan, log = setup_cog(draft=True)
chan.on_send = lambda: story.retract_round(g)
chan.edit_fail = [refused(discord.Forbidden, 403)]
tick(cog, guild, 10, 12)
ok(s["nodes"] == {} and not getattr(chan, "deleted", []), "a stray message that can't be deleted: the tick goes on")

# ---- the timer loop ----
cog, guild, g, s, chan, log = setup_cog(draft=True)
NOW = at(10, 12)
cog.bot.cogs["Management"] = switched_off("story")
run(cog._timer())
ok(not chan.sent and g["next_draft"] is not None, "the feature switched off: the guild is skipped")
cog.bot.cogs["Management"] = switched_off()
other = Guild(2, [], {})
cog.bot.guilds = [other, guild]
real_tick = cog._tick
async def flaky(guild, now):
    if guild.id == 2: raise RuntimeError("boom")
    await real_tick(guild, now)
cog._tick = flaky
run(cog._timer())
ok(len(chan.sent) == 1 and story.current_node(s)["phase"] == "open", "one guild's failure does not stop the others")
cog, guild, g, s, chan, log = setup_cog()
run(cog._tick(Guild(3, [], {}), at(10, 12)))
ok("3" not in cog.data and 3 not in cog._locks, "a tick for a guild that never used the story stores nothing and takes no lock")

# ---- moving up at close ----
cog, guild, g, s, chan, log = setup_cog(draft=True)
tick(cog, guild, 10, 12)
node = story.current_node(s)
for uid in (104, 105, 106, 107, 102, 103): story.cast_vote(node, uid, "A", at(10, 13))
g["optout"].append(105)
write(story.CHAT_MEMORY_FILE, {"1": {"optout": [103]}})
tick(cog, guild, 10, 22)
ok(set(s["cast"]) == {"101", "104", "102"} and list(s["cast"])[1:] == ["104", "102"], "voters move up in order; not who opted out (here or in chat), left, or is a bot: %r" % list(s["cast"]))
cog, guild, g, s, chan, log = setup_cog(draft=True)
tick(cog, guild, 10, 12)
story.cast_vote(story.current_node(s), 104, "A", at(10, 13))
cog._chat_optout = lambda guild: 1 / 0
tick(cog, guild, 10, 22)
ok(set(s["cast"]) == {"101"} and story.current_node(s)["phase"] == "closed", "who opted out can't be told: nobody moves up, the round still closes")

# ---- proposals at the draw ----
cog, guild, g, s, chan, log = setup_cog(draft=True)
tick(cog, guild, 10, 12)
node = story.current_node(s)
story.submit_proposal(node, 104, "Wir folgen Kai", at(10, 13)); story.judge_proposal(node, 104, True, at(10, 13))
g["optout"].append(103)
tick(cog, guild, 10, 16)
ok(node["proposal_done"] and node["proposal"] is None and len(node["options"]) == 3, "a proposal naming someone who opted out after the check is not drawn")
cog, guild, g, s, chan, log = setup_cog(draft=True)
tick(cog, guild, 10, 12)
node = story.current_node(s)
story.submit_proposal(node, 104, "Den Turm besteigen", at(10, 13)); story.judge_proposal(node, 104, True, at(10, 13))
cog._chat_optout = lambda guild: 1 / 0
tick(cog, guild, 10, 16)
ok(not node["proposal_done"] and node["proposals"] and not chan.edits, "who is hidden can't be told: the draw waits")
del cog._chat_optout
tick(cog, guild, 10, 16, 1)
ok(node["proposal"]["text"] == "Den Turm besteigen" and len(chan.edits) == 1, "and happens on a later tick")

# ---- an opt-out between writing a chapter and posting it ----
cog, guild, g, s, chan, log = setup_cog(draft=True)
write(story.CHAT_MEMORY_FILE, {"1": {"optout": [101]}})
tick(cog, guild, 10, 12)
ok(not chan.sent and g["next_draft"] is None and s["current_node"] is None and "101" not in s["cast"] and stored()["next_draft"] is None, "before the first chapter: the draft that used them is not posted, they were never in the cast")
answers[:] = [chapter()]; calls.clear()
tick(cog, guild, 10, 12, 1)
ok(len(calls) == 1 and g["next_draft"] is not None and not chan.sent, "the next tick writes it anew")
tick(cog, guild, 10, 12, 2)
ok(len(chan.sent) == 1 and story.current_node(s)["round"] == 1, "and the one after posts it")
cog, guild, g, s, chan, log = setup_cog(draft=True)
tick(cog, guild, 10, 12); tick(cog, guild, 10, 22); tick(cog, guild, 10, 22, 1)
answers[:] = [chapter()]
tick(cog, guild, 10, 22, 2); tick(cog, guild, 10, 22, 3)
ok(g["next_draft"]["round"] == 2 and story.current_node(s)["phase"] == "resolved", "chapter 2 is written and waits")
count = len(chan.sent)
write(story.CHAT_MEMORY_FILE, {"1": {"optout": [101]}})
tick(cog, guild, 11, 12)
ok(len(chan.sent) == count and g["next_draft"] is None and s["current_node"] == "n1" and s["cast"]["101"]["left"] == 2 and stored()["season"]["cast"]["101"]["left"] == 2, "a cast member opted out of chat after it was written: nothing posted at 12:00, the draft gone, the character leaves in chapter 2")
answers[:] = [chapter()]; calls.clear()
tick(cog, guild, 11, 12, 1)
ok(len(calls) == 1 and "Rin" in calls[0]["content"] and g["next_draft"]["round"] == 2, "the new chapter 2 is written, with Rin leaving")
tick(cog, guild, 11, 12, 2)
ok(len(chan.sent) == count + 1 and chan.sent[-1]["embed"].title == "Kapitel 2", "and posted")
cog, guild, g, s, chan, log = setup_cog(draft=True)
cog._chat_optout = lambda guild: 1 / 0
tick(cog, guild, 10, 12)
ok(not chan.sent and g["next_draft"] is not None and s["current_node"] is None, "who opted out can't be told: nothing posted, the draft kept")
del cog._chat_optout
tick(cog, guild, 10, 12, 1)
ok(len(chan.sent) == 1 and story.current_node(s)["message_id"] == chan.sent[0]["id"], "and posted on a later tick")

# ---- option D names someone who opts out after it was drawn ----
cog, guild, g, s, chan, log = setup_cog(draft=True); GUILD = guild
tick(cog, guild, 10, 12)
node = story.current_node(s)
story.submit_proposal(node, 104, "Wir folgen Kai", at(10, 13)); story.judge_proposal(node, 104, True, at(10, 13))
tick(cog, guild, 10, 16)
ok(buttons(chan.edits[-1])[-1][0] == "D · Wir folgen Kai", "option D is drawn while Kai may appear")
ok(click(cog, Mem(102, "Max"), "D", hour=17).startswith("Deine Stimme: D."), "a vote for D")
g["optout"].append(103)
tick(cog, guild, 10, 22)
closing = chan.edits[-1]
ok(closing["view"] is None and closing["embed"].fields[3].name == "D · ausgeblendet" and "Kai" not in json.dumps(closing["embed"].to_dict()), "Kai opted out: the closing redraw leaves option D out")
tick(cog, guild, 10, 22, 1)
result = chan.sent[-1]["embed"].description
ok(node["chosen"] == "D" and node["chosen_by"] == "vote" and "D · ausgeblendet: 1 Stimme" in result and "Gewählt: D · ausgeblendet" in result and "Kai" not in result, "the vote for D still counts, the result leaves it out: %r" % result)
HIDDEN_D = (cog, guild, g, s, chan, log)  # for /story status below

# ---- the click ----
cog, guild, g, s, chan, log = setup_cog(draft=True); GUILD = guild
tick(cog, guild, 10, 12)
node = story.current_node(s)
max_ = Mem(102, "Max")
inter = NS(guild=None, user=max_, client=cog.bot, response=Resp()); run(cog.vote(inter, 1, "n1", "A"))
ok(inter.response.sent == [("Abstimmen geht nur auf dem Server.", True)], "not in a guild")
ok(click(cog, NS(id=102, roles=[]), "A") == "Abstimmen geht nur auf dem Server.", "not a member")
cog.bot.cogs["Management"] = switched_off("story")
ok(click(cog, max_, "A") == "Das Story-Spiel ist auf diesem Server ausgeschaltet." and node["votes"] == {}, "the feature switched off")
cog.bot.cogs["Management"] = switched_off()
ok(click(cog, max_, "A", season_id=2) == "Diese Abstimmung ist geschlossen." and click(cog, max_, "A", node_id="n9") == "Diese Abstimmung ist geschlossen." and node["votes"] == {}, "a button of another season or round")
ok(click(cog, max_, "A", hour=22) == "Diese Abstimmung ist geschlossen." and node["votes"] == {}, "after the deadline, before the timer closed it")
story.pause(s, "mod")
ok(click(cog, max_, "A") == "Diese Abstimmung ist geschlossen.", "while the season is paused")
story.resume(s, at(10, 13))
write(story.VERIFICATION_FILE, {"1": {"target_role_id": 555, "granter_role_id": 1}})
ok(click(cog, max_, "A") == "Abstimmen dürfen nur verifizierte Mitglieder." and node["votes"] == {}, "not verified")
text = click(cog, Mem(102, "Max", roles=[555]), "A")
ok(text.startswith("Deine Stimme: A. Du kannst bis 22:00 umstimmen.") and node["votes"] == {"102": "A"} and stored()["season"]["nodes"]["n1"]["votes"] == {"102": "A"}, "verified: the vote counts and is saved: %r" % text)
ok("Bits" not in text and node["paid"] == [], "no economy: no bits, nobody marked paid")
ok("Nebenfigur" in text and "/story optout" in text, "the first vote of someone not in the cast: the hint")
write(story.VERIFICATION_FILE, {"1": {"target_role_id": None}})
ok(click(cog, max_, "A") == "Du hast schon für A gestimmt.", "no target role: everyone votes; the same vote twice")
write(story.VERIFICATION_FILE, "[1, 2]")
text = click(cog, max_, "B")
ok(text.startswith("Deine Stimme: B.") and "Nebenfigur" not in text and node["votes"]["102"] == "B", "a malformed file: everyone; a changed vote, without the hint")
ok("Nebenfigur" not in click(cog, Mem(101, "Rin"), "A"), "who is in the cast gets no hint")
g["optout"].append(105)
ok("Nebenfigur" not in click(cog, Mem(105, "Ole"), "A"), "who opted out gets no hint")
eco = economy.Economy(cog.bot); cog.bot.cogs["Economy"] = eco
on_disk = []
def grant_after_save(*a, real=eco.grant):
    n = stored()["season"]["nodes"]["n1"]; on_disk.append((n["votes"].get("104"), n["paid"]))
    return real(*a)
eco.grant = grant_after_save
text = click(cog, Mem(104, "Ida"), "C")
ok(f"Dafür bekommst du {story.VOTE_BITS} Bits." in text and eco.data["1"]["104"]["balance"] == story.VOTE_BITS and node["paid"] == [104], "economy loaded: the bits are granted: %r" % text)
ok(on_disk == [("C", [104])], "the vote and who was paid are saved before the bits go out: %r" % on_disk)
text = click(cog, Mem(104, "Ida"), "A")
ok("Bits" not in text and eco.data["1"]["104"]["balance"] == story.VOTE_BITS, "once per round")
cog.bot.cogs["Management"] = switched_off("economy")
text = click(cog, Mem(103, "Kai"), "A")
ok("Bits" not in text and 103 not in node["paid"] and "103" not in eco.data.get("1", {}), "economy switched off here: no bits, nobody marked paid")
cog.bot.cogs["Management"] = switched_off()
story.submit_proposal(node, 103, "Den Turm besteigen", at(10, 13)); story.judge_proposal(node, 103, True, at(10, 13))
tick(cog, guild, 10, 16)
ok(click(cog, Mem(103, "Kai"), "D", hour=17).startswith("Deine Stimme: D."), "a vote for D")
story.remove_proposal(node)
ok(click(cog, Mem(103, "Kai"), "D", hour=17) == "Diese Option gibt es nicht mehr.", "D was struck")
node["closes_at"] = at(11, 22)
ok("Du kannst bis 11.12. 22:00 umstimmen." in click(cog, Mem(105, "Ole"), "B", hour=17), "a deadline on another day carries its date")

# ---- the button ----
b = story.VoteButton(123, 4, "n12", "D", "D · " + "x" * 100)
match = b.template.fullmatch(b.custom_id)
ok(b.custom_id == "story:123:4:n12:D" and match and match.groupdict() == {"guild": "123", "season": "4", "node": "n12", "key": "D"}, "the custom id carries the round: %r" % b.custom_id)
ok(len(b.item.label) == 80 and b.item.label.endswith("…"), "the label is clipped to Discord's 80")
again = run(story.VoteButton.from_custom_id(None, b.item, match))
ok((again.guild_id, again.season_id, again.node_id, again.key, again.item.label, again.custom_id) == (123, 4, "n12", "D", b.item.label, b.custom_id), "rebuilt from the custom id")
ok(not story.VoteButton.__discord_ui_compiled_template__.fullmatch("story:1:1:n1:E") and not story.VoteButton.__discord_ui_compiled_template__.fullmatch("story:1:1:x1:A"), "the template takes nothing else")
inter = NS(guild=guild, user=Mem(104, "Ida"), client=Bot(), response=Resp())
run(story.VoteButton(1, 1, "n1", "A").callback(inter))
ok(inter.response.sent == [(story.VOTE_UNAVAILABLE, True)], "no cog loaded: the click says so")
cog, guild, g, s, chan, log = setup_cog(draft=True); GUILD = guild
tick(cog, guild, 10, 12)
cog.bot.cogs["Story"] = cog
NOW = at(10, 13)
inter = NS(guild=guild, user=Mem(104, "Ida"), client=cog.bot, response=Resp())
run(story.VoteButton(1, 1, "n1", "B").callback(inter))
ok(story.current_node(s)["votes"] == {"104": "B"} and inter.response.sent[0][0].startswith("Deine Stimme: B."), "the click finds the cog and votes")

# ---- the messages ----
def node_with(**kw):
    n = {"id": "n1", "round": 1, "chapter": WORDS, "phase": "open", "options": [
        {"key": "A", "title": "Tür öffnen", "text": "Leise.", "risk": "low"}, {"key": "B", "title": "Warten", "text": "Lange.", "risk": "mid"},
        {"key": "C", "title": "Fliehen", "text": "Schnell.", "risk": "high"}],
        "opens_at": at(10, 12), "proposal_at": at(10, 16), "closes_at": at(10, 22), "proposal_done": False, "votes": {}, "tally": None, "chosen": None, "chosen_by": None}
    n.update(kw); return n
season = {"id": 1}
e = story.chapter_embed(season, node_with())
shown = json.dumps(e.to_dict(), ensure_ascii=False)
ok(all(word not in shown for word in ("low", "mid", "high", "risk")), "the risk is not shown")
ok([(f.name, f.value, f.inline) for f in e.fields][0] == ("A · Tür öffnen", "Leise.", False), "an option as a field")
ok(story.chapter_embed(season, node_with(opens_at=at(10, 17), proposal_at=at(10, 17))).footer.text == "Abstimmung bis 22:00", "posted after 16:00: no proposal window")
ok(story.chapter_embed(season, node_with(phase="closed")).footer.text == "Abstimmung geschlossen", "closed")
ok(story.chapter_embed(season, node_with(closes_at=at(11, 22))).footer.text.startswith("Abstimmung bis 11.12. 22:00"), "a deadline on the next day carries its date")
ok(story.chapter_embed(season, node_with()).colour == story.STORY_COLOUR, "one colour")
big = node_with(chapter="x" * 4000, options=[{"key": k, "title": "t" * 60, "text": "y" * 200, "risk": "high"} for k in "ABCD"])
ok(len(story.chapter_embed(season, big)) < 6000, "the worst case fits in an embed: %d" % len(story.chapter_embed(season, big)))
async def views():
    open_view = story.round_view(1, season, node_with())
    return [b.custom_id for b in open_view.children], story.round_view(1, season, node_with(phase="closed"))
ids, closed = run(views())
ok(ids == ["story:1:1:n1:A", "story:1:1:n1:B", "story:1:1:n1:C"] and closed is None, "buttons only while open")
tie = story.result_embed(node_with(phase="closed", votes={"1": "A", "2": "C"}, chosen="C", chosen_by="tie")).description
ok(tie.splitlines() == ["A · Tür öffnen: 1 Stimme", "B · Warten: 0 Stimmen", "C · Fliehen: 1 Stimme", "", "Gewählt: C · Fliehen", "Gleichstand, das Los entschied."], "a tie: %r" % tie)
ok(story.result_embed(node_with(votes=None, tally={"A": 0, "B": 0, "C": 0}, chosen="A", chosen_by="narrator")).description.endswith("Niemand hat abgestimmt, die Erzählerin wählte."), "a reduced round, chosen by the narrator")
# an option that names someone who must not appear
named = node_with(options=node_with()["options"] + [{"key": "D", "title": "Wir folgen Kai", "text": "Wir folgen Kai", "risk": "mid"}], votes={"1": "D", "2": "A"}, chosen="D", chosen_by="tie")
named["options"][1] = {"key": "B", "title": "Warten", "text": "Auf Kais Zeichen.", "risk": "mid"}
e = story.chapter_embed(season, named, blocked_names=["Kai"])
ok([(f.name, f.value) for f in e.fields][1:] == [("B · ausgeblendet", story.OPTION_HIDDEN_TEXT), ("C · Fliehen", "Schnell."), ("D · ausgeblendet", story.OPTION_HIDDEN_TEXT)] and "Kai" not in json.dumps(e.to_dict()), "a named option shows its key and a placeholder, title and text alike: %r" % [(f.name, f.value) for f in e.fields])
async def labels(node, blocked): return [b.item.label for b in story.round_view(1, season, node, blocked_names=blocked).children]
ok(run(labels(named, ["Kai"])) == ["A · Tür öffnen", "B · ausgeblendet", "C · Fliehen", "D · ausgeblendet"], "the buttons too")
lines = story.result_embed(named, blocked_names=["Kai"]).description.splitlines()
ok(lines[:4] == ["A · Tür öffnen: 1 Stimme", "B · ausgeblendet: 0 Stimmen", "C · Fliehen: 0 Stimmen", "D · ausgeblendet: 1 Stimme"] and lines[5] == "Gewählt: D · ausgeblendet", "the result too, the votes still counted: %r" % lines)
ok(run(labels(named, None)) == ["A · Tür öffnen", "B · Warten", "C · Fliehen", "D · ausgeblendet"] and story.chapter_embed(season, named, blocked_names=None).fields[1].value == "Auf Kais Zeichen.", "who must not appear unknown: only option D, a member's text, is left out")
ok(story.chapter_embed(season, named).fields[3].value == "Vorschlag aus der Runde: Wir folgen Kai", "nothing blocked: shown as written")

# ---- the commands ----
llm.configured = lambda: True
class Ctx:
    """A command's context that records its answers: via / (interaction
    set, answers private) or via the prefix."""
    def __init__(self, guild, author, slash=True):
        self.guild, self.author, self.channel = guild, author, NS(id=55)
        self.interaction = NS() if slash else None
        self.replies, self.deferred = [], []
    async def defer(self, ephemeral=False): self.deferred.append(ephemeral)
    async def reply(self, content=None, **kw):
        no_pings(kw)
        self.replies.append(dict(kw, content=content))
    send = reply
    def text(self): return "\n".join(r["content"] or "" for r in self.replies)
MOD = Mem(201, "Moderatorin")
def cmd(cog, name, author=MOD, slash=True, *a, **k):
    """Runs a command's callback as the framework would after its checks."""
    ctx = Ctx(cog.bot.guilds[0], author, slash)
    run(getattr(cog, name).callback(cog, ctx, *a, **k))
    return ctx
def private(ctx): return bool(ctx.replies) and all(r.get("ephemeral") is True for r in ctx.replies)
def fresh(with_season=False):
    """A cog with a usable story channel and no season (or one waiting in setup with its bible)."""
    cog, guild, g, s, chan, log = setup_cog()
    g["season"] = None
    if with_season:
        s = story.new_season(g); story.set_bible(s, BIBLE)
    cog._save()
    return cog, guild, g, chan, log
def snap(g): return json.dumps(g, sort_keys=True)
def bible_answer(premise="Eine Stadt am Fluss.", beats=("Der Fund.", "Der Verrat.", "Die Flucht."), ending="Sie bleibt.", tone="Trocken.", roles=ROLES):
    return NS(premise=premise, beats=list(beats), ending=ending, tone=tone, roles=list(roles))
WORST = bible_answer(premise="p" * 1500, beats=[f"{i} " + "b" * (story.BIBLE_BEAT_CHARS - 2) for i in range(story.ROUNDS_MAX)], ending="e" * 800, tone="t" * 400, roles=[f"r{i:02d}" + "x" * (story.ROLE_MAX_CHARS - 3) for i in range(story.BIBLE_ROLES)])

# slash-only commands under the prefix: one line, nothing else
SLASH_ONLY = [("story_vorschlag", {"text": "Den Turm besteigen"}), ("story_optout", {}), ("story_optin", {}), ("story_start", {"runden": 8, "ton": None}),
              ("story_bibel", {}), ("story_bibel_neu", {})]
for name, kw in SLASH_ONLY:
    cog, guild, g, chan, log = fresh(with_season=True)
    g["optout"].append(201)
    before, calls[:] = snap(g), []
    ctx = cmd(cog, name, MOD, False, **kw)
    ok(len(ctx.replies) == 1 and "nur als Slash-Befehl" in ctx.replies[0]["content"] and ctx.replies[0]["ephemeral"] is False and "embed" not in ctx.replies[0], f"{name} via the prefix: one line: {ctx.replies!r}")
    ok(snap(g) == before and not ctx.deferred and not calls and not chan.sent, f"{name} via the prefix changes nothing")
    ok(not any(text in ctx.text() for text in ("Eine Stadt", "Der Verrat", "die Rolle")), f"{name} via the prefix shows no bible")

# start: refusals
def start_refused(prepare, expect, label, **kw):
    cog, guild, g, chan, log = fresh()
    prepare(cog, g, chan)
    before, calls[:] = snap(g), []
    ctx = cmd(cog, "story_start", **dict({"runden": 8, "ton": None}, **kw))
    ok(expect in ctx.text() and private(ctx) and snap(g) == before and not calls, f"start refused ({label}): {ctx.text()!r}")
start_refused(lambda cog, g, chan: g.update(channel_id=None), "/story kanal set", "no channel")
start_refused(lambda cog, g, chan: setattr(chan, "perms", False), "Mir fehlen im Story-Kanal Rechte", "no rights")
start_refused(lambda cog, g, chan: None, "höchstens 200 Zeichen", "tone too long", ton="x" * 201)
llm.configured = lambda: False
start_refused(lambda cog, g, chan: None, "API-Schlüssel", "no model")
llm.configured = lambda: True
def season_in(status):
    def prepare(cog, g, chan):
        s = story.new_season(g); story.set_bible(s, BIBLE); s["status"] = status
    return prepare
start_refused(season_in("setup"), "/story bibel annehmen", "season in setup")
start_refused(season_in("running"), "/story ende", "season running")
start_refused(season_in("paused"), "/story ende", "season paused")

# start: the happy path, the worst-case bible
cog, guild, g, chan, log = fresh()
answers[:] = [WORST]; calls.clear()
ctx = cmd(cog, "story_start", runden=10, ton="  Düster,\n aber mit Witz.  ")
s = g["season"]
ok(ctx.deferred == [True] and len(calls) == 1 and s["status"] == "setup" and s["rounds_total"] == 10 and s["tone"] == "Düster, aber mit Witz." and s["bible"]["premise"] == "p" * 1500, "start: deferred, the bible written and kept")
ok(stored()["season"]["bible"] == s["bible"], "start: the bible is saved")
ok(len(ctx.replies) == 2 and private(ctx) and all(len(r["embeds"] if "embeds" in r else [r["embed"]]) == 1 for r in ctx.replies), "start: the bible in two private messages of one embed each")
sizes = [len(r["embed"]) for r in ctx.replies]
ok(all(size < 6000 for size in sizes) and all(len(r["embed"].description) <= 4096 for r in ctx.replies), "the worst-case bible fits: %r" % sizes)
shown = "\n".join(r["embed"].description for r in ctx.replies)
ok("p" * 1500 in shown and "e" * 800 in shown and "t" * 400 in shown and all(b in shown for b in s["bible"]["beats"]) and all(r in shown for r in s["bible"]["roles"]) and "Düster, aber mit Witz." in shown, "nothing of it is cut")
ok("/story bibel annehmen" in ctx.replies[0]["content"] and "/story bibel neu" in ctx.replies[0]["content"] and "keine Verifikationsrolle" in ctx.replies[0]["content"], "what to do next, and that everyone may vote: %r" % ctx.replies[0]["content"])
cog, guild, g, chan, log = fresh()
write(story.VERIFICATION_FILE, {"1": {"target_role_id": 555}})
answers[:] = [bible_answer()]
ctx = cmd(cog, "story_start")
ok(g["season"]["rounds_total"] == story.ROUNDS_DEFAULT and len(ctx.replies) == 2 and "Verifikationsrolle" not in ctx.text() and "Eine Stadt am Fluss." in ctx.replies[0]["embed"].description, "with a verification role: no note")
ctx = cmd(cog, "story_bibel")
ok(len(ctx.replies) == 2 and private(ctx) and "Eine Stadt am Fluss." in ctx.replies[0]["embed"].description and "Der Verrat." in ctx.replies[1]["embed"].description, "bibel zeigen: the bible, privately")

# a failed bible, then bibel neu
cog, guild, g, chan, log = fresh()
answers[:] = [bible_answer(premise=""), bible_answer(premise="")]
ctx = cmd(cog, "story_start")
ok(g["season"]["status"] == "setup" and g["season"]["bible"] is None and "Grund: length" in ctx.text() and "/story bibel neu" in ctx.text() and "embed" not in ctx.replies[0], "a bible refused twice: the season waits in setup: %r" % ctx.text())
ctx = cmd(cog, "story_bibel")
ok("keine Bibel" in ctx.text(), "bibel zeigen without a bible")
answers[:] = [llm.LLMUnavailable("timeout")]
ctx = cmd(cog, "story_bibel_neu")
ok("Grund: timeout" in ctx.text() and g["season"]["bible"] is None, "a failed request names its reason")
answers[:] = [bible_answer()]
ctx = cmd(cog, "story_bibel_neu")
ok(ctx.deferred == [True] and g["season"]["bible"]["premise"] == "Eine Stadt am Fluss." and len(ctx.replies) == 2 and stored()["season"]["bible"] is not None, "bibel neu then succeeds")
g["season"]["status"] = "running"
calls.clear()
ok("nur, solange" in cmd(cog, "story_bibel_neu").text() and not calls, "bibel neu only in setup")

# bibel annehmen
cog, guild, g, chan, log = fresh(with_season=True)
guild.member_map[105].display_name = "_Ole_"
g["optout"].append(104)
write(story.CHAT_MEMORY_FILE, {"1": {"optout": [103]}})
ctx = cmd(cog, "story_bibel_annehmen")
s = g["season"]
ok(s["status"] == "running" and set(s["cast"]) == {"101", "102", "105"} and stored()["season"]["cast"] == s["cast"], "annehmen: running, the cast without bots and without who opted out (here or in chat): %r" % list(s["cast"]))
ok(s["cast"]["105"]["name"] == "_Ole_" and len({e["role"] for e in s["cast"].values()}) == 3, "each with their name and a role of their own")
note = chan.sent[-1]["content"] if chan.sent else ""
ok(len(chan.sent) == 1 and all(t in note for t in ("12:00", "22:00", "16:00", "/story vorschlag", "/story optout", "Anthropic-API", "Nebenfiguren")), "the announcement: %r" % note)
ok("\\_Ole\\_" in note and "Rin" in note and "Ida" not in note and "Kai" not in note and "Bits" not in note, "names escaped, only the cast, no bits without economy")
ok(private(ctx) and f"Staffel {s['id']} läuft" in ctx.text() and "3 Mitglieder" in ctx.text() and "nicht raus" not in ctx.text(), "the mod is told: %r" % ctx.text())
answers[:] = [chapter()]; calls.clear()
tick(cog, guild, 10, 3)
ok(len(calls) == 1 and g["next_draft"] is not None and "<cast>" in calls[0]["content"], "the timer writes the first chapter")
cog, guild, g, chan, log = fresh(with_season=True)
cog.bot.cogs["Economy"] = economy.Economy(cog.bot)
chan.fail = [refused()]
ctx = cmd(cog, "story_bibel_annehmen")
ok(g["season"]["status"] == "running" and "nicht raus" in ctx.text(), "an announcement that failed is reported")
cog, guild, g, chan, log = fresh(with_season=True)
cog.bot.cogs["Economy"] = economy.Economy(cog.bot)
cmd(cog, "story_bibel_annehmen")
ok(f"{story.VOTE_BITS} Bits" in chan.sent[0]["content"], "with economy the bits are announced")
# the announcement of a full starting cast, worst case: the longest variant (with bits), names of 32 characters that all escape to 64
cog, guild, g, chan, log = fresh(with_season=True)
cog.bot.cogs["Economy"] = economy.Economy(cog.bot)
for uid in range(1, story.CAST_SIZE + 1): story.add_cast(g["season"], uid, "*" * 32, 1)
text = cog._announcement(guild, g["season"], [int(uid) for uid in g["season"]["cast"]])
ok(len(g["season"]["cast"]) == story.CAST_SIZE and len(text) <= 2000 and text.count("\\*") == 32 * story.CAST_SIZE and f"{story.VOTE_BITS} Bits" in text, "the announcement of a full cast fits a message: %d" % len(text))
cog, guild, g, chan, log = fresh(with_season=True)
cog._chat_optout = lambda guild: 1 / 0
before = snap(g)
ctx = cmd(cog, "story_bibel_annehmen")
ok(snap(g) == before and g["season"]["status"] == "setup" and not chan.sent and "nicht feststellen" in ctx.text(), "who opted out can't be told: no cast, nothing changed")
cog, guild, g, chan, log = fresh(with_season=True)
chan.perms = False
before = snap(g)
ctx = cmd(cog, "story_bibel_annehmen")
ok(snap(g) == before and "Rechte" in ctx.text() and not chan.sent, "an unusable channel: refused")
cog, guild, g, chan, log = fresh()
ok("keine Bibel" in cmd(cog, "story_bibel_annehmen").text(), "nothing to accept")
cog, guild, g, chan, log = fresh(with_season=True)
async def no_stats(guild): raise RuntimeError("db")
cog.active_ids = no_stats
cmd(cog, "story_bibel_annehmen")
ok(g["season"]["status"] == "running" and len(g["season"]["cast"]) == 5, "unreadable activity: the cast is drawn")

# when the next chapter may come
ok(story.next_post_at(at(10, 3), last_day=None) == at(10, 12) and story.next_post_at(at(10, 13), last_day=None) == at(10, 13), "next_post_at: today at 12:00, or now")
ok(story.next_post_at(at(10, 19), last_day=None) == at(11, 12) and story.next_post_at(at(10, 19), last_day=None, final=True) == at(10, 19), "next_post_at: too late for a vote, but not for the ending")
ok(story.next_post_at(at(10, 22, 30), last_day="2026-12-10") == at(11, 12) and story.next_post_at(at(11, 13), last_day="2026-12-10") == at(11, 13), "next_post_at: never on the day the last round closed")

# status in every state
def status(cog, author=Mem(102, "Max"), slash=True): return cmd(cog, "story", author, slash)
cog, guild, g, chan, log = fresh()
ok(status(cog).text() == "Gerade läuft keine Staffel.", "status: no season")
cog, guild, g, chan, log = fresh(with_season=True)
ctx = status(cog)
ok("vorbereitet" in ctx.text() and "Eine Stadt" not in ctx.text() and private(ctx), "status: setup, no bible")
cog, guild, g, s, chan, log = setup_cog(draft=True); NOW = at(10, 3)
ok("Das erste Kapitel erscheint ab 12:00." in status(cog).text(), "status: before the first chapter: %r" % status(cog).text())
tick(cog, guild, 10, 12)
n1 = story.current_node(s)
click(cog, Mem(102, "Max"), "B", hour=13)
ctx = status(cog)
link = f"https://discord.com/channels/1/30/{n1['message_id']}"
ok(all(t in ctx.text() for t in ("Runde 1 von 2", "Abstimmung offen bis 22:00", "/story vorschlag` bis 16:00", "Deine Stimme: B.", link)), "status: an open round: %r" % ctx.text())
ok(private(ctx) and ctx.replies[0]["embed"].title == "Kapitel 1" and [b.custom_id for b in ctx.replies[0]["view"].children] == ["story:1:1:n1:A", "story:1:1:n1:B", "story:1:1:n1:C"], "via /: the chapter with its buttons, privately")
ctx = status(cog, slash=False)
ok(len(ctx.replies) == 1 and "embed" not in ctx.replies[0] and "view" not in ctx.replies[0] and link in ctx.text() and ctx.replies[0]["ephemeral"] is False, "via the prefix: text and link only")
n1["message_id"] = None
ok("discord.com" not in status(cog).text(), "no link without a message")
tick(cog, guild, 10, 22); tick(cog, guild, 10, 22, 1)
NOW = at(10, 22, 30)
ctx = status(cog)
ok("Die Abstimmung ist geschlossen. Gewählt: B · Warten." in ctx.text() and "Das nächste Kapitel erscheint ab 11.12. 12:00." in ctx.text() and "embed" not in ctx.replies[0], "status: closed: %r" % ctx.text())
story.pause(s, "no_votes")
ctx = status(cog)
ok(story.PAUSE_LINE in ctx.text() and "Zwei Runden" in ctx.text() and "erscheint" not in ctx.text(), "status: paused: %r" % ctx.text())
story.finish_season(g, NOW)
ok(status(cog).text() == "Staffel 1 ist zu Ende.", "status: finished")
cog, guild, g, s, chan, log = setup_cog(draft=True)
tick(cog, guild, 10, 12)
story.pause(s, "mod")
ctx = status(cog)
ok("embed" not in ctx.replies[0] and "Ein Mod hat sie angehalten." in ctx.text() and "Die Abstimmung ruht" in ctx.text(), "status: a paused open round, without buttons: %r" % ctx.text())
cog, guild, g, s, chan, log = HIDDEN_D
NOW = at(10, 22, 30)
ctx = status(cog, slash=False)
ok("Gewählt: D · ausgeblendet." in ctx.text() and "Kai" not in ctx.text(), "status: a chosen option that names someone hidden is left out: %r" % ctx.text())
cog, guild, g, s, chan, log = setup_cog(draft=True)
tick(cog, guild, 10, 12)
node = story.current_node(s)
story.submit_proposal(node, 104, "Den Turm besteigen", at(10, 13)); story.judge_proposal(node, 104, True, at(10, 13))
tick(cog, guild, 10, 16)
cog._chat_optout = lambda guild: 1 / 0
NOW = at(10, 17)
ctx = status(cog)
ok([b.item.label for b in ctx.replies[0]["view"].children] == ["A · Tür öffnen", "B · Warten", "C · Fliehen", "D · ausgeblendet"] and ctx.replies[0]["embed"].fields[3].value == story.OPTION_HIDDEN_TEXT, "status while who opted out can't be told: option D is left out, the rest is shown")
del cog._chat_optout
# a channel change while the round is closed: the link leads to where the message is
tick(cog, guild, 10, 22)
other = Chan(33); guild.channels[33] = other
cmd(cog, "story_kanal_set", MOD, True, other)
NOW = at(10, 22, 0)
ok(g["channel_id"] == 33 and f"https://discord.com/channels/1/30/{node['message_id']}" in status(cog).text(), "status after a channel change in a closed round links to the old channel's message: %r" % status(cog).text())

# vorschlag
cog, guild, g, s, chan, log = setup_cog(draft=True)
tick(cog, guild, 10, 12)
node = story.current_node(s)
NOW = at(10, 13)
def propose(uid, text, *answer):
    answers[:] = list(answer); calls.clear()
    ctx = cmd(cog, "story_vorschlag", Mem(uid, f"M{uid}", roles=[555]), True, text=text)
    ok(private(ctx), "a proposal is answered privately")
    return ctx
ctx = propose(102, "Den Turm besteigen", NS(ok=True, reason=""))
ok(ctx.deferred == [True] and "angenommen" in ctx.text() and "16:00" in ctx.text() and node["proposals"]["102"]["ok"] is True, "vorschlag: ok")
ok("schon einen Vorschlag" in propose(102, "Noch einer").text() and not calls, "vorschlag: twice")
for text, expect in (("x" * 121, "zu lang"), ("   ", "leer"), ("Frag <@5>", "Erwähnungen"), ("Siehe https://x.y", "Links"), ("*fett*", "Formatierungszeichen")):
    ok(expect in propose(103, text).text() and not calls and "103" not in node["proposals"], f"vorschlag: a hard rule ({expect})")
g["optout"].append(103)
ok("nicht vorkommen darf" in propose(104, "Wir folgen Kai").text() and not calls, "vorschlag: it names someone who opted out")
g["optout"].remove(103)
ctx = propose(103, "Die Brücke sprengen", NS(ok=False, reason="Das passt nicht zum Kapitel."))
ok(ctx.text() == "Der Vorschlag wurde abgelehnt. Das passt nicht zum Kapitel." and node["proposals"]["103"]["ok"] is False, "vorschlag: refused with the reason: %r" % ctx.text())
ok("gleich noch einmal" in propose(104, "Warten", llm.LLMUnavailable("timeout")).text() and "104" not in node["proposals"], "vorschlag: the check failed")
def too_late():
    global NOW
    NOW = at(10, 16, 1)
    return NS(ok=True, reason="")
ok("zu spät" in propose(104, "Die Wache rufen", too_late).text() and "104" not in node["proposals"], "vorschlag: the verdict came too late")
NOW = at(10, 16, 30)
ok("keine Runde Vorschläge" in propose(105, "Laufen").text() and not calls, "vorschlag: the window is closed")
NOW = at(10, 13)
write(story.VERIFICATION_FILE, {"1": {"target_role_id": 555}})
ctx = cmd(cog, "story_vorschlag", Mem(105, "Ole"), True, text="Laufen")
ok(ctx.text() == "Abstimmen dürfen nur verifizierte Mitglieder." and not ctx.deferred and "105" not in node["proposals"], "vorschlag: not verified")

# optout and optin
cog, guild, g, s, chan, log = setup_cog(draft=True)
cog._chat_optout = lambda guild: 1 / 0
ctx = cmd(cog, "story_optout", Mem(101, "Rin"))
ok(101 in g["optout"] and "101" not in s["cast"] and g["next_draft"] is None and stored()["optout"] == [101], "optout works while chat can't be read: out of the cast, the draft dropped")
ok(private(ctx) and "Anthropic-API" in ctx.text() and "Notizen" in ctx.text() and "öffentlichen Kanälen" in ctx.text() and "Aktivitätszahlen" in ctx.text(), "optout says what went to the API: %r" % ctx.text())
cog, guild, g, s, chan, log = setup_cog(draft=True)
tick(cog, guild, 10, 12)
ctx = cmd(cog, "story_optout", Mem(101, "Rin"))
ok(s["cast"]["101"]["left"] == 2 and "nächsten Kapitel" in ctx.text() and "bleiben, wie sie sind" in ctx.text(), "optout with a chapter posted: the character leaves in the next one")
g["optout"].append(104)
write(story.CHAT_MEMORY_FILE, {"1": {"optout": [103]}})
g["optout"].append(103)
ctx = cmd(cog, "story_optin", Mem(103, "Kai"))
ok(103 not in g["optout"] and g["optin_override"] == [103] and "/mynotes" in ctx.text() and "Anthropic-API" in ctx.text() and "nicht zurück" in ctx.text(), "optin while opted out of chat: the override: %r" % ctx.text())
ctx = cmd(cog, "story_optin", Mem(104, "Ida"))
ok(104 not in g["optout"] and 104 not in g["optin_override"] and "/mynotes" not in ctx.text() and stored()["optin_override"] == [103], "optin without a chat opt-out: no override")
cmd(cog, "story_optout", Mem(103, "Kai"))
ok(103 in g["optout"] and g["optin_override"] == [], "optout again drops the override")
cog._chat_optout = lambda guild: 1 / 0
before = snap(g)
ctx = cmd(cog, "story_optin", Mem(103, "Kai"))
ok(snap(g) == before and "gerade nicht" in ctx.text(), "optin while chat can't be read: nothing changes")

# besetzung
cog, guild, g, chan, log = fresh()
ok(cmd(cog, "story_besetzung").text() == "Gerade läuft keine Staffel.", "besetzung: no season")
cog, guild, g, chan, log = fresh(with_season=True)
ok("wenn die Staffel beginnt" in cmd(cog, "story_besetzung").text(), "besetzung: setup")
g["season"]["status"] = "running"
ok("niemand" in cmd(cog, "story_besetzung").text(), "besetzung: nobody plays")
story.add_cast(g["season"], 101, "*Rin* @everyone", 1); story.add_cast(g["season"], 102, "Max", 1)
ctx = cmd(cog, "story_besetzung", slash=False)
ok(ctx.text() == f"Besetzung von Staffel {g['season']['id']}:\n\\*Rin\\* @everyone — die Rolle 0\nMax — die Rolle 1", "besetzung zeigen, names escaped: %r" % ctx.text())
write(story.CHAT_MEMORY_FILE, {"1": {"optout": [102]}})
ctx = cmd(cog, "story_besetzung")
ok("Max" not in ctx.text() and "Rin" in ctx.text() and "102" in g["season"]["cast"], "besetzung: who opted out of chat is not shown, though still in the cast until the next chapter: %r" % ctx.text())
clear(story.CHAT_MEMORY_FILE)
g["optout"].append(101)
ok("Rin" not in cmd(cog, "story_besetzung").text(), "nor who opted out here")
g["optout"].remove(101)
cog._chat_optout = lambda guild: 1 / 0
ctx = cmd(cog, "story_besetzung")
ok("nicht zeigen" in ctx.text() and "Rin" not in ctx.text() and "Max" not in ctx.text() and "Rolle" not in ctx.text(), "besetzung while who opted out can't be told: no names: %r" % ctx.text())
del cog._chat_optout
ctx = cmd(cog, "story_besetzung_entfernen", MOD, True, Mem(101, "Rin"))
ok("Rin ist aus der Besetzung genommen" in ctx.text() and "/story optout" in ctx.text() and "101" not in g["season"]["cast"] and stored()["season"]["cast"].keys() == {"102"}, "besetzung entfernen before the first chapter")
story.keep_draft(g, story.accept_chapter(chapter())[0]); story.post_draft(g, at(10, 12))
ctx = cmd(cog, "story_besetzung_entfernen", MOD, True, Mem(102, "Max"))
ok(g["season"]["cast"]["102"]["left"] == 2 and "nächsten Kapitel" in ctx.text() and "/story optout" not in ctx.text(), "besetzung entfernen after the first chapter: the character leaves")
before = snap(g)
ok("spielt gerade nicht mit" in cmd(cog, "story_besetzung_entfernen", MOD, True, Mem(104, "Ida")).text() and snap(g) == before, "besetzung entfernen: someone not playing")
# a full cast, worst case: names of 32 characters and roles of ROLE_MAX_CHARS, nearly all of it escaped
cog, guild, g, chan, log = fresh(with_season=True)
g["season"]["status"] = "running"
g["season"]["bible"] = {**g["season"]["bible"], "roles": ["*" * (story.ROLE_MAX_CHARS - 2) + f"{i:02d}" for i in range(story.BIBLE_ROLES)]}
for uid in range(1, story.CAST_MAX + 1): story.add_cast(g["season"], uid, "*" * 32, 1)
ctx = cmd(cog, "story_besetzung")
ok(len(g["season"]["cast"]) == story.CAST_MAX and ctx.text().count("\n") == story.CAST_MAX and len(ctx.text()) <= 2000 and len(ctx.replies) == 1, "besetzung zeigen with a full cast fits a message: %d" % len(ctx.text()))

# kanal
cog, guild, g, s, chan, log = setup_cog(draft=True)
ok("<#30>" in cmd(cog, "story_kanal").text(), "kanal zeigen")
chan.perms = False
ok("Rechte" in cmd(cog, "story_kanal").text(), "kanal zeigen names the problem")
chan.perms = True
g["channel_id"] = None
ok("kein Story-Kanal" in cmd(cog, "story_kanal").text(), "kanal zeigen without a channel")
g["channel_id"] = 30
bad = Chan(31, perms=False); guild.channels[31] = bad
ctx = cmd(cog, "story_kanal_set", MOD, True, bad)
ok("geht nicht" in ctx.text() and "Rechte" in ctx.text() and g["channel_id"] == 30, "kanal set refuses a channel without rights")
tick(cog, guild, 10, 12)
node = story.current_node(s)
old = node["message_id"]
new = Chan(32); guild.channels[32] = new
ctx = cmd(cog, "story_kanal_set", MOD, True, new)
ok(g["channel_id"] == 32 and chan.edits[-1] == {"view": None, "allowed_mentions": chan.edits[-1]["allowed_mentions"], "id": old}, "kanal set: the old message loses its buttons")
ok(ctx.deferred == [True] and len(new.sent) == 1 and node["message_id"] == new.sent[0]["id"] and len(buttons(new.sent[0])) == 3 and stored()["season"]["nodes"]["n1"]["message_id"] == node["message_id"], "the open round is posted in the new channel")
ok("neu gepostet" in ctx.text(), "and the mod is told: %r" % ctx.text())
ctx = cmd(cog, "story_kanal_aus")
ok(g["channel_id"] is None and s["status"] == "paused" and s["pause_reason"] == "channel" and not log.sent and stored()["season"]["status"] == "paused" and "pausiert" in ctx.text(), "kanal aus pauses the season, no notice")
moved = node["message_id"]
ok(f"https://discord.com/channels/1/32/{moved}" in status(cog).text(), "without a story channel the link still leads to the message, in its own channel")
node["channel_id"] = None
ok("discord.com" not in status(cog).text(), "no link for a message whose channel is unknown, without a story channel")
node["channel_id"] = 32
ctx = cmd(cog, "story_kanal_set", MOD, True, chan)
ok(g["channel_id"] == 30 and node["message_id"] is None and node["channel_id"] is None and len(chan.sent) == 1 and "/story weiter" in ctx.text() and "sobald es weitergeht" in ctx.text(), "kanal set while paused for the channel: the hint, nothing posted: %r" % ctx.text())
ok(new.edits and new.edits[-1]["view"] is None and new.edits[-1]["id"] == moved, "after kanal aus the old message still loses its buttons, in its own channel")
NOW = at(10, 14)
ctx = cmd(cog, "story_weiter")
ok(s["status"] == "running" and len(chan.sent) == 3 and chan.sent[1]["content"] == "Die Geschichte geht weiter." and node["message_id"] == chan.sent[2]["id"] and "Abstimmung bis 22:00" in ctx.text(), "weiter: the missing round is posted")
ok(node["channel_id"] == 30 and [m["embed"].title for m in chan.sent + new.sent if m.get("embed")] == ["Kapitel 1", "Kapitel 1", "Kapitel 1"] and len(new.sent) == 1, "once in the new channel, each channel's post its own: %r" % [m.get("embed") and m["embed"].title for m in chan.sent])
cog, guild, g, s, chan, log = setup_cog(draft=True)
tick(cog, guild, 10, 12)
node = story.current_node(s)
cmd(cog, "story_kanal_aus")
ctx = cmd(cog, "story_kanal_set", MOD, True, chan)
ok(node["message_id"] == chan.sent[0]["id"] and not chan.edits and len(chan.sent) == 1, "kanal aus, then the same channel again: the round stays where it is")
cmd(cog, "story_kanal_aus")
cmd(cog, "story_ende")
ok(s["status"] == "finished" and chan.edits[-1]["view"] is None and chan.edits[-1]["id"] == node["message_id"], "ende after kanal aus: the buttons go, in the message's own channel")
# zurueckziehen after a channel change: each message where it went
cog, guild, g, s, chan, log = setup_cog(draft=True)
tick(cog, guild, 10, 12); tick(cog, guild, 10, 22)
other = Chan(33); guild.channels[33] = other
cmd(cog, "story_kanal_set", MOD, True, other)
tick(cog, guild, 10, 22, 1)
node = story.current_node(s)
ok(node["channel_id"] == 30 and node["result_channel_id"] == 33 and other.sent[-1]["id"] == node["result_id"], "the chapter in the old channel, the result in the new one")
cmd(cog, "story_zurueckziehen")
ok(getattr(chan, "deleted", []) == [node["message_id"]] and getattr(other, "deleted", []) == [node["result_id"]], "zurueckziehen deletes each in its own channel")

# pause and weiter
cog, guild, g, s, chan, log = setup_cog(draft=True)
tick(cog, guild, 10, 12)
node = story.current_node(s)
ctx = cmd(cog, "story_pause")
ok(s["status"] == "paused" and s["pause_reason"] == "mod" and chan.sent[-1]["content"] == story.PAUSE_LINE and stored()["season"]["pause_reason"] == "mod" and "/story weiter" in ctx.text(), "pause")
ok(ctx.deferred == [True], "pause defers before it sends")
ok("pausiert schon" in cmd(cog, "story_pause").text(), "pause twice")
chan.perms = False
ok("Rechte" in cmd(cog, "story_weiter").text() and s["status"] == "paused", "weiter refuses an unusable channel")
chan.perms = True
NOW = at(10, 20)
count = len(chan.sent)
ctx = cmd(cog, "story_weiter")
ok(ctx.deferred == [True] and s["status"] == "running" and node["closes_at"] == at(11, 22) and stored()["season"]["nodes"]["n1"]["closes_at"] == at(11, 22), "weiter with under 4 hours left: the deadline moves to tomorrow")
ok(chan.sent[count]["content"] == "Die Geschichte geht weiter." and footer(chan.edits[-1]).startswith("Abstimmung bis 11.12. 22:00") and node["resync"] is False and len(buttons(chan.edits[-1])) == 3, "the line, and the message redrawn with the new deadline")
ok("Abstimmung bis 11.12. 22:00" in ctx.text(), "the mod is told the deadline: %r" % ctx.text())
ok("läuft schon" in cmd(cog, "story_weiter").text(), "weiter while running")

# ende
cog, guild, g, chan, log = fresh(with_season=True)
ctx = cmd(cog, "story_ende")
ok(g["season"]["status"] == "finished" and "verworfen" in ctx.text() and not chan.sent, "ende in setup: discarded, nothing in the channel")
ok("keine Staffel" in cmd(cog, "story_ende").text(), "ende of a finished season")
ok(status(cog).text() == "Gerade läuft keine Staffel.", "a discarded season is no season")
cog, guild, g, s, chan, log = setup_cog(draft=True)
tick(cog, guild, 10, 12)
node = story.current_node(s)
ctx = cmd(cog, "story_ende")
ok(ctx.deferred == [True] and s["status"] == "finished" and node["phase"] == "closed" and chan.edits[-1]["view"] is None and footer(chan.edits[-1]) == "Abstimmung geschlossen", "ende of a running season: the buttons go")
ok(chan.sent[-1]["content"] == "Staffel 1 ist beendet." and "beendet" in ctx.text() and stored()["season"]["status"] == "finished", "and the channel is told")
cog, guild, g, s, chan, log = setup_cog(draft=True)
story.pause(s, "mod")
cmd(cog, "story_ende")
ok(s["status"] == "finished" and g["next_draft"] is None, "ende of a paused season")
cog, guild, g, s, chan, log = setup_cog()
async def end_while_writing():
    global NOW
    NOW = at(10, 3)
    gate = asyncio.Event()
    async def waits(): await gate.wait(); return chapter()
    calls.clear(); answers[:] = [waits()]
    await cog._tick(guild, NOW)
    task = cog._tasks[1]
    await asking()
    ctx = Ctx(guild, MOD)
    await cog.story_ende.callback(cog, ctx)
    for _ in range(5): await asyncio.sleep(0)
    return task
task = run(end_while_writing())
ok(task.cancelled() and cog._tasks == {} and g["next_draft"] is None and s["status"] == "finished", "ende cancels the chapter being written")

# a mod command issued while the timer sends waits for it (the guild's lock)
def during_send(name, hour=12):
    """A tick that posts the chapter, and the command `name` issued while
    the post is under way; both run to the end in one event loop."""
    cog, guild, g, s, chan, log = setup_cog(draft=True)
    ctx, pending = Ctx(guild, MOD), []
    real = cog._delete_stray
    async def stray(*a):
        ctx.strays = True; await real(*a)
    cog._delete_stray, ctx.strays = stray, False
    async def go():
        global NOW
        NOW = at(10, hour)
        chan.slow = True
        chan.on_send = lambda: pending.append(asyncio.ensure_future(getattr(cog, name).callback(cog, ctx)))
        await cog._tick(guild, NOW)
        await pending[0]
    run(go())
    return cog, g, s, chan, ctx
cog, g, s, chan, ctx = during_send("story_ende")
node = s["nodes"]["n1"]
ok(s["status"] == "finished" and node["message_id"] == chan.sent[0]["id"] and chan.edits and chan.edits[-1]["id"] == node["message_id"] and chan.edits[-1]["view"] is None, "ende during the timer's post runs after it: it knows the message and takes its buttons")
ok(not getattr(chan, "deleted", []) and chan.sent[-1]["content"] == "Staffel 1 ist beendet.", "nothing stray, and the channel is told")
cog, g, s, chan, ctx = during_send("story_zurueckziehen")
ok(s["nodes"] == {} and getattr(chan, "deleted", []) == [chan.sent[0]["id"]] and not ctx.strays and "zurückgezogen" in ctx.text() and "nicht löschen" not in ctx.text(), "zurueckziehen during the timer's post runs after it and deletes the message itself")
# a tick and weiter at once: the round missing from the channel is posted once
cog, guild, g, s, chan, log = setup_cog(draft=True)
chan.fail = [refused()]
tick(cog, guild, 10, 12)
node = story.current_node(s)
story.pause(s, "mod")
ok(node["message_id"] is None and not chan.sent, "a paused round that was never posted")
async def both():
    global NOW
    NOW = at(10, 13)
    chan.slow = True
    await asyncio.gather(cog.story_weiter.callback(cog, Ctx(guild, MOD)), cog._tick(guild, NOW))
run(both())
chapters = [m for m in chan.sent if m.get("embed")]
ok(s["status"] == "running" and len(chapters) == 1 and node["message_id"] == chapters[0]["id"], "a tick and weiter at once post the chapter exactly once: %d" % len(chapters))

# neu
cog, guild, g, s, chan, log = setup_cog(draft=True)
ctx = cmd(cog, "story_neu")
ok(g["next_draft"] is None and stored()["next_draft"] is None and "neu geschrieben" in ctx.text(), "neu drops the draft")
ctx = cmd(cog, "story_neu")
ok("keinen Entwurf" in ctx.text() and "/story zurueckziehen" in ctx.text(), "neu without a draft")

# zurueckziehen
cog, guild, g, s, chan, log = setup_cog(draft=True); GUILD = guild
eco = economy.Economy(cog.bot); cog.bot.cogs["Economy"] = eco
ok("kein gepostetes Kapitel" in cmd(cog, "story_zurueckziehen").text(), "zurueckziehen without a chapter")
tick(cog, guild, 10, 12)
click(cog, Mem(104, "Ida"), "A", hour=13)
tick(cog, guild, 10, 22); tick(cog, guild, 10, 22, 1)
node = story.current_node(s)
ok(node["result_id"] is not None and eco.data["1"]["104"]["balance"] == story.VOTE_BITS, "a round decided, a member paid")
NOW = at(10, 22, 1)
ctx = cmd(cog, "story_zurueckziehen")
ok(ctx.deferred == [True] and private(ctx) and s["nodes"] == {} and s["current_node"] is None and sorted(chan.deleted) == sorted([node["message_id"], node["result_id"]]), "zurueckziehen deletes the chapter and its result")
ok(story.due_step(g, NOW) == "generate" and stored()["season"]["paid_carry"] == {"1": [104]} and "zurückgezogen" in ctx.text(), "the chapter is written anew; who was paid is carried")
answers[:] = [chapter()]
tick(cog, guild, 11, 3); tick(cog, guild, 11, 12)
again = story.current_node(s)
ok(again["round"] == 1 and again["paid"] == [104], "the replacement round knows who was paid")
text = click(cog, Mem(104, "Ida"), "B", day=11, hour=13)
ok("Bits" not in text and eco.data["1"]["104"]["balance"] == story.VOTE_BITS, "and does not pay them twice")

# streichen
cog, guild, g, s, chan, log = setup_cog(draft=True); GUILD = guild
tick(cog, guild, 10, 12)
node = story.current_node(s)
ok("keine Option D" in cmd(cog, "story_streichen").text(), "streichen without D")
story.submit_proposal(node, 103, "Den Turm besteigen", at(10, 13)); story.judge_proposal(node, 103, True, at(10, 13))
tick(cog, guild, 10, 16)
click(cog, Mem(103, "Kai"), "D", hour=17); click(cog, Mem(102, "Max"), "B", hour=17)
NOW = at(10, 17)
ctx = cmd(cog, "story_streichen")
ok(node["proposal"] is None and [o["key"] for o in node["options"]] == ["A", "B", "C"] and node["votes"] == {"102": "B"} and stored()["season"]["nodes"]["n1"]["votes"] == {"102": "B"}, "streichen: D and its votes are gone")
ok(ctx.deferred == [True] and len(buttons(chan.edits[-1])) == 3 and node["resync"] is False and "neu abstimmen" in ctx.text(), "the message is redrawn")
ok(click(cog, Mem(103, "Kai"), "A", hour=17).startswith("Deine Stimme: A."), "who voted for D votes again")

# who may run which command
MODS = {"story kanal", "story kanal set", "story kanal aus", "story besetzung entfernen", "story start", "story bibel", "story bibel neu",
        "story bibel annehmen", "story pause", "story weiter", "story ende", "story neu", "story zurueckziehen", "story streichen"}
MEMBERS = {"story", "story vorschlag", "story optout", "story optin", "story besetzung"}
cog, guild, g, chan, log = fresh()
every = {c.qualified_name: c for c in cog.story.walk_commands()} | {"story": cog.story}
ok(set(every) == MODS | MEMBERS, "every command is listed as for mods or members: %r" % sorted(set(every) ^ (MODS | MEMBERS)))
async def not_owner(user): return False
def checked(command, perms):
    ctx = NS(guild=guild, author=Mem(102, "Max"), permissions=perms, bot=NS(is_owner=not_owner))
    async def go():
        for check in command.checks: await discord.utils.maybe_coroutine(check, ctx)
    try: run(go()); return "ok"
    except discord.ext.commands.CheckAnyFailure: return "mods"
    except Exception as e: return type(e).__name__
for name, command in sorted(every.items()):
    mod = name in MODS
    ok(any("check_any" in c.__qualname__ for c in command.checks) == mod and any("guild_only" in c.__qualname__ for c in command.checks), f"{name}: the checks")
    ok(checked(command, discord.Permissions.none()) == ("mods" if mod else "ok"), f"{name}: a member without Manage Server {'is refused' if mod else 'may'}")
    ok(checked(command, discord.Permissions(manage_guild=True)) == "ok", f"{name}: Manage Server may")
ctx = Ctx(guild, Mem(102, "Max"))
run(cog.cog_command_error(ctx, discord.ext.commands.CheckAnyFailure([], [])))
ok(ctx.text() == "Das dürfen nur Mods mit dem Recht „Server verwalten“." and private(ctx), "the refusal is German and private")
ctx = Ctx(guild, Mem(102, "Max"), slash=False)
run(cog.cog_command_error(ctx, discord.ext.commands.MissingRequiredArgument(NS(name="text", displayed_name="text"))))
ok(ctx.text() == "Da fehlt noch etwas: `text`.", "a missing argument, in German")

# ---- six small fixes ----
def open_round():
    """A running season with its first round posted at 12:00."""
    global GUILD
    cog, guild, g, s, chan, log = setup_cog(draft=True); GUILD = guild
    tick(cog, guild, 10, 12)
    return cog, guild, g, s, chan, log, story.current_node(s)
def member_named(display, account, uid=1):
    m = Mem(uid, "x"); m.display_name, m.name = display, account
    return m
INVISIBLE = "​‍"
LINK_NAMES = ["https://discord.gg/abcd", "www.example.com", "discord.gg/x", "<@123>", "@everyone"]

# 1. a proposal judged after its round is gone
def retracts(g):
    def answer(): story.retract_round(g); return NS(ok=True, reason="")
    return answer
def ends(g):
    def answer(): story.finish_season(g, NOW); return NS(ok=True, reason="")
    return answer
for how, make in (("taken back", retracts), ("the season ended", ends)):
    cog, guild, g, s, chan, log, node = open_round()
    NOW = at(10, 13)
    answers[:] = [make(g)]
    outcome = run(cog.check_proposal(guild, 102, "Den Turm besteigen"))
    ok(outcome == ("late", ""), f"a verdict after the round was gone ({how}): late: {outcome!r}")
    ok(node["proposals"].get("102", {"ok": None})["ok"] is not True and not node["proposal"], f"({how}) nothing is written to the old node: {node['proposals']!r}")
    if how == "taken back": ok(s["nodes"] == {} and s["current_node"] is None, "the chapter is gone, and no node was brought back by the verdict")
    cog, guild, g, s, chan, log, node = open_round()
    NOW = at(10, 13)
    answers[:] = [make(g)]
    ctx = cmd(cog, "story_vorschlag", Mem(102, "Max", roles=[555]), True, text="Den Turm besteigen")
    ok(private(ctx) and ctx.text() == story._PROPOSAL_REPLIES["late"] and "angenommen" not in ctx.text(), f"vorschlag, round gone ({how}): the member is told it was late: {ctx.text()!r}")

# 2. opting out redraws the open round
for how in ("optout", "entfernen"):
    cog, guild, g, s, chan, log, node = open_round()
    story.add_cast(s, 103, "Kai", 1)
    story.submit_proposal(node, 104, "Wir folgen Kai", at(10, 13)); story.judge_proposal(node, 104, True, at(10, 13))
    tick(cog, guild, 10, 16)
    ok(node["resync"] is False and buttons(chan.edits[-1])[-1][0] == "D · Wir folgen Kai", f"{how}: option D names Kai while he may appear")
    count = len(chan.edits)
    if how == "optout": cmd(cog, "story_optout", Mem(103, "Kai"))
    else: cmd(cog, "story_besetzung_entfernen", MOD, True, Mem(103, "Kai"))
    ok(node["resync"] is True and stored()["season"]["nodes"]["n1"]["resync"] is True and len(chan.edits) == count, f"{how}: the open round is marked for a redraw, not drawn yet")
    tick(cog, guild, 10, 16, 1)
    shown = chan.edits[-1]
    ok(len(chan.edits) == count + 1 and node["resync"] is False and shown["id"] == node["message_id"], f"{how}: the next tick redraws the message")
    ok(shown["embed"].fields[3].name == "D · ausgeblendet" and shown["embed"].fields[3].value == story.OPTION_HIDDEN_TEXT and "Kai" not in json.dumps(shown["embed"].to_dict()), f"{how}: the field shows the placeholder")
    ok(buttons(shown)[-1][0] == "D · " + story.OPTION_HIDDEN and "Kai" not in json.dumps(buttons(shown)), f"{how}: and so does the button label: {buttons(shown)!r}")
# nothing to redraw: no season, no round, no message, a closed round
cog, guild, g, chan, log = fresh()
story.Story._mark_redraw(g)
cmd(cog, "story_optout", Mem(103, "Kai"))
ok(g["season"] is None and 103 in g["optout"], "optout without a season: nothing to mark, the opt-out holds")
cog, guild, g, s, chan, log = setup_cog(draft=True)
cmd(cog, "story_optout", Mem(104, "Ida")); cmd(cog, "story_besetzung_entfernen", MOD, True, Mem(101, "Rin"))
ok(s["nodes"] == {} and s["current_node"] is None and 104 in g["optout"], "no round yet: nothing is marked")
cog, guild, g, s, chan, log = setup_cog(draft=True)
chan.fail = [refused()]
tick(cog, guild, 10, 12)
node = story.current_node(s)
ok(node["phase"] == "open" and node["message_id"] is None and node["resync"] is False, "a round that was never posted")
cmd(cog, "story_optout", Mem(104, "Ida")); cmd(cog, "story_besetzung_entfernen", MOD, True, Mem(101, "Rin"))
ok(node["resync"] is False and stored()["season"]["nodes"]["n1"]["resync"] is False, "no message: nothing is marked")
cog, guild, g, s, chan, log, node = open_round()
tick(cog, guild, 10, 22)
ok(node["phase"] == "closed" and node["resync"] is False, "a closed round")
cmd(cog, "story_optout", Mem(104, "Ida")); cmd(cog, "story_besetzung_entfernen", MOD, True, Mem(101, "Rin"))
ok(node["resync"] is False, "a closed round is not marked")

# 3. no empty names in the cast
cog, guild, g, s, chan, log, node = open_round()
guild.member_map[108] = Mem(108, INVISIBLE)
for uid in (108, 102): story.cast_vote(node, uid, "A", at(10, 13))
tick(cog, guild, 10, 22)
ok(set(s["cast"]) == {"101", "102"} and all(_cast["name"] for _cast in s["cast"].values()), "a voter whose names are invisible characters does not join, a normal one does: %r" % s["cast"])
ok(guild.member_map[108].display_name == INVISIBLE and story._cast_name(guild.member_map[108]) == "", "(that member's name is empty once the invisible characters are gone)")

# 4. the cast hint on the vote reply
cog, guild, g, s, chan, log, node = open_round()
cog.bot.cogs["Chat"] = NS(optout_state=lambda guild: [{"id": 103, "shown": ["Kai"]}, {"id": 104, "self": ["Ida"]}])
text = click(cog, Mem(103, "Kai"), "A")
ok(text.startswith("Deine Stimme: A.") and "Nebenfigur" not in text and node["votes"]["103"] == "A", "opted out of chat: the vote counts, no hint: %r" % text)
cmd(cog, "story_optin", Mem(104, "Ida"))
ok(g["optin_override"] == [104] and 104 not in g["optout"], "ida opted in again for the story, though out of chat")
text = click(cog, Mem(104, "Ida"), "A")
ok("Nebenfigur" in text and "/story optout" in text and node["votes"]["104"] == "A", "opted out of chat but in for the story: the hint: %r" % text)
def unreadable(guild): raise RuntimeError("chat")
cog.bot.cogs["Chat"] = NS(optout_state=unreadable)
text = click(cog, Mem(105, "Ole"), "B")
ok("Nebenfigur" in text and node["votes"]["105"] == "B", "chat's opt-out can't be read: the hint is shown, the vote counts: %r" % text)
g["optout"].append(102)
text = click(cog, Mem(102, "Max"), "B")
ok("Nebenfigur" not in text and node["votes"]["102"] == "B", "chat's opt-out can't be read, but opted out of the story: no hint, the vote counts: %r" % text)

# 5. links and mentions in display names
for link in LINK_NAMES:
    ok(story._cast_name(member_named(link, "plain")) == "plain", f"a display name that is {link!r}: the account name")
    ok(story._cast_name(member_named(link, link)) == "" and story._cast_name(member_named(link, INVISIBLE)) == "", f"both names unusable ({link!r}): no name")
ok(story._cast_name(member_named("Ole *the* Great", "ole")) == "Ole *the* Great" and story._cast_name(member_named("  Ole \n Kai ", "x")) == "Ole Kai", "a usable display name is kept, on one line")
cog, guild, g, chan, log = fresh(with_season=True)
guild.member_map[108] = Mem(108, "https://discord.gg/abcd")
guild.member_map[109] = member_named("www.example.com", "plainname", 109)
guild.member_map[110] = member_named("<@123>", "@everyone", 110)
async def most_active(guild): return [108, 109, 110]
cog.active_ids = most_active
ctx = cmd(cog, "story_bibel_annehmen")
s = g["season"]
note = chan.sent[-1]["content"]
ok(s["status"] == "running" and "108" not in s["cast"] and "110" not in s["cast"], "annehmen: members whose names are both links or mentions are not in the cast, though most active: %r" % list(s["cast"]))
ok("109" in s["cast"] and s["cast"]["109"]["name"] == "plainname", "and one whose display name is a link plays under the account name: %r" % s["cast"].get("109"))
ok(len(chan.sent) == 1 and "plainname" in note and not any(t in note.lower() for t in ("http", "discord.gg", "<@", "www.", "@everyone")), "the announcement names no link or mention: %r" % note)
cog, guild, g, s, chan, log, node = open_round()
guild.member_map[108] = Mem(108, "https://discord.gg/abcd")
guild.member_map[109] = member_named("www.example.com", "plainname", 109)
for uid in (108, 109, 102): story.cast_vote(node, uid, "A", at(10, 13))
tick(cog, guild, 10, 22)
ok(set(s["cast"]) == {"101", "109", "102"} and s["cast"]["109"]["name"] == "plainname", "at the close, a voter whose names are both links does not join; one with a link display name joins under the account name: %r" % s["cast"])

# 6. besetzung entfernen for a member whose name is unusable
for bad in (INVISIBLE, "https://discord.gg/abcd", "<@123>"):
    cog, guild, g, chan, log = fresh(with_season=True)
    g["season"]["status"] = "running"
    story.add_cast(g["season"], 101, "Rin", 1)
    nameless = Mem(108, bad)
    ctx = cmd(cog, "story_besetzung_entfernen", MOD, True, nameless)
    ok(ctx.text() == "Das Mitglied spielt gerade nicht mit.", f"entfernen, not playing, name {bad!r}: the fallback wording: {ctx.text()!r}")
    story.add_cast(g["season"], 108, "Früher", 1)
    ctx = cmd(cog, "story_besetzung_entfernen", MOD, True, nameless)
    ok(ctx.text().startswith("Das Mitglied ist aus der Besetzung genommen.") and "108" not in g["season"]["cast"], f"entfernen, in the cast, name {bad!r}: the fallback wording: {ctx.text()!r}")

ok(not pinged, "every send and edit goes out without pings: %d did not" % len(pinged))

if fails: print(f"{fails} check(s) failed"); sys.exit(1)
print("story discord run: OK")
