# Prints how many players are searching for a match in each region.

import os

from steam.ext import dota2

# The Game Coordinator sends a list without names, these are the positions in it.
# They come from "matchgroup" in scripts/regions.txt of the game files.
REGIONS = {
    0: "US West",
    1: "US East",
    2: "Europe West",
    3: "Singapore",
    5: "Brazil",
    6: "Argentina",
    7: "Stockholm",
    8: "Austria and Poland",
    9: "Australia",
    10: "South Africa",
    11: "China (Shanghai)",
    13: "Dubai",
    14: "Chile",
    15: "Peru",
    16: "India",
    17: "China (Guangzhou)",
    19: "Japan",
    20: "China (Chengdu)",
    25: "China (Beijing)",
}


class MyClient(dota2.Client):
    async def on_gc_ready(self) -> None:
        stats = await self.matchmaking_stats()
        searching = {
            REGIONS.get(index, f"Unknown region {index}"): group.players_searching
            for index, group in enumerate(stats.match_groups)
            if index in REGIONS or group.players_searching
        }
        for region, players in sorted(searching.items(), key=lambda item: item[1], reverse=True):
            print(f"{region:<20} {players:>6}")

        await self.close()


client = MyClient()
client.run(os.environ["STEAM_USERNAME"], os.environ["STEAM_PASSWORD"])
