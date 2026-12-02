# Prints the MMR, the behavior score and the recent matches of the account you log in with.

import os

from steam.ext import dota2


class MyClient(dota2.Client):
    async def on_gc_ready(self) -> None:
        await self.wait_until_ready()  # self.user isn't complete before that

        rating = await self.user.glicko_rating()
        behavior = await self.user.behavior_summary()
        print(f"MMR: {rating.mmr}")
        print(f"Behavior score: {behavior.behavior_score}")
        print(f"Communication score: {behavior.communication_score}")

        # this also works for friends: self.create_partial_user(friend_id).match_history()
        history = await self.user.match_history(matches_requested=10)
        print(f"\nLast {len(history)} matches:")
        for match in history:
            result = "won" if match.win else "lost"
            print(f"- {match.id}: {result} as {match.hero.display_name} in {match.duration}")

        await self.close()


client = MyClient()
client.run(os.environ["STEAM_USERNAME"], os.environ["STEAM_PASSWORD"])
