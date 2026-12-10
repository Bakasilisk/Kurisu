import asyncio, sys, os
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _setup import *
import discord
from discord.ext import commands
from cogs import chat, summary, llm, story
chat.MEMORY_FILE = os.path.join(TMP, "load_mem.json"); llm.QUOTA_FILE = os.path.join(TMP, "load_usage.json"); llm.STATS_FILE = os.path.join(TMP, "llm_stats_test.json"); llm._stats.clear()
summary.LEGACY_SUMMARY_FILE = os.path.join(TMP, "nope.json")
story.STORY_FILE = os.path.join(TMP, "load_story.json"); story.STATS_DB = os.path.join(TMP, "load_stats.db")
story.CHAT_MEMORY_FILE = os.path.join(TMP, "load_chat_memory.json"); story.PERSONA_PATH = os.path.join(TMP, "no_persona.md")
story.VERIFICATION_FILE = os.path.join(TMP, "load_verification.json"); story.MODLOG_FILE = os.path.join(TMP, "load_mod_log.json")

def descriptions(node, path):
    """Every description in an app command payload, with where it is."""
    yield path, node.get("description")
    for option in node.get("options", ()):
        yield from descriptions(option, f"{path} {option['name']}")

async def main():
    bot = commands.Bot(command_prefix=".", intents=discord.Intents.none())
    from discord.ext import tasks; tasks.Loop.start = lambda self, *a, **k: None
    await bot.add_cog(chat.Chat(bot)); await bot.add_cog(summary.Summary(bot)); await bot.add_cog(story.Story(bot))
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

    group = bot.tree.get_command("story")
    s = group.to_dict(bot.tree)
    tree = {o["name"]: sorted(x["name"] for x in o.get("options", ()) if x["type"] == 1) if o["type"] == 2 else None for o in s["options"]}
    want = {
        "status": None, "vorschlag": None, "optout": None, "optin": None, "start": None, "pause": None, "weiter": None,
        "ende": None, "neu": None, "zurueckziehen": None, "streichen": None,
        "kanal": ["aus", "set", "zeigen"], "besetzung": ["entfernen", "zeigen"], "bibel": ["annehmen", "neu", "zeigen"],
    }
    print("story tree ok" if tree == want else f"FAIL: story tree: {tree}")
    print("story group open to members ok" if group.default_permissions is None and group.guild_only else f"FAIL: story group permissions: {group.default_permissions} {group.guild_only}")
    # discord.py fills a missing description with "…".
    bad = [(where, text) for where, text in descriptions(s, "story") if not text or text == "…" or len(text) > 100]
    print("story descriptions ok" if not bad else f"FAIL: story descriptions: {bad}")
    start = next(o for o in s["options"] if o["name"] == "start")
    runden = next(o for o in start["options"] if o["name"] == "runden")
    ok_range = (runden.get("min_value"), runden.get("max_value"), runden.get("required", False)) == (story.ROUNDS_MIN, story.ROUNDS_MAX, False)
    print("story start range ok" if ok_range else f"FAIL: story start runden: {runden}")

    prefix = {c.qualified_name for c in bot.walk_commands()}
    print("prefix listen now ok" if "memory listen now" in prefix else "FAIL: no prefix 'memory listen now'")
asyncio.run(main())
