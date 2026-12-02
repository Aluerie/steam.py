# Prints the scoreboard and the replay link of a finished match.
# Pass the match id as an argument, you can find one in the game or on sites like OpenDota.

import os
import sys

from steam.ext import dota2


class MyClient(dota2.Client):
    def __init__(self, match_id: int) -> None:
        super().__init__()
        self.match_id = match_id

    async def on_gc_ready(self) -> None:
        try:
            # .minimal() is a lighter alternative with only the basic information
            match = await self.create_partial_match(self.match_id).details()
        except dota2.MatchNotFound:
            print(f"Match {self.match_id} doesn't exist or is still being played")
        else:
            self.print_match(match)
        await self.close()

    def print_match(self, match: dota2.DetailedMatch) -> None:
        print(f"{match.game_mode.display_name}, {match.start_time:%d %B %Y}, lasted {match.duration}")
        print(f"{match.match_outcome.name}, {match.radiant_team_score}-{match.dire_team_score}\n")

        for player in match.players:  # these are still raw protobuf messages
            hero = dota2.Hero.try_value(player.hero_id)
            kda = f"{player.kills}/{player.deaths}/{player.assists}"
            print(f"{hero.display_name:<20} {kda:<9} {player.net_worth:>6} net worth  {player.player_name}")

        print(f"\nReplay: {match.replay_url}")  # Valve deletes replays after a while


if len(sys.argv) != 2:
    sys.exit("Usage: match_details.py MATCH_ID")

client = MyClient(int(sys.argv[1]))
client.run(os.environ["STEAM_USERNAME"], os.environ["STEAM_PASSWORD"])
