from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

import steam
from steam.ext import commands

bot = commands.Bot(command_prefix="!")

# TODO test kwargs


def make_command(name: str, *aliases: str) -> commands.Command:
    async def callback(ctx: commands.Context) -> None: ...

    return commands.Command(callback, name=name, aliases=aliases)


@pytest.mark.parametrize("case_insensitive", [False, True])
def test_remove_command(case_insensitive: bool) -> None:
    bot = commands.Bot(command_prefix="!", case_insensitive=case_insensitive)
    before = set(bot.__commands__)
    assert bot.remove_command("unknown") is None

    command = make_command("first", "a", "b")
    for name in ("first", "a"):
        bot.add_command(command)
        assert bot.remove_command(name) is command
        assert set(bot.__commands__) == before


def test_add_command_alias_clash_keeps_other_command() -> None:
    bot = commands.Bot(command_prefix="!")
    first = make_command("first", "a")
    bot.add_command(first)
    before = dict(bot.__commands__)

    with pytest.raises(ValueError):
        bot.add_command(make_command("second", "x", "a", "y"))
    assert bot.__commands__ == before


@pytest.mark.asyncio
async def test_trade_history_nothing_in_range() -> None:
    client = steam.Client()
    trade = {"tradeid": "1", "steamid_other": "76561198248053954", "time_init": 1_600_000_000, "status": 3}
    client.http.get_trade_history = AsyncMock(return_value={"total_trades": 1, "trades": [trade]})

    after = datetime(2024, 1, 1, tzinfo=UTC)
    assert [trade async for trade in client.trade_history(after=after)] == []
