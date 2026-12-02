# A chat bot with Dota 2 commands. Message it on Steam from another account, e.g. "!live Anti-Mage".

import datetime
import os

import steam
from steam.ext import commands, dota2


class HeroConverter(commands.Converter[dota2.Hero]):  # used for every command parameter annotated with dota2.Hero
    async def convert(self, ctx: commands.Context, argument: str) -> dota2.Hero:
        for hero, name in dota2.Hero.DISPLAY_NAMES.items():
            if hero and name.casefold() == argument.casefold():
                return hero
        raise commands.BadArgument(f"There is no hero called {argument!r}")


bot = dota2.Bot(command_prefix="!")


@bot.event
async def on_gc_ready() -> None:
    print("Ready for commands")


@bot.command
async def rank(ctx: commands.Context, user: steam.User = commands.DefaultAuthor):  # type: ignore
    """Show the medal of a user, yours by default."""
    card = await bot.create_partial_user(user.id64).dota2_profile_card()
    await ctx.send(f"{user.name} is {card.rank_tier.display_name} with {card.lifetime_games} games played")


@bot.command
async def live(ctx: commands.Context, *, hero: dota2.Hero):
    """Find the top live matches with a hero."""
    matches = await bot.top_live_matches(hero=hero)
    if not matches:
        return await ctx.send(f"Nobody plays {hero.display_name} in the top matches right now")
    lines = []
    for match in matches[:5]:
        game_time = max(match.game_time, datetime.timedelta())  # negative before the game starts
        lines.append(f"{match.id}: {match.average_mmr} average MMR, {game_time}")
    await ctx.send("\n".join(lines))


@bot.command
async def match(ctx: commands.Context, match_id: int):
    """Show the result of a finished match."""
    try:
        match = await bot.create_partial_match(match_id).minimal()
    except dota2.MatchNotFound:
        return await ctx.send("This match doesn't exist or is still being played")
    await ctx.send(f"{match.outcome.name}, {match.radiant_score}-{match.dire_score} in {match.duration}")


@bot.event
async def on_command_error(ctx: commands.Context, error: Exception) -> None:
    if isinstance(error, commands.CommandError):  # wrong arguments, unknown commands and so on
        await ctx.send(str(error))
    elif isinstance(error, TimeoutError):
        await ctx.send("Dota 2 didn't answer in time, try again later")
    else:
        raise error


bot.run(os.environ["STEAM_USERNAME"], os.environ["STEAM_PASSWORD"])
