# Prints the matches from the "Watch" tab of Dota 2 and the medals of everyone in the first one.

import asyncio
import datetime
import os

from steam.ext import dota2


class MyClient(dota2.Client):
    async def on_gc_ready(self) -> None:
        # pass hero=dota2.Hero.Muerta to only get the matches with that hero
        matches = await self.top_live_matches(limit=10)

        for match in matches:
            if match.tournament:
                radiant, dire = match.tournament.teams
                title = f"{radiant.name or 'Radiant'} vs {dire.name or 'Dire'}"
            else:
                title = f"{match.average_mmr} average MMR"
            game_time = max(match.game_time, datetime.timedelta())  # negative before the game starts
            print(f"{match.id}: {title}, {match.radiant_score}-{match.dire_score} at {game_time}")

        if matches:
            await self.print_players(matches[0])
        await self.close()

    async def print_players(self, match: dota2.LiveMatch) -> None:
        print(f"\nPlayers in {match.id}:")
        cards = await asyncio.gather(*(player.dota2_profile_card() for player in match.players))
        for player, card in zip(match.players, cards, strict=True):
            rank = card.rank_tier.display_name
            if card.leaderboard_rank:
                rank += f" #{card.leaderboard_rank}"
            print(f"- {player.hero.display_name}: {rank}")


client = MyClient()
client.run(os.environ["STEAM_USERNAME"], os.environ["STEAM_PASSWORD"])
