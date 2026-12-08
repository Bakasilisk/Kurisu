import asyncio, sys, types, os, json, time
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _setup import *
import discord
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
os.environ["WEBAPI_KEY"] = "k"
from cogs import llm, chat, webapi
llm.QUOTA_FILE = os.path.join(TMP, "w_usage.json"); llm.STATS_FILE = os.path.join(TMP, "w_stats.json"); llm._stats.clear()
chat.MEMORY_FILE = os.path.join(TMP, "w_mem.json")
if os.path.exists(chat.MEMORY_FILE): os.remove(chat.MEMORY_FILE)
NS = types.SimpleNamespace
fails = 0; n = 0
def ok(c, label):
    global fails, n
    n += 1
    if not c: fails += 1; print("FAIL:", label)

OWNER, MOD, PLEB, GONE = 1, 2, 3, 99
def member(uid, manage): return NS(id=uid, bot=False, display_name=f"user{uid}", display_avatar=NS(url=f"http://a/{uid}"), guild_permissions=NS(manage_guild=manage))
members = {MOD: member(MOD, True), PLEB: member(PLEB, False), OWNER: member(OWNER, False)}
EVERYONE, ME = NS(name="everyone"), NS(name="me")
class Chan:
    """A text channel she may listen in unless `pub` or `nsfw` says otherwise."""
    type = discord.ChannelType.text
    def __init__(self, cid, name, pub=True, nsfw=False, category=None, messages=()):
        self.id, self.name, self._pub, self._nsfw, self.category, self.messages = cid, name, pub, nsfw, category, list(messages)
    def is_nsfw(self): return self._nsfw
    def permissions_for(self, who): return NS(view_channel=self._pub or who is ME, read_message_history=True)
    def history(self, **kw):
        async def gen():
            for m in reversed(self.messages[-kw["limit"]:]): yield m
        return gen()
def line(i, uid, text):
    import datetime
    return NS(id=i, author=NS(id=uid, bot=False, display_name=f"user{uid}"), type=discord.MessageType.default, clean_content=text, content=text,
              attachments=[], created_at=datetime.datetime(2026, 12, 7, 12, i % 60, tzinfo=datetime.timezone.utc))
lab = Chan(80, "lab", category=NS(name="Science"), messages=[line(i, PLEB, f"lab talk {i}") for i in range(1, 9)])
hidden, lewd = Chan(81, "staff", pub=False), Chan(82, "lewd", nsfw=True)
guild = NS(id=500, name="Lab", icon=None, get_member=lambda uid: members.get(uid), members=list(members.values()), default_role=EVERYONE, me=ME, text_channels=[lab, hidden, lewd],
           get_channel=lambda cid: {80: lab, 81: hidden, 82: lewd}.get(cid))
other = NS(id=600, name="Other", icon=None, get_member=lambda uid: None, default_role=EVERYONE, me=ME, text_channels=[], get_channel=lambda cid: None)
class Bot:
    owner_id = OWNER
    cogs = {}
    def get_guild(self, gid): return {500: guild, 600: other}.get(gid)
    def get_cog(self, name): return self.cogs.get(name)
    async def application_info(self): return NS(owner=NS(id=OWNER))
bot = Bot()
H = {"X-API-Key": "k"}

async def main():
    api = webapi.WebAPI(bot)
    c = chat.Chat(bot); c._memory = {}
    client = TestClient(TestServer(api.app)); await client.start_server()
    async def call(method, path, body=None, headers=H):
        r = await client.request(method, path, json=body, headers=headers)
        try: data = await r.json()
        except Exception: data = None
        return r.status, data
    G = "/api/guilds/500"
    # auth + chat cog missing
    ok((await call("GET", f"{G}/memory?requested_by={MOD}", headers={}))[0] == 401, "no key 401")
    ok((await call("GET", f"{G}/memory?requested_by={MOD}"))[0] == 503, "chat missing 503")
    bot.cogs["Chat"] = c
    # permission matrix on every endpoint
    routes = [("GET", f"{G}/memory", None), ("PUT", f"{G}/memory", {"enabled": False}),
              ("POST", f"{G}/memory/notes", {"text": "x"}), ("PATCH", f"{G}/memory/notes/1", {"text": "x"}),
              ("DELETE", f"{G}/memory/notes/1", None), ("DELETE", f"{G}/memory/notes?all=confirm", None),
              ("GET", f"{G}/llm-usage", None),
              ("PUT", f"{G}/memory/channels/80", {"excluded": True}), ("POST", f"{G}/memory/listen", {}),
              ("GET", f"{G}/memory/listen", None), ("GET", f"{G}/memory/listen/report", None),
              ("GET", f"{G}/memory/tidy", None), ("POST", f"{G}/memory/tidy", {}), ("POST", f"{G}/memory/tidy/abc", {"action": "dismiss"}),
              ("POST", f"{G}/memory/tidy/abc", {"action": "nope"}), ("PUT", f"{G}/memory/optout/{PLEB}/names", {"names": ["Pleb"]})]
    for method, path, body in routes:
        sep = "&" if "?" in path else "?"
        def variant(uid):
            if body is None: return path + (f"{sep}requested_by={uid}" if uid is not None else ""), None
            return path, ({**body, "requested_by": uid} if uid is not None else dict(body))
        for uid, want in ((None, 400), ("abc", 400), (PLEB, 403), (GONE, 403)):
            p, b = variant(uid)
            st, _ = await call(method, p, b)
            ok(st == want, f"{method} {path} uid={uid}: {st} want {want}")
        p, b = variant(MOD)
        st, _ = await call(method, p.replace("/500", "/777"), b)
        ok(st == 404, f"{method} {path} unknown guild: {st}")
        # body requested_by cannot be smuggled through the query on body routes
        if body is not None:
            st, _ = await call(method, path + f"?requested_by={MOD}", {**body, "requested_by": PLEB})
            ok(st == 403, f"{method} {path} query cannot override body: {st}")
            st, _ = await call(method, path + f"?requested_by={MOD}", dict(body))
            ok(st == 400, f"{method} {path} query ignored on body route: {st}")
    ok(c._memory.get("500", {}).get("notes", []) == [] and c._memory.get("500", {}).get("enabled", True) is True and c._memory.get("500", {}).get("listen_exclude", []) == [] and c._memory.get("500", {}).get("listen_runs", []) == [] and c._listening == set() and c._tidying == set() and c._memory.get("500", {}).get("tidy") is None and c._memory.get("500", {}).get("tidy_dismissed", []) == [] and not api._tidy_tasks and c._memory.get("500", {}).get("optout_names", {}) == {}, "nothing changed by refused calls")
    # owner without membership rights passes
    ok((await call("GET", f"{G}/memory?requested_by={OWNER}"))[0] == 200, "owner allowed")
    ok((await call("GET", f"/api/guilds/600/memory?requested_by={OWNER}"))[0] == 200, "owner allowed in guild they are not in")
    ok((await call("GET", f"/api/guilds/600/memory?requested_by={MOD}"))[0] == 403, "mod of 500 refused in 600")
    # add
    st, d = await call("POST", f"{G}/memory/notes", {"requested_by": MOD, "text": "  Likes <@5> tea\nvery much  "})
    ok(st == 201 and d["id"] == 1 and d["about"] is None and d["by"]["id"] == str(MOD) and d["source"] == "mod" and "\n" not in d["text"], f"add {st} {d}")
    ok(d["mod"] == {"by": d["by"], "at": d["ts"]}, f"an entered note carries the mod who entered it, the same user object as by {d}")
    st, d = await call("POST", f"{G}/memory/notes", {"requested_by": MOD, "text": "x" * 500, "about": str(PLEB)})
    ok(st == 201 and len(d["text"]) == 200 and d["about"] == {"id": "3", "name": "user3", "avatar": "http://a/3"}, f"add about {st}")
    st, d = await call("POST", f"{G}/memory/notes", {"requested_by": MOD, "text": "left", "about": GONE})
    ok(st == 201 and d["about"]["name"] == "Unknown", "about departed member")
    ok((await call("POST", f"{G}/memory/notes", {"requested_by": MOD, "text": "left", "about": GONE}))[0] == 409, "duplicate 409")
    for bad in ({"text": "   "}, {"text": 5}, {}, {"text": "a", "about": "x"}, {"text": "a", "about": True}, {"text": "a", "about": 0}):
        st, _ = await call("POST", f"{G}/memory/notes", {"requested_by": MOD, **bad})
        ok(st == 400, f"add bad {bad}: {st}")
    r = await client.post(f"{G}/memory/notes", data="not json", headers=H); ok(r.status == 400, "bad json")
    r = await client.post(f"{G}/memory/notes", data="[1]", headers={**H, "Content-Type": "application/json"}); ok(r.status == 400, "json list")
    # hostile input never becomes a 500
    st, d = await call("POST", f"{G}/memory/notes", {"requested_by": MOD, "text": "tea \ud800 time"})
    ok(st == 201 and "\ud800" not in d["text"] and d["text"].encode("utf-8") is not None, f"lone surrogate dropped: {st}")
    await call("DELETE", f"{G}/memory/notes/{d['id']}?requested_by={MOD}")
    c._memory["500"]["next_id"] = 4
    for raw in ('{"requested_by": 1e999, "text": "x"}', '{"requested_by": 2, "text": "x", "about": 1e999}', '{"requested_by": 2.0, "text": "x"}',
                '{"requested_by": ' + "9" * 5000 + ', "text": "x"}', '{"requested_by": true, "text": "x"}'):
        r = await client.post(f"{G}/memory/notes", data=raw, headers={**H, "Content-Type": "application/json"})
        ok(r.status in (400, 403), f"hostile body {raw[:40]}: {r.status}")
    r = await client.post(f"{G}/memory/notes", data=b'{"requested_by": 2, "text": "x"}', headers={**H, "Content-Type": "application/json; charset=nope"})
    ok(r.status == 400, f"unknown charset: {r.status}")
    ok((await call("GET", f"{G}/memory?requested_by=1e999"))[0] == 400 and (await call("GET", "/api/llm-usage?requested_by=inf"))[0] == 400, "hostile query ids")
    ok(len(c._memory["500"]["notes"]) == 3, "hostile input stored nothing")
    c._memory["500"]["notes"][0]["ts"] = 1e300
    st, d = await call("GET", f"{G}/memory?requested_by={MOD}")
    ok(st == 200 and [x["ts"] for x in d["notes"]].count(None) == 1, "unusable ts -> null")
    c._memory["500"]["notes"][0]["ts"] = 1765000000.0
    # listening switch and overheard notes
    real_get_channel = guild.get_channel
    guild.get_channel = lambda cid: NS(name="general") if cid == 77 else None
    st, d = await call("GET", f"{G}/memory?requested_by={MOD}"); ok(st == 200 and d["listening"] is True and all(x["channel"] is None for x in d["notes"]), "listening reported, default on")
    st, d = await call("PUT", f"{G}/memory", {"requested_by": MOD, "listening": False}); ok(st == 200 and d == {"enabled": True, "listening": False} and c._memory["500"]["listen"] is False, f"listening off {d}")
    st, d = await call("PUT", f"{G}/memory", {"requested_by": MOD, "listening": True, "enabled": True}); ok(st == 200 and d == {"enabled": True, "listening": True}, "both keys")
    ok((await call("PUT", f"{G}/memory", {"requested_by": MOD, "listening": "yes"}))[0] == 400 and (await call("PUT", f"{G}/memory", {"requested_by": MOD}))[0] == 400 and (await call("PUT", f"{G}/memory", {"requested_by": MOD, "enabled": True, "listening": 1}))[0] == 400, "bad switch bodies")
    ok((await call("PUT", f"{G}/memory", {"requested_by": PLEB, "listening": False}))[0] == 403 and c._memory["500"]["listen"] is True, "listening switch needs manage server")
    c._memory["500"]["notes"].append({"id": 900, "text": "Overheard.", "about": PLEB, "by": PLEB, "source": "listen", "channel": 77, "ts": 1765000001.0})
    c._memory["500"]["notes"].append({"id": 901, "text": "Overheard 2.", "about": None, "by": PLEB, "source": "listen", "channel": 78, "ts": 1765000002.0})
    st, d = await call("GET", f"{G}/memory?requested_by={MOD}"); by = {x["id"]: x for x in d["notes"]}
    ok(by[900]["source"] == "listen" and by[900]["channel"] == {"id": "77", "name": "general"} and by[901]["channel"] == {"id": "78", "name": None}, "overheard note carries its channel")
    st, d = await call("PATCH", f"{G}/memory/notes/900", {"requested_by": MOD, "text": "Edited."}); ok(st == 200 and d["source"] == "mod" and d["channel"] == {"id": "77", "name": "general"} and d["by"]["id"] == str(MOD), f"edited overheard note keeps its channel {d}")
    c._memory["500"]["notes"] = [x for x in c._memory["500"]["notes"] if x["id"] < 900]; c._memory["500"]["next_id"] = 4
    guild.get_channel = real_get_channel
    # list
    st, d = await call("GET", f"{G}/memory?requested_by={MOD}")
    ok(st == 200 and d["enabled"] is True and d["note_limit"] == 200 and [x["id"] for x in d["notes"]] == [3, 2, 1], f"list {d}")
    ok(d["notes"][0]["ts"].endswith("+00:00"), "iso ts")
    # edit
    st, d = await call("PATCH", f"{G}/memory/notes/1", {"requested_by": OWNER, "text": "new"})
    ok(st == 200 and d["text"] == "new" and d["by"]["id"] == "1", f"edit {st} {d}")
    ok(d["mod"]["by"] == d["by"] and d["mod"]["at"].endswith("+00:00"), f"an edit records the mod {d}")
    c._memory["500"]["notes"][0]["mod"] = {"by": MOD, "at": 1e300}
    saved_mod = c._memory["500"]["notes"][1].pop("mod")
    st, d = await call("GET", f"{G}/memory?requested_by={MOD}"); mods = {x["id"]: x["mod"] for x in d["notes"]}
    ok(mods[1] == {"by": {"id": str(MOD), "name": f"user{MOD}", "avatar": f"http://a/{MOD}"}, "at": None} and mods[2] is None, f"mod record JSON: user object, unusable time -> null, null without one {mods}")
    c._memory["500"]["notes"][0]["mod"] = {"by": OWNER, "at": 1765000000.0}
    c._memory["500"]["notes"][1]["mod"] = saved_mod
    ok((await call("PATCH", f"{G}/memory/notes/77", {"requested_by": MOD, "text": "new"}))[0] == 404, "edit missing")
    ok((await call("PATCH", f"{G}/memory/notes/abc", {"requested_by": MOD, "text": "new"}))[0] == 400, "edit bad id")
    ok((await call("PATCH", f"{G}/memory/notes/1", {"requested_by": MOD, "text": " "}))[0] == 400, "edit empty")
    ok((await call("PATCH", f"{G}/memory/notes/1", {"requested_by": MOD}))[0] == 400, "edit no text")
    # guild isolation: note 1 of guild 500 is not reachable through 600
    ok((await call("DELETE", f"/api/guilds/600/memory/notes/1?requested_by={OWNER}"))[0] == 404, "other guild cannot delete")
    # toggle
    ok((await call("PUT", f"{G}/memory", {"requested_by": MOD, "enabled": "no"}))[0] == 400, "enabled must be bool")
    st, d = await call("PUT", f"{G}/memory", {"requested_by": MOD, "enabled": False})
    ok(st == 200 and d == {"enabled": False, "listening": True} and c._memory["500"]["enabled"] is False, "toggle off")
    ok(json.load(open(chat.MEMORY_FILE))["500"]["enabled"] is False, "saved to file")
    # delete
    ok((await call("DELETE", f"{G}/memory/notes?requested_by={MOD}"))[0] == 400, "bulk needs a selector")
    ok((await call("DELETE", f"{G}/memory/notes?requested_by={MOD}&all=yes"))[0] == 400, "all needs confirm")
    ok((await call("DELETE", f"{G}/memory/notes?requested_by={MOD}&all=confirm&about=3"))[0] == 400, "not both")
    ok((await call("DELETE", f"{G}/memory/notes?requested_by={MOD}&about=x"))[0] == 400, "bad about")
    ok(len(c._memory["500"]["notes"]) == 3, "still three")
    st, d = await call("DELETE", f"{G}/memory/notes?requested_by={MOD}&about={PLEB}")
    ok(st == 200 and d == {"deleted": 1}, "forget member")
    st, d = await call("DELETE", f"{G}/memory/notes/3?requested_by={MOD}")
    ok(st == 200 and d == {"deleted": 1}, "delete one")
    ok((await call("DELETE", f"{G}/memory/notes/3?requested_by={MOD}"))[0] == 404, "delete again 404")
    st, d = await call("DELETE", f"{G}/memory/notes?requested_by={MOD}&all=confirm")
    ok(st == 200 and d == {"deleted": 1} and c._memory["500"]["notes"] == [], "clear")
    st, d = await call("POST", f"{G}/memory/notes", {"requested_by": MOD, "text": "again"})
    ok(d["id"] == 4, "ids never reused")
    # reload: a fresh Chat instance is the one used
    c2 = chat.Chat(bot); bot.cogs["Chat"] = c2
    st, d = await call("GET", f"{G}/memory?requested_by={MOD}")
    ok([x["id"] for x in d["notes"]] == [4] and d["enabled"] is False, "fresh cog instance after reload reads the file")

    # usage
    llm._stats[llm._utc_day()] = {"500": {"Chat": {llm.MODEL_SMART: dict(calls=2, failed=0, input=1_000_000, output=0, cache_read=0, cache_write=0, searches=0)}},
                                  "600": {"Summary": {llm.MODEL_SMART: dict(calls=1, failed=1, input=500_000, output=0, cache_read=0, cache_write=0, searches=0)}},
                                  "global": {"Reminders": {llm.MODEL_FAST: dict(calls=3, failed=0, input=0, output=0, cache_read=0, cache_write=0, searches=0)}}}
    st, d = await call("GET", f"{G}/llm-usage?requested_by={MOD}&period=week")
    ok(st == 200 and d["period"] == "week" and d["totals"]["cost"] == 4.0 and len(d["features"]) == 1 and "scopes" not in d, f"guild usage {d}")
    st, d = await call("GET", f"{G}/llm-usage?requested_by={MOD}&period=bogus")
    ok(d["period"] == "month", "period fallback")
    for uid, want in ((None, 400), (MOD, 403), (PLEB, 403), (OWNER, 200)):
        st, d = await call("GET", "/api/llm-usage" + (f"?requested_by={uid}" if uid else ""))
        ok(st == want, f"all usage uid={uid}: {st}")
    ok(d["totals"]["cost"] == 6.0 and {s["scope"]: (s["guild"] or {}).get("name") for s in d["scopes"]} == {"500": "Lab", "600": "Other", "global": None}, f"all usage {d['scopes']}")
    ok((await call("GET", "/api/llm-usage?requested_by=1", headers={}))[0] == 401, "all usage needs key")
    llm._stats[llm._utc_day()]["\u00b2"] = {"X": {"m": dict(calls=1, failed=0, input=0, output=0, cache_read=0, cache_write=0, searches=0)}}
    ok((await call("GET", "/api/llm-usage?requested_by=1"))[0] == 200, "odd scope key is not a 500")
    # --- listening: channels, manual run, status, report
    # (the cog in use is the reloaded one from above, with memory switched off on file)
    c = bot.cogs["Chat"]; mem = chat.guild_memory(c._memory, 500); mem["enabled"] = True; mem["notes"] = []; MQ = f"?requested_by={MOD}"
    LAB = {"id": "80", "name": "lab", "category": "Science", "excluded": False, "eligible": True, "heard": 0, "read_limit": None}
    st, d = await call("GET", f"{G}/memory{MQ}")
    ok(st == 200 and d["channels"] == [LAB] and d["channels_counted_at"] is None, f"channel list: only where she may listen, nothing counted yet {d.get('channels')}")
    st, d = await call("GET", f"/api/guilds/600/memory?requested_by={OWNER}"); ok(st == 200 and d["channels"] == [], "guild without channels")
    st, d = await call("PUT", f"{G}/memory/channels/80", {"requested_by": MOD, "excluded": True})
    ok(st == 200 and d == {**LAB, "excluded": True} and mem["listen_exclude"] == [80], f"exclude a channel {d}")
    st, d = await call("PUT", f"{G}/memory/channels/80", {"requested_by": MOD, "excluded": True}); ok(st == 200 and mem["listen_exclude"] == [80], "excluding twice is fine")
    st, d = await call("PUT", f"{G}/memory/channels/80", {"requested_by": MOD, "excluded": False}); ok(st == 200 and d == LAB and mem["listen_exclude"] == [], "include again")
    for bad in ({}, {"excluded": "yes"}, {"excluded": 1}, {"excluded": None}):
        ok((await call("PUT", f"{G}/memory/channels/80", {"requested_by": MOD, **bad}))[0] == 400, f"bad excluded {bad}")
    ok((await call("PUT", f"{G}/memory/channels/abc", {"requested_by": MOD, "excluded": True}))[0] == 400, "bad channel id")
    for cid, label in ((81, "hidden"), (82, "nsfw"), (4242, "unknown")):
        st, d = await call("PUT", f"{G}/memory/channels/{cid}", {"requested_by": MOD, "excluded": True})
        ok(st == 404 and d == {"error": "unknown channel"} and mem["listen_exclude"] == [], f"{label} channel can't be switched")
    mem["listen_exclude"] = [81, 4242]
    st, d = await call("GET", f"{G}/memory{MQ}")
    ok([(x["id"], x["eligible"], x["excluded"], x["name"]) for x in d["channels"]] == [("80", True, False, "lab"), ("81", False, True, "staff"), ("4242", False, True, None)], f"stale exclusions listed {d['channels']}")
    st, d = await call("PUT", f"{G}/memory/channels/4242", {"requested_by": MOD, "excluded": False})
    ok(st == 200 and d == {"id": "4242", "name": None, "category": None, "excluded": False, "eligible": False, "heard": 0, "read_limit": None} and mem["listen_exclude"] == [81], f"a stale exclusion can be lifted {d}")
    st, d = await call("PUT", f"{G}/memory/channels/81", {"requested_by": MOD, "excluded": False}); ok(st == 200 and d["name"] == "staff" and d["eligible"] is False and mem["listen_exclude"] == [], "… also of a channel that still exists")
    ok((await call("PUT", f"{G}/memory/channels/81", {"requested_by": MOD, "excluded": False}))[0] == 404, "and then it is gone from the list")
    # manual run
    st, d = await call("GET", f"{G}/memory/listen{MQ}"); ok(st == 200 and d == {"state": "idle", "last": None, "retry_after": 0}, f"status before any run {d}")
    asked = []
    gate = asyncio.Event()
    async def fake_ask(**kw): asked.append(kw); await gate.wait(); return NS(notes=[NS(line=1, about="member", text="Talks about the lab.", quote="lab talk 1", subject_line=0)])
    llm.ask = fake_ask; llm.configured = lambda: True
    mem["enabled"] = False; st, d = await call("POST", f"{G}/memory/listen", {"requested_by": MOD}); ok(st == 409 and d == {"error": "disabled"}, "start: memory off"); mem["enabled"] = True
    mem["listen"] = False; st, d = await call("POST", f"{G}/memory/listen", {"requested_by": MOD}); ok(st == 409 and d == {"error": "off"}, "start: listening off"); mem["listen"] = True
    ok(not asked and mem["listen_runs"] == [], "refused starts did nothing")
    notes0 = len(mem["notes"])
    st, d = await call("POST", f"{G}/memory/listen", {"requested_by": MOD}); ok(st == 202 and d == {"state": "running"} and len(api._listen_tasks) == 1, f"start {st} {d}")
    st, d = await call("GET", f"{G}/memory/listen{MQ}"); ok(d["state"] == "running" and d["last"] is None, "status while it runs")
    st, d = await call("POST", f"{G}/memory/listen", {"requested_by": OWNER}); ok(st == 409 and d == {"error": "busy"}, "second start while running")
    gate.set()
    for _ in range(200):
        if not api._listen_tasks: break
        await asyncio.sleep(0.01)
    st, d = await call("GET", f"{G}/memory/listen{MQ}"); last = d["last"]
    ok(d["state"] == "idle" and 890 <= d["retry_after"] <= 900 and last["outcome"] == "ok" and last["lines"] == 8 and last["channels"] == 1 and last["notes"] == 1 and last["via"] == "web" and last["min_lines"] == 5 and last["at"].endswith("+00:00") and len(last["note_ids"]) == 1, f"status after the run {d}")
    ok(len(asked) == 1 and len(mem["notes"]) == notes0 + 1 and mem["notes"][-1]["source"] == "listen" and mem["notes"][-1]["about"] == PLEB and mem["notes"][-1]["channel"] == 80 and not api._listen_tasks, "the run stored an overheard note")
    st, d = await call("POST", f"{G}/memory/listen", {"requested_by": MOD}); ok(st == 409 and d["error"] == "early" and 890 <= d["retry_after"] <= 900, f"start within the cooldown {d}")
    st, d = await call("GET", f"{G}/memory{MQ}"); ch = d["channels"][0]
    ok(ch["heard"] == 8 and ch["read_limit"] == 200 and d["channels_counted_at"].endswith("+00:00") and d["notes"][0]["channel"] == {"id": "80", "name": "lab"}, f"after the run: heard, read depth, counted_at {ch}")
    # report
    st, d = await call("GET", f"{G}/memory/listen/report{MQ}")
    ok(st == 200 and d["model"] == llm.MODEL_BEST and d["effort"] == "medium" and d["days"] == 7 and d["totals"]["runs"] == 1 and d["totals"]["notes_kept"] == 1 and d["totals"]["lines"] == 8 and len(d["runs"]) == 1 and d["runs"][0]["at"].endswith("+00:00") and d["runs"][0]["via"] == "web", f"report {d}")
    await call("DELETE", f"{G}/memory/notes/{last['note_ids'][0]}{MQ}")
    st, d = await call("GET", f"{G}/memory/listen/report{MQ}&days=99"); ok(d["days"] == 30 and d["totals"]["notes_deleted"] == 1 and d["totals"]["notes_kept"] == 0 and d["totals"]["cost_per_kept_note"] is None, "report: days clamped, a deleted note counted as such")
    ok((await call("GET", f"{G}/memory/listen/report{MQ}&days=x"))[1]["days"] == 7 and (await call("GET", f"{G}/memory/listen/report{MQ}&days=0"))[1]["days"] == 1, "report: unusable days")
    # --- tidying up
    mem["notes"] = []; mem["tidy"] = None; mem["tidy_dismissed"] = []
    llm.configured = lambda: False
    st, d = await call("GET", f"{G}/memory/tidy{MQ}")
    ok(st == 200 and d == {"state": "idle", "available": False, "model": llm.MODEL_BEST, "effort": "medium", "reviewed_at": None, "outcome": None, "reviewed_notes": None, "retry_after": 0, "suggestions": []}, f"tidy status before anything {d}")
    st, d = await call("POST", f"{G}/memory/tidy", {"requested_by": MOD}); ok(st == 409 and d == {"error": "unavailable"}, f"tidy start without an API key {d}")
    llm.configured = lambda: True
    st, d = await call("POST", f"{G}/memory/tidy", {"requested_by": MOD}); ok(st == 409 and d == {"error": "empty"}, f"tidy start without notes {d}")
    BIG = 123456789012345678  # beyond 2^53
    mem["notes"] = [{"id": 50, "text": "Favourite is Kronii.", "about": BIG, "by": BIG, "source": "auto", "ts": 100.0},
                    {"id": 51, "text": "Favourite VTuber is Ina.", "about": BIG, "by": BIG, "source": "listen", "channel": 80, "ts": 200.0},
                    {"id": 52, "text": "Likes tea.", "about": PLEB, "by": PLEB, "source": "auto", "ts": 300.0},
                    {"id": 53, "text": "likes TEA!", "about": PLEB, "by": MOD, "source": "mod", "ts": 250.0},
                    {"id": 54, "text": "Server thing.", "about": None, "by": MOD, "source": "mod", "ts": 400.0}]
    mem["next_id"] = 55
    tidy_gate = asyncio.Event(); tidy_asked = []
    async def tidy_ask(**kw):
        tidy_asked.append(kw); await tidy_gate.wait()
        return NS(suggestions=[NS(action="rewrite", notes=[50, 51], text="Favourite VTuber is Ina (used to be Kronii).", reason="Newer wins."),
                               NS(action="delete", notes=[54], text="", reason="Trivial.")])
    llm.ask = tidy_ask
    st, d = await call("POST", f"{G}/memory/tidy", {"requested_by": MOD}); ok(st == 202 and d == {"state": "running"} and len(api._tidy_tasks) == 1, f"tidy start {st} {d}")
    st, d = await call("GET", f"{G}/memory/tidy{MQ}"); ok(d["state"] == "running" and d["outcome"] is None, "tidy status while it runs")
    st, d = await call("POST", f"{G}/memory/tidy", {"requested_by": OWNER}); ok(st == 409 and d == {"error": "busy"}, "second tidy start while running")
    tidy_gate.set()
    for _ in range(200):
        if not api._tidy_tasks: break
        await asyncio.sleep(0.01)
    st, d = await call("GET", f"{G}/memory/tidy{MQ}")
    ok(st == 200 and len(tidy_asked) == 1 and d["state"] == "idle" and d["available"] is True and d["outcome"] == "ok" and d["reviewed_notes"] == 5 and d["reviewed_at"].endswith("+00:00") and 3590 <= d["retry_after"] <= 3600 and not api._tidy_tasks, f"tidy status after the review {d}")
    sug = d["suggestions"]
    ok([(x["source"], x["kind"]) for x in sug] == [("rule", "delete"), ("review", "rewrite"), ("review", "delete")], f"rules first {sug}")
    dup, rw, dl = sug
    ok(dup == {"key": dup["key"], "kind": "delete", "source": "rule", "rule": "duplicate", "about": "3", "notes": [{"id": 53, "text": "likes TEA!", "source": "mod"}],
               "keep": {"id": 52, "text": "Likes tea.", "source": "auto"}, "text": None, "reason": None} and len(dup["key"]) == 16, f"duplicate rule JSON: the newest stays, a mod's note counts like any other {dup}")
    ok(rw == {"key": rw["key"], "kind": "rewrite", "source": "review", "rule": None, "about": str(BIG),
              "notes": [{"id": 50, "text": "Favourite is Kronii.", "source": "auto"}, {"id": 51, "text": "Favourite VTuber is Ina.", "source": "listen"}],
              "keep": None, "text": "Favourite VTuber is Ina (used to be Kronii).", "reason": "Newer wins."}, f"review rewrite JSON, user id as a string {rw}")
    ok(dl["about"] is None and dl["text"] is None and dl["reason"] == "Trivial.", "review delete JSON, about the server")
    st, d = await call("POST", f"{G}/memory/tidy", {"requested_by": MOD}); ok(st == 409 and d["error"] == "early" and 3590 <= d["retry_after"] <= 3600, f"tidy start within the cooldown {d}")
    T = f"{G}/memory/tidy"
    for bad in ({}, {"action": "nope"}, {"action": None}, {"action": ["apply"]}):
        st, d = await call("POST", f"{T}/{dup['key']}", {"requested_by": MOD, **bad}); ok(st == 400 and d == {"error": "bad action"}, f"bad action {bad}: {st}")
    st, _ = await call("POST", f"{T}/{dup['key']}", {"requested_by": PLEB, "action": "nope"}); ok(st == 403, "rights are checked before the action")
    st, _ = await call("POST", f"{T}/{dup['key']}", {"requested_by": PLEB, "action": "apply"}); ok(st == 403 and len(mem["notes"]) == 5, "a non-manager can't apply")
    for action in ("apply", "dismiss"):
        st, d = await call("POST", f"{T}/{'0' * 16}", {"requested_by": MOD, "action": action}); ok(st == 404 and d == {"error": "unknown suggestion"}, f"{action} an unknown key: {st}")
    st, d = await call("POST", f"{T}/{dup['key']}", {"requested_by": MOD, "action": "dismiss"}); ok(st == 200 and d == {"ok": True, "action": "dismiss"} and mem["tidy_dismissed"] == [dup["key"]], f"dismiss {d}")
    st, d = await call("GET", f"{G}/memory/tidy{MQ}"); ok([x["key"] for x in d["suggestions"]] == [rw["key"], dl["key"]], "a dismissed suggestion is no longer listed")
    await call("PATCH", f"{G}/memory/notes/54", {"requested_by": MOD, "text": "Server thing, edited."})
    st, d = await call("POST", f"{T}/{dl['key']}", {"requested_by": MOD, "action": "apply"}); ok(st == 409 and d == {"error": "stale"} and any(x["id"] == 54 for x in mem["notes"]), f"a note changed since: stale {st} {d}")
    st, d = await call("GET", f"{G}/memory/tidy{MQ}"); ok([x["key"] for x in d["suggestions"]] == [rw["key"]], "a stale suggestion is no longer listed")
    st, d = await call("POST", f"{T}/{rw['key']}", {"requested_by": MOD, "action": "apply"})
    ok(st == 200 and d["ok"] is True and d["action"] == "apply" and d["deleted"] == [51] and d["note"]["id"] == 50 and d["note"]["text"] == "Favourite VTuber is Ina (used to be Kronii)." and d["note"]["source"] == "auto" and d["note"]["about"]["id"] == str(BIG) and d["note"]["ts"].endswith("+00:00") and d["note"]["mod"]["by"]["id"] == str(MOD) and d["note"]["mod"]["at"].endswith("+00:00"), f"apply a rewrite: the approving mod recorded {d}")
    ok([x["id"] for x in mem["notes"] if x["about"] == BIG] == [50], "applied: one note left")
    st, d = await call("POST", f"{T}/{rw['key']}", {"requested_by": MOD, "action": "apply"}); ok(st == 409 and d == {"error": "stale"}, "applying twice: stale")
    mem["notes"].append({"id": 55, "text": "Likes tea", "about": PLEB, "by": PLEB, "source": "auto", "ts": 500.0})
    st, d = await call("GET", f"{G}/memory/tidy{MQ}"); dup2 = d["suggestions"][0]
    st, d = await call("POST", f"{T}/{dup2['key']}", {"requested_by": MOD, "action": "apply"})
    ok(st == 200 and d == {"ok": True, "action": "apply", "deleted": [52, 53], "note": None} and [x["id"] for x in mem["notes"] if x["about"] == PLEB] == [55], f"apply a duplicate rule: a deletion, note null {d}")
    # --- opted-out members and their names
    st, d = await call("GET", f"{G}/memory{MQ}"); ok(st == 200 and d["optout"] == [], "optout: an empty list while nobody opted out")
    members[PLEB].name = "pleb_acc"; members[PLEB].global_name = "Plebby"
    mem["optout"] = [GONE, PLEB, BIG, MOD]
    mem["optout_names"] = {str(PLEB): {"self": ["Pleb One"], "mod": [], "seen": ["Old Pleb"]}, str(GONE): {"self": [], "mod": ["Ghost"], "seen": []}}
    st, d = await call("GET", f"{G}/memory{MQ}")
    ok(st == 200 and d["optout"] == [
        {"id": str(MOD), "name": "user2", "present": True, "shown": ["user2"], "self": [], "mod": [], "seen": []},
        {"id": str(PLEB), "name": "user3", "present": True, "shown": ["user3", "pleb_acc", "Plebby"], "self": ["Pleb One"], "mod": [], "seen": ["Old Pleb"]},
        {"id": str(GONE), "name": None, "present": False, "shown": [], "self": [], "mod": ["Ghost"], "seen": []},
        {"id": str(BIG), "name": None, "present": False, "shown": [], "self": [], "mod": [], "seen": []},
    ], f"optout: by display name, those who left last, ids as strings {d['optout']}")
    O = lambda uid: f"{G}/memory/optout/{uid}/names"
    st, d = await call("PUT", O(PLEB), {"requested_by": MOD, "names": [" Plebster ", "plebster", "<P>leb King"]})
    ok(st == 200 and d == {"id": str(PLEB), "name": "user3", "present": True, "shown": ["user3", "pleb_acc", "Plebby"], "self": ["Pleb One"], "mod": ["Plebster", "Pleb King"], "seen": ["Old Pleb"]}
       and mem["optout_names"][str(PLEB)]["mod"] == ["Plebster", "Pleb King"], f"PUT replaces the mod list, cleaned and without repeats, and answers the entry {d}")
    st, d = await call("PUT", O(BIG), {"requested_by": MOD, "names": ["Big One"]})
    ok(st == 200 and d["id"] == str(BIG) and d["mod"] == ["Big One"] and d["present"] is False and mem["optout_names"][str(BIG)] == {"self": [], "mod": ["Big One"], "seen": []}, f"a member who left: names can still be set, id beyond 2^53 as a string {d}")
    st, d = await call("PUT", O(PLEB), {"requested_by": MOD, "names": []}); ok(st == 200 and d["mod"] == [] and d["self"] == ["Pleb One"], "an empty list clears the mod list only")
    for bad in ({}, {"names": "Pleb"}, {"names": None}, {"names": [f"Name{i}" for i in range(11)]}, {"names": ["ab"]}, {"names": ["x" * 33]}, {"names": ["Fine", 5]}, {"names": ["<<ab>>"]}, {"names": ["Fine", "<@123456789012345678>"]}, {"names": ["123456789012345"]}):
        st, d = await call("PUT", O(PLEB), {"requested_by": MOD, **bad}); ok(st == 400 and d == {"error": "invalid names"}, f"invalid names {bad}: {st} {d}")
    ok(mem["optout_names"][str(PLEB)]["mod"] == [], "nothing changed by invalid names")
    st, d = await call("PUT", O(PLEB), {"requested_by": MOD, "names": [f"Name{i}" for i in range(10)]}); ok(st == 200 and len(d["mod"]) == 10, "ten names are fine")
    st, d = await call("PUT", O(OWNER), {"requested_by": MOD, "names": ["Owner"]}); ok(st == 404 and d == {"error": "unknown member"} and str(OWNER) not in mem["optout_names"], "not opted out: 404")
    for uid in ("abc", "-3", "0", "1.5"):
        st, d = await call("PUT", O(uid), {"requested_by": MOD, "names": ["Name"]}); ok(st == 400 and d == {"error": "invalid user id"}, f"bad user id {uid}: {st}")
    ok((await call("PUT", O(PLEB), {"requested_by": PLEB, "names": ["Pleb"]}))[0] == 403 and len(mem["optout_names"][str(PLEB)]["mod"]) == 10, "needs manage server")
    c.optout_state = None; st, d = await call("GET", f"{G}/memory{MQ}"); ok(st == 200 and "optout" not in d, "older cog: memory answers without optout"); del c.optout_state
    mem["optout"] = []; mem["optout_names"] = {}; del members[PLEB].name, members[PLEB].global_name
    # a Chat cog loaded before these existed
    for name, method, path, body in (("mod_set_optout_names", "PUT", f"/memory/optout/{PLEB}/names", {"requested_by": MOD, "names": []}), ("tidy_state", "GET", f"/memory/tidy{MQ}", None), ("tidy_review", "POST", "/memory/tidy", {"requested_by": MOD}), ("tidy_apply", "POST", "/memory/tidy/abc", {"requested_by": MOD, "action": "apply"}), ("tidy_dismiss", "POST", "/memory/tidy/abc", {"requested_by": MOD, "action": "dismiss"}),
                                     ("listen_now", "POST", "/memory/listen", {"requested_by": MOD}), ("listen_state", "GET", f"/memory/listen{MQ}", None), ("listen_report", "GET", f"/memory/listen/report{MQ}", None), ("listen_channels", "PUT", "/memory/channels/80", {"requested_by": MOD, "excluded": True})):
        setattr(c, name, None)
        st, d = await call(method, G + path, body); ok(st == 503 and d == {"error": "chat unavailable"}, f"older cog without {name}: {st}")
        delattr(c, name)
    c.listen_channels = None; st, d = await call("GET", f"{G}/memory{MQ}"); ok(st == 200 and "channels" not in d, "older cog: memory answers without the channel list"); del c.listen_channels
    st, d = await call("GET", f"{G}/memory{MQ}")
    ok(st == 200 and d["reach"] == c.memory_reach(500) and set(d["reach"]) == {"ceiling", "server", "largest", "all", "notes", "review_reads"} and d["reach"]["notes"] == len(d["notes"]) and all(type(v) is int for v in d["reach"].values()), f"memory carries reach {d.get('reach')}")
    c.memory_reach = None; st, d = await call("GET", f"{G}/memory{MQ}"); ok(st == 200 and "reach" not in d, "older cog: memory answers without reach"); del c.memory_reach
    # owner unknown: nobody passes the owner-only view
    api._owner_id = None
    async def boom(): raise RuntimeError
    bot.application_info = boom; bot.owner_id = None
    ok((await call("GET", "/api/llm-usage?requested_by=1"))[0] == 403, "owner unresolved -> 403")
    await client.close()
asyncio.run(main())
print(f"{n - fails}/{n} ok")
sys.exit(1 if fails else 0)
