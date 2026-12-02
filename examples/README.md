# 🧪 Examples

These are a specially curated collection of programs written with steam.py. More information about any of the functions
used can be found in [the documentation](https://steamio-fork.readthedocs.io).

## ▶️ Running

Create a `.env` file in the root of the repository with the account to log in with. Git ignores this file.

```sh
STEAM_USERNAME=username
STEAM_PASSWORD=password
```

Then run any example from the root of the repository with [uv](https://docs.astral.sh/uv):

```sh
uv run --env-file .env examples/dota2/live_matches.py
```

Use a spare account if you can. The Dota 2, Team Fortress 2 and CS:GO examples start the game on it, as far as Steam is
concerned.

If you run examples right after one another, Steam sometimes ignores the new login. It's retried after about a minute,
so either wait or start the example again a few seconds later.

## 🚂 General

- For a basic bot using `ext.commands`, see [`basic_bot.py`](basic_bot.py).
- For a client that automatically replies to messages, see [`reply.py`](reply.py).
- For logging in without a Steam Guard code every time, see [`refresh_token.py`](refresh_token.py).
- For getting information about apps without an account, see [`anonymous_login.py`](anonymous_login.py).
- For a basic trade framework that prints trades to stdout and auto-accepts gifts see [`trade.py`](trade.py).
- For an automatic suspicious comment deleter see [`comment_monitor.py`](comment_monitor.py).
- For integration with a discord.py bot see [`discord_integration.py`](discord_integration.py) (You'll need to install discord.py for this, `uv sync --group examples`, and to add `DISCORD_TOKEN` to `.env`)
- For working with your wallet see [`wallet.py`](wallet.py) (You'll need to install babel for this, `uv sync --group examples`)

## ⚔️ Dota 2

- For the top live matches and the medals of their players, see [`live_matches.py`](dota2/live_matches.py).
- For the scoreboard and the replay of a finished match, see [`match_details.py`](dota2/match_details.py).
- For following the matches of your friends using rich presence, see [`friends_matches.py`](dota2/friends_matches.py).
- For net worth, levels and more during a live match, see [`realtime_stats.py`](dota2/realtime_stats.py).
- For your own MMR, behavior score and match history, see [`my_account.py`](dota2/my_account.py).
- For the number of players searching for a match in each region, see [`matchmaking_stats.py`](dota2/matchmaking_stats.py).
- For a chat bot with Dota 2 commands, see [`bot.py`](dota2/bot.py).

## 🔫 Other games

- For working with CS:GO storage units, see [`casket.py`](csgo/casket.py).
- For crafting Team Fortress 2 metal after trades, see [`autocraft.py`](tf2/autocraft.py).

###### 👋 Anyways that's all from me for now, Good luck and happy coding.
