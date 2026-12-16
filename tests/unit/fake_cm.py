"""A fake Steam CM, so logging in, reconnecting and everything after it can be tested without a network."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import aiohttp

import steam
from steam._const import CLEAR_PROTO_BIT, READ_U32, SET_PROTO_BIT
from steam.protobufs import (
    GCProtobufMessage,
    ProtobufMessage,
    chat,
    client_server,
    client_server_2,
    friends,
    login,
    notifications,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable

    from steam.types.id import ID64

ALL_STATUS_FLAGS = 0b1111111011111


def id64(id: int) -> ID64:
    return steam.ID(id, type=steam.Type.Individual).id64


ME = 1000


def make_token(expires_in: float = 24 * 60 * 60) -> str:
    payload = json.dumps({"sub": str(id64(ME)), "exp": int(time.time() + expires_in)})
    return f"header.{base64.urlsafe_b64encode(payload.encode()).decode().rstrip('=')}.signature"


def make_user(id: int, **kwargs: Any) -> friends.CMsgClientPersonaStateFriend:
    kwargs = {"player_name": f"user {id}", "avatar_hash": b"\x01" * 20, "persona_state": 1} | kwargs
    return friends.CMsgClientPersonaStateFriend(friendid=id64(id), **kwargs)


def make_persona_state(
    *users: friends.CMsgClientPersonaStateFriend, flags: int = ALL_STATUS_FLAGS
) -> friends.CMsgClientPersonaState:
    return friends.CMsgClientPersonaState(status_flags=flags, friends=list(users))


def make_friends_list(
    relationships: dict[int, steam.FriendRelationship], *, incremental: bool = False
) -> friends.CMsgClientFriendsList:
    return friends.CMsgClientFriendsList(
        bincremental=incremental,
        friends=[friends.CMsgClientFriendsListFriend(id64(id), value) for id, value in relationships.items()],
    )


class FakeSocket:
    """The part of :class:`aiohttp.ClientWebSocketResponse` the gateway uses, with a CM on the other end."""

    def __init__(self, cm: FakeCM) -> None:
        self.cm = cm
        self.closed = False
        self.broken = False
        self.sent: list[ProtobufMessage] = []
        self._queue: asyncio.Queue[SimpleNamespace] = asyncio.Queue()

    def push(self, *messages: ProtobufMessage) -> None:
        """Send messages to the client."""
        for message in messages:
            self._queue.put_nowait(SimpleNamespace(type=aiohttp.WSMsgType.BINARY, data=bytes(message)))

    def push_gc(self, message: GCProtobufMessage) -> None:
        self.push(
            client_server_2.CMsgGcClientFromGC(
                appid=message.APP_ID, msgtype=SET_PROTO_BIT(message.MSG), payload=bytes(message)
            )
        )

    def reply(
        self, request: ProtobufMessage, response: ProtobufMessage, result: steam.Result = steam.Result.OK
    ) -> None:
        response.header.job_id_target = request.header.job_id_source
        response.header.eresult = result
        self.push(response)

    def drop(self) -> None:
        """Close the connection from Steam's side."""
        self._queue.put_nowait(SimpleNamespace(type=aiohttp.WSMsgType.CLOSED, data=None))

    async def receive(self) -> SimpleNamespace:
        return await self._queue.get()

    async def close(self, **_: Any) -> None:
        self.closed = True
        self.drop()

    async def send_bytes(self, data: bytes) -> None:
        if self.closed or self.broken:
            raise ConnectionResetError("Cannot write to closing transport")
        message = ProtobufMessage().parse(data[4:], CLEAR_PROTO_BIT(READ_U32(data)))
        self.sent.append(message)
        if not self.cm.on_message(self, message):
            self.cm.respond(self, message)

    def sent_of(self, cls: type[Any]) -> list[Any]:
        return [message for message in self.sent if isinstance(message, cls)]


class FakeCM:
    """Answers everything a login needs. Set :attr:`on_message` to answer something else by returning ``True``."""

    def __init__(self, client: steam.Client) -> None:
        self.client = client
        self.sockets: list[FakeSocket] = []
        self.events: list[tuple[str, tuple[Any, ...]]] = []
        self.relationships: dict[int, steam.FriendRelationship] = dict.fromkeys(
            (1, 2, 3), steam.FriendRelationship.Friend
        )
        self.heartbeat = 9
        self.on_message: Callable[[FakeSocket, ProtobufMessage], bool | None] = lambda *_: False
        self.login: asyncio.Task[None]

        dispatch = client.dispatch

        def record(event: str, /, *args: Any, **kwargs: Any) -> None:
            self.events.append((event, args))
            dispatch(event, *args, **kwargs)

        client.dispatch = client._state.dispatch = record  # type: ignore
        client.http.get_cm_list = self._get_cm_list  # type: ignore
        client.http.connect_to_cm = self._connect  # type: ignore

    async def _get_cm_list(self, _: int) -> dict[str, Any]:
        return {"success": True, "serverlist": [{"endpoint": f"cm{i}", "wtd_load": i} for i in range(50)]}

    async def _connect(self, _: str) -> FakeSocket:
        self.sockets.append(FakeSocket(self))
        return self.sockets[-1]

    @property
    def socket(self) -> FakeSocket:
        """The latest connection."""
        return self.sockets[-1]

    def count(self, event: str) -> int:
        return sum(name == event for name, _ in self.events)

    def respond(self, socket: FakeSocket, message: ProtobufMessage) -> None:
        match message:
            case login.CMsgClientLogon():
                response = login.CMsgClientLogonResponse(eresult=1, heartbeat_seconds=self.heartbeat)
                response.header.steam_id = id64(ME)
                response.header.session_id = 1
                socket.push(response)
            case friends.CMsgClientRequestFriendData():
                socket.push(make_persona_state(*(make_user(steam.ID(id).id) for id in message.friends)))
            case notifications.GetSteamNotificationsRequest():
                socket.reply(message, notifications.GetSteamNotificationsResponse())
            case chat.GetMyChatRoomGroupsRequest():
                socket.reply(message, chat.GetMyChatRoomGroupsResponse())
            case friends.CMsgClientGetEmoticonList():
                socket.push(
                    friends.CMsgClientEmoticonList(),
                    client_server.CMsgClientLicenseList(),
                    client_server.CMsgClientWalletInfoUpdate(),
                    make_friends_list(self.relationships),
                )

    async def wait_for_ready(self, connections: int = 1) -> None:
        await until(lambda: len(self.sockets) >= connections and self.client.is_ready())

    async def reconnect(self) -> None:
        """Drop the connection and wait for the client to be back."""
        connections = len(self.sockets)
        self.socket.drop()
        await self.wait_for_ready(connections + 1)


async def until(condition: Callable[[], object], timeout: float = 5) -> None:
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.01)


async def settle() -> None:
    """Let the client handle what was pushed."""
    for _ in range(20):
        await asyncio.sleep(0)


@asynccontextmanager
async def connect(
    client: steam.Client, *, wait: bool = True, setup: Callable[[FakeCM], object] = lambda _: None
) -> AsyncGenerator[FakeCM, None]:
    """Log the client in to a fake CM for the duration of the block."""
    cm = FakeCM(client)
    setup(cm)
    async with client:
        cm.login = asyncio.create_task(client.login(refresh_token=make_token()))
        try:
            if wait:
                await cm.wait_for_ready()
            yield cm
        finally:
            await client.close()
            cm.login.cancel()
            await asyncio.wait([cm.login], timeout=5)
            assert cm.login.done()
