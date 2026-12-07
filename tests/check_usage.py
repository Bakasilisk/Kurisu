import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _setup import *

import discord
from discord.ext import commands
from cogs import llm
llm.QUOTA_FILE = os.path.join(TMP, "llm_usage_test.json"); llm.STATS_FILE = os.path.join(TMP, "usage_stats_test.json"); llm._stats.clear()
llm._usage.clear()

fails = 0; n = 0
def ok(cond, label):
    global fails, n
    n += 1
    if not cond:
        fails += 1; print("FAIL:", label)

NS = types.SimpleNamespace


import json, asyncio
if os.path.exists(llm.STATS_FILE): os.remove(llm.STATS_FILE)
def U(i=0,o=0,cr=0,cw=0,s=None):
    return NS(input_tokens=i, output_tokens=o, cache_read_input_tokens=cr, cache_creation_input_tokens=cw,
              server_tool_use=NS(web_search_requests=s) if s is not None else None)
def R(stop="end_turn", text="hi", model=None, **u):
    return NS(stop_reason=stop, content=[NS(type="text", text=text)], usage=U(**u), model=model)
class Seq:
    def __init__(self, *items): self.items = list(items)
    async def create(self, **kw):
        it = self.items.pop(0)
        if isinstance(it, Exception): raise it
        if it == "hang": await asyncio.sleep(5)
        return it
def client(*items):
    m = Seq(*items); llm.get_client = lambda: NS(messages=m, beta=NS(messages=m))
def today(): return llm._stats[llm._utc_day()]
async def main():
    # plain success
    client(R(i=1000, o=200, cr=5000, cw=300))
    await llm.ask(model=llm.MODEL_SMART, system="s", content="x", log_name="Chat", scope=42)
    b = today()["42"]["Chat"][llm.MODEL_SMART]
    ok(b == dict(calls=1, failed=0, input=1000, output=200, cache_read=5000, cache_write=300, searches=0), f"plain {b}")
    ok(json.load(open(llm.STATS_FILE)) == llm._stats, "saved")
    # paused turn: tokens of both requests, one call, searches summed
    client(R(stop="pause_turn", i=10, o=1, s=1), R(i=20, o=2, s=1))
    await llm.ask(model=llm.MODEL_SMART, system="s", content="x", log_name="Chat", scope=42, tools=[{"t":1}])
    b = today()["42"]["Chat"][llm.MODEL_SMART]
    ok((b["calls"], b["input"], b["output"], b["searches"]) == (2, 1030, 203, 2), f"resume {b}")
    # refusal: usage counted, failed
    client(R(stop="refusal", i=7, o=0))
    try: await llm.ask(model=llm.MODEL_FAST, system="s", content="x", log_name="Reminders"); ok(False,"raise")
    except llm.LLMUnavailable as e: ok(e.reason == "refusal", "refusal")
    b = today()["global"]["Reminders"][llm.MODEL_FAST]
    ok(b == dict(calls=1, failed=1, input=7, output=0, cache_read=0, cache_write=0, searches=0), f"refusal {b}")
    # timeout: failed, no tokens
    client("hang")
    try: await llm.ask(model=llm.MODEL_SMART, system="s", content="x", log_name="Summary", scope=42, timeout=0.05); ok(False,"raise")
    except llm.LLMUnavailable as e: ok(e.reason == "timeout", "timeout")
    b = today()["42"]["Summary"][llm.MODEL_SMART]
    ok(b["calls"] == 1 and b["failed"] == 1 and b["input"] == 0, f"timeout {b}")
    # api error
    client(llm.anthropic.RateLimitError())
    try: await llm.ask(model=llm.MODEL_SMART, system="s", content="x", log_name="Summary", scope=42)
    except llm.LLMUnavailable: pass
    ok(today()["42"]["Summary"][llm.MODEL_SMART]["failed"] == 2, "api error counted")
    # fallback model: tokens and call under the serving model
    client(R(model="claude-other-9", i=100, o=10))
    await llm.ask(model=llm.MODEL_BEST, system="s", content="x", log_name="Stats/Wrapped", scope=7)
    ok(today()["7"]["Stats/Wrapped"] == {"claude-other-9": dict(calls=1, failed=0, input=100, output=10, cache_read=0, cache_write=0, searches=0)}, "fallback row")
    # not configured: nothing counted
    def nc(): raise llm.LLMUnavailable("not_configured")
    llm.get_client = nc
    before = json.dumps(llm._stats, sort_keys=True)
    try: await llm.ask(model=llm.MODEL_SMART, system="s", content="x", log_name="Chat", scope=42)
    except llm.LLMUnavailable: pass
    ok(json.dumps(llm._stats, sort_keys=True) == before, "not_configured uncounted")
    # broken usage object never fails the request
    client(NS(stop_reason="end_turn", content=[NS(type="text", text="hi")], usage=NS(input_tokens=1, output_tokens=1, cache_read_input_tokens=0, cache_creation_input_tokens=0), model=None))
    real = llm._stats_bucket; llm._stats_bucket = lambda *a, **k: 1/0
    r = await llm.ask(model=llm.MODEL_SMART, system="s", content="x", log_name="Chat", scope=42)
    llm._stats_bucket = real
    ok(r == "hi", "stats failure does not fail ask")

    # report
    rep = llm.usage_report(42, 7)
    chat = [f for f in rep["features"] if f["feature"] == "Chat"][0]
    want = (1030*4 + 203*20 + 5000*0.20 + 300*5)/1e6 + 2*0.01
    ok(abs(chat["cost"] - round(want, 4)) < 1e-9, f"chat cost {chat['cost']} vs {want}")
    ok({f["feature"] for f in rep["features"]} == {"Chat", "Summary"}, "scope filter")
    ok("scopes" not in rep and rep["totals"]["calls"] == 4 and rep["totals"]["failed"] == 2, f"totals {rep['totals']}")
    ok(len(rep["days"]) == 1 and rep["days"][0]["day"] == llm._utc_day() and abs(rep["days"][0]["cost"] - rep["totals"]["cost"]) < 1e-9, "days")
    ok(rep["totals"]["unpriced"] is False, "priced")
    allr = llm.usage_report(None, 7)
    ok({s["scope"] for s in allr["scopes"]} == {"42", "7", "global"}, "all scopes")
    ok(allr["totals"]["unpriced"] is True, "unpriced flag")
    w = [f for f in allr["features"] if f["feature"] == "Stats/Wrapped"][0]
    ok(w["cost"] is None and w["input"] == 100, "unpriced row has tokens, no cost")
    ok(llm.usage_report(999, 7)["features"] == [] and llm.usage_report(999, 7)["totals"]["cost"] == 0, "empty guild")
    # window and retention
    now = time.time()
    old = llm._utc_day(now - 10*86400); llm._stats[old] = {"42": {"Chat": {llm.MODEL_SMART: dict(calls=5, failed=0, input=10**6, output=0, cache_read=0, cache_write=0, searches=0)}}}
    ancient = llm._utc_day(now - 400*86400); llm._stats[ancient] = {"42": {}}
    edge = llm._utc_day(now - 398*86400); llm._stats[edge] = {"42": {}}
    ok(llm.usage_report(42, 7)["totals"]["calls"] == 4, "7 day window excludes day 10")
    r30 = llm.usage_report(42, 30)
    ok(r30["totals"]["calls"] == 9 and [d["day"] for d in r30["days"]] == [old, llm._utc_day()], "30 day window")
    ok(llm.usage_report(42, 11)["totals"]["calls"] == 9 and llm.usage_report(42, 10)["totals"]["calls"] == 4, "window edge")
    client(R(i=1, o=1))
    await llm.ask(model=llm.MODEL_FAST, system="s", content="x", log_name="Reminders")
    ok(ancient not in llm._stats and edge in llm._stats, "retention prunes past 400 days")
    # a damaged bucket is repaired, not abandoned
    llm._stats[llm._utc_day()]["42"]["Chat"] = "junk"
    llm._stats[llm._utc_day()]["7"] = {"Stats/Wrapped": {llm.MODEL_BEST: {"calls": 2}}}
    client(R(i=5, o=5)); await llm.ask(model=llm.MODEL_SMART, system="s", content="x", log_name="Chat", scope=42)
    client(R(i=5, o=5)); await llm.ask(model=llm.MODEL_BEST, system="s", content="x", log_name="Stats/Wrapped", scope=7)
    ok(today()["42"]["Chat"][llm.MODEL_SMART]["calls"] == 1 and today()["7"]["Stats/Wrapped"][llm.MODEL_BEST] == dict(calls=3, failed=0, input=5, output=5, cache_read=0, cache_write=0, searches=0), "bucket repaired")
    ok(llm._cost(llm.MODEL_SMART + "-20261101", dict(calls=0, failed=0, input=10**6, output=0, cache_read=0, cache_write=0, searches=0)) == 4.0 and llm._cost("claude-opus-5-55", dict.fromkeys(llm.STATS_COUNTERS, 1)) is None, "dated model id priced, lookalike not")
    ok(llm.usage_report(7, 30)["since"] == llm._utc_day() and llm.usage_report(42, 30)["since"] == old and llm.usage_report(999, 30)["since"] is None, "since is per scope")
    ok(open(llm.STATS_FILE).read().count("\n") == 0 and json.load(open(llm.STATS_FILE)) == llm._stats, "compact save round-trips")
    # malformed file content is skipped
    llm._stats["2026-12-01"] = "junk"; llm._stats[llm._utc_day()]["42"]["Chat"]["bad"] = [1]
    llm._stats[llm._utc_day()]["42"]["X"] = {"m": {"calls": "3", "input": True}}
    r = llm.usage_report(42, 30)
    x = [f for f in r["features"] if f["feature"] == "X"][0]
    ok(x["calls"] == 0 and x["input"] == 0, "malformed counters read as 0")
    ok(json.dumps(r) is not None, "json serialisable")
asyncio.run(main())
print(f"{n - fails}/{n} ok")
sys.exit(1 if fails else 0)
