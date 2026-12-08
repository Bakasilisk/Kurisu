"""Cerberus's prefix commands: Manage Server or the bot owner, nobody else."""
import asyncio, sys, os, types
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _setup import *
import discord
from discord.ext import commands, tasks
from cogs import cerberus
cerberus.CERBERUS_FILE = os.path.join(TMP, "cerberus_test.json")
tasks.Loop.start = lambda self, *a, **k: None
NS = types.SimpleNamespace
fails = 0; n = 0
def ok(c, label):
    global fails, n
    n += 1
    if not c: fails += 1; print("FAIL:", label)

OWNER, MOD, PLEB = 1, 2, 3
GUILD = NS(id=500)
OFF_LIMITS = "You don't have permission to do that. Security settings are off-limits."

class Ctx:
    """Just what the checks read: bot, author, guild and the invoker's permissions."""
    def __init__(self, bot, uid, manage, guild=GUILD):
        self.bot, self.author, self.guild = bot, NS(id=uid), guild
        self.permissions = discord.Permissions(manage_guild=manage)
        self.command = None; self.replies = []
    async def reply(self, text=None, **kw): self.replies.append(text)

async def verdict(command, ctx):
    """None if every check in the chain (the group's first, then the command's) passes, else the error."""
    chain = []
    cmd = command
    while cmd is not None:
        chain.insert(0, cmd); cmd = cmd.parent
    try:
        for c in chain:
            if not await c.can_run(ctx): return commands.CheckFailure("can_run false")
    except commands.CheckFailure as e:
        return e
    return None

async def main():
    bot = commands.Bot(command_prefix=".", intents=discord.Intents.none(), owner_id=OWNER)
    async def ready(): return None
    bot.wait_until_ready = ready  # the cog's startup tasks would wait for a login that never comes
    await bot.add_cog(cerberus.Cerberus(bot))
    cog = bot.get_cog("Cerberus")
    group = bot.get_command("cerberus")
    cmds = [group, *group.walk_commands()]
    names = sorted(c.qualified_name for c in cmds)
    ok(len(cmds) >= 14 and "cerberus unlock" in names and "cerberus exempt add" in names and "cerberus protectedrole list" in names, f"walk found the group: {names}")

    no_bypass = []
    for c in cmds:
        mod = await verdict(c, Ctx(bot, MOD, True))
        ok(mod is None, f"{c.qualified_name}: member with Manage Server passes ({mod!r})")
        owner = await verdict(c, Ctx(bot, OWNER, False))
        ok(owner is None, f"{c.qualified_name}: owner without Manage Server passes ({owner!r})")
        if owner is not None: no_bypass.append(c.qualified_name)
        pleb = await verdict(c, Ctx(bot, PLEB, False))
        ok(type(pleb) is commands.CheckAnyFailure, f"{c.qualified_name}: member with neither fails with CheckAnyFailure ({pleb!r})")
    ok(not no_bypass, f"every command lets the owner through, without: {no_bypass}")

    # In a DM the group's own check runs first and guild_only fails before the
    # permission check, for the owner and everyone else alike (as before the owner bypass).
    for c in cmds:
        for uid in (PLEB, OWNER):
            e = await verdict(c, Ctx(bot, uid, False, guild=None))
            ok(type(e) is commands.NoPrivateMessage, f"{c.qualified_name}: DM, user {uid} -> NoPrivateMessage ({e!r})")

    # The error handler: a CheckAnyFailure and a MissingPermissions get the same reply.
    ctx = Ctx(bot, PLEB, False)
    await cog.cog_command_error(ctx, commands.CheckAnyFailure([], []))
    ok(ctx.replies == [OFF_LIMITS], f"CheckAnyFailure reply: {ctx.replies}")
    ctx = Ctx(bot, PLEB, False)
    await cog.cog_command_error(ctx, commands.MissingPermissions(["manage_guild"]))
    ok(ctx.replies == [OFF_LIMITS], f"MissingPermissions reply: {ctx.replies}")
    ctx = Ctx(bot, PLEB, False)
    try:
        await cog.cog_command_error(ctx, commands.CommandError("other"))
        ok(False, "an unrelated error is still raised")
    except commands.CommandError:
        ok(not ctx.replies, "an unrelated error is still raised, with no reply")

asyncio.run(main())
print(f"{n - fails}/{n} ok")
sys.exit(1 if fails else 0)
