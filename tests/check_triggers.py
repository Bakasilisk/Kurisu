import asyncio, sys, types, time
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _setup import *
import discord
from cogs import chat, triggers, llm
NS = types.SimpleNamespace
enabled = {"chat": True}
class Bot:
    def __init__(self): self.cogs = {}
    def get_cog(self, n): return self.cogs.get(n)
    async def get_context(self, m): return m._ctx
bot = Bot(); bot.cogs["Management"] = NS(is_cog_enabled=lambda g, k: enabled.get(k, True))
c = chat.Chat(bot); bot.cogs["Chat"] = c
t = triggers.Triggers(bot)
c._threads[500] = chat.Thread(1, 10, (), time.time())
def msg(text, reply_to=None, ask=False, bot_author=False):
    replies = []
    async def reply(x, **k): replies.append(x)
    m = NS(guild=NS(id=1), author=NS(bot=bot_author, mention="@u"), content=text, channel=NS(id=10),
           type=discord.MessageType.reply if reply_to else discord.MessageType.default,
           reference=NS(message_id=reply_to) if reply_to else None, reply=reply,
           _ctx=NS(valid=ask, command=c.ask if ask else None))
    return m, replies
async def run():
    res = []
    for label, kw, expect in [
        ("plain message", dict(text="hi Kurisutina"), 1),
        (".ask", dict(text=".ask wer ist Kurisutina", ask=True), 0),
        ("reply to her answer", dict(text="ok Kurisutina", reply_to=500), 0),
        ("reply to other message", dict(text="ok Kurisutina", reply_to=501), 1),
        ("stimmt mir zu in .ask", dict(text=".ask kurisu stimmt mir zu oder", ask=True), 0),
        ("stimmt mir zu plain", dict(text="kurisu stimmt mir zu"), 1),
        ("horny in .ask silent", dict(text=".ask bin ich horny", ask=True), 0),
        ("horny plain", dict(text="bin horny"), 1),
        ("thorny", dict(text="thorny"), 0),
        ("all three plain", dict(text="horny kurisutina, kurisu stimmt mir zu"), 3),
    ]:
        m, r = msg(**kw); await t.on_message(m); res.append((label, len(r) == expect, r))
    enabled["chat"] = False
    m, r = msg(".ask Kurisutina", ask=True); await t.on_message(m); res.append(("chat disabled -> trigger fires", len(r) == 1, r))
    enabled["chat"] = True; del bot.cogs["Chat"]
    m, r = msg(".ask Kurisutina", ask=True); await t.on_message(m); res.append(("chat unloaded -> trigger fires", len(r) == 1, r))
    for l, okk, r in res:
        if not okk: print("FAIL", l, r)
    print(sum(o for _, o, _ in res), "/", len(res), "trigger checks passed")
    return sum(not o for _, o, _ in res)
fails = asyncio.run(run())
sys.exit(1 if fails else 0)
