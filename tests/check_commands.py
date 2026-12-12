import asyncio, sys, os
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _setup import *
import discord
from discord.ext import commands
from cogs import chat, summary, llm, story, help as help_cog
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

    # Help names a slash command as it can be typed and describes it with
    # the text written for members.
    line = help_cog.Help._line
    got = line(bot.get_command("story"))
    print("help story ok" if got == f"`.story` / `/story status` — {bot.get_command('story').description}" and "Where the game" not in got else f"FAIL: help story: {got}")
    got = [line(bot.get_command(name)).split(" — ")[0] for name in ("story kanal", "story vorschlag", "memory", "mynotes")]
    want = ["`.story kanal` / `/story kanal zeigen`", "`.story vorschlag` / `/story vorschlag`", "`.memory` / `/memory status`", "`.mynotes` / `/mynotes show`"]
    print("help slash names ok" if got == want else f"FAIL: help slash names: {got}")

    class Probe(commands.Cog):
        @commands.hybrid_group(name="bare", invoke_without_command=True, description="A group without a fallback.")
        async def bare(self, ctx): pass
        @bare.command(name="sub", description="Its subcommand.")
        async def bare_sub(self, ctx): pass
        @commands.hybrid_group(name="named", invoke_without_command=True, fallback="show", description="A group with one.")
        async def named(self, ctx): pass
        @named.command(name="show", with_app_command=False)
        async def named_show(self, ctx):
            """Prefix twin of the fallback.
            More."""
        @commands.hybrid_group(name="quiet", invoke_without_command=True, with_app_command=False)
        async def quiet(self, ctx):
            """Prefix only group."""
        @commands.command(name="plain")
        async def plain(self, ctx):
            """First line of the docstring.
            Second line."""
        @commands.command(name="undocumented")
        async def undocumented(self, ctx): pass
    await bot.add_cog(Probe())
    got = {name: line(bot.get_command(name)) for name in ("bare", "bare sub", "named", "named show", "quiet", "plain", "undocumented")}
    want = {
        "bare": "`.bare` — A group without a fallback.", "bare sub": "`.bare sub` / `/bare sub` — Its subcommand.",
        "named": "`.named` / `/named show` — A group with one.", "named show": "`.named show` — Prefix twin of the fallback.",
        "quiet": "`.quiet` — Prefix only group.", "plain": "`.plain` — First line of the docstring.",
        "undocumented": "`.undocumented` — No description.",
    }
    print("help line forms ok" if got == want else f"FAIL: help line forms: {got}")
    # Every command with a description is described by it, never by a docstring cut at its first line break.
    cut = [c.qualified_name for c in bot.walk_commands() if c.description and not line(c).endswith(f" — {c.description}")]
    print("help uses descriptions ok" if not cut else f"FAIL: help text is not the description: {cut}")

    pages = help_cog.Help._pages
    lines = [f"line {i} " + "x" * 90 for i in range(100)]
    got = pages(lines)
    whole = len(got) > 1 and all(len(p) <= help_cog.PAGE_CHARS for p in got) and "\n".join(got).split("\n") == lines
    edges = pages([]) == [] and pages(["a"]) == ["a"] and pages(["ab", "cd"], limit=5) == ["ab\ncd"] and pages(["ab", "cde"], limit=5) == ["ab", "cde"] and pages(["abcdefgh"], limit=5) == ["abcde"]
    print("help pages ok" if whole and edges else f"FAIL: help pages: {[len(p) for p in got]} {edges}")
    sent = []
    class Ctx:
        interaction = None
        async def reply(self, *a, **k): sent.append(k["embed"])
    async def everything(ctx): return {"Big": [bot.get_command("plain")] * 120, "Story": [c for c in bot.walk_commands() if c.cog_name == "Story"]}
    h = help_cog.Help(bot); h._accessible_by_cog = everything
    await h.help_command.callback(h, Ctx(), "big")
    many = len(sent) > 1 and all(len(e.description) <= 4096 and e.title == "📖 Big Commands" for e in sent) and sum(e.description.count("\n") + 1 for e in sent) == 120
    sent.clear(); await h.help_command.callback(h, Ctx(), "story")
    one = len(sent) == 1 and "`.story` / `/story status`" in sent[0].description and len(sent[0].description) <= 4096
    print("help command pages ok" if many and one else f"FAIL: help command pages: {many} {one} {[len(e.description) for e in sent]}")

    prefix = {c.qualified_name for c in bot.walk_commands()}
    print("prefix listen now ok" if "memory listen now" in prefix else "FAIL: no prefix 'memory listen now'")
asyncio.run(main())
