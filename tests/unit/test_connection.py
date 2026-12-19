from __future__ import annotations

import asyncio
import math
from typing import TYPE_CHECKING, Any

import pytest

import steam
from steam import FriendRelationship
from steam.ext import dota2
from steam.ext.dota2.protobufs import sdk, watch
from steam.gateway import ConnectionClosed
from steam.protobufs import ProtobufMessage, auth, client_server, client_server_2, friends, login, notifications, player
from tests.unit.fake_cm import (
    ALL_STATUS_FLAGS,
    ME,
    FakeCM,
    FakeSocket,
    connect,
    id64,
    make_friends_list,
    make_persona_state,
    make_token,
    make_user,
    settle,
    until,
)

if TYPE_CHECKING:
    from collections.abc import Callable

pytestmark = pytest.mark.asyncio

KV = friends.CMsgClientPersonaStateFriendKv


@pytest.fixture(autouse=True)
def no_reconnect_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("steam.client.MAX_RECONNECT_DELAY", 0)


def on_connection(number: int, cls: type[ProtobufMessage], action: Callable[[FakeSocket, Any], object]) -> Any:
    """Do ``action`` instead of answering messages of a type on the connection with this number."""

    def setup(cm: FakeCM) -> None:
        def on_message(socket: FakeSocket, message: ProtobufMessage) -> bool:
            if cm.sockets.index(socket) != number or not isinstance(message, cls):
                return False
            action(socket, message)
            return True

        cm.on_message = on_message

    return setup


# login and reconnects


async def test_login_does_not_need_notifications() -> None:
    def fail(socket: FakeSocket, message: ProtobufMessage) -> None:
        socket.reply(message, notifications.GetSteamNotificationsResponse(), steam.Result.ServiceUnavailable)

    async with connect(steam.Client(), setup=on_connection(0, notifications.GetSteamNotificationsRequest, fail)) as cm:
        await settle()
        assert len(cm.sockets) == 1
        assert not cm.login.done()


async def test_temporary_error_while_logging_in_is_retried() -> None:
    def fail(socket: FakeSocket, _: ProtobufMessage) -> None:
        message = make_persona_state(make_user(ME))
        message.header.eresult = steam.Result.ServiceUnavailable
        socket.push(message)

    async with connect(steam.Client(), setup=on_connection(1, friends.CMsgClientRequestFriendData, fail)) as cm:
        cm.socket.drop()
        await cm.wait_for_ready(3)
        assert not cm.login.done()


async def test_rejected_login_is_not_retried() -> None:
    def reject(socket: FakeSocket, _: ProtobufMessage) -> None:
        socket.push(login.CMsgClientLogonResponse(eresult=steam.Result.AccessDenied))

    async with connect(steam.Client(), wait=False, setup=on_connection(0, login.CMsgClientLogon, reject)) as cm:
        await asyncio.wait([cm.login], timeout=5)
        assert isinstance(cm.login.exception(), steam.InvalidCredentials)
        assert cm.socket.closed


async def test_wrong_password() -> None:
    client = steam.Client()
    cm = FakeCM(client)

    def on_message(socket: FakeSocket, message: ProtobufMessage) -> bool:
        match message:
            case auth.GetPasswordRsaPublicKeyRequest():
                response = auth.GetPasswordRsaPublicKeyResponse(
                    publickey_mod=f"{(1 << 2047) + 1:x}", publickey_exp="10001"
                )
                socket.reply(message, response)
            case auth.BeginAuthSessionViaCredentialsRequest():
                response = auth.BeginAuthSessionViaCredentialsResponse()
                socket.reply(message, response, steam.Result.InvalidPassword)
            case _:
                return False
        return True

    cm.on_message = on_message
    with pytest.raises(steam.InvalidCredentials):
        async with client:
            await client.login("username", "password")


async def test_login_timeout_closes_the_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("steam.client.LOGIN_TIMEOUT", 0.2)

    async with connect(
        steam.Client(), setup=on_connection(0, friends.CMsgClientRequestFriendData, lambda *_: None)
    ) as cm:
        assert len(cm.sockets) == 2
        assert cm.sockets[0].closed
        assert not cm.sockets[1].closed


@pytest.mark.parametrize("ignored_request", [0, 1], ids=["own user", "friends"])
async def test_ignored_user_request_is_sent_again(monkeypatch: pytest.MonkeyPatch, ignored_request: int) -> None:
    monkeypatch.setattr("steam.gateway.USER_RESEND_DELAY", 0.1)
    requests = 0

    def setup(cm: FakeCM) -> None:
        def on_message(_: FakeSocket, message: ProtobufMessage) -> bool:
            nonlocal requests
            if not isinstance(message, friends.CMsgClientRequestFriendData):
                return False
            requests += 1
            # Steam ignores requests like this after a quick relogin
            return requests == ignored_request + 1

        cm.on_message = on_message

    # connect waits up to 5s for ready, well before the 60s timeouts
    async with connect(client := steam.Client(), setup=setup) as cm:
        assert len(cm.sockets) == 1
        assert requests == 3
        assert {friend.id for friend in await client.user.friends()} == {1, 2, 3}


async def test_old_connection_cannot_close_the_new_one() -> None:
    client = steam.Client()
    async with connect(client) as cm:
        old = client.ws
        assert old is not None
        await cm.reconnect()
        with pytest.raises(ConnectionClosed):
            await old.send_proto(login.CMsgClientHeartBeat())
        await settle()
        assert client.ws is not old
        assert not cm.socket.closed
        assert client.is_ready()


async def test_requests_fail_when_the_connection_is_lost() -> None:
    client = steam.Client()
    async with connect(client) as cm:
        request = asyncio.create_task(client._state.ws.send_um_and_wait(player.GetOwnedGamesRequest(steamid=id64(1))))
        await settle()
        assert not request.done()
        await cm.reconnect()
        with pytest.raises(ConnectionClosed):
            await asyncio.wait_for(request, 1)


async def test_logged_off() -> None:
    async with connect(steam.Client()) as cm:
        cm.socket.push(login.CMsgClientLoggedOff(eresult=steam.Result.ServiceUnavailable))
        await cm.wait_for_ready(2)
        assert cm.sockets[0].closed


async def test_logged_off_while_logging_in() -> None:
    def log_off(socket: FakeSocket, _: ProtobufMessage) -> None:
        socket.push(login.CMsgClientLoggedOff(eresult=steam.Result.ServiceUnavailable))

    async with connect(steam.Client(), setup=on_connection(1, friends.CMsgClientRequestFriendData, log_off)) as cm:
        cm.socket.drop()
        await cm.wait_for_ready(3)
        assert cm.sockets[1].closed
        assert not cm.login.done()


async def test_latency_and_refresh_token_while_disconnected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("steam.client.MAX_RECONNECT_DELAY", 5)
    client = steam.Client()
    async with connect(client) as cm:
        cm.socket.drop()
        await until(lambda: not client.is_ready())
        assert math.isnan(client.latency)
        assert client.refresh_token is not None


@pytest.mark.parametrize("intents", [steam.Intents.Users, steam.Intents.ChatGroups, steam.Intents.Safe])
async def test_ready_waits_for_what_the_intents_get(intents: steam.Intents) -> None:
    client = steam.Client(intents=intents)
    async with connect(client):  # would time out if it waited for something that isn't handled
        assert len(await client.user.friends()) == (3 if intents & steam.Intents.Users > 0 else 0)


async def test_steam_time() -> None:
    client = steam.Client()
    async with connect(client) as cm:
        cm.socket.push(login.CMsgClientServerTimestampResponse(client_request_timestamp=1, server_timestamp_ms=60_001))
        await settle()
        assert client._state.ws.server_offset.total_seconds() == 60


async def test_expired_access_token_is_replaced() -> None:
    client = steam.Client()
    async with connect(client) as cm:
        new_token = make_token()

        def on_message(socket: FakeSocket, message: ProtobufMessage) -> bool:
            if isinstance(message, auth.GenerateAccessTokenForAppRequest):
                socket.reply(message, auth.GenerateAccessTokenForAppResponse(access_token=new_token))
                return True
            return False

        cm.on_message = on_message
        ws = client._state.ws
        ws._access_token = make_token(expires_in=60)
        assert await ws.access_token() == new_token
        assert await ws.access_token() == new_token
        assert len(cm.socket.sent_of(auth.GenerateAccessTokenForAppRequest)) == 1


# friends


@pytest.mark.parametrize("cls", [steam.Client, dota2.Client])
async def test_friends_after_reconnect(cls: type[steam.Client]) -> None:
    client = cls()
    async with connect(client) as cm:
        user = client.user
        assert {friend.id for friend in await user.friends()} == {1, 2, 3}
        await cm.reconnect()
        assert client.user is user is client._state.user
        assert {friend.id for friend in await user.friends()} == {1, 2, 3}


@pytest.mark.parametrize("cls", [steam.Client, dota2.Client])
async def test_own_updates(cls: type[steam.Client]) -> None:
    client = cls()
    async with connect(client) as cm:
        cm.socket.push(make_persona_state(make_user(ME, player_name="new name")))
        await settle()
        assert client.user.name == "new name"


async def test_friends_steam_does_not_send_after_reconnect(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("steam.gateway.READY_TIMEOUT", "steam.state.READY_TIMEOUT", "steam.gateway.USER_FETCH_TIMEOUT"):
        monkeypatch.setattr(name, 0.3)
    monkeypatch.setattr("steam.gateway.USER_RESEND_DELAY", 0.1)
    client = steam.Client()
    ignoring = False

    def setup(cm: FakeCM) -> None:
        def on_message(_: FakeSocket, message: ProtobufMessage) -> bool:
            # like after the 2026-12-15 maintenance: the own user came, the friends didn't
            return (
                ignoring
                and isinstance(message, friends.CMsgClientRequestFriendData)
                and id64(ME) not in message.friends
            )

        cm.on_message = on_message

    async def no_web_api_key(*_: Any) -> Any:
        raise RuntimeError("You must have a premium Steam account or validated email address to use this method")
        yield

    async with connect(client, setup=setup) as cm:
        client.http.get_users = no_web_api_key  # type: ignore
        ignoring = True
        cm.relationships[4] = FriendRelationship.Friend  # added while disconnected
        del cm.relationships[3]  # removed while disconnected
        await cm.reconnect()
        await until(lambda: client._state.handled_friends.is_set())
        assert {friend.id for friend in await client.user.friends()} == {1, 2}

        ignoring = False
        await until(lambda: not client._state._unloaded_friends)
        assert {friend.id for friend in await client.user.friends()} == {1, 2, 4}


async def test_fetch_users_split_response() -> None:
    client = steam.Client()
    async with connect(client) as cm:

        def on_message(socket: FakeSocket, message: ProtobufMessage) -> bool:
            if not isinstance(message, friends.CMsgClientRequestFriendData):
                return False
            users = [make_user(steam.ID(id).id) for id in message.friends]
            socket.push(make_persona_state(*users[2:]), make_persona_state(*reversed(users[:2])))
            return True

        cm.on_message = on_message
        ids = [id64(id) for id in (11, 12, 13)]
        assert [user.id for user in await client.fetch_users(*ids)] == [11, 12, 13]
        ids = [id64(id) for id in (21, 22, 23, 21)]
        assert [user.id for user in await client._state._maybe_users(ids)] == [21, 22, 23, 21]


async def test_invite_accepted_while_disconnected() -> None:
    client = steam.Client()

    def setup(cm: FakeCM) -> None:
        cm.relationships[9] = FriendRelationship.RequestInitiator

    async with connect(client, setup=setup) as cm:
        assert cm.count("invite") == 1
        cm.relationships[9] = FriendRelationship.Friend
        await cm.reconnect()
        assert cm.count("friend_add") == 1
        assert {friend.id for friend in await client.user.friends()} == {1, 2, 3, 9}


async def test_get_friend_request() -> None:
    client = steam.Client()

    def setup(cm: FakeCM) -> None:
        cm.relationships[8] = FriendRelationship.RequestRecipient
        cm.relationships[9] = FriendRelationship.RequestInitiator

    async with connect(client, setup=setup):
        invite = client.user.get_friend_request(id64(8))
        assert invite is not None
        assert invite.author.id == 8
        assert client.user.get_friend_request(id64(9)) is None  # sent by the client user, not received
        assert client.user.get_friend_request(id64(1)) is None  # a friend already


async def test_friend_add_and_remove() -> None:
    client = steam.Client()
    async with connect(client) as cm:
        cm.socket.push(make_friends_list({9: FriendRelationship.Friend}, incremental=True))
        await settle()
        assert cm.count("friend_add") == 1

        # an unknown user doesn't stop the rest from being handled
        removed = {404: FriendRelationship.NONE, 1: FriendRelationship.NONE, 9: FriendRelationship.NONE}
        cm.socket.push(make_friends_list(removed, incremental=True))
        await settle()
        assert cm.count("friend_remove") == 2
        assert {friend.id for friend in await client.user.friends()} == {2, 3}


# presence


async def test_rich_presence() -> None:
    client = steam.Client()
    async with connect(client) as cm:
        user = client.get_user(1)
        assert user is not None
        status = [KV("status", "playing")]
        in_game = make_user(1, game_played_app_id=570, gameid=570, rich_presence=status)

        cm.socket.push(make_persona_state(in_game))
        await settle()
        assert user.app == steam.DOTA2
        assert user.rich_presence == {"status": "playing"}

        # only a part of the user
        friend = friends.CMsgClientPersonaStateFriend(friendid=id64(1), rich_presence=[KV("status", "menu")])
        cm.socket.push(make_persona_state(friend, flags=4096))
        await settle()
        assert user.rich_presence == {"status": "menu"}
        assert user.name == "user 1"
        assert user.state == steam.PersonaState.Online
        assert user.app == steam.DOTA2

        cm.socket.push(make_persona_state(friends.CMsgClientPersonaStateFriend(id64(1), player_name="new"), flags=2))
        await settle()
        assert user.name == "new"
        assert user.rich_presence == {"status": "menu"}

        # still in the game, but it has cleared its rich presence
        cm.socket.push(make_persona_state(make_user(1, game_played_app_id=570, gameid=570)))
        await settle()
        assert user.app == steam.DOTA2
        assert user.rich_presence is None


@pytest.mark.parametrize("flags", [0, 1, 1 | 2 | 16 | 256, ALL_STATUS_FLAGS])
async def test_quitting_the_game_clears_rich_presence(flags: int) -> None:
    client = steam.Client()
    async with connect(client) as cm:
        user = client.get_user(1)
        assert user is not None
        status = [KV("status", "playing")]
        cm.socket.push(make_persona_state(make_user(1, game_played_app_id=570, gameid=570, rich_presence=status)))
        await settle()
        cm.socket.push(make_persona_state(make_user(1), flags=flags))
        await settle()
        assert user.app is None
        assert user.rich_presence is None


def games_played(socket: FakeSocket) -> list[list[int]]:
    return [
        [game.game_id for game in message.games_played]
        for message in socket.sent_of(client_server.CMsgClientGamesPlayed)
    ]


async def test_change_presence_apps() -> None:
    client = dota2.Client()
    async with connect(client) as cm:
        assert games_played(cm.socket) == [[570]]
        await client.change_presence(state=steam.PersonaState.Away)
        assert games_played(cm.socket) == [[570]]
        await client.change_presence(app=steam.TF2)
        assert games_played(cm.socket)[1:] == [[570, 440]]
        await cm.reconnect()
        assert games_played(cm.socket) == [[570, 440]]
        await client.change_presence(apps=[])
        await cm.reconnect()
        assert games_played(cm.socket) == [[]]


async def test_ui_mode_is_sent_at_login() -> None:
    async with connect(steam.Client(ui_mode=steam.UIMode.BigPicture)) as cm:
        (message,) = cm.socket.sent_of(client_server_2.CMsgClientUiMode)
        assert message.uimode == steam.UIMode.BigPicture


# the Dota 2 Game Coordinator


async def test_gc_hello_is_sent_after_launching_the_game(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dota2.Client, "_GC_FIRST_RETRY", 0.02)
    client = dota2.Client()
    async with connect(client) as cm:
        for _ in range(2):
            await until(lambda: len(cm.socket.sent_of(client_server_2.CMsgGcClientToGC)) >= 2)  # retried
            wanted = (client_server.CMsgClientGamesPlayed, client_server_2.CMsgGcClientToGC)
            assert isinstance(cm.socket.sent_of(wanted)[0], client_server.CMsgClientGamesPlayed)  # type: ignore
            cm.socket.push_gc(sdk.ClientWelcome())
            await until(client.is_gc_ready)
            await cm.reconnect()
            assert not client.is_gc_ready()


@pytest.mark.parametrize(
    "status", [status for status in sdk.GCConnectionStatus if status != sdk.GCConnectionStatus.HaveSession]
)
async def test_gc_disconnect(status: sdk.GCConnectionStatus) -> None:
    client = dota2.Client()
    async with connect(client) as cm:
        cm.socket.push_gc(sdk.ClientWelcome())
        cm.socket.push_gc(sdk.ConnectionStatus(status=sdk.GCConnectionStatus.HaveSession))
        await settle()
        assert client.is_gc_ready()
        for _ in range(3):
            cm.socket.push_gc(sdk.ConnectionStatus(status=status))
        await settle()
        assert not client.is_gc_ready()
        assert cm.count("gc_disconnect") == 1

        cm.socket.push_gc(sdk.ClientWelcome())
        await settle()
        assert client.is_gc_ready()
        assert cm.count("gc_ready") == 2


async def test_late_live_match_response(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("steam.ext.dota2.state.TIMEOUT_DEFAULT", 0.1)

    def response(*lobby_ids: int) -> watch.GCToClientFindTopSourceTVGamesResponse:
        games = [watch.SourceTVGameSmall(lobby_id=id) for id in lobby_ids]
        return watch.GCToClientFindTopSourceTVGamesResponse(specific_games=True, game_list=games)

    client = dota2.Client()
    async with connect(client) as cm:
        with pytest.raises(TimeoutError):
            await client.live_match(111)

        lookup = asyncio.create_task(client.live_match(222))
        await settle()
        cm.socket.push_gc(response(111))
        cm.socket.push_gc(response(222))
        assert (await lookup).lobby_id == 222

        lookup = asyncio.create_task(client.live_match(333))
        await settle()
        cm.socket.push_gc(response())
        with pytest.raises(dota2.MatchNotFound):
            await lookup
