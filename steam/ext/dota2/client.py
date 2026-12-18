"""Licensed under The MIT License (MIT) - Copyright (c) 2020-present James H-B. See LICENSE"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from ..._const import DOCS_BUILDING
from ..._gc import Client as Client_
from ...app import DOTA2
from ...ext import commands
from ...utils import (
    MISSING,
    cached_property,
)
from .errors import MatchNotFound
from .models import ClientUser, LiveMatch, PartialMatch, PartialUser
from .state import GCState  # noqa: TC001

if TYPE_CHECKING:
    from ...types.id import Intable
    from .enums import Hero
    from .models import User
    from .protobufs import client_messages, watch

__all__ = (
    "Client",
    "Bot",
)

MAX_LOBBY_IDS_PER_REQUEST: Final = 20  # found by testing: the GC ignores any lobby ids past the first 20


class Client(Client_):
    """Represents a client connection that connects to Steam. This class is used to interact with the Steam API, CMs
    and the Dota 2 Game Coordinator.

    :class:`Client` is a subclass of :class:`steam.Client`, so whatever you can do with :class:`steam.Client` you can
    do with :class:`Client`.
    """

    _APP: Final = DOTA2
    _ClientUserCls = ClientUser
    _state: GCState

    if TYPE_CHECKING:

        @cached_property
        def user(self) -> ClientUser: ...

    # TODO: maybe this should exist as a part of the whole lib (?)
    def create_partial_user(self, id: Intable) -> PartialUser:
        """Create partial user.

        Convenience method, allows using user related requests to GC like `user.dota2_profile`
        for any user.

        Parameters
        ----------
        id
            Steam ID for the user in any of supported forms.
        """
        return self._state.get_partial_user(id)

    def create_partial_match(self, id: int) -> PartialMatch:
        """Create partial match.

        Convenience method, allows using match related requests to GC like `match.details`
        for any match.

        Parameters
        ----------
        id
            Match ID.
        """
        return PartialMatch(self._state, id)

    async def top_live_matches(self, *, hero: Hero = MISSING, limit: int = 100) -> list[LiveMatch]:
        """Fetch top live matches.

        This is similar to the game list in the "Watch" tab of Dota 2 game client.
        These matches usually are:

        * featured tournament matches
        * highest average MMR matches

        Parameters
        ----------
        hero
            Filter matches by Hero. In this case Game Coordinator still only uses current top100 live matches,
            i.e. requesting "filter by Muerta" results only in subset of those matches in which
            Muerta is currently being played. It does not look into lower MMR match than top100 to extend the return
            list to number of games from `limit` argument. This behavior is consistent with how Watch Tab works.
        limit
            Maximum amount of matches to fetch. This works rather as a boundary limit than "number of matches" to
            fetch, i.e. Dota 2 will sometimes give 90 matches when `limit` is 100.
            Or even "successfully" return 0 matches.

        Returns
        -------
        List of currently live top matches.

        Raises
        ------
        ValueError
            `limit` value should be between 1 and 100 inclusively.
        asyncio.TimeoutError
            Request time-outed. The reason is usually Dota 2 Game Coordinator lagging or being down.
        """
        if limit < 1 or limit > 100:
            raise ValueError("limit value should be between 1 and 100 inclusively.")

        protos = await self._state.fetch_top_source_tv_games(
            start_game=(limit - 1) // 10 * 10,  # mini-math: limit 100 -> start_game 90, 91 -> 90, 90 -> 80
            hero_id=hero.value if hero else 0,
        )
        live_matches = [LiveMatch(self._state, match) for proto in protos for match in proto.game_list]
        # still need to slice the list, i.e. limit = 85, but live_matches above will have 90 matches
        return live_matches[:limit]

    async def tournament_live_matches(self, league_id: int) -> list[LiveMatch]:
        """Fetch currently live tournament matches

        Parameters
        ----------
        league_id
            Tournament league_id

        Returns
        -------
        List of currently live tournament matches.

        Raises
        ------
        asyncio.TimeoutError
            Request time-outed. The reason is usually Dota 2 Game Coordinator lagging or being down.
        """

        protos = await self._state.fetch_top_source_tv_games(league_id=league_id)
        # TODO: ^ this will only fetch 10 games because of implementation...
        # but there is no good way to know if there gonna be more than 10 games
        # but does any tournament play more than 10 games at once? :x
        return [LiveMatch(self._state, match) for proto in protos for match in proto.game_list]

    async def live_match(self, lobby_id: int) -> LiveMatch:
        """Fetch a currently live match by its lobby id.

        Parameters
        ----------
        lobby_id
            Lobby ID of the match.

        Returns
        -------
        The live match.

        Raises
        ------
        MatchNotFound
            The match wasn't found, e.g. it ended or it's private.
        asyncio.TimeoutError
            Request time-outed. The reason is usually Dota 2 Game Coordinator lagging or being down.
        """
        protos = await self._state.fetch_top_source_tv_games(lobby_ids=[lobby_id])
        match = next((match for proto in protos for match in proto.game_list), None)
        if match is None:
            raise MatchNotFound(protos, lobby_id=lobby_id)
        return LiveMatch(self._state, match)

    async def live_matches(self, lobby_ids: list[int]) -> list[LiveMatch]:
        """Fetch currently live matches by their lobby ids, in as few requests as possible.

        Parameters
        ----------
        lobby_ids
            Lobby IDs of the matches.

        Returns
        -------
        The live matches. Matches that aren't found (e.g. they ended) are left out.

        Raises
        ------
        asyncio.TimeoutError
            Request time-outed. The reason is usually Dota 2 Game Coordinator lagging or being down.
        """
        live_matches: list[LiveMatch] = []
        # the GC silently answers with only the first 20 games of a longer lobby_ids list
        # and an empty list would make it answer with the top live matches instead
        for start in range(0, len(lobby_ids), MAX_LOBBY_IDS_PER_REQUEST):
            chunk = lobby_ids[start : start + MAX_LOBBY_IDS_PER_REQUEST]
            protos = await self._state.fetch_top_source_tv_games(lobby_ids=chunk)
            live_matches += (LiveMatch(self._state, match) for proto in protos for match in proto.game_list)
        return live_matches

    async def spectate_friend_game(self, id: Intable, *, live: bool = False) -> watch.SpectateFriendGameResponse:
        """Ask the Game Coordinator for the game server of a friend's live match, as the client does to spectate it.

        The response's ``server_steamid`` is what ``IDOTA2MatchStats_570/GetRealtimeStats`` takes.
        The Game Coordinator refuses users that aren't the bot's friends.

        Parameters
        ----------
        id
            Steam ID of the friend in any of supported forms.
        live
            Whether to ask for the game without the spectator delay.
            The Game Coordinator answers ``ErrorNoPlus`` to that unless the bot has Dota Plus.

        Returns
        -------
        The raw protobuf message: check ``watch_live_result`` before using ``server_steamid``.

        Raises
        ------
        asyncio.TimeoutError
            Request time-outed. The reason is usually Dota 2 Game Coordinator lagging or being down.
        """
        return await self._state.fetch_spectate_friend_game(self.create_partial_user(id).id64, live=live)

    async def matchmaking_stats(self) -> client_messages.MatchmakingStatsResponse:
        """Fetch matchmaking stats: how many players are searching for a match in each region.

        Returns
        -------
        The raw protobuf message, the regions aren't mapped to names yet.

        Raises
        ------
        asyncio.TimeoutError
            Request time-outed. The reason is usually Dota 2 Game Coordinator lagging or being down.
        """
        return await self._state.fetch_matchmaking_stats()  # TODO: model it once the region order is known

    if TYPE_CHECKING or DOCS_BUILDING:

        def get_user(self, id: Intable) -> User | None: ...

        async def fetch_user(self, id: Intable) -> User:
            raise NotImplementedError


class Bot(commands.Bot, Client):
    """Represents a Steam bot.

    :class:`Bot` is a subclass of :class:`~steam.ext.commands.Bot`, so whatever you can do with
    :class:`~steam.ext.commands.Bot` you can do with :class:`Bot`.
    """
