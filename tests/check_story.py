"""Offline check of the story game's rules (cogs/story.py): no Discord, no model."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _setup import *
import copy, datetime, json
from cogs import story
story.STORY_FILE = os.path.join(TMP, "story_test.json")
NS = types.SimpleNamespace
fails = 0
def ok(c, l):
    global fails
    if not c: fails += 1; print("FAIL", l)

def at(day, hour, minute=0, month=12):
    return datetime.datetime(2026, month, day, hour, minute, tzinfo=story.STORY_TZ).timestamp()

WORDS = " ".join(["Wort"] * 150)
def opt(title, risk="mid", text="Was dann geschieht."): return NS(title=title, text=text, risk=risk)
def changes(**kw):
    fields = {f: [] for f in story.CHANGE_FIELDS}; fields.update(kw); return NS(**fields)
def chapter(text=WORDS, options=None, final=False, **kw):
    if options is None: options = [] if final else [opt("Tür öffnen", "low"), opt("Warten"), opt("Fliehen", "high")]
    return NS(chapter=text, options=options, state_changes=changes(**kw))
def why(result, **kw): return story.accept_chapter(result, **kw)[1]
# Day 10, 13:00 unless a time is given: inside every window of a round posted at noon.
def pay(node, uid, now=None): return story.pay_once(node, uid, at(10, 13) if now is None else now)
def judge(node, uid, verdict, now=None): return story.judge_proposal(node, uid, verdict, at(10, 13) if now is None else now)

def fresh(rounds=3):
    g = story.guild_story({}, 1); s = story.new_season(g, rounds=rounds)
    s["status"] = "running"; s["bible"] = {"roles": [f"Rolle {i}" for i in range(story.BIBLE_ROLES)]}
    return g, s
def draft(g, s, final=False, **kw):
    accepted, _ = story.accept_chapter(chapter(final=final, **kw), final=final)
    g["next_draft"] = story.make_draft(s, accepted)
def open_round(day=10, hour=12):
    g, s = fresh(); draft(g, s); return g, s, story.post_draft(g, at(day, hour))

# ---- accept_chapter ----
accepted, reason = story.accept_chapter(chapter(add_items=["  Schlüssel  "]))
ok(reason == "ok" and [o["key"] for o in accepted["options"]] == ["A", "B", "C"] and accepted["options"][0] == {"key": "A", "title": "Tür öffnen", "text": "Was dann geschieht.", "risk": "low"} and accepted["changes"]["add_items"] == ["Schlüssel"], "valid chapter: %r" % (accepted,))
ok(why(chapter(text="zu kurz")) == "length" and why(chapter(text=" ".join(["Wort"] * 401))) == "length" and why(chapter(text="W" * 4001 + " " + WORDS)) == "length", "length bounds")
ok(why(chapter(options=[opt("A1"), opt("B1")])) == "options" and why(chapter(options=[opt("Gehen"), opt("gehen"), opt("Bleiben")])) == "options", "three options with distinct titles")
ok(why(chapter(options=[opt("x" * 61), opt("b"), opt("c")])) == "options" and why(chapter(options=[opt("a", risk="extreme"), opt("b"), opt("c")])) == "options" and why(chapter(options=[opt("a", text=""), opt("b"), opt("c")])) == "options" and why(chapter(options=[NS(title="a"), opt("b"), opt("c")])) == "options", "option shape")
ok(why(chapter(final=True), final=True) == "ok" and why(chapter(), final=True) == "options" and why(chapter(final=True)) == "options", "the ending has no options, a round has three")
ok(why(NS(chapter=None, options=[])) == "shape" and why(NS(chapter=WORDS, options="A")) == "shape", "wrong shape")
ok(why(NS(chapter=WORDS, options=chapter().options, state_changes=NS(add_items=[]))) == "state" and why(chapter(add_flags=[1])) == "state" and why(chapter(add_flags="abc")) == "state", "state changes must be lists of strings")
clipped = story.accept_chapter(chapter(add_flags=[f"f{i}" for i in range(9)] + ["", "x" * 80]))[0]["changes"]["add_flags"]
ok(clipped == [f"f{i}" for i in range(5)], "long change lists are cut, not refused: %r" % clipped)
ok(why(chapter(text=WORDS + " <@123>")) == "markup" and why(chapter(text=WORDS + " https://x.example")) == "markup" and why(chapter(options=[opt("@everyone"), opt("b"), opt("c")])) == "markup", "no mentions or links")
ok(why(chapter(text=WORDS + " Rin lacht."), blocked_names=["Rin"]) == "names" and why(chapter(text=WORDS + " rin lacht."), blocked_names=["@Rin"]) == "names" and why(chapter(text=WORDS + " Die Rinde."), blocked_names=["Rin"]) == "ok", "blocked name as a whole word")
ok(why(chapter(options=[opt("Rin fragen"), opt("b"), opt("c")]), blocked_names=["Rin"]) == "names" and why(chapter(add_characters=["Rin"]), blocked_names=["Rin"]) == "names" and why(chapter(text=WORDS + " Al geht."), blocked_names=["Al"]) == "ok", "names in options and state count, two-letter names don't")
hit = lambda text, *names: bool(story.name_hits(text, list(names)))
ok(hit("Rins Hut liegt da.", "Rin") and hit("Rin's Hut", "Rin") and not hit("Die Rinse.", "Rin"), "genitive s still names the member")
ok(hit("Dort steht Max  Mustermann.", "Max Mustermann") and hit("Max\nMustermann", "Max Mustermann"), "a name over two spaces or a line break")
ok(hit("Rin lacht.", "✨Rin✨") and hit("Rin lacht.", "@Rin") and not hit("Wort", "✨✨"), "decoration around a name is ignored")
ok(not hit("Der Wirt und die Tür.", "Der", "und", "DIE") and hit("Der Wirt und die Tür.", "Wirt"), "the commonest words are never names")
ok(story.name_hits("Wort 123", [123, None, "Wort"]) == ["Wort"], "names that are no text are skipped")
kept = story.scrub_state({"items": ["Rins Hut", "Karte"], "characters": ["Rin", "Wirt"], "flags": ["Rin schuldet Geld"], "tension": 4}, ["Rin"])
ok(kept == {"items": ["Karte"], "characters": ["Wirt"], "flags": [], "tension": 4}, "state scrubbed of a name: %r" % kept)

# ---- next_state ----
state = story.next_state({"items": ["Lampe", "Seil"], "characters": [], "flags": ["Nacht"], "tension": 9},
                         {"add_items": ["lampe", "Karte"], "remove_items": ["SEIL"], "add_characters": ["Wirt"], "add_flags": [], "remove_flags": ["nacht"]}, "high")
ok(state == {"items": ["Lampe", "Karte"], "characters": ["Wirt"], "flags": [], "tension": 10}, "state merged, tension capped: %r" % state)
ok(story.next_state(story.empty_state(), {f: [] for f in story.CHANGE_FIELDS}, None)["tension"] == 0 and len(story.next_state(story.empty_state(), {**{f: [] for f in story.CHANGE_FIELDS}, "add_items": [str(i) for i in range(20)]})["items"]) == story.STATE_LIST_MAX, "no risk before the first choice; lists stay bounded")

# ---- schedule ----
ok(not story.can_post(at(10, 11, 59), last_day=None) and story.can_post(at(10, 12), last_day=None) and story.can_post(at(10, 18), last_day=None) and not story.can_post(at(10, 18, 1), last_day=None), "posting window 12:00-18:00")
ok(not story.can_post(at(10, 21, 50), last_day=None) and story.can_post(at(10, 21, 50), last_day=None, final=True), "a late start opens no round; the ending needs no voting time")
ok(not story.can_post(at(10, 13), last_day="2026-12-10") and story.can_post(at(11, 13), last_day="2026-12-10"), "one round per day")
times = story.round_times(at(10, 12, 30))
ok(times == {"opens_at": at(10, 12, 30), "proposal_at": at(10, 16), "closes_at": at(10, 22)}, "round times: %r" % times)
ok(story.round_times(at(10, 17))["proposal_at"] == at(10, 17), "posted after 16:00: no proposal window")
node = {"phase": "open", "closes_at": at(10, 22)}
ok(not story.extend_deadline(node, at(10, 14)) and node["closes_at"] == at(10, 22), "enough time left: deadline stays")
ok(story.extend_deadline(node, at(10, 21, 50)) and node["closes_at"] == at(11, 22), "resumed late: closes the next evening")
node = {"phase": "open", "closes_at": at(10, 22)}
ok(story.extend_deadline(node, at(12, 13)) and node["closes_at"] == at(12, 22), "resumed days later at noon: closes that evening")
node = {"phase": "resolved", "closes_at": at(10, 22)}
ok(not story.extend_deadline(node, at(11, 13)) and node["closes_at"] == at(10, 22), "only an open round is extended")
dst = lambda hour, minute=0: at(29, hour, minute, month=3)
ok(story.can_post(dst(18), last_day=None) and not story.can_post(dst(18, 1), last_day=None) and story.round_times(dst(12))["closes_at"] - dst(12) == 10 * 3600, "the day the clocks change keeps its wall-clock window")

# ---- votes ----
g, s, node = open_round()
ok(node["phase"] == "open" and node["id"] == "n1" and s["current_node"] == "n1" and g["next_draft"] is None and node["closes_at"] == at(10, 22), "posted draft is the open round")
ok([story.cast_vote(node, 5, k, at(10, 13)) for k in ("A", "A", "B", "D")] == ["ok", "same", "changed", "unknown"] and node["votes"] == {"5": "B"}, "vote, same, changed, unknown: %r" % node["votes"])
ok(story.cast_vote(node, 6, "A", at(10, 22)) == "closed", "no vote at the deadline")
ok(pay(node, 5) and not pay(node, 5) and node["paid"] == [5], "paid once per round")
ok(story.tally(node) == {"A": 0, "B": 1, "C": 0} and story.choose(node, "x") == ("B", "vote"), "tally and plain win")
story.cast_vote(node, 6, "C", at(10, 13))
picks = {story.choose(node, f"seed{i}") for i in range(30)}
ok(story.choose(node, "s") == story.choose(node, "s") and story.choose(node, "s")[1] == "tie" and {p[0] for p in picks} == {"B", "C"}, "tie drawn among the leaders, same seed same draw: %r" % picks)
node["votes"] = {}
ok(story.choose(node, "s") == ("A", "narrator"), "nobody voted: the low-risk option")
node["options"][0]["risk"] = "high"; node["options"][1]["risk"] = "mid"
ok(story.choose(node, "s") == ("A", "narrator"), "nobody voted, no low risk: the first option")
node["options"][2]["risk"] = "low"
ok(story.choose(node, "s") == ("C", "narrator"), "nobody voted: the low-risk option, wherever it stands")
story.submit_proposal(node, 3, "Offen", at(10, 13)); story.close_round(node, at(10, 22))
ok(node["phase"] == "closed" and node["closed_at"] == at(10, 22) and node["proposals"] == {} and story.cast_vote(node, 9, "A", at(10, 13)) == "closed" and not pay(node, 9), "a closed round takes no votes, pays nobody and drops its proposals")

# ---- pause, resume, a season cut short ----
g, s, node = open_round()
story.cast_vote(node, 5, "B", at(10, 13)); story.pause(s, "mod")
ok(story.due_step(g, at(10, 23)) is None and s["pause_reason"] == "mod", "paused: the deadline passes without a step")
ok(story.resume(s, at(10, 23)) and s["status"] == "running" and s["pause_reason"] is None and node["closes_at"] == at(11, 22) and node["votes"] == {"5": "B"} and not story.resume(s, at(10, 23)), "resumed: the round closes the next evening, votes stay")
ok(story.due_step(g, at(10, 23)) == "proposal" and story.draw_proposal(node, "s") is None, "the proposal step that fell into the pause is taken first")
ok(story.due_step(g, at(11, 21)) is None and story.due_step(g, at(11, 22)) == "close", "the extended round closes at its new deadline")
g, s, node = open_round()
story.cast_vote(node, 5, "B", at(10, 13)); pay(node, 5); story.submit_proposal(node, 6, "Hallo", at(10, 13)); story.finish_season(g, at(10, 14))
ok(s["status"] == "finished" and node["phase"] == "closed" and node["chosen"] is None and node["votes"] is None and node["tally"] == {"A": 0, "B": 1, "C": 0} and node["voters"] == [5] and node["proposals"] == {}, "cut short: the open round is closed and reduced: %r" % node["phase"])
ok(story.cast_vote(node, 7, "A", at(10, 15)) == "closed" and not pay(node, 7) and story.submit_proposal(node, 7, "Hallo", at(10, 15)) == "closed" and not story.remove_proposal(node) and story.tally(node) == {"A": 0, "B": 1, "C": 0} and story.due_step(g, at(10, 22)) is None, "nothing works on a finished season's round, and nothing crashes")

# ---- proposals ----
ok([story.proposal_error(t) for t in ("", "x" * 121, "geh zu <@1>", "siehe www.x.de", "**laut** rufen", "Die Tür leise öffnen")] == ["empty", "long", "mention", "link", "markup", None], "hard rules")
ok(story.clean_proposal("  Die   Tür\nöffnen​ ") == "Die Tür öffnen", "proposal on one line, no invisible characters")
ok(story.proposal_error("Rin um Hilfe bitten", ["Rin"]) == "names" and story.proposal_error("Den Wirt um Hilfe bitten", ["Rin"]) is None, "a proposal must not name someone who is out")
g, s, node = open_round()
long_text = "Wir " + "sehr " * 15 + "leise gehen"
ok(story.submit_proposal(node, 7, "Den Wirt fragen", at(10, 13)) == "ok" and story.submit_proposal(node, 7, "Noch einer", at(10, 13)) == "twice" and story.submit_proposal(node, 8, long_text, at(10, 16)) == "closed", "one proposal per member, only inside the window")
story.submit_proposal(node, 9, "Abgelehnt", at(10, 13))
ok(judge(node, 9, False) and judge(node, 7, True) and not judge(node, 99, True), "a verdict lands only on a proposal that is there")
story.submit_proposal(node, 11, "Prüfung fiel aus", at(10, 13)); story.withdraw_proposal(node, 11)
ok(story.submit_proposal(node, 11, "Noch einmal", at(10, 13)) == "ok", "a proposal whose check never ran may be sent again")
story.withdraw_proposal(node, 11)
drawn = story.draw_proposal(node, "seed")
ok(not judge(node, 7, True), "a verdict after the draw comes too late")
ok(drawn == {"by": 7, "text": "Den Wirt fragen"} and node["options"][-1] == {"key": "D", "title": "Den Wirt fragen", "text": "Den Wirt fragen", "risk": "mid"} and node["proposal_done"] and node["proposals"] == {}, "approved proposal becomes option D: %r" % (drawn,))
ok(story.submit_proposal(node, 10, "Zu spät", at(10, 13)) == "closed", "no proposals after the draw")
ok(story.cast_vote(node, 7, "D", at(10, 17)) == "ok" and pay(node, 7) and story.cast_vote(node, 8, "A", at(10, 17)) == "ok", "votes for D")
ok(story.remove_proposal(node) and node["votes"] == {"8": "A"} and node["proposal"] is None and len(node["options"]) == 3 and not story.remove_proposal(node), "mod removes option D, its votes lapse")
ok(story.cast_vote(node, 7, "D", at(10, 18)) == "unknown" and story.cast_vote(node, 7, "B", at(10, 18)) == "ok" and not pay(node, 7), "voting again after the removal pays no second time")
g, s, node = open_round()
story.submit_proposal(node, 8, long_text, at(10, 13)); judge(node, 8, True); story.draw_proposal(node, "seed")
ok(len(node["options"][-1]["title"]) <= story.OPTION_TITLE_MAX and node["options"][-1]["title"].endswith("…") and node["options"][-1]["text"] == long_text, "long proposal: clipped title, full text")
g, s, node = open_round()
story.submit_proposal(node, 8, "Nur abgelehnt", at(10, 13)); judge(node, 8, False); story.submit_proposal(node, 9, "Ungeprüft", at(10, 13))
ok(story.draw_proposal(node, "seed") is None and len(node["options"]) == 3 and node["proposal_done"], "nothing approved: no option D")
g, s, node = open_round()
story.submit_proposal(node, 8, "Gut", at(10, 13)); judge(node, 8, True); story.PROPOSALS_ENABLED = False
ok(story.draw_proposal(node, "seed") is None and len(node["options"]) == 3, "switched off: no option D")
g, s, node = open_round()
ok(story.submit_proposal(node, 8, "Gut", at(10, 13)) == "closed", "switched off: no proposals taken")
story.PROPOSALS_ENABLED = True
g, s, node = open_round()
story.submit_proposal(node, 7, "Den Wirt fragen", at(10, 13)); judge(node, 7, True); story.draw_proposal(node, "seed")
for uid in (7, 8, 9): story.cast_vote(node, uid, "D", at(10, 17))
story.close_round(node, at(10, 22))
ok(not story.remove_proposal(node) and story.choose(node, "s") == ("D", "vote"), "option D can't be removed once the round is closed")

# ---- cast, opt-out, voting rights ----
ok(story.CAST_SIZE <= story.CAST_MAX < story.BIBLE_ROLES, "the bible has roles to spare beyond a full cast")
members = [(i, False) for i in range(1, story.CAST_MAX + 1)] + [(50, True)]
cast = story.pick_cast(members, active=[9, 50, 3, 4, 9], excluded={3}, size=story.CAST_SIZE, seed="s1")
ok(cast[:2] == [9, 4] and len(cast) == story.CAST_SIZE and len(set(cast)) == story.CAST_SIZE and 3 not in cast and 50 not in cast and cast == story.pick_cast(members, active=[9, 50, 3, 4, 9], excluded={3}, size=story.CAST_SIZE, seed="s1"), "cast: active first, no bots, nobody excluded, same seed same cast: %r" % cast)
ok(len(story.pick_cast(members, active=[9, 50, 3, 4, 9], excluded={3}, seed="s1")) == story.CAST_SIZE, "the default size is CAST_SIZE")
ok(len(story.pick_cast(members, excluded=set(range(1, story.CAST_MAX - 1)), seed="s")) == 2, "small server: a smaller cast")
g, s = fresh()
story.set_optout(g, 3, True); story.set_optout(g, 3, True)
ok(g["optout"] == [3] and story.excluded_ids(g, chat_optout=[4, 5]) == {3, 4, 5}, "story opt-out plus chat opt-out")
story.set_optout(g, 4, False, chat_out=True)
ok(g["optin_override"] == [4] and story.excluded_ids(g, chat_optout=[4, 5]) == {3, 5}, "opting in lifts a chat opt-out for the story only")
story.set_optout(g, 4, True, chat_out=True); story.set_optout(g, 3, False)
ok(g["optout"] == [4] and g["optin_override"] == [] and story.excluded_ids(g, chat_optout=[4]) == {4}, "opting out again drops the override: %r" % g)
ok(story.add_cast(s, 1, "Rin", 1) and not story.add_cast(s, 1, "Rin", 1) and s["cast"]["1"] == {"name": "Rin", "role": "Rolle 0", "since": 1, "left": None}, "cast entry with the first free role")
for uid in range(2, story.CAST_MAX + 1): story.add_cast(s, uid, f"M{uid}", 2)
ok(len(s["cast"]) == story.CAST_MAX and not story.add_cast(s, story.CAST_MAX + 1, "Zu viel", 2), "cast is capped")
ok(story.leave_cast(s, 1, 2) and not story.leave_cast(s, 1, 2) and not story.leave_cast(s, 77, 2) and s["cast"]["1"]["left"] == 3, "leaving takes effect in the next chapter")
playing, leaving = story.cast_view(s, 3)
ok(leaving == [(1, "Rin", "Rolle 0")] and len(playing) == story.CAST_MAX - 1 and story.cast_view(s, 4)[1] == [] and (1, "Rin", "Rolle 0") not in story.cast_view(s, 4)[0], "written out once, then gone")
late = story.CAST_MAX + 1
ok(story.add_cast(s, late, "Neu", 3) and s["cast"][str(late)]["role"] == f"Rolle {story.CAST_MAX}" and not story.add_cast(s, 1, "Rin", 3), "a free seat gets a new role; nobody returns")
ok(story.may_vote([5, 6], 6) and not story.may_vote([5], 6) and story.may_vote([], None), "voting needs the verified role, unless none is set")
g, s = fresh(); story.add_cast(s, 1, "Rin", 1); story.add_cast(s, 2, "Mayu", 1); draft(g, s)
ok(not story.take_out(g, 77) and g["next_draft"] is not None, "taking out someone who isn't playing changes nothing")
ok(story.take_out(g, 1) and "1" not in s["cast"] and g["next_draft"] is None and story.due_step(g, at(10, 12)) == "generate", "out before the first chapter: never in the cast, chapter 1 is written again")
draft(g, s); node = story.post_draft(g, at(10, 12)); node["state"]["characters"] = ["Mayu", "Wirt"]
story.close_round(node, at(10, 22)); story.set_chosen(node, "s"); draft(g, s)
ok(story.take_out(g, 2) and s["cast"]["2"]["left"] == 2 and g["next_draft"] is None and story.due_step(g, at(10, 22)) == "generate" and not story.take_out(g, 2), "out while a chapter waits: it is thrown away, the next one writes the character out")
accepted, _ = story.accept_chapter(chapter())
ok(story.make_draft(s, accepted, blocked_names=["Mayu"])["state"]["characters"] == ["Wirt"] and story.cast_view(s, 2) == ([], [(2, "Mayu", "Rolle 1")]), "the rewritten chapter starts from a state without the name")
s["status"] = "finished"
ok(not story.take_out(g, 2), "nothing to take out of a finished season")

# ---- a whole season, step by step ----
g, s = fresh(rounds=3)
log = []
def run(now, votes=()):
    """Take every step due at `now`, like the timer, reloading from JSON in between."""
    global g, s
    while True:
        g = json.loads(json.dumps(g)); s = g["season"]
        step = story.due_step(g, now)
        if step is None: return
        log.append(step); node = story.current_node(s)
        seed = f"1:{s['id']}:{node['id'] if node else '-'}"
        if step == "generate":
            final = story.is_final_round(s, story.next_round(s)); draft(g, s, final=final, add_flags=[f"Runde {story.next_round(s)}"])
        elif step == "post":
            node = story.post_draft(g, now)
            for uid, key in votes: story.cast_vote(node, uid, key, now); pay(node, uid)
            if votes: pay(node, 9)  # took part, then lost the vote with option D
        elif step == "proposal": story.draw_proposal(node, seed)
        elif step == "close": story.close_round(node, now)
        elif step == "choose":
            if story.choose_round(s, seed):
                log.append("paused"); ok(story.due_step(g, now) is None, "paused for silence: no step"); story.resume(s, now)
        elif step == "resolve": story.resolve_round(node)
        elif step == "finish": story.finish_season(g, now)
        ok(len(log) < 60, "season does not loop")
        if len(log) >= 60: return
run(at(10, 9))
ok(log == ["generate"] and g["next_draft"]["round"] == 1 and g["next_draft"]["phase"] == "draft" and s["current_node"] is None, "before noon: chapter 1 is written and waits: %r" % log)
run(at(10, 12), votes=[(5, "C"), (6, "C"), (7, "A")]); run(at(10, 15))
ok(log == ["generate", "post"], "noon: posted, nothing else until 16:00: %r" % log)
run(at(10, 16)); run(at(10, 21, 59))
ok(log[2:] == ["proposal"] and story.current_node(s)["proposal_done"], "16:00: proposal step once: %r" % log)
run(at(10, 22))
first = s["nodes"]["n1"]
ok(log[3:] == ["close", "choose", "generate", "resolve"] and first["phase"] == "resolved" and first["chosen"] == "C" and first["chosen_by"] == "vote" and g["next_draft"]["round"] == 2 and g["next_draft"]["parent"] == "n1", "22:00: closed, chosen, next chapter written, resolved: %r" % log[3:])
ok(g["next_draft"]["state"] == {"items": [], "characters": [], "flags": ["Runde 1", "Runde 2"], "tension": 2}, "the chosen option's risk raises the tension: %r" % g["next_draft"]["state"])
run(at(10, 23)); run(at(11, 11))
ok(len(log) == 7, "nothing more that night or next morning")
run(at(11, 12)); run(at(11, 22)); run(at(12, 12)); run(at(12, 22))
ok(s["nodes"]["n2"]["chosen_by"] == "narrator" and s["nodes"]["n3"]["chosen_by"] == "narrator" and story.narrator_streak(s) == 2, "two rounds without votes in a row: %r" % story.narrator_streak(s))
ok(log.count("paused") == 1 and log[log.index("paused") - 1] == "choose" and log[log.index("paused") + 1] == "generate", "the second silent round pauses the season once, after the choice: %r" % log)
ok(g["next_draft"]["options"] == [] and g["next_draft"]["round"] == 4, "after the last vote the ending is written, without options")
run(at(13, 12))
first, last = s["nodes"]["n1"], s["nodes"]["n4"]
ok(log[-2:] == ["post", "finish"] and s["status"] == "finished" and last["phase"] == "resolved" and [n["id"] for n in story.path_nodes(s)] == ["n1", "n2", "n3", "n4"], "ending posted, season finished: %r" % log[-2:])
ok(first["votes"] is None and first["paid"] is None and first["tally"] == {"A": 1, "B": 0, "C": 2} and first["voters"] == [5, 6, 7, 9] and last["tally"] == {}, "votes reduced to tally and everyone who took part: %r" % ((first["tally"], first["voters"]),))
ok(story.due_step(g, at(14, 12)) is None, "a finished season takes no steps")
g, s = fresh(); s["status"] = "paused"
ok(story.due_step(g, at(10, 12)) is None and story.due_step(story.guild_story({}, 2), at(10, 12)) is None, "paused or no season: no steps")

# ---- restart after "closed" ----
g, s, node = open_round()
story.cast_vote(node, 5, "B", at(10, 13)); story.close_round(node, at(10, 22))
g = json.loads(json.dumps(g))
ok(story.due_step(g, at(10, 22, 5)) == "choose", "restart after closing continues with the choice")
story.set_chosen(story.current_node(g["season"]), "s")
ok(story.due_step(g, at(10, 22, 5)) == "generate" and story.current_node(g["season"])["chosen"] == "B", "then with the next chapter")

# ---- a late post, and a round that sat through downtime ----
g, s = fresh(); draft(g, s); node = story.post_draft(g, at(10, 17))
ok(story.due_step(g, at(10, 17)) == "proposal" and story.draw_proposal(node, "s") is None and story.due_step(g, at(10, 17)) is None and story.submit_proposal(node, 5, "Zu spät", at(10, 17)) == "closed", "posted after 16:00: the proposal step finds nothing, no option D")
g, s, node = open_round()
ok(story.due_step(g, at(11, 13)) == "close", "back a day late: the round is closed")
story.close_round(node, at(11, 13)); story.set_chosen(node, "s"); draft(g, s); story.resolve_round(node)
ok(story.due_step(g, at(11, 13)) is None and story.due_step(g, at(12, 11)) is None and story.due_step(g, at(12, 12)) == "post", "the next round is not posted on the day the last one really closed")

# ---- the gate for votes, deadlines the timer has not acted on yet ----
g, s, node = open_round()
ok(story.votable_node(g, at(10, 13)) is node and story.votable_node(g, at(10, 22)) is None and story.votable_node(story.guild_story({}, 2), at(10, 13)) is None, "votable: the open round before its deadline")
story.pause(s, "mod")
ok(story.votable_node(g, at(10, 13)) is None, "a paused season takes no votes or proposals")
story.resume(s, at(10, 13)); story.close_round(node, at(10, 14))
ok(story.votable_node(g, at(10, 15)) is None, "a closed round is not votable")
g, s, node = open_round()
ok(not pay(node, 5, at(10, 22)) and node["paid"] == [] and pay(node, 5, at(10, 21, 59)), "no bits after the deadline, even before the timer closes the round")
story.submit_proposal(node, 7, "Den Wirt fragen", at(10, 15, 59))
ok(not judge(node, 7, True, at(10, 16)) and node["proposals"] == {} and story.draw_proposal(node, "s") is None, "a verdict at 16:00 is too late, before the timer draws")
g, s, node = open_round()
story.submit_proposal(node, 7, "tür öffnen", at(10, 13)); judge(node, 7, True)
ok(story.draw_proposal(node, "s") is None and len(node["options"]) == 3, "a proposal that repeats an option's title is not drawn")
g, s, node = open_round()
story.submit_proposal(node, 7, "tür öffnen", at(10, 13)); judge(node, 7, True); story.submit_proposal(node, 8, "Den Wirt fragen", at(10, 13)); judge(node, 8, True)
ok(all(story.draw_proposal(json.loads(json.dumps(node)), f"s{i}") == {"by": 8, "text": "Den Wirt fragen"} for i in range(10)), "the draw is among the proposals that add something")
story.close_round(node, at(10, 22)); story.set_chosen(node, "s"); draft(g, s); story.finish_season(g, at(10, 23))
ok(g["next_draft"] is None and s["status"] == "finished", "cut short: the chapter that was waiting is dropped")

# ---- stored data and the cog ----
broken = story.guild_story({"1": {"seasons": None, "optout": None, "season": [], "channel_id": "x", "optin_override": [3]}}, 1)
ok(broken == {"channel_id": None, "season": None, "next_draft": None, "optout": [], "optin_override": [3], "seasons": 0} and story.guild_story({"1": {"seasons": True}}, 1)["seasons"] == 0, "values of the wrong kind are reset: %r" % broken)
store = {"1": "junk", "2": {"channel_id": 9}}
ok(story.guild_story(store, 1)["optout"] == [] and story.guild_story(store, 2) == {"channel_id": 9, "season": None, "next_draft": None, "optout": [], "optin_override": [], "seasons": 0} and story.guild_story(store, 1)["optout"] is not story.guild_story(store, 2)["optout"], "guild entry repaired and completed")
ok(story.new_season(store["2"], rounds=99)["rounds_total"] == story.ROUNDS_MAX and store["2"]["season"]["id"] == 1 and story.new_season(store["2"])["id"] == 2, "season ids count up, rounds are clamped")
cog = story.Story(NS(get_cog=lambda n: None))
cog._guild(1)["channel_id"] = 42; cog._save()
ok(json.load(open(story.STORY_FILE))["1"]["channel_id"] == 42 and story.Story(NS()).data["1"]["channel_id"] == 42, "the cog saves to and loads from its file")

# ---- node fields for the messages ----
g, s = fresh(); draft(g, s)
ok(g["next_draft"]["result_id"] is None and g["next_draft"]["resync"] is False and g["next_draft"]["message_id"] is None, "a fresh draft knows no message yet")
ok(g["next_draft"]["channel_id"] is None and g["next_draft"]["result_channel_id"] is None, "nor the channels of its messages")
node = story.post_draft(g, at(10, 12))
ok(node["result_id"] is None and node["resync"] is False, "posting keeps the new fields")

# ---- starting a season ----
def setup_season(bible=True):
    g = story.guild_story({}, 1); s = story.new_season(g)
    if bible: s["bible"] = {"roles": [f"Rolle {i}" for i in range(story.BIBLE_ROLES)]}
    return g, s
members = [(i, False) for i in range(1, story.CAST_MAX + 1)] + [(50, True)]
names = {uid: f"M{uid}" for uid in range(1, story.CAST_MAX + 1)}; names[50] = "Bot"
g, s = setup_season(bible=False); before = copy.deepcopy(g)
ok(story.begin_season(g, members, names=names, seed="s") is None and g == before, "no bible: the season does not start")
g, s = setup_season(); s["status"] = "paused"; before = copy.deepcopy(g)
ok(story.begin_season(g, members, names=names, seed="s") is None and g == before, "not in setup: the season does not start again")
ok(story.begin_season(story.guild_story({}, 2), members, names=names, seed="s") is None, "no season: nothing to start")
g, s = setup_season()
added = story.begin_season(g, members, active=[9, 50, 3, 4], excluded={3, 5}, names={k: v for k, v in names.items() if k != 4}, seed="s")
ok(added[0] == 9 and len(added) == story.CAST_SIZE - 1 and not {3, 4, 5, 50} & set(added) and added == [int(uid) for uid in s["cast"]], "cast picked: active first, no bot, nobody excluded, a member without a name left out: %r" % added)
ok([s["cast"][str(uid)]["role"] for uid in added] == [f"Rolle {i}" for i in range(len(added))] and s["cast"]["9"] == {"name": "M9", "role": "Rolle 0", "since": 1, "left": None}, "roles from the bible, in round 1: %r" % s["cast"])
ok(s["status"] == "running" and s["pause_reason"] is None and story.due_step(g, at(10, 9)) == "generate", "the season runs, chapter 1 is due")
g, s = setup_season()
ok(story.begin_season(g, [(50, True)], names=names, seed="s") == [] and s["cast"] == {} and s["status"] == "running", "an empty cast still starts")

# ---- moving up into the cast ----
g, s, node = open_round()
story.add_cast(s, 2, "Alt", 1); story.add_cast(s, 3, "Weg", 1); story.leave_cast(s, 3, 1)
for uid in (2, 7, 3, 5, 99, 6): story.cast_vote(node, uid, "A", at(10, 13))
story.cast_vote(node, 7, "B", at(10, 14))
added = story.join_cast(s, node, {2: "Alt", 3: "Weg", 5: "Fünf", 6: "Sechs", 7: "Sieben"})
ok(added == [7, 5, 6] and s["cast"]["7"] == {"name": "Sieben", "role": "Rolle 2", "since": 2, "left": None} and "99" not in s["cast"] and len(s["cast"]) == 5 and s["cast"]["3"]["left"] == 2, "voters join in the order of their first vote, only eligible ones, nobody twice: %r" % added)
ok(story.join_cast(s, node, {5: "Fünf", 7: "Sieben"}) == [], "joining again adds nobody")
g, s, node = open_round()
for uid in range(1, story.CAST_MAX - 1): story.add_cast(s, uid, f"M{uid}", 1)
for uid in (1, 20, 21, 22): story.cast_vote(node, uid, "A", at(10, 13))
ok(story.join_cast(s, node, {uid: f"M{uid}" for uid in (1, 20, 21, 22)}) == [20, 21] and len(s["cast"]) == story.CAST_MAX and "22" not in s["cast"], "joining stops at CAST_MAX")
node["votes"] = None
ok(story.join_cast(s, node, {22: "M22"}) == [], "reduced votes: nobody joins")

# ---- retracting a posted chapter ----
g, s, node = open_round()
node["message_id"] = 123; story.cast_vote(node, 5, "A", at(10, 13)); pay(node, 5); pay(node, 6)
removed = story.retract_round(g)
ok(removed is node and removed["message_id"] == 123 and s["nodes"] == {} and s["current_node"] is None and story.path_nodes(s) == [] and s["paid_carry"] == {"1": [5, 6]} and g["next_draft"] is None, "round 1 retracted: %r" % s["current_node"])
ok(story.due_step(g, at(10, 13)) == "generate", "after round 1 is retracted, chapter 1 is written anew")
draft(g, s)
ok(g["next_draft"]["id"] == "n2" and g["next_draft"]["round"] == 1 and g["next_draft"]["parent"] is None, "the new chapter 1 has a new id")
g = json.loads(json.dumps(g)); s = g["season"]
new = story.post_draft(g, at(11, 12))
ok(new["paid"] == [5, 6] and s["paid_carry"] == {} and new["votes"] == {} and not pay(new, 5, at(11, 13)) and pay(new, 7, at(11, 13)), "the replacement keeps who was paid, the votes are gone: %r" % new["paid"])
story.close_round(new, at(11, 22)); story.set_chosen(new, "s"); draft(g, s); story.resolve_round(new)
ok(story.post_draft(g, at(12, 12))["paid"] == [], "the carry is used once: the next round pays anew")

def round_two(phase):
    """A season at round 2, its round in `phase`."""
    g, s, first = open_round()
    story.cast_vote(first, 5, "B", at(10, 13)); story.close_round(first, at(10, 22)); story.set_chosen(first, "s")
    draft(g, s); story.resolve_round(first)
    second = story.post_draft(g, at(11, 12)); pay(second, 8, at(11, 13)); story.cast_vote(second, 8, "A", at(11, 13))
    if phase != "open":
        story.close_round(second, at(11, 22)); story.set_chosen(second, "s"); draft(g, s)
    if phase == "resolved":
        story.resolve_round(second)
    return g, s, first, second
for phase in ("open", "closed", "resolved"):
    g, s, first, second = round_two(phase)
    removed = story.retract_round(g)
    ok(removed is second and "n2" not in s["nodes"] and s["current_node"] == "n1" and [n["id"] for n in story.path_nodes(s)] == ["n1"] and first["phase"] == "closed" and first["chosen"] == "B" and first["chosen_by"] == "vote" and g["next_draft"] is None and s["paid_carry"] == {"2": [8]}, "round 2 retracted while %s" % phase)
    ok(story.due_step(g, at(11, 22, 5)) == "generate", "after round 2 is retracted (%s), chapter 2 is written anew: %r" % (phase, story.due_step(g, at(11, 22, 5))))
    draft(g, s)
    ok(g["next_draft"]["round"] == 2 and g["next_draft"]["parent"] == "n1" and g["next_draft"]["id"] not in ("n1", "n2"), "the new chapter 2 follows round 1 with a new id (%s)" % phase)
g, s, first, second = round_two("open"); story.pause(s, "mod")
ok(story.retract_round(g) is second and s["status"] == "paused" and s["current_node"] == "n1", "a paused season's chapter can be retracted")
g, s, first, second = round_two("open"); story.finish_season(g, at(11, 14)); before = copy.deepcopy(g)
ok(story.retract_round(g) is None and g == before, "nothing is retracted from a finished season")
g, s = fresh(); draft(g, s, final=True); story.post_draft(g, at(10, 12)); before = copy.deepcopy(g)
ok(story.retract_round(g) is None and g == before, "the ending is not retracted")
g, s = fresh(); draft(g, s); before = copy.deepcopy(g)
ok(story.retract_round(g) is None and g == before and story.retract_round(story.guild_story({}, 2)) is None, "nothing posted, or no season: nothing to retract")
g, s = setup_season()
ok(story.retract_round(g) is None, "a season in setup has nothing to retract")
# what the retracted round did to the cast is taken back
g, s, first, second = round_two("closed")
story.add_cast(s, 1, "Rin", 1); story.add_cast(s, 2, "Max", 1); story.add_cast(s, 3, "Kai", 2)
story.leave_cast(s, 2, 1)                                  # leaves in chapter 2, the one taken back
story.leave_cast(s, 1, 2)                                  # taken out while round 2 was current
story.add_cast(s, 4, "Ida", 3)                             # joined through round 2's vote
story.add_cast(s, 5, "Ole", 3); story.leave_cast(s, 5, 2)  # joined, then taken out
ok(s["cast"]["1"]["left"] == 3 and story.cast_view(s, 2)[1] == [(2, "Max", "Rolle 1")], "before: Rin would leave in chapter 3")
story.retract_round(g)
ok(s["cast"]["1"]["left"] == 2 and s["cast"]["2"]["left"] == 2 and s["cast"]["3"]["left"] is None and s["cast"]["3"]["since"] == 2, "round 2 retracted: who was taken out while it was current leaves in the new chapter 2; earlier comings and goings stay: %r" % s["cast"])
ok("4" not in s["cast"] and "5" not in s["cast"], "who joined through round 2's vote is out of the cast, also if taken out since: that vote is void")
playing, leaving = story.cast_view(s, 2)
ok(playing == [(3, "Kai", "Rolle 2")] and sorted(leaving) == [(1, "Rin", "Rolle 0"), (2, "Max", "Rolle 1")], "the new chapter 2 writes both out: %r" % (story.cast_view(s, 2),))
g, s, node = open_round()
story.add_cast(s, 1, "Rin", 1); story.add_cast(s, 2, "Max", 1)
story.leave_cast(s, 2, 1)
story.close_round(node, at(10, 22)); story.add_cast(s, 3, "Kai", 2)
story.retract_round(g)
ok(list(s["cast"]) == ["1"] and s["cast"]["1"]["left"] is None and story.cast_view(s, 1) == ([(1, "Rin", "Rolle 0")], []), "round 1 retracted: the initial cast stays; who left during it was never in the cast, as before the first chapter; who joined through it is gone: %r" % s["cast"])

# ---- proposals that name someone who is out by now ----
g, s, node = open_round()
for uid, text in ((1, "Rin um Hilfe bitten"), (2, "Rins Hut nehmen"), (3, "Den Wirt fragen"), (4, "Rin rufen"), (5, "Rin suchen")):
    story.submit_proposal(node, uid, text, at(10, 13))
judge(node, 1, True); judge(node, 2, True); judge(node, 3, True); judge(node, 5, False)
ok(story.drop_named_proposals(node, ["Rin"]) == 2 and sorted(node["proposals"]) == ["3", "4", "5"] and story.drop_named_proposals(node, ["Rin"]) == 0, "approved proposals naming someone out are dropped, genitive too; unjudged and refused ones stay: %r" % node["proposals"])
ok(story.draw_proposal(node, "s") == {"by": 3, "text": "Den Wirt fragen"}, "the clean one is drawn")

# ---- Economy.grant ----
from cogs import economy
economy.ECONOMY_FILE = os.path.join(TMP, "economy_test.json")
bank = economy.Economy(NS())
ok(bank.data == {} and bank.grant(1, 5, 20, "story vote") and bank.data == {"1": {"5": {"balance": 20, "last_payday": 0.0}}} and json.load(open(economy.ECONOMY_FILE)) == bank.data, "grant pays and saves: %r" % bank.data)
ok(bank.grant(1, 5, 5, "story vote") and bank.data["1"]["5"]["balance"] == 25, "grant adds to the balance")
saved, before = open(economy.ECONOMY_FILE).read(), copy.deepcopy(bank.data)
ok(not any(bank.grant(1, uid, amount, "x") for uid in (5, 6) for amount in (0, -5, True, 2.5, "10", None)) and bank.data == before and open(economy.ECONOMY_FILE).read() == saved, "no grant for a zero, negative or non-int amount, no account created")
ok(economy.Economy(NS()).data == before, "granted bits are loaded again")

print("story run:", "OK" if not fails else f"{fails} FAILED")
sys.exit(1 if fails else 0)
