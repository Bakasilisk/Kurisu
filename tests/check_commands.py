import asyncio, sys, os
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _setup import *
import discord
from discord.ext import commands
from cogs import chat, summary, llm
chat.MEMORY_FILE = os.path.join(TMP, "load_mem.json"); llm.QUOTA_FILE = os.path.join(TMP, "load_usage.json"); llm.STATS_FILE = os.path.join(TMP, "llm_stats_test.json"); llm._stats.clear()
summary.LEGACY_SUMMARY_FILE = os.path.join(TMP, "nope.json")
async def main():
    bot = commands.Bot(command_prefix=".", intents=discord.Intents.none())
    from discord.ext import tasks; tasks.Loop.start = lambda self, *a, **k: None
    await bot.add_cog(chat.Chat(bot)); await bot.add_cog(summary.Summary(bot))
    for cmd in bot.tree.get_commands():
        subs = getattr(cmd, "commands", None)
        if subs:
            print(cmd.name, "default_permissions:", cmd.default_permissions, "guild_only:", cmd.guild_only)
            for sc in subs:
                if hasattr(sc, "commands"): print("  ", sc.name, "->", [x.name for x in sc.commands])
                else: print("  ", sc.name, [(p.name, p.required, p.type.name) for p in sc.parameters])
        else:
            print(cmd.name, [(p.name, p.required) for p in cmd.parameters])
    print("prefix:", sorted(c.qualified_name for c in bot.walk_commands()))
    d = bot.tree.get_command("memory").to_dict(bot.tree)
    print("payload ok:", len(d["options"]), "subcommands")
    listen = sorted(o["name"] for o in next(o for o in d["options"] if o["name"] == "listen")["options"])
    want = ["exclude", "include", "now", "off", "on", "status"]
    print("listen group ok:" if listen == want else "FAIL: listen group:", listen)
    prefix = {c.qualified_name for c in bot.walk_commands()}
    print("prefix listen now ok" if "memory listen now" in prefix else "FAIL: no prefix 'memory listen now'")
asyncio.run(main())
