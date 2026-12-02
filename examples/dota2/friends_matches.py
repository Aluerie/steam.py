# Follows the Dota 2 matches of the account's friends using their rich presence.
#
# The useful rich presence keys are:
# - status: what they're doing, e.g. #DOTA_RP_IDLE, #DOTA_RP_FINDING_MATCH, #DOTA_RP_HERO_SELECTION,
#   #DOTA_RP_STRATEGY_TIME, #DOTA_RP_PLAYING_AS or #DOTA_RP_SPECTATING
# - WatchableGameID: the lobby id of their match, from the hero selection onwards
# - param0, param1, param2: for #DOTA_RP_PLAYING_AS the lobby type or game mode, hero level and hero
# - watching_server: the id of the game server, steam.ID.from_id3() converts it to LiveMatch.server_steam_id

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from steam.ext import dota2

if TYPE_CHECKING:
    import steam


class MyClient(dota2.Client):
    def __init__(self) -> None:
        super().__init__()
        self.last_seen: dict[int, tuple[str | None, int]] = {}  # to not repeat ourselves on every hero level

    async def on_ready(self) -> None:
        friends = await self.user.friends()
        print(f"Following {len(friends)} friends")
        for friend in friends:  # some might be in a match already
            await self.check_user(friend)

    async def on_user_update(self, before: steam.User, after: steam.User) -> None:
        await self.check_user(after)

    async def check_user(self, user: steam.User | steam.Friend) -> None:
        presence = user.rich_presence or {}
        status = presence.get("status")
        lobby_id = int(presence.get("WatchableGameID", 0))
        if self.last_seen.get(user.id, (None, 0)) == (status, lobby_id):
            return
        self.last_seen[user.id] = status, lobby_id

        if status != "#DOTA_RP_PLAYING_AS" or not lobby_id:
            print(f"{user.name}: {status or 'not in Dota 2'}")
            return

        hero = dota2.Hero.create_from_npc_dota_hero_name(presence["param2"].removeprefix("#"))
        print(f"{user.name}: playing {hero.display_name}")

        await self.wait_until_gc_ready()
        try:
            match = await self.live_match(lobby_id)
        except dota2.MatchNotFound:
            print("- the match can't be watched")
        else:
            print(f"- match {match.id}, {match.average_mmr} average MMR")
            print(f"- heroes: {', '.join(hero.display_name for hero in match.heroes)}")


client = MyClient()
client.run(os.environ["STEAM_USERNAME"], os.environ["STEAM_PASSWORD"])
