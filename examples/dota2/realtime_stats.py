# Follows the top live match with GetRealtimeStats from the Steam Web API, which knows more than the Game Coordinator:
# net worth, items, levels, positions on the map, buildings and so on.

import asyncio
import os
from typing import Any

import steam
from steam.ext import dota2
from steam.models import api_route


class MyClient(dota2.Client):
    async def on_gc_ready(self) -> None:
        matches = await self.top_live_matches(limit=1)
        if matches:
            await self.follow(matches[0])
        else:
            print("There are no live matches right now")
        await self.close()

    async def follow(self, match: dota2.LiveMatch) -> None:
        print(f"Following match {match.id}")
        for _ in range(5):
            try:
                # the client adds its own access token, so this doesn't need a Steam Web API key
                stats = await self.http.get(
                    api_route("IDOTA2MatchStats_570/GetRealtimeStats"),
                    params={"server_steam_id": match.server_steam_id},
                )
            except steam.HTTPException as exc:
                print(f"No stats, the match has probably ended: {exc}")
                return
            self.print_stats(stats)
            await asyncio.sleep(10)

    def print_stats(self, stats: dict[str, Any]) -> None:
        minutes, seconds = divmod(abs(stats["match"]["game_time"]), 60)
        radiant, dire = stats["teams"]
        print(f"\n{minutes}:{seconds:02} Radiant {radiant['score']}-{dire['score']} Dire")

        players = [*radiant["players"], *dire["players"]]
        for player in sorted(players, key=lambda player: player["net_worth"], reverse=True)[:3]:
            hero = dota2.Hero.try_value(player["heroid"])
            kda = f"{player['kill_count']}/{player['death_count']}/{player['assists_count']}"
            print(f"- {hero.display_name}: level {player['level']}, {kda}, {player['net_worth']} net worth")


client = MyClient()
client.run(os.environ["STEAM_USERNAME"], os.environ["STEAM_PASSWORD"])
