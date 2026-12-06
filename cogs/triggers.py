import glob
import os
import random
import re

import discord
from discord.ext import commands

from .management import cog_enabled
from .storage import data_path

FUSSE_TARGET_USER_ID = 1058738968339955782

NUKO_START = "<:nukoHinten:988561883617439784>"
NUKO_MIDDLE = "<:nukoMittel:988561885131599982>"
NUKO_END = "<:nukoVorne:988561886490533978>"
NUKO_MIN_REPEAT = 3
NUKO_MAX_REPEAT = 12

HORNY_PATTERN = re.compile(r"\bhorny\b", re.IGNORECASE)

KING_DIR = data_path(os.path.join("assets", "king"))
KING_SELF_GIF = os.path.join(KING_DIR, "self.gif")
KING_KURI_GIF = os.path.join(KING_DIR, "kuri.gif")
KING_GLOB = os.path.join(KING_DIR, "king*.gif")


class Triggers(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def cog_check(self, ctx):
        return ctx.guild is None or cog_enabled(self.bot, ctx.guild.id, "triggers")

    async def cog_command_error(self, ctx, error):
        if isinstance(error, commands.CheckFailure):
            return
        raise error

    @commands.command(name="füße")
    async def fusse(self, ctx):
        """Mention a specific user."""
        await ctx.reply(f"<@{FUSSE_TARGET_USER_ID}>")

    @commands.command(name="nuko")
    async def nuko(self, ctx):
        """Post a chain of nuko emotes with a random-length middle section."""
        count = round(random.triangular(NUKO_MIN_REPEAT, NUKO_MAX_REPEAT, NUKO_MIN_REPEAT))
        await ctx.reply(NUKO_START + NUKO_MIDDLE * count + NUKO_END)

    @commands.command(name="sex")
    async def sex(self, ctx):
        """Post a YouTube video."""
        await ctx.reply("https://www.youtube.com/watch?v=ce4IzbEQyNo")

    @commands.command(name="king")
    async def king(self, ctx, member: discord.Member = None):
        """Crown yourself or another member King."""
        if member is None:
            await ctx.reply(f"{ctx.author.mention} ist King.", file=discord.File(KING_SELF_GIF))
        elif member.id == self.bot.user.id:
            await ctx.reply(
                "W-was ich? Nein Bruder, du bist der einzig wahre King.",
                file=discord.File(KING_KURI_GIF),
            )
        else:
            gif_path = random.choice(glob.glob(KING_GLOB))
            await ctx.reply(
                f"{ctx.author.mention} ernennt {member.mention} zum King. Wahre Kings meine Freunde!",
                file=discord.File(gif_path),
            )

    @commands.Cog.listener()
    async def on_message(self, message):
        # Ignore all bots (itself included) so two bots can't trigger each other
        if message.author.bot:
            return

        if message.guild and not cog_enabled(self.bot, message.guild.id, "triggers"):
            return

        content = message.content.lower()
        # The two lines spoken as Kurisu stay out of a message the chat cog
        # answers itself (`.ask`, or a reply to one of her answers): she
        # reacts to the nickname there in her own words.
        in_voice = "kurisutina" in content or "kurisu stimmt mir zu" in content
        if in_voice:
            chat = self.bot.get_cog("Chat")
            if chat is not None and await chat.will_answer(message):
                in_voice = False

        # Check if "kurisutina" is in the message content (case-insensitive)
        if in_voice and "kurisutina" in content:
            # Reply with "Hör auf mich Kurisutina zu nennen" in cursive (italics), and "Kurisutina" in bold as well
            response = "*Hör auf mich* ***Kurisutina*** *zu nennen!*"
            await message.reply(response)

        # Check if "horny" appears as a whole word (case-insensitive) — not inside e.g. "thorny"
        if HORNY_PATTERN.search(message.content):
            await message.reply(f"{message.author.mention} ist Horny!")

        # Check if "kurisu stimmt mir zu" is in the message content (case-insensitive)
        if in_voice and "kurisu stimmt mir zu" in content:
            await message.reply("Wie kommst du darauf, dass ich dir zustimme?!")


async def setup(bot):
    await bot.add_cog(Triggers(bot))
