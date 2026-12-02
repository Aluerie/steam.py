from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

import steam
from steam.ext import csgo
from steam.ext.csgo.protobufs import sdk
from steam.protobufs import ProtobufMessage, chat, client_server, friend_messages
from steam.utils import DateTime
from tests.unit.fake_cm import ME, FakeCM, FakeSocket, connect, id64, make_persona_state, make_user, settle

if TYPE_CHECKING:
    from collections.abc import Callable

pytestmark = pytest.mark.asyncio

GROUP, CHAT = 50, 60
OFFICER, MODERATOR, MEMBER, STRANGER = 1, 2, 3, 9
NOW = 1_700_000_000
HISTORY_LENGTH = 250


def make_page(last_time: int, make: Callable[[int], Any]) -> tuple[list[Any], bool]:
    """Up to 100 messages from a history that has one every second, newest first, with their age as the content."""
    start = max(NOW - last_time, 0)
    stop = min(start + 100, HISTORY_LENGTH)
    return [make(age) for age in range(start, stop)], stop < HISTORY_LENGTH


def setup(cm: FakeCM) -> None:
    """Put the client in a group and give it and its friends a message history."""

    def on_message(socket: FakeSocket, message: ProtobufMessage) -> bool:
        match message:
            case chat.GetMyChatRoomGroupsRequest():
                summary = chat.GetChatRoomGroupSummaryResponse(
                    chat_group_id=GROUP,
                    chat_group_name="group",
                    default_chat_id=CHAT,
                    chat_rooms=[chat.State(chat_id=CHAT, chat_name="general")],
                )
                pair = chat.SummaryPair(group_summary=summary)
                socket.reply(message, chat.GetMyChatRoomGroupsResponse(chat_room_groups=[pair]))
            case chat.SetSessionActiveChatRoomGroupsRequest():
                ranks = {
                    ME: chat.EChatRoomGroupRank.Member,
                    OFFICER: chat.EChatRoomGroupRank.Officer,
                    MODERATOR: chat.EChatRoomGroupRank.Moderator,
                    MEMBER: chat.EChatRoomGroupRank.Member,
                }
                state = chat.GroupState(
                    header_state=chat.GroupHeaderState(chat_group_id=GROUP),
                    members=[chat.Member(id, chat.EChatRoomJoinState.Joined, rank) for id, rank in ranks.items()],
                )
                socket.reply(message, chat.SetSessionActiveChatRoomGroupsResponse(chat_states=[state]))
            case chat.GetMessageHistoryRequest():
                messages, more = make_page(
                    message.last_time,
                    lambda age: chat.GetMessageHistoryResponseChatMessage(
                        sender=STRANGER, server_timestamp=NOW - age, message=f"[mention={MEMBER}]@user[/mention] {age}"
                    ),
                )
                socket.reply(message, chat.GetMessageHistoryResponse(messages=messages, more_available=more))
            case friend_messages.GetRecentMessagesRequest():
                messages, more = make_page(
                    message.time_last,
                    lambda age: friend_messages.GetRecentMessagesResponseFriendMessage(
                        accountid=MEMBER, timestamp=NOW - age, message=str(age)
                    ),
                )
                socket.reply(message, friend_messages.GetRecentMessagesResponse(messages=messages, more_available=more))
            case _:
                return False
        return True

    cm.on_message = on_message


@pytest.mark.parametrize("auto_chunk", [False, True])
async def test_members(auto_chunk: bool) -> None:
    client = steam.Client(auto_chunk_chat_groups=auto_chunk)
    async with connect(client, setup=setup) as cm:
        (group,) = client.groups
        assert [member.id for member in group.officers] == [OFFICER]
        assert [member.id for member in group.mods] == [MODERATOR]
        assert group.chunked == auto_chunk

        # someone can write or be invited without being a member, whether their user is cached or not
        for cached in (False, True):
            if cached:
                cm.socket.push(make_persona_state(make_user(STRANGER)))
            cm.socket.push(
                chat.IncomingChatMessageNotification(
                    chat_group_id=GROUP, chat_id=CHAT, steamid_sender=id64(STRANGER), message="hi", timestamp=NOW
                ),
                chat.IncomingChatMessageNotification(
                    chat_group_id=GROUP,
                    chat_id=CHAT,
                    steamid_sender=id64(MEMBER),
                    timestamp=NOW,
                    server_message=chat.ServerMessage(
                        message=chat.EChatRoomServerMessage.Invited, accountid_param=STRANGER
                    ),
                ),
            )
            await settle()
            assert cm.count("message") == cm.count("invite") == 1 + cached

        cm.socket.push(
            chat.MemberStateChangeNotification(
                chat_group_id=GROUP,
                member=chat.Member(MEMBER),
                change=chat.EChatRoomMemberStateChange.Parted,
            )
        )
        await settle()
        assert cm.count("member_leave") == 1
        assert group.get_member(id64(MEMBER)) is None


@pytest.mark.parametrize("dm", [False, True])
@pytest.mark.parametrize(
    "limit, before, after, expected",
    [
        (10, None, None, range(10)),
        (100, None, None, range(100)),
        (None, None, 50, range(50)),
        (5, 20, None, range(21, 26)),
    ],
)
async def test_history(dm: bool, limit: int | None, before: int | None, after: int | None, expected: range) -> None:
    client = steam.Client()
    async with connect(client, setup=setup):
        channel: Any = client.user.get_friend(id64(MEMBER)) if dm else client.groups[0].channels[0]
        messages = [
            message
            async for message in channel.history(
                limit=limit,
                before=None if before is None else DateTime.from_timestamp(NOW - before),
                after=None if after is None else DateTime.from_timestamp(NOW - after),
            )
        ]
        assert [int(message.content.split()[-1]) for message in messages] == list(expected)
        if not dm:
            assert [member.id for member in messages[0].mentions] == [MEMBER]


async def test_close_with_active_auth_tickets() -> None:
    client = steam.Client()
    async with connect(client) as cm:

        def on_message(socket: FakeSocket, message: ProtobufMessage) -> bool:
            if not isinstance(message, client_server.CMsgClientAuthList):
                return False
            socket.push(client_server.CMsgClientAuthListAck(message_sequence=message.message_sequence))
            return True

        cm.on_message = on_message
        for user in (client.user.get_friend(id64(MEMBER)), client.user):
            assert user is not None
            ticket: Any = SimpleNamespace(app=steam.CSGO, user=user, auth_ticket=b"ticket")
            client._state._active_auth_tickets[ticket.app.id, user.id64] = ticket
        await client.close()

        (auth_list,) = cm.socket.sent_of(client_server.CMsgClientAuthList)
        assert not auth_list.tickets
        assert client.http._session.closed


async def test_csgo_gc_disconnect_is_dispatched_once() -> None:
    client = csgo.Client()
    async with connect(client) as cm:
        client._state._gc_ready.set()
        for _ in range(3):
            cm.socket.push_gc(sdk.ConnectionStatus(status=sdk.GcConnectionStatus.NoSession))
        await settle()
        assert cm.count("gc_disconnect") == 1


async def test_empty_inventory(monkeypatch: pytest.MonkeyPatch) -> None:
    client = steam.Client()

    async def get(*_: Any, **__: Any) -> dict[str, int]:
        return {"total_inventory_count": 0, "success": 1, "rwgrsn": -2}

    monkeypatch.setattr(client.http, "get", get)
    inventory = await client._state.get_partial_user(MEMBER).inventory(steam.CSGO)
    assert not inventory.items
