import asyncio, sys, types, os, datetime
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _setup import *
import discord
from cogs import summary, llm
import json, time
summary.LEGACY_SUMMARY_FILE = os.path.join(TMP, "summary_test.json")
llm.QUOTA_FILE = os.path.join(TMP, "summary_usage_test.json"); llm._usage.clear(); llm.STATS_FILE = os.path.join(TMP, "llm_stats_test.json"); llm._stats.clear()
_now = time.time()
json.dump({"1": [["77", _now - 3600], ["78", _now - 90000], ["bad"]], "2": "junk"}, open(summary.LEGACY_SUMMARY_FILE, "w"))
NS = types.SimpleNamespace
os.environ["ANTHROPIC_API_KEY"] = "x"
def mk(i):
    return NS(id=i, author=NS(bot=False, display_name=f"U{i}", id=100+i), type=discord.MessageType.default, content=f"message number {i}",
              attachments=[], embeds=[], stickers=[], created_at=datetime.datetime.now(datetime.timezone.utc), reference=None, mentions=[], flags=NS(forwarded=False), message_snapshots=[])
class Typing:
    async def __aenter__(self): pass
    async def __aexit__(self, *a): return False
class Ctx:
    def __init__(self, user=1):
        async def history(**kw):
            for i in range(8): yield mk(i)
        self.channel = NS(id=10, history=history, permissions_for=lambda me: NS(read_message_history=True), is_nsfw=lambda: False)
        self.guild = NS(id=1, me=object()); self.author = NS(id=user, display_name=f"Caller{user}")
        self.permissions = NS(manage_guild=False); self.interaction = None
        self.bot = NS(is_owner=self._no); self.command = NS(reset_cooldown=lambda c: None, name="summary")
        self.message = NS(id=999); self.sent = []
    async def _no(self, u): return False
    def typing(self, **k): return Typing()
    async def reply(self, *a, **k): self.sent.append((a, k))
mode = {"v": "ok"}; calls = []
async def fake_ask(**kw):
    calls.append(kw); llm.last_usage.clear(); llm.last_usage.update(served_by=mode.get("served", kw["model"]))
    if mode["v"] == "ok": return "## Thema\nAlles gut."
    raise llm.LLMUnavailable(mode["v"])
llm.ask = fake_ask
fails = 0
def ok(c, l):
    global fails
    if not c: fails += 1; print("FAIL", l)
async def main():
    cog = summary.Summary(NS(get_cog=lambda n: None))
    run = summary.Summary.summary.callback
    ok(llm._usage.get("summary") == {"1": [["77", _now - 3600]]}, "legacy state adopted: %r" % llm._usage)
    ok(summary.Summary(NS(get_cog=lambda n: None)).quota.adopt({"1": [["9", _now]]}) is False, "adopt only once")
    c = Ctx(user=77); await run(cog, c)
    ok(c.sent[0][0][0].startswith(summary.USER_LIMIT_MESSAGE.split("{")[0]), "adopted cooldown still holds: %r" % (c.sent[0],))
    c = Ctx(); await run(cog, c)
    ok(len(c.sent) == 1 and "embed" in c.sent[0][1], "embed sent: %r" % c.sent)
    e = c.sent[0][1]["embed"]
    ok("Alles gut." in e.description and "claude-opus-5-5" in e.footer.text, "embed content/footer: %r" % e.footer.text)
    k = calls[-1]
    ok(k["model"] == "claude-opus-5-5" and k["effort"] == "medium" and k["max_tokens"] == 6000 and k["system"] == summary.SYSTEM_PROMPT and "message number 3" in str(k["content"]) and k["log_name"] == "Summary" and "timeout" not in k, "ask kwargs")
    ok(len(llm._usage["summary"]["1"]) == 2 and "2/10 (24h)" in e.footer.text, "run counted: %r" % llm._usage)
    for reason, msg in [("auth", summary.AUTH_FAILED_MESSAGE), ("rate_limited", summary.RATE_LIMITED_MESSAGE), ("service", summary.SERVICE_FAILED_MESSAGE), ("refusal", summary.SERVICE_FAILED_MESSAGE), ("empty", summary.SERVICE_FAILED_MESSAGE), ("timeout", summary.SERVICE_FAILED_MESSAGE), ("not_configured", summary.NOT_CONFIGURED_MESSAGE)]:
        mode["v"] = reason; c = Ctx(user=2); await run(cog, c)
        billed = reason in ("refusal", "empty", "timeout")
        before = len(llm._usage["summary"]["1"])
        ok(c.sent[0][0] == (msg,) and not cog._in_progress, "failure %s: message" % reason)
        ok((len([r for r in llm._usage["summary"]["1"] if r[0] == "2"]) > 0) == billed, "failure %s: %s" % (reason, "counted" if billed else "refunded"))
        llm._usage["summary"]["1"][:] = [r for r in llm._usage["summary"]["1"] if r[0] != "2"]
    mode.update(v="ok", served="claude-opus-4-8"); c = Ctx(user=3); await run(cog, c)
    ok("claude-opus-4-8" in c.sent[0][1]["embed"].footer.text and len(llm._usage["summary"]["1"]) == 3, "fallback model in footer: %r" % llm._usage)
    c = Ctx(user=3); await run(cog, c)
    ok("embed" not in c.sent[0][1] and len(llm._usage["summary"]["1"]) == 3, "user cooldown still enforced")
    # ---- chat notes in the request ----
    class FakeChat:
        def __init__(s): s.asked = None; s.block = "<notes>\n<about_server>\n- Mondays are Mayuri day.\n</about_server>\n</notes>"; s.boom = False
        def notes_for(s, guild_id, people):
            s.asked = (guild_id, dict(people))
            if s.boom: raise RuntimeError("x")
            return s.block
    fc = FakeChat(); mode.pop("served", None)
    cog2 = summary.Summary(NS(get_cog=lambda n: fc if n == "Chat" else None))
    c = Ctx(user=40); await run(cog2, c)
    k = calls[-1]["content"]
    ok(isinstance(k, str) and k.startswith(fc.block + "\n\n<transcript>") and fc.asked[0] == 1 and fc.asked[1][40] is not None and 103 in fc.asked[1], "notes precede the transcript; people = authors + invoker: %r" % (fc.asked,))
    fc.boom = True; c = Ctx(user=41); await run(cog2, c)
    ok("embed" in c.sent[0][1] and calls[-1]["content"].startswith("<transcript>"), "notes failure: summary still runs")
    fc.boom = False; fc.block = ""; c = Ctx(user=42); await run(cog2, c)
    ok(calls[-1]["content"].startswith("<transcript>"), "no notes: content unchanged")
    ok(summary.with_notes("N", [{"type": "text", "text": "a"}]) == [{"type": "text", "text": "N"}, {"type": "text", "text": "a"}] and summary.with_notes("", "x") == "x", "with_notes forms")
    ok("‹notes>" in summary._defuse("<notes> </about_member> <@123>") and "<@123>" in summary._defuse("<@123>") and "‹/about_member>" in summary._defuse("</about_member>"), "transcript can't fake a notes block")
    ok("<notes>" in summary.SYSTEM_PROMPT and "<notes>" in summary.CATCHUP_SYSTEM_PROMPT, "both prompts explain the block")
    print("summary run:", "OK" if not fails else f"{fails} FAILED")
asyncio.run(main())
sys.exit(1 if fails else 0)
