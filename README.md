# 🚂 steam.py

A modern, easy to use, and async ready package to interact with the Steam API. Heavily inspired by
[discord.py](https://github.com/Rapptz/discord.py).

![Python](https://img.shields.io/badge/python-3.11%20--%203.15-blue)
[![License](https://img.shields.io/github/license/Aluerie/steam.py)](LICENSE)
[![Tests](https://github.com/Aluerie/steam.py/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Aluerie/steam.py/actions/workflows/tests.yml)
[![Documentation Status](https://readthedocs.org/projects/steamio-fork/badge/?version=latest)](https://steamio-fork.readthedocs.io)

> [!NOTE]
> This is a fork of [Gobot1234/steam.py](https://github.com/Gobot1234/steam.py), based on its version 1.2.0. It isn't on
> PyPI: `steamio` there is the original library.

## 🍴 What this fork adds

- `steam.ext.dota2`, an extension for the Dota 2 Game Coordinator: live matches, match details, match history, profile
  cards and more. Its heroes and items are updated automatically.
- More reliable connections: fixes for logins, reconnects after Steam maintenance and requests that got stuck
- `ManifestPath.read_range` to read a part of a depot file without downloading all of it
- Support for Python 3.15

## ✨ Key Features

- Modern Pythonic API using `async`/`await` syntax
- Command extension to aid with bot creation
- Easy to use with an object-oriented design
- Fully type hinted for faster development
- Extensions for the Dota 2, Team Fortress 2 and CS:GO Game Coordinators

## 📦 Installation

**Python 3.11 or higher is required**

Install it from GitHub with [uv](https://docs.astral.sh/uv):

```sh
uv add "steamio @ git+https://github.com/Aluerie/steam.py@main"
```

## 🚀 Quick Example

```python
import steam


class MyClient(steam.Client):
    async def on_ready(self) -> None:
        print("Logged in as", self.user)

    async def on_trade(self, trade: steam.TradeOffer) -> None:
        if not trade.is_our_offer():
            await trade.user.send("Thank you for your trade")
            print(f"Received trade: #{trade.id}")
            print("Trade partner is:", trade.user)
            print("We would send:", len(trade.sending), "items")
            print("We would receive:", len(trade.receiving), "items")

            if trade.is_gift():
                print("Accepting the trade as it is a gift")
                await trade.accept()


client = MyClient()
client.run("username", "password")
```

## 🤖 Bot Example

```python
from steam.ext import commands

bot = commands.Bot(command_prefix="!")


@bot.command
async def ping(ctx: commands.Context) -> None:
    await ctx.send("Pong!")


bot.run("username", "password")
```

## 🎮 Dota 2 Example

```python
from steam.ext import dota2


class MyClient(dota2.Client):
    async def on_gc_ready(self) -> None:
        for match in await self.top_live_matches(limit=10):
            print(f"Match {match.id}: {match.average_mmr} average MMR, {match.spectators} spectators")


client = MyClient()
client.run("username", "password")
```

## 🔗 Links

- [Documentation](https://steamio-fork.readthedocs.io)
- [Examples](examples)
- [Original library](https://github.com/Gobot1234/steam.py) and its [Discord server](https://discord.gg/MQ68WUS)
