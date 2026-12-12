import discord
from discord import app_commands
from discord.ext import commands

from .management import reply_ephemeral_aware

# A cog's command list is sent as embed descriptions (Discord allows 4096).
PAGE_CHARS = 4000


class Help(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @staticmethod
    async def _reply(ctx, *args, **kwargs):
        """ctx.reply, but ephemeral (visible only to the invoker) when the
        command was invoked via / rather than the text prefix."""
        return await reply_ephemeral_aware(ctx, *args, **kwargs)

    @staticmethod
    def _line(command: commands.Command) -> str:
        """One command as the help lists it. The slash form is named as it
        can be typed: a group with subcommands can't be invoked by itself via
        /, only under its fallback name, and a command without an app command
        has no slash form. The text is the description written for the slash
        UI where there is one, else the first line of the docstring."""
        text = f"`.{command.qualified_name}`"
        # Falsy without a slash form: None on a command, MISSING on a group.
        if getattr(command, "app_command", None):
            fallback = getattr(command, "fallback", None)
            if fallback:
                text += f" / `/{command.qualified_name} {fallback}`"
            elif not isinstance(command, commands.HybridGroup):
                text += f" / `/{command.qualified_name}`"
        return f"{text} — {command.description or command.short_doc or 'No description.'}"

    @staticmethod
    def _pages(lines: list[str], limit: int = PAGE_CHARS) -> list[str]:
        """The lines joined into as few texts of at most `limit` characters
        as it takes, never splitting a line (one longer than `limit` is cut)."""
        pages, current = [], ""
        for line in (line[:limit] for line in lines):
            if current and len(current) + 1 + len(line) > limit:
                pages.append(current)
                current = line
            else:
                current = f"{current}\n{line}" if current else line
        return pages + [current] if current else pages

    async def _accessible_by_cog(self, ctx) -> dict[str, list[commands.Command]]:
        by_cog: dict[str, list[commands.Command]] = {}
        for command in self.bot.walk_commands():
            if command.hidden:
                continue
            try:
                allowed = await command.can_run(ctx)
            except commands.CommandError:
                continue
            if not allowed:
                continue
            by_cog.setdefault(command.cog_name or "Other", []).append(command)
        return by_cog

    async def _cog_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        ctx = await commands.Context.from_interaction(interaction)
        by_cog = await self._accessible_by_cog(ctx)
        current_lower = current.lower()
        names = [name for name in sorted(by_cog) if current_lower in name.lower()]
        return [app_commands.Choice(name=name, value=name) for name in names[:25]]

    @commands.hybrid_command(
        name="help",
        description="List the cogs you can use here, or view one cog's commands.",
    )
    @app_commands.describe(cog="A cog to show commands for, e.g. Moderation.")
    @app_commands.autocomplete(cog=_cog_autocomplete)
    async def help_command(self, ctx, cog: str = None):
        """List the cogs you can use here, or view one cog's commands."""
        by_cog = await self._accessible_by_cog(ctx)

        if not by_cog:
            embed = discord.Embed(title="📖 Commands", description="Nothing to show.", color=discord.Color.blurple())
            await self._reply(ctx, embed=embed)
            return

        if cog is None:
            names = sorted(by_cog)
            description = "\n".join(f"- {name}" for name in names)
            description += "\n\nUse `.help <cog>` / `/help cog:<cog>` to view a cog's commands."
            embed = discord.Embed(title="📖 Commands", description=description, color=discord.Color.blurple())
            await self._reply(ctx, embed=embed)
            return

        match = next((name for name in by_cog if name.lower() == cog.lower()), None)
        if match is None:
            embed = discord.Embed(
                title="📖 Commands",
                description=(
                    f"There's no cog named `{cog}`. Pick one that actually exists: " + ", ".join(sorted(by_cog))
                ),
                color=discord.Color.red(),
            )
            await self._reply(ctx, embed=embed)
            return

        commands_ = sorted(by_cog[match], key=lambda c: c.qualified_name)
        # A cog with many commands doesn't fit one embed description.
        for page in self._pages([self._line(command) for command in commands_]):
            embed = discord.Embed(title=f"📖 {match} Commands", description=page, color=discord.Color.blurple())
            await self._reply(ctx, embed=embed)


async def setup(bot):
    await bot.add_cog(Help(bot))
