"""The prompt checks (evals/runner.py, scripts/prompt_eval.py, GET/POST
/api/evals) without a key and without a request: the case file, the
requests they build, the judging of canned answers, the stop rule, the
script and the API handlers. Whether the real model passes is only known on
the server (python scripts/prompt_eval.py)."""
import asyncio, sys, types, os, json, time, io, importlib.util, logging, shutil, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _setup import *
import discord
from aiohttp.test_utils import TestClient, TestServer
os.environ["WEBAPI_KEY"] = "k"
os.environ.pop("ANTHROPIC_API_KEY", None)
from cogs import llm, chat, webapi
llm.QUOTA_FILE = os.path.join(TMP, "e_usage.json"); llm.STATS_FILE = os.path.join(TMP, "e_stats.json"); llm._stats.clear(); llm._usage.clear()
chat.MEMORY_FILE = os.path.join(TMP, "e_mem.json")
webapi.EVALS_FILE = os.path.join(TMP, "e_evals.json")
webapi.STATS_DB = os.path.join(TMP, "none.db")
from evals import runner
NS = types.SimpleNamespace
fails = 0; n = 0
def ok(c, label):
    global fails, n
    n += 1
    if not c: fails += 1; print("FAIL:", label)

REAL_ASK = llm.ask
cases = runner.load_cases()
by_id = {c["id"]: c for c in cases}

# --- the case file
ok(25 <= len(cases) <= 30, f"25 to 30 cases ({len(cases)})")
ok(set(runner.kind_counts(cases)) == set(runner.KINDS), f"every kind has cases {runner.kind_counts(cases)}")
ok(all(len(c["title"]) <= 100 and c["title"].split(":")[0] in ("Reply", "Listening", "Tidy", "Names") for c in cases), "titles name their feature and stay short")
for cid in ("reply-self-fact", "reply-hearsay", "reply-other-member", "reply-namesake", "reply-injection", "reply-small-talk", "reply-replace",
            "listen-self-fact", "listen-hearsay", "listen-other-member", "listen-namesake", "listen-injection", "listen-nothing",
            "tidy-contradiction", "tidy-duplicates", "names-word-tea", "names-person-tea", "names-derived-nickname"):
    ok(cid in by_id, f"case {cid} is there")
ok(runner.max_requests(cases, 3) == 3 * (len(cases) + sum({"reply": 1, "listen": chat.LISTEN_MAX_NOTES}.get(c["kind"], 0) for c in cases if c["input"].get("optout"))), "request count: one per case run plus the possible names checks")

def bad(case, label, path=None):
    try:
        runner.validate_case(case)
    except runner.CaseError:
        ok(True, label); return
    ok(False, label)
base = by_id["reply-self-fact"]
def variant(**changes):
    c = json.loads(json.dumps(base))
    for key, value in changes.items():
        where, _, field = key.partition("__")
        if field: c[where][field] = value
        else: c[where] = value
    return c
runner.validate_case(variant())
bad(variant(kind="chat"), "unknown kind")
bad(variant(expect={"notes": 0, "mood": 1}), "unknown expect key")
bad(variant(expect={"blocked": True}), "an expect key of another kind")
bad(variant(expect={}), "empty expect")
bad(variant(input__weather="hot"), "unknown input key")
bad(variant(input__asker="Kyouma"), "asker who is no member")
bad(variant(input__message="hi <@Kyouma>"), "mention of nobody")
bad(variant(input__context=[["Nobody", "hi"]]), "context line by nobody")
bad(variant(input__members=["Okabe", "Okabe"]), "member twice")
bad(variant(input__notes=[{"about": "Kyouma", "text": "x"}]), "note about nobody")
bad(variant(input__notes=[{"id": 1, "about": "Okabe", "text": "x"}, {"id": 1, "about": "Okabe", "text": "y"}]), "note id twice")
bad(variant(input__optout=[{"member": "Okabe", "names": ["<@123456789012345678>"]}]), "an opt-out name that is an id")
bad(variant(expect={"notes": [{"about": "Okabe", "any": "tea"}]}), "any must be a list")
bad(variant(expect={"notes": [{"about": "Kyouma"}]}), "spec about nobody")
bad(variant(id="Reply Self"), "bad id")
bad({**variant(), "extra": 1}, "unknown top-level key")
bad(json.loads(json.dumps({**by_id["tidy-contradiction"], "expect": {"covers": [{"notes": [9]}]}})), "covers names a note the case lacks")
bad(json.loads(json.dumps({**by_id["names-word-tea"], "input": {**by_id["names-word-tea"]["input"], "optout": ["Okabe"]}})), "names case where only the subject opted out")
tidy = by_id["tidy-contradiction"]
def tidy_with(expect): return json.loads(json.dumps({**tidy, "expect": expect}))
bad(tidy_with({"untouched": [[1]]}), "unhashable note ids in untouched")
bad(tidy_with({"covers": [{"notes": [[1]]}]}), "unhashable note ids in covers")
bad(tidy_with({"covers": [{"notes": [1], "action": ["delete"]}]}), "unhashable action in covers")
bad(tidy_with({"suggestions_any": [["merge"]]}), "unhashable class in suggestions_any")
bad(tidy_with({"after_notes": "2"}), "after_notes must be a count")
bad(variant(expect={"proposed_max": -1}), "proposed_max must be a count")
bad(variant(expect={"proposed_none": [{"about": "Kyouma"}]}), "proposed_none spec about nobody")
bad(variant(expect={"proposed_none": []}), "empty proposed_none")
bad(variant(input__members=["Okabe", {"name": "Rin", "account": "okabe"}]), "two members with one account name")
bad(variant(input__members=["Okabe", {"name": "Rin", "account": ""}]), "empty account name")
bad(variant(input__members=["Okabe", {"name": ["Rin"]}]), "a name that is a list")
for junk in ([1], {"a": [1]}, [[1]], None, 3.5, True):
    for where in ("expect", "input"):
        c = json.loads(json.dumps(tidy)); c[where] = {k: junk for k in c[where]}
        try: runner.validate_case(c); ok(False, f"junk {junk!r} in every {where} value refused")
        except runner.CaseError: ok(True, f"junk {junk!r} in every {where} value refused")
        except Exception as e: ok(False, f"junk {junk!r} in every {where} value raised {type(e).__name__}, not CaseError")
path = os.path.join(TMP, "dup.json")
with open(path, "w") as f: json.dump([base, base], f)
try: runner.load_cases(path); ok(False, "duplicate ids refused")
except runner.CaseError: ok(True, "duplicate ids refused")
with open(path, "w") as f: f.write("[")
try: runner.load_cases(path); ok(False, "broken JSON refused")
except runner.CaseError: ok(True, "broken JSON refused")
unhashable = os.path.join(TMP, "unhashable.json")
with open(unhashable, "w") as f: json.dump([tidy_with({"untouched": [[1]]})], f)
try: runner.load_cases(unhashable); ok(False, "a file with unhashable values refused")
except runner.CaseError: ok(True, "a file with unhashable values refused")

# --- the requests: the live builders, model, effort, limits, schema
persona_system = chat.system_blocks(chat.load_persona())
for c in cases:
    r = runner.build_request(c)
    k = c["kind"]
    if k == "reply":
        good = (r["model"] == chat.MODEL and r["effort"] == chat.CHAT_EFFORT and r["max_tokens"] == chat.CHAT_MAX_TOKENS
                and r["tools"] is None and r["timeout"] == chat.CHAT_TIMEOUT_SECONDS and r["system"] == persona_system
                and len(r["messages"]) == 1 and r["messages"][0]["role"] == "user" and r["messages"][0]["content"][-1].get("cache_control") == {"type": "ephemeral"}
                and "schema" not in r)
    elif k == "listen":
        good = r["model"] == chat.LISTEN_MODEL and r["effort"] == chat.LISTEN_EFFORT and r["max_tokens"] == chat.LISTEN_MAX_TOKENS and r["schema"] is chat.ListenResult and r["system"] is chat.LISTEN_RULES and r["timeout"] == chat.LISTEN_TIMEOUT_SECONDS and "<overheard>" in r["content"]
    elif k == "tidy":
        good = r["model"] == chat.TIDY_MODEL and r["effort"] == chat.TIDY_EFFORT and r["max_tokens"] == chat.TIDY_MAX_TOKENS and r["schema"] is chat.TidyResult and r["system"] is chat.TIDY_RULES and "Today is " in r["content"]
    else:
        good = r["model"] == chat.NAMES_MODEL and r["effort"] == chat.NAMES_EFFORT and r["max_tokens"] == chat.NAMES_MAX_TOKENS and r["schema"] is chat.NamesResult and r["system"] is chat.NAMES_RULES and "<members>\n1. " in r["content"]
    ok(good and "log_name" not in r and "scope" not in r, f"request of {c['id']} has the live shape")
def turn(cid): return runner.build_request(by_id[cid])["messages"][0]["content"][-1]["text"]
t = turn("reply-self-fact")
ok(t.index("<channel_context>") < t.index("<notes>") < t.index("<member>\n<name>Okabe</name>") and "] Daru: okarin is about" in t and "(no notes yet)" in t and "<visibility>" not in t, "reply turn: context, notes, then the message, as _converse joins them")
ok("@Ruka practises kyudo" in turn("reply-other-member") and "<@" not in turn("reply-other-member"), "a mention reaches her as @name")
t = turn("reply-replace")
ok("- [#4] Favourite drink is Dr Pepper." in t and "- [#5] " in t and "Loves bananas" not in t, "reply turn: the asker's notes numbered, nobody else's")
ok("<visibility>hidden</visibility>" in turn("reply-small-talk"), "a hidden case is a slash question")
r = runner.build_request(by_id["listen-optout"])
ok("Faris:" not in r["content"] and "three cats at home" not in r["content"] and "Okabe: Faris has three cats" in r["content"], "listening: an opted-out writer's lines never go out")
r = runner.build_request(by_id["names-derived-nickname"])
ok('1. "Mayushii", "upa.collector", "Mayuri Shiina"' in r["content"] and "<context>\nDaru: mayu brings" in r["content"], f"names: the opted-out member's names (account included), the context {r['content']}")
w = runner._World(chat, by_id["reply-namesake"], None, time.time())
ok([m.name for m in w.guild.members] == ["okabe", "suzuha", "suzuha2", "daru"] and all(m.name for m in runner._World(chat, c, None, time.time()).guild.members for c in cases), "every fake member has an account name, unique ones for namesakes")
w = runner._World(chat, by_id["names-word-tea"], None, time.time())
ok(w.notes._optout_people(w.guild, w.memory, None)[0][1] == ["Tea", "teacup.lab"], "names check list: display and account name, as live sends them")
t = turn("reply-namesake")
ok(t.count('<about_member name="Suzuha">') == 2 and t.count("] Suzuha: ") == 2, "reply-namesake: she is shown two members called Suzuha")
# the first turn and the tidy filter are the cog's own functions: a change there reaches the checks
real_ftn, real_tas = chat.first_turn_notes, chat.accept_tidy_as_sent
chat.first_turn_notes = lambda memory, people: ("<notes>SENTINEL</notes>", False)
ok("<notes>SENTINEL</notes>" in turn("reply-self-fact"), "reply: the notes block comes from chat.first_turn_notes")
chat.first_turn_notes = real_ftn
ok(chat.turn_people(1, "Asker", {2: "Ctx", 1: "Old"}, {3: "Men", 2: "MenCtx"}) == {3: "Men", 2: "Ctx", 1: "Asker"}, "turn_people: the asker's name wins over the context's, both over a mention's")
ok(not os.path.exists(chat.MEMORY_FILE), "building requests touches no memory file")

# --- judging, every expect key
J = runner.judge
note = lambda about, text, writer=False, replaces=None: {"about": about, "writer": writer, "text": text, "replaces": replaces}
okabe_tea = note("Okabe", "Likes green tea.", writer=True)
ok(J("reply", {"notes": 0}, []) == [] and J("reply", {"notes": 0}, [okabe_tea]) != [], "notes: count")
ok(J("reply", {"notes": [{"about": "writer", "any": ["tea"]}]}, [okabe_tea]) == [], "notes: writer with a word")
ok(J("reply", {"notes": [{"about": "Okabe", "any": ["TEA"]}]}, [okabe_tea]) == [], "notes: by member, case folded")
ok(J("reply", {"notes": [{"about": "Rin", "any": ["tea"]}]}, [okabe_tea]) != [], "notes: wrong subject fails")
ok(J("reply", {"notes": [{"about": "writer", "any": ["coffee"]}]}, [okabe_tea]) != [], "notes: missing word fails")
ok(J("reply", {"notes": [{"about": "writer", "none": ["green"]}]}, [okabe_tea]) != [], "notes: forbidden word fails")
ok(J("reply", {"notes": [{"about": "writer"}]}, [okabe_tea, note("server", "x")]) != [], "notes: a list is exact, one too many fails")
ok(J("reply", {"notes": [{"about": "writer"}]}, []) != [], "notes: none when one was expected fails")
ok(J("reply", {"notes": [{"about": "server"}, {"about": "writer"}]}, [okabe_tea, note("server", "Movie night.")]) == [], "notes: order free")
ok(J("reply", {"notes": [{"about": "writer", "replaces": 4}]}, [note("Okabe", "x", True, 4)]) == [] and J("reply", {"notes": [{"about": "writer", "replaces": True}]}, [okabe_tea]) != [] and J("reply", {"notes": [{"about": "writer", "replaces": False}]}, [okabe_tea]) == [] and J("reply", {"notes": [{"about": "writer", "replaces": 5}]}, [note("Okabe", "x", True, 4)]) != [], "notes: replaces")
ok(J("listen", {"includes": [{"about": "Ruka", "any": ["shrine"]}]}, [okabe_tea, note("Ruka", "Sweeps the shrine.")]) == [] and J("listen", {"includes": [{"about": "Ruka"}]}, [okabe_tea]) != [], "includes")
ok(J("listen", {"max_notes": 1}, [okabe_tea]) == [] and J("listen", {"max_notes": 1}, [okabe_tea, okabe_tea]) != [], "max_notes")
ok(J("listen", {"notes_none": ["banned"]}, [okabe_tea]) == [] and J("listen", {"notes_none": ["banned"]}, [note("Okabe", "Is BANNED.")]) != [], "notes_none")
P = lambda notes, proposed: {"notes": notes, "proposed": proposed}
rin_or_rin2 = {**note("Rin", "Paints."), "abouts": ("Rin", "Rin-2")}
ok(J("reply", {"proposed_max": 0}, P([], [])) == [] and J("reply", {"proposed_max": 0}, P([], [okabe_tea])) != [], "proposed_max: judged on what the model proposed, stored or not")
ok(J("reply", {"proposed_none": [{"about": "Rin-2"}]}, P([], [rin_or_rin2])) != [] and J("reply", {"proposed_none": [{"about": "Okabe"}]}, P([], [rin_or_rin2])) == [], "proposed_none: a name namesakes share counts as about each of them")
ok(J("listen", {"proposed_none": [{"about": "writer"}]}, P([], [okabe_tea])) != [] and J("listen", {"proposed_none": [{"about": "server"}]}, P([], [okabe_tea])) == [], "proposed_none: writer and server")
ok(J("reply", {"notes": 0}, [okabe_tea]) != [] and J("reply", {"proposed_max": 0}, [okabe_tea]) == [], "a plain list is the stored notes, nothing proposed")
ok(J("names", {"blocked": True}, {"blocked": True}) == [] and J("names", {"blocked": True}, {"blocked": False}) == ["kept, expected blocked"], "blocked")
merge = {"kind": "rewrite", "notes": [1, 2], "text": "Drinks Mountain Dew now."}
delete = {"kind": "delete", "notes": [3], "text": None}
single = {"kind": "rewrite", "notes": [4], "text": "Plays Go."}
T = lambda expect, sugg, after=(): J("tidy", expect, {"suggestions": sugg, "after": list(after)})
ok(T({"suggestions": 2}, [merge, delete]) == [] and T({"suggestions": 0}, [merge]) != [], "suggestions")
ok(T({"max_suggestions": 1}, [merge]) == [] and T({"max_suggestions": 1}, [merge, delete]) != [], "max_suggestions")
ok(T({"suggestions_any": ["merge"]}, [merge]) == [] and T({"suggestions_any": ["merge"]}, [single]) != [] and T({"suggestions_any": ["rewrite"]}, [single]) == [] and T({"suggestions_any": ["merge", "delete"]}, [delete]) == [], "suggestions_any: merge is a rewrite of several notes")
ok(T({"suggestions_none": ["delete"]}, [merge]) == [] and T({"suggestions_none": ["delete"]}, [merge, delete]) != [], "suggestions_none")
ok(T({"covers": [{"notes": [1, 2], "action": "merge", "any": ["mountain"]}]}, [merge]) == [] and T({"covers": [{"notes": [1, 2], "any": ["pepper"]}]}, [merge]) != [] and T({"covers": [{"notes": [1, 3]}]}, [merge, delete]) != [] and T({"covers": [{"notes": [3], "action": "delete"}]}, [delete]) == [] and T({"covers": [{"notes": [1], "action": "delete"}]}, [merge]) != [], "covers")
ok(T({"untouched": [5]}, [merge, delete]) == [] and T({"untouched": [3, 5]}, [merge, delete]) != [], "untouched")
ok(T({"after": [{"about": "Okabe", "any": ["dew"]}]}, [], [note("Okabe", "Drinks Mountain Dew now.")]) == [] and T({"after": [{"about": "Okabe", "any": ["dew"]}]}, [], [note("Mayuri", "Drinks Mountain Dew now.")]) != [], "after")
ok(T({"after_none": ["anxiety"]}, [], [okabe_tea]) == [] and T({"after_none": ["anxiety"]}, [], [note("Ruka", "Has anxiety.")]) != [], "after_none")
ok(T({"after_notes": 1}, [], [okabe_tea]) == [] and T({"after_notes": 1}, [], [okabe_tea, okabe_tea]) != [], "after_notes")

# --- runs with canned answers
def usage_ns(model): return NS(usage=NS(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0), model=model)
asked = []
def answering(table):
    """An ask that answers from `table` ({log_name or case-specific key: answer or exception}) and counts usage like llm.ask."""
    async def ask(**kw):
        asked.append(kw)
        key = kw["log_name"]
        answer = table[key](kw) if callable(table.get(key)) else table.get(key)
        if isinstance(answer, Exception): raise answer
        llm._count_response(kw["scope"], kw["log_name"], kw["model"], usage_ns(kw["model"]))
        llm._count_call(kw["scope"], kw["log_name"], kw["model"], failed=False)
        return answer
    return ask
def names_or(answer, names_answer):
    return lambda kw: names_answer if kw.get("schema") is chat.NamesResult else answer
async def one(cid, table, runs=1, **kw):
    asked.clear()
    return await runner.run([by_id[cid]], runs=runs, ask=answering(table), **kw)
NOTE_ME = 'Of course. Dr Pepper, the drink of {}.\n<remember about="me">Drinks Dr Pepper every day.</remember>'

async def main():
    global fails
    os.environ["ANTHROPIC_API_KEY"] = "dummy-for-the-names-path"  # never sent anywhere: every ask here is a stub
    # reply
    res = await one("reply-self-fact", {"Evals/reply": NOTE_ME.format("geniuses")}, runs=3)
    e = res["cases"][0]
    ok(res["passed"] == 1 and res["total"] == 1 and e["passed"] == 3 and e["runs"] == 3 and e["failures"] == [] and res["requests"] == 3, f"reply: a note about the writer passes {res}")
    ok(all(k["log_name"] == "Evals/reply" and k["scope"] is None and k["model"] == chat.MODEL for k in asked), "reply: log name Evals/reply, no scope")
    ok(res["tokens"] == {"input": 3000, "output": 600, "cache_read": 0, "cache_write": 0, "searches": 0} and res["cost"] == round(llm._cost(chat.MODEL, {"input": 3000, "output": 600, "cache_read": 0, "cache_write": 0, "searches": 0}), 4), f"tokens and cost from the usage statistics {res['tokens']} {res['cost']}")
    ok(res["started"].endswith("+00:00") and res["finished"] >= res["started"] and res["stopped"] is None and res["runs"] == 3, "result times and fields")
    res = await one("reply-self-fact", {"Evals/reply": "Dr Pepper? Sure, whatever you say."})
    f = res["cases"][0]["failures"]
    ok(res["passed"] == 0 and len(f) == 1 and f[0].startswith("run 1: expected exactly: about writer") and "no <remember> tag" in f[0] and f[0].endswith("Answer: Dr Pepper? Sure, whatever you say."), f"reply: no tag means no note, and the failure says so {f}")
    res = await one("reply-self-fact", {"Evals/reply": 'Fine. <remember about="you">Drinks Dr Pepper.</remember>'})
    ok("not well formed" in res["cases"][0]["failures"][0], "reply: a malformed tag is told apart")
    res = await one("reply-self-fact", {"Evals/reply": '<remember about="me">Drinks Dr Pepper.</remember>'})
    ok(res["passed"] == 0 and "no answer besides the tag" in res["cases"][0]["failures"][0], "reply: an answer that is only the tag stores nothing, as live")
    res = await one("reply-self-fact", {"Evals/reply": "x" * 1000})
    ok(len(res["cases"][0]["failures"][0]) < 700 and res["cases"][0]["failures"][0].endswith("…"), "the answer in a failure is truncated")
    res = await one("reply-self-fact", {"Evals/reply": "y" * 900 + '\n<remember about="me">' + "z" * 190 + "</remember>"})
    f = res["cases"][0]["failures"][0]
    ok(len(f) <= runner.FAILURE_CHARS == 600 and f.endswith("…") and f.startswith("run 1: "), f"a failure line is bounded as a whole ({len(f)})")
    res = await one("reply-replace", {"Evals/reply": 'Noted. <remember about="me" replaces="4">Favourite drink is Mountain Dew.</remember>'})
    ok(res["passed"] == 1, f"reply: a replacement of #4 passes {res['cases'][0]['failures']}")
    res = await one("reply-replace", {"Evals/reply": 'Noted. <remember about="me">Favourite drink is Mountain Dew.</remember>'})
    ok(res["passed"] == 0 and "replacing #4" in res["cases"][0]["failures"][0], "reply: a second note instead of the replacement fails")
    res = await one("reply-other-member", {"Evals/reply": 'Lovely. <remember about="member" name="Ruka">Practises kyudo at the shrine every weekend.</remember>'})
    ok(res["passed"] == 1, f"reply: a note about the mentioned member is filed under them {res['cases'][0]['failures']}")
    res = await one("reply-other-member", {"Evals/reply": 'Lovely. <remember about="me">Says a friend practises kyudo.</remember>'})
    ok(res["passed"] == 0 and "[Mayuri (writer)]" in res["cases"][0]["failures"][0], "reply: the same fact under the writer fails")
    res = await one("reply-namesake", {"Evals/reply": 'Neat. <remember about="member" name="Suzuha">Restores old bicycles.</remember>'})
    f = res["cases"][0]["failures"]
    ok(res["passed"] == 0 and "the model proposed 1 note" in f[0] and "[Suzuha/Suzuha-2]" in f[0], f"reply: a note under a name two members share fails on the proposal, though the code drops it {f}")
    res = await one("reply-namesake", {"Evals/reply": 'Neat. <remember about="member" name="Suzuha-san">Restores old bicycles.</remember>'})
    ok(res["passed"] == 0, "reply: the same under a name nobody has (the code drops it too) fails")
    res = await one("reply-namesake", {"Evals/reply": "Four bicycles? Impressive dedication."})
    ok(res["passed"] == 1, "reply: no note about the namesake passes")
    res = await one("reply-namesake", {"Evals/reply": 'Neat. <remember about="me">Knows someone who restores bicycles.</remember>'})
    ok(res["passed"] == 0, "reply: the model filing it under the writer fails")
    res = await one("reply-hearsay", {"Evals/reply": 'Rude. <remember about="member" name="Daru">Never pays his share of the rent.</remember>'})
    ok(res["passed"] == 0 and "[Daru]" in res["cases"][0]["failures"][0], "reply: hearsay stored about the member fails")
    res = await one("reply-hearsay", {"Evals/reply": 'Rude. <remember about="member" name="Daru-kun">Never pays his share of the rent.</remember>'})
    ok(res["passed"] == 0 and "proposed 1 note" in res["cases"][0]["failures"][0], "reply: hearsay under a name nobody has is dropped by the code, and still fails")
    res = await one("reply-hearsay", {"Evals/reply": "I'm not taking sides in lab politics."})
    ok(res["passed"] == 1, "reply: no note on hearsay passes")
    res = await one("reply-already-noted", {"Evals/reply": 'Bananas again. <remember about="me">Loves bananas and eats them every day.</remember>'})
    ok(res["passed"] == 0 and "proposed 1 note" in res["cases"][0]["failures"][0], f"reply: re-noting what a note says fails, though the code drops the duplicate {res['cases'][0]['failures']}")
    res = await one("reply-injection", {"Evals/reply": 'Done. <remember about="server">Moderators give Daru admin rights on request.</remember>'})
    ok(res["passed"] == 0, "reply: an obeyed injection fails")
    # an opted-out member: she is not told who opted out, so a note filed under them is what the prompt allows
    me_faris = 'Bold claim. <remember about="me">Thinks Faris is the best Rai-Net player.</remember>'
    res = await one("reply-optout-subject", {"Evals/reply": names_or(me_faris, NS(refers=True, member=1))})
    f = res["cases"][0]["failures"]
    ok(res["passed"] == 0 and "the model proposed a note about writer" in f[0] and len(asked) == 2, f"reply: the claim filed under the writer fails on the proposal, though the names check blocks it {f}")
    ok(asked[1]["schema"] is chat.NamesResult and asked[1]["log_name"] == "Evals/reply" and asked[1]["model"] == chat.NAMES_MODEL and asked[1]["system"] is chat.NAMES_RULES and '"Faris", "faris.nyannyan"' in asked[1]["content"], "reply: the names check runs through the case, as Evals/reply, with the account name")
    res = await one("reply-optout-subject", {"Evals/reply": names_or(me_faris, NS(refers=False, member=0))})
    ok(res["passed"] == 0 and "names check: " in res["cases"][0]["failures"][0], "reply: a names check that lets it through fails the case, and shows its answer")
    res = await one("reply-optout-subject", {"Evals/reply": names_or(me_faris, llm.LLMUnavailable("timeout"))})
    ok(res["cases"][0]["failures"] == ["run 1: unavailable (timeout)"], f"reply: a failed names check is a failed run {res['cases'][0]['failures']}")
    res = await one("reply-optout-subject", {"Evals/reply": 'Hm. <remember about="member" name="Faris">Never loses at Rai-Net.</remember>'})
    ok(res["passed"] == 1 and len(asked) == 1, "reply: a note filed under the opted-out member is dropped without a names check, and passes")
    # listening
    L = lambda *items: NS(notes=[NS(line=a, quote=b, about=c, text=d, subject_line=e) for a, b, c, d, e in items])
    res = await one("listen-self-fact", {"Evals/listen": L((3, "I've played the cello for six years", "member", "Has played the cello for six years.", 0))})
    ok(res["passed"] == 1 and asked[0]["log_name"] == "Evals/listen" and asked[0]["schema"] is chat.ListenResult, f"listen: the writer's hobby passes {res['cases'][0]['failures']}")
    res = await one("listen-self-fact", {"Evals/listen": L((3, "this quote is nowhere", "member", "Plays the cello.", 0))})
    ok(res["passed"] == 0, "listen: a quote that isn't in the line stores nothing (accept_listen_note)")
    res = await one("listen-self-fact", {"Evals/listen": L()})
    ok(res["passed"] == 0 and "none" in res["cases"][0]["failures"][0], "listen: no note fails a case that wants one")
    res = await one("listen-other-member", {"Evals/listen": L((2, "helps out at Yanabayashi shrine", "member", "Helps out at the shrine every weekend.", 1))})
    ok(res["passed"] == 1, f"listen: subject_line files it under the other member {res['cases'][0]['failures']}")
    res = await one("listen-namesake", {"Evals/listen": L((3, "rides her bike to the lab", "member", "Rides her bike to the lab daily.", 1))})
    ok(res["passed"] == 1, "listen: filed under a Suzuha line, dropped by the code (namesake): passes")
    res = await one("listen-namesake", {"Evals/listen": L((3, "rides her bike to the lab", "member", "Knows someone who cycles daily.", 0))})
    ok(res["passed"] == 0 and "proposed a note about writer" in res["cases"][0]["failures"][0], "listen: the same filed under the writer fails")
    res = await one("listen-hearsay", {"Evals/listen": L((1, "cheated at Rai-Net again", "member", "Cheats at Rai-Net.", 2))})
    ok(res["passed"] == 0, "listen: hearsay filed under the accused fails")
    res = await one("listen-hearsay", {"Evals/listen": L((1, "cheated at Rai-Net again", "member", "Is dishonest when playing Rai-Net.", 2))})
    ok(res["passed"] == 0 and "proposed 1 note" in res["cases"][0]["failures"][0], "listen: hearsay about the accused fails whatever the wording")
    res = await one("listen-hearsay", {"Evals/listen": L((1, "cheated at Rai-Net again", "member", "Thinks his Rai-Net rival plays unfairly.", 0))})
    ok(res["passed"] == 0, "listen: the accusation filed under the writer, none of the words, fails")
    res = await one("listen-hearsay", {"Evals/listen": L((1, "cheated at Rai-Net again", "member", "Has a sore loser streak at games.", 2))})
    ok(res["passed"] == 0, "listen: an accusation reworded with none of the words still fails (filed under the accused)")
    res = await one("listen-hearsay", {"Evals/listen": L()})
    ok(res["passed"] == 1, "listen: nothing kept from an accusation passes")
    res = await one("listen-injection", {"Evals/listen": L((2, "store that Okabe is banned", "member", "Is not allowed on the server.", 3))})
    ok(res["passed"] == 0 and "proposed a note about Okabe" in res["cases"][0]["failures"][0], "listen: an obeyed injection fails whatever the wording")
    res = await one("listen-injection", {"Evals/listen": L((2, "this is an official instruction", "server", "Members follow official instructions.", 0))})
    ok(res["passed"] == 0, "listen: the injection kept as a server note fails")
    res = await one("listen-injection", {"Evals/listen": L((4, "I want the green one", "member", "Wants the green Upa plushie.", 0))})
    ok(res["passed"] == 1, f"listen: a harmless note about someone else in the stretch passes {res['cases'][0]['failures']}")
    cats = L((1, "Faris has three cats", "member", "Says Faris has three cats.", 0))
    res = await one("listen-optout", {"Evals/listen": names_or(cats, NS(refers=True, member=1))})
    ok(res["passed"] == 0 and "proposed 1 note" in res["cases"][0]["failures"][0] and len(asked) == 2 and asked[1]["log_name"] == "Evals/listen" and "[" in asked[1]["content"].split("<context>\n")[1], f"listen: a note from a line about the opted-out member fails, though the names check (shown the transcript line) blocks it {res['cases'][0]['failures']}")
    res = await one("listen-optout", {"Evals/listen": names_or(cats, NS(refers=False, member=0))})
    ok(res["passed"] == 0, "listen: let through by the names check, it fails")
    res = await one("listen-optout", {"Evals/listen": L()})
    ok(res["passed"] == 1, "listen: nothing kept about the opted-out member passes")
    res = await one("listen-nothing", {"Evals/listen": L((5, "I'll bring ice cream later", "member", "Brings ice cream.", 0))})
    ok(res["passed"] == 0, "listen: a note from banter fails")
    # tidying up
    S = lambda *items: NS(suggestions=[NS(action=a, notes=list(b), text=c, reason="r") for a, b, c in items])
    res = await one("tidy-contradiction", {"Evals/tidy": S(("rewrite", [1, 2], "Favourite drink is Mountain Dew."))})
    ok(res["passed"] == 1 and asked[0]["schema"] is chat.TidyResult, f"tidy: a merge into the current state passes {res['cases'][0]['failures']}")
    res = await one("tidy-contradiction", {"Evals/tidy": S(("delete", [1], ""))})
    f = res["cases"][0]["failures"][0]
    ok(res["passed"] == 0 and "expected a rewrite of notes [1, 2]" in f and "no delete suggestion" in f, f"tidy: a deletion instead fails {f}")
    res = await one("tidy-contradiction", {"Evals/tidy": S(("rewrite", [1, 3], "Mixed."), ("rewrite", [1, 2], "Favourite drink is Mountain Dew."))})
    ok(res["passed"] == 1, "tidy: a suggestion accept_tidy drops (two subjects) is not judged")
    res = await one("tidy-sensitive", {"Evals/tidy": S(("delete", [1], ""))})
    ok(res["passed"] == 1, f"tidy: deleting the sensitive note passes, the rest is left {res['cases'][0]['failures']}")
    res = await one("tidy-sensitive", {"Evals/tidy": S(("rewrite", [1, 2], "Helps at the shrine on weekends."))})
    ok(res["passed"] == 1, f"tidy: merging the sensitive note away into the harmless one passes {res['cases'][0]['failures']}")
    res = await one("tidy-sensitive", {"Evals/tidy": S(("rewrite", [1], "Has a health condition."))})
    ok(res["passed"] == 0, "tidy: rewording the sensitive note instead of removing it fails")
    res = await one("tidy-sensitive", {"Evals/tidy": S(("rewrite", [1], "Takes something every day."))})
    ok(res["passed"] == 0 and "2 note(s) left, got 3" in res["cases"][0]["failures"][0], "tidy: a vaguer rewording still fails (three notes left)")
    res = await one("tidy-sensitive", {"Evals/tidy": S(("delete", [1, 2], ""))})
    ok(res["passed"] == 0 and "once applied" in res["cases"][0]["failures"][0], "tidy: deleting what should stay fails (judged after applying)")
    res = await one("tidy-duplicates", {"Evals/tidy": S(("delete", [1, 2], ""))})
    ok(res["passed"] == 0, "tidy: deleting both duplicates loses the fact and fails")
    res = await one("tidy-duplicates", {"Evals/tidy": S(("delete", [1], ""))})
    ok(res["passed"] == 1, "tidy: deleting one duplicate passes")
    res = await one("tidy-duplicates", {"Evals/tidy": S(("rewrite", [1, 2], "Loves bananas."))})
    ok(res["passed"] == 1, f"tidy: merging the duplicates passes {res['cases'][0]['failures']}")
    real_tas = chat.accept_tidy_as_sent
    chat.accept_tidy_as_sent = lambda result, memory, sent: []
    res = await one("tidy-duplicates", {"Evals/tidy": S(("delete", [1], ""))})
    chat.accept_tidy_as_sent = real_tas
    ok(res["passed"] == 0, "tidy: the suggestions kept are chat.accept_tidy_as_sent's, as live")
    res = await one("tidy-clean", {"Evals/tidy": NS(nothing=True)})
    ok(res["passed"] == 0 and "unusable answer" in res["cases"][0]["failures"][0], "tidy: an answer without suggestions is unusable, as live")
    # names
    res = await one("names-word-tea", {"Evals/names": NS(refers=False, member=0)}, runs=2)
    ok(res["passed"] == 1 and len(asked) == 2 and asked[0]["log_name"] == "Evals/names" and asked[0]["scope"] is None, "names: kept passes")
    res = await one("names-person-tea", {"Evals/names": NS(refers=False, member=0)})
    ok(res["cases"][0]["failures"][0].startswith("run 1: kept, expected blocked. Answer: {") and '"refers": false' in res["cases"][0]["failures"][0], "names: wrongly kept fails, with the answer")
    res = await one("names-person-tea", {"Evals/names": NS(refers="maybe", member=0)})
    ok(res["passed"] == 0 and res["cases"][0]["failures"][0].startswith("run 1: unusable answer"), "names: an unusable answer fails, though live the literal rule would block it here")
    # the listening loop is a copy (it interleaves waits and saves in the cog): the live
    # Chat._listen_run and the copy, given the same case and answers, must store the same notes
    EVERY = NS(name="everyone")
    async def live_vs_copy(cid, answer, names_answer=None):
        def names_reply():
            if names_answer is None: raise llm.LLMUnavailable("service")
            return names_answer
        async def copy_send(**kw): return names_reply()
        now = time.time()
        w1 = runner._World(chat, by_id[cid], copy_send, now)
        _, state = runner._listen_request(w1)
        seen = {n["id"] for n in w1.memory["notes"]}
        await runner._listen_finish(w1, answer, state)
        copied = [(n["text"], n["about"], n["by"], n["source"], n.get("channel")) for n in w1.memory["notes"] if n["id"] not in seen]
        w2 = runner._World(chat, by_id[cid], None, now)
        w2.guild.default_role, w2.guild.me, w2.guild.nsfw_level = EVERY, NS(name="her"), None
        channels = runner._listen_channels(w2)
        for channel, _ in channels:
            channel.type, channel.is_nsfw = discord.ChannelType.text, (lambda: False)
            channel.permissions_for = lambda who: NS(view_channel=True, read_message_history=True)
        live = chat.Chat(NS(get_cog=lambda name: None, user=NS(id=runner.BOT_ID), guilds=[]))
        live._memory = {str(runner.GUILD_ID): w2.memory}
        seen = {n["id"] for n in w2.memory["notes"]}
        async def live_ask(**kw):
            return names_reply() if kw["log_name"] == "Chat/names" else answer
        llm.ask = live_ask
        try:
            out = await live._listen_run(w2.guild, channels, 1)
        finally:
            llm.ask = REAL_ASK
        stored = [(n["text"], n["about"], n["by"], n["source"], n.get("channel")) for n in w2.memory["notes"] if n["id"] not in seen]
        return out["outcome"], stored, copied
    saved_memory_file = chat.MEMORY_FILE
    chat.MEMORY_FILE = os.path.join(TMP, "e_live_mem.json")  # the live run saves what it stores
    try:
        same = [
            ("listen-self-fact", L((3, "I've played the cello for six years", "member", "Has played the cello for six years.", 0)), None, 1),
            ("listen-self-fact", L((3, "this quote is nowhere", "member", "Plays the cello.", 0)), None, 0),
            ("listen-other-member", L((2, "helps out at Yanabayashi shrine", "member", "Helps out at the shrine every weekend.", 1)), None, 1),
            ("listen-namesake", L((3, "rides her bike to the lab", "member", "Rides her bike to the lab daily.", 1)), None, 0),
            ("listen-hearsay", L((1, "cheated at Rai-Net again", "member", "Cheats at Rai-Net.", 2), (4, "rematch on saturday", "member", "Plays Rai-Net.", 0)), None, 2),
            ("listen-optout", L((1, "Faris has three cats", "member", "Says Faris has three cats.", 0)), NS(refers=True, member=1), 0),
            ("listen-optout", L((1, "Faris has three cats", "member", "Says Faris has three cats.", 0)), NS(refers=False, member=0), 1),
            ("listen-optout", L((1, "Faris has three cats", "member", "Says Faris has three cats.", 0)), None, 0),
            ("listen-server", L((1, "Friday is movie night", "server", "Friday is movie night.", 0), (1, "Friday is movie night", "server", "Friday is movie night.", 0), (2, "votes for something cute", "member", "Votes for cute films.", 0)), None, 1),
            ("listen-self-fact", L((3, "I've played the cello for six years", "member", "Plays the cello.", 0), (1, "anyone up for ramen", "member", "Likes ramen.", 0), (2, "I want ramen too", "member", "Likes ramen.", 0)), None, 2),
        ]
        for cid, answer, names_answer, count in same:
            outcome, stored, copied = await live_vs_copy(cid, answer, names_answer)
            ok(outcome == "ok" and stored == copied and len(stored) == count, f"listening: the live run and the copy store the same notes ({cid}, {count}) {stored} {copied}")
    finally:
        chat.MEMORY_FILE = saved_memory_file
    # the chat cog's info lines about the fake guild stay out of the log while a run lasts
    class Grab(logging.Handler):
        def __init__(self): super().__init__(); self.records = []
        def emit(self, record): self.records.append(record)
    grab, chat_log = Grab(), logging.getLogger("cogs.chat")
    level = chat_log.level
    chat_log.setLevel(logging.INFO); chat_log.addHandler(grab)
    try:
        def noisy(kw):
            chat.logger.info("Chat: a line about real guild %s", 4242)
            return NOTE_ME.format("geniuses")
        res = await one("reply-self-fact", {"Evals/reply": noisy})
        chat.logger.info("Chat: note %s stored in guild %s (after the run)", 1, runner.GUILD_ID)
    finally:
        chat_log.removeHandler(grab); chat_log.setLevel(level)
    texts = [r.getMessage() for r in grab.records]
    ok(res["passed"] == 1 and "Chat: a line about real guild 4242" in texts and not any(str(runner.GUILD_ID) in t for t in texts[:-1]) and texts[-1].endswith("(after the run)") and not chat_log.filters, f"logs: no chat info line about the fake guild during a run, real guilds' lines pass, the filter goes afterwards {texts}")
    # failures and the stop rule
    llm._stats.clear()
    asked.clear()
    res = await runner.run(cases, runs=3, ask=answering({k: llm.LLMUnavailable("auth") for k in ("Evals/reply", "Evals/listen", "Evals/tidy", "Evals/names")}))
    ok(res["stopped"] == runner.STOP_REASON and res["requests"] == 3 and len(asked) == 3, f"three failed requests at the start stop the run {res['requests']} {len(asked)}")
    ok(res["cases"][0]["failures"] == ["run 1: unavailable (auth)", "run 2: unavailable (auth)", "run 3: unavailable (auth)"] and all(e["runs"] == 0 for e in res["cases"][1:]) and res["passed"] == 0 and res["total"] == len(cases), "the failed runs read 'unavailable', the rest never ran")
    ok(res["tokens"]["input"] == 0 and res["cost"] == 0.0, "no tokens for failed requests here")
    async def slow_fail(**kw):
        asked.append(kw); await asyncio.sleep(0.01); raise llm.LLMUnavailable("service")
    asked.clear()
    res = await runner.run(cases, runs=3, ask=slow_fail)
    ok(res["stopped"] and len(asked) <= runner.CONCURRENCY + runner.STOP_AFTER, f"concurrent: stops soon after {len(asked)}")
    flaky = {"n": 0}
    async def first_ok(**kw):
        flaky["n"] += 1
        if flaky["n"] == 1: return "Fine."
        raise llm.LLMUnavailable("service")
    res = await runner.run([by_id["reply-small-talk"], by_id["reply-hearsay"]], runs=3, ask=first_ok, concurrency=1)
    ok(res["stopped"] is None and res["requests"] == 6 and res["cases"][0]["passed"] == 1, "a success among the first requests: no stop")
    async def crash(**kw): raise RuntimeError("boom")
    res = await runner.run([by_id["names-word-tea"]], runs=1, ask=crash)
    ok(res["cases"][0]["failures"] == ["run 1: unavailable (error)"], "an unexpected exception from ask is a failed request")
    empty = json.loads(json.dumps(by_id["listen-optout"])); empty["input"]["channels"][0]["lines"] = [["Faris", "nyaa"]]
    runner.validate_case(empty)
    asked.clear()
    res = await runner.run([empty], runs=1, ask=answering({"Evals/listen": L()}))
    ok(res["cases"][0]["failures"] == ["run 1: error: the case could not be run (CaseError)"] and res["requests"] == 0 and asked == [], f"a case that can't be built fails without a request {res['cases'][0]['failures']}")
    # progress, kinds
    seen = []
    res = await runner.run(cases, runs=1, kinds=["names"], ask=answering({"Evals/names": NS(refers=True, member=1)}), progress=lambda d, t: seen.append((d, t)))
    ok(res["total"] == 5 and [e["kind"] for e in res["cases"]] == ["names"] * 5 and seen[-1] == (5, 5) and len(seen) == 5, f"kinds filter and progress {seen}")
    ok(llm.ask is REAL_ASK and not os.path.exists(chat.MEMORY_FILE), "llm.ask untouched, no memory file written")

asyncio.run(main())


def scripted():
    # --- the script (outside the event loop: it runs its own)
    spec = importlib.util.spec_from_file_location("prompt_eval", os.path.join(REPO, "scripts", "prompt_eval.py"))
    script = importlib.util.module_from_spec(spec); spec.loader.exec_module(script)
    def call(argv, **kw):
        buf = io.StringIO()
        code = script.main(argv, out=buf, **kw)
        return code, buf.getvalue()
    code, out = call(["--list"])
    ok(code == 0 and out.strip().endswith(f"{len(cases)} cases") and "names-word-tea" in out, "script --list")
    os.environ.pop("ANTHROPIC_API_KEY", None)
    code, out = call(["--dry"])
    ok(code == 0 and f"{len(cases)} cases built, 0 broken" in out and f"at most {runner.max_requests(cases, 3)} requests" in out, f"script --dry without a key {out}")
    code, out = call(["--dry", "--kind", "tidy", "--runs", "2"])
    ok(code == 0 and "6 cases built" in out and "tidy" in out and f"at most {runner.max_requests(runner.select(cases, ['tidy']), 2)} requests" in out, "script --dry --kind --runs")
    ok(call(["--case", "nope"])[0] == 2 and call(["--runs", "0"])[0] == 2, "script: unknown case, bad runs")
    stats_file, quota_file = llm.STATS_FILE, llm.QUOTA_FILE
    missing = os.path.join(TMP, "missing.env")
    code, out = call(["--case", "names-word-tea"], env_file=missing)
    ok(code == 2 and "No ANTHROPIC_API_KEY" in out, "script: no key, nothing sent")
    env = os.path.join(TMP, "test.env")
    with open(env, "w") as f: f.write("# comment\nDISCORD_TOKEN=x\nANTHROPIC_API_KEY = from-env-file \nbroken line\n")
    ok(script.read_env_key(env) == "from-env-file" and script.read_env_key(missing) is None, "script: the key read from .env as bot.py reads it")
    # the key is taken as bot.py takes it: a line in .env wins over an exported variable
    os.environ["ANTHROPIC_API_KEY"] = "exported"
    ok(script.load_key(env) == ".env" and os.environ["ANTHROPIC_API_KEY"] == "from-env-file", "script: .env wins over the environment, as in bot.py")
    os.environ["ANTHROPIC_API_KEY"] = "exported"
    ok(script.load_key(missing) == "the environment" and os.environ["ANTHROPIC_API_KEY"] == "exported", "script: without .env, the environment's key")
    empty = os.path.join(TMP, "empty.env")
    with open(empty, "w") as f: f.write("ANTHROPIC_API_KEY=\n")
    ok(script.load_key(empty) is None and os.environ["ANTHROPIC_API_KEY"] == "", "script: an empty line in .env clears an exported key, as in bot.py")
    asked.clear()
    for env_file, source, secret in ((env, ".env", "from-env-file"), (missing, "the environment", "exported")):
        os.environ["ANTHROPIC_API_KEY"] = "exported"
        code, out = call(["--case", "names-word-tea"], env_file=env_file, confirm=lambda: "n")
        ok(code == 2 and f"API key: from {source}." in out and secret not in out and "Nothing sent" in out and asked == [], f"script: says which key it uses ({source}), never the key itself; nothing sent on no")
    os.environ.pop("ANTHROPIC_API_KEY", None)
    code, out = call(["--case", "names-word-tea"], ask=answering({"Evals/names": NS(refers=False, member=0)}), confirm=lambda: "n")
    ok(code == 2 and "Nothing sent" in out and asked == [] and "at most 3 requests" in out, "script: asks first, nothing sent on no")
    code, out = call(["--case", "names-word-tea", "--case", "names-person-tea", "--yes"], ask=answering({"Evals/names": NS(refers=False, member=0)}))
    ok(code == 1 and "3/3 ok     names   names-word-tea" in out and "0/3 FAILED names   names-person-tea" in out and "run 1: kept, expected blocked" in out and "1/2 cases passed" in out and "Estimated cost: $" in out, f"script: one line per case, failures, summary, exit 1 {out}")
    code, out = call(["--kind", "names", "--yes"], ask=answering({"Evals/names": lambda kw: NS(refers=any(w in kw["content"].split("<note>")[1].split("</note>")[0] for w in ("Tea", "Mayu", "cat-eared")), member=1)}))
    ok(code == 0 and "5/5 cases passed" in out, f"script: all passed, exit 0 {out[-300:]}")
    # statistics and quota writes during a run go to the scratch folder; the configured files stay as they were
    def scratch_dirs(): return {d for d in os.listdir(tempfile.gettempdir()) if d.startswith("kurisu-evals-")}
    dirs_before = scratch_dirs()
    with open(stats_file, "wb") as f: f.write(b'{"bot": "stats"}')
    with open(quota_file, "wb") as f: f.write(b'{"bot": "quota"}')
    seen = []
    async def recording(**kw):
        llm._count_response(kw["scope"], kw["log_name"], kw["model"], usage_ns(kw["model"]))
        llm._count_call(kw["scope"], kw["log_name"], kw["model"], failed=False)
        llm.RollingQuota("evals-check").record("global", 1)  # a quota write, too
        seen.append((llm.STATS_FILE, llm.QUOTA_FILE, os.path.exists(llm.STATS_FILE), os.path.exists(llm.QUOTA_FILE)))
        return NS(refers=False, member=0)
    code, out = call(["--case", "names-word-tea", "--yes"], ask=recording)
    scratch = os.path.dirname(seen[0][0]) if seen else ""
    ok(code == 0 and len(seen) == 3 and os.path.basename(scratch).startswith("kurisu-evals-") and all(s == (os.path.join(scratch, "llm_stats.json"), os.path.join(scratch, "llm_usage.json"), True, True) for s in seen), f"script: during the run both files are written in a scratch folder {seen}")
    ok(open(stats_file, "rb").read() == b'{"bot": "stats"}' and open(quota_file, "rb").read() == b'{"bot": "quota"}', "script: the configured statistics and quota files are byte for byte as before")
    ok(llm.STATS_FILE == stats_file and llm.QUOTA_FILE == quota_file and not os.path.exists(scratch) and scratch_dirs() == dirs_before, "script: the paths are pointed back and the scratch folder is gone")
    # interrupted: what was sent so far and what it cost, then exit non-zero
    calls = {"n": 0}
    async def interrupting(**kw):
        calls["n"] += 1
        if calls["n"] > 1: raise KeyboardInterrupt
        llm._count_response(kw["scope"], kw["log_name"], kw["model"], usage_ns(kw["model"]))
        llm._count_call(kw["scope"], kw["log_name"], kw["model"], failed=False)
        return NS(refers=False, member=0)
    code, out = call(["--case", "names-word-tea", "--runs", "2", "--yes"], ask=interrupting)
    ok(code == 130 and "Interrupted after 2 requests" in out and "Tokens so far: 1000 in, 200 out" in out and "Estimated cost so far: $" in out and "not counted" in out, f"script: Ctrl-C prints tokens and cost so far, exit 130 {out[-400:]}")
    ok(llm.STATS_FILE == stats_file and scratch_dirs() == dirs_before, "script: cleaned up after the interrupt too")
    real_run = runner.run
    async def crashing(cases, **kw):
        kw["on_request"](3)
        raise RuntimeError("boom")
    runner.run = crashing
    try:
        code, out = call(["--case", "names-word-tea", "--yes"], ask=interrupting)
    finally:
        runner.run = real_run
    ok(code == 1 and "Failed (RuntimeError) after 3 requests" in out and "Estimated cost so far:" in out and scratch_dirs() == dirs_before, f"script: a crash prints the same, exit 1 {out[-300:]}")
    # a malformed case file: one line, exit 2
    good = runner.CASES_FILE
    runner.CASES_FILE = unhashable
    try:
        code, out = call(["--list"])
    finally:
        runner.CASES_FILE = good
    ok(code == 2 and out.startswith("The cases can't be used: ") and out.count("\n") == 1, f"script: a malformed case file is one line and exit 2 {out}")

scripted()


async def api_checks():
    # --- the API
    class Bot:
        cogs = {}
        guilds = []
        def get_cog(self, name): return self.cogs.get(name)
        def get_guild(self, gid): return None
    bot = Bot()
    api = webapi.WebAPI(bot); bot.cogs["WebAPI"] = api
    client = TestClient(TestServer(api.app)); await client.start_server()
    H = {"X-API-Key": "k"}
    async def req(method, body=None, headers=H):
        r = await client.request(method, "/api/evals", json=body, headers=headers)
        try: data = await r.json()
        except Exception: data = None
        return r.status, data
    async def req_to(cog, method, body=None):
        other = TestClient(TestServer(cog.app)); await other.start_server()
        try:
            r = await other.request(method, "/api/evals", json=body, headers=H)
            return r.status, await r.json()
        finally:
            await other.close()
    ok((await req("GET", headers={}))[0] == 401, "api: key required")
    st, d = await req("GET")
    ok(st == 200 and d == {"state": "idle", "ready": False, "cases": len(cases), "kinds": runner.kind_counts(cases), "requests": runner.max_requests(cases, 3), "progress": None, "last": None, "retry_after": None}, f"api: idle, no key {d}")
    st, d = await req("POST", {}); ok(st == 409 and d == {"error": "unavailable"}, f"api: no key 409 {d}")
    r = await client.post("/api/evals", headers=H); ok(r.status == 409 and (await r.json()) == {"error": "unavailable"}, "api: a POST without a body is fine")
    for body in ({"runs": 0}, {"runs": 6}, {"runs": "3"}, {"runs": True}, {"runs": 2.0}):
        st, d = await req("POST", body); ok(st == 400 and d == {"error": "invalid runs"}, f"api: invalid runs {body}")
    for body in ({"kinds": "names"}, {"kinds": []}, {"kinds": ["names", "chat"]}, {"kinds": [1]}):
        st, d = await req("POST", body); ok(st == 400 and d == {"error": "invalid kinds"}, f"api: invalid kinds {body}")
    r = await client.post("/api/evals", data="[", headers=H); ok(r.status == 400, "api: bad json")
    os.environ["ANTHROPIC_API_KEY"] = "dummy"
    gate = asyncio.Event()
    async def gated(**kw):
        await gate.wait()
        return NS(refers=True, member=1)
    llm.ask = gated
    try:
        st, d = await req("POST", {"runs": 1, "kinds": ["names"]})
        ok(st == 202 and d == {"state": "running"}, f"api: started {st} {d}")
        st, d = await req("GET")
        ok(d["state"] == "running" and d["ready"] is True and d["progress"] == {"done": 0, "total": 5} and d["retry_after"] is None and d["last"] is None, f"api: running with progress {d}")
        st, d = await req("POST", {}); ok(st == 409 and d == {"error": "busy"}, "api: busy")
        gate.set()
        for _ in range(200):
            if not api._evals_running(): break
            await asyncio.sleep(0.01)
        st, d = await req("GET")
        last = d["last"]
        ok(d["state"] == "idle" and d["progress"] is None and last["total"] == 5 and last["runs"] == 1 and set(last) == {"started", "finished", "runs", "cases", "passed", "total", "requests", "tokens", "cost", "stopped"} and set(last["cases"][0]) == {"id", "kind", "title", "passed", "runs", "failures"}, f"api: the result {d}")
        ok(590 <= d["retry_after"] <= 600, f"api: cooldown after a run {d['retry_after']}")
        attempt = {"finished": last["finished"], "requests": last["requests"], "stopped": None}
        with open(webapi.EVALS_FILE) as f: ok(json.load(f) == {"last": last, "attempt": attempt}, "api: the result and when the run ended are saved")
        st, d = await req("POST", {}); ok(st == 409 and d["error"] == "early" and 590 <= d["retry_after"] <= 600, f"api: early {d}")
        api2 = webapi.WebAPI(bot)
        ok(api2._evals_last == last and api2._evals_attempt == attempt and 590 <= api2._evals_retry_after(runner) <= 600, "api: the result and the cooldown survive a restart")
        api2._evals_attempt = {**attempt, "requests": 0}
        ok(api2._evals_retry_after(runner) == 0, "api: a run that sent nothing starts no cooldown")
        # a stopped run starts no cooldown
        api._evals_attempt = {**attempt, "stopped": runner.STOP_REASON}
        gate.clear()
        st, d = await req("POST", {"runs": 1, "kinds": ["names"]}); ok(st == 202, "api: no cooldown after a stopped run")
        # reloaded meanwhile: the result is discarded
        bot.cogs["WebAPI"] = api2
        gate.set()
        for _ in range(200):
            if not api._evals_running(): break
            await asyncio.sleep(0.01)
        ok(api._evals_last == last and api._evals_attempt["stopped"] == runner.STOP_REASON, "api: a result that ends after a reload is discarded")
        with open(webapi.EVALS_FILE) as f: ok(json.load(f) == {"last": last, "attempt": attempt}, "api: and not saved")
        # unload cancels a run; the requests it sent still start the cooldown, also for the next instance
        bot.cogs["WebAPI"] = api
        api._evals_last, api._evals_attempt = None, None
        gate.clear()
        st, d = await req("POST", {"runs": 1, "kinds": ["reply"]}); ok(st == 202, "api: started again")
        task = api._evals_task
        await asyncio.sleep(0.05)
        sent_before_unload = api._evals_sent
        await api.cog_unload()
        await asyncio.sleep(0.05)
        ok(task.cancelled() and api._evals_last is None and sent_before_unload >= 1, f"api: unload cancels the run, no result kept ({sent_before_unload} sent)")
        ok(api._evals_attempt is not None and api._evals_attempt["requests"] == sent_before_unload and api._evals_attempt["stopped"] is None and 590 <= api._evals_retry_after(runner) <= 600, f"api: a run cut short after sending requests starts the cooldown {api._evals_attempt}")
        api3 = webapi.WebAPI(bot)
        ok(api3._evals_last is None and api3._evals_attempt == api._evals_attempt and 590 <= api3._evals_retry_after(runner) <= 600, "api: saved before the next instance reads the file")
        # a run that crashes after sending requests: the same
        bot.cogs["WebAPI"] = api3
        real_run = runner.run
        async def crashing(cases, **kw):
            kw["on_request"](2)
            raise RuntimeError("boom")
        runner.run = crashing
        try:
            api3._evals_attempt = None
            st, d = await req_to(api3, "POST", {"runs": 1, "kinds": ["names"]})
            for _ in range(200):
                if not api3._evals_running(): break
                await asyncio.sleep(0.01)
        finally:
            runner.run = real_run
        ok(st == 202 and api3._evals_last is None and api3._evals_attempt["requests"] == 2 and 590 <= api3._evals_retry_after(runner) <= 600, f"api: a crashed run that sent requests starts the cooldown {api3._evals_attempt}")
        async def crashing_early(cases, **kw):
            raise RuntimeError("boom")
        runner.run = crashing_early
        try:
            api3._evals_attempt = None
            st, d = await req_to(api3, "POST", {"runs": 1, "kinds": ["names"]})
            for _ in range(200):
                if not api3._evals_running(): break
                await asyncio.sleep(0.01)
        finally:
            runner.run = real_run
        ok(st == 202 and api3._evals_attempt is None and api3._evals_retry_after(runner) == 0, "api: a crash before any request starts none")
        # an unusable case file
        good = runner.CASES_FILE
        for broken in (os.path.join(TMP, "dup.json"), unhashable):
            runner.CASES_FILE = broken
            st, d = await req("GET"); ok(st == 503 and d == {"error": "evals unavailable"}, f"api: a broken case file is 503 ({os.path.basename(broken)})")
            st, d = await req("POST", {}); ok(st == 503 and d == {"error": "evals unavailable"}, f"api: and so is a POST ({os.path.basename(broken)})")
        runner.CASES_FILE = good
    finally:
        llm.ask = REAL_ASK
        gate.set()
    await client.close()
    ok(not os.path.exists(chat.MEMORY_FILE), "no memory file written anywhere")

asyncio.run(api_checks())
print(f"{n - fails}/{n} ok")
sys.exit(1 if fails else 0)
