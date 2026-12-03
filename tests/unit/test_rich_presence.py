from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

import steam
from steam.protobufs import community
from tests.unit.fake_cm import connect

if TYPE_CHECKING:
    from steam.protobufs import ProtobufMessage
    from tests.unit.fake_cm import FakeSocket

Response = community.GetAppRichPresenceLocalizationResponse

TOKENS = {
    "#DOTA_RP_INIT": "Main Menu",
    "#DOTA_RP_PLAYING_AS": "{%param0%}: Lvl %param1% {%param2%}",
    "#DOTA_lobby_type_name_ranked": "Ranked",
    "#npc_dota_hero_juggernaut": "Juggernaut",
    "#dota_rp_playing_dark_carnival_match_stage": "Midway of Madness: {%param0%} - {%param1%}",
    "#dota_rp_darkcarnival_difficulty_0": "Clown",
    "#darkcarnival_roundname_stage1_1": "Stage 1-1",
    "#Level": "Playing Spoon Man, Stage %SPOONMANLEVEL%",
    "#Nested": "{#Status_%mode%}",
    "#Status_Casual": "Casual on {%map%}",
    "#Loop": "{#Loop}",
}


@pytest.fixture
def localization() -> steam.RichPresenceLocalization:
    return steam.RichPresenceLocalization(steam.DOTA2, TOKENS.items())


@pytest.mark.parametrize(
    ("rich_presence", "expected"),
    [
        ({"steam_display": "#DOTA_RP_INIT"}, "Main Menu"),
        (
            {
                "steam_display": "#DOTA_RP_PLAYING_AS",
                "param0": "#DOTA_lobby_type_name_ranked",
                "param1": "12",
                "param2": "#npc_dota_hero_juggernaut",
            },
            "Ranked: Lvl 12 Juggernaut",
        ),
        (  # the casing is different from the strings
            {
                "steam_display": "#DOTA_RP_PLAYING_DARK_CARNIVAL_MATCH_STAGE",
                "param0": "#DOTA_RP_DarkCarnival_Difficulty_0",
                "param1": "#DarkCarnival_RoundName_Stage1_1",
            },
            "Midway of Madness: Clown - Stage 1-1",
        ),
        ({"steam_display": "#Level", "SpoonManLevel": "3"}, "Playing Spoon Man, Stage 3"),
        ({"steam_display": "#Level"}, "Playing Spoon Man, Stage %SPOONMANLEVEL%"),
        (  # values are not templates
            {"steam_display": "#Level", "SpoonManLevel": "{#Loop} %steam_display%"},
            "Playing Spoon Man, Stage {#Loop} %steam_display%",
        ),
        ({"steam_display": "#Nested", "mode": "Casual", "map": "Dust"}, "Casual on Dust"),
        ({"steam_display": "#Loop"}, "#Loop"),
        ({"steam_display": "#Unknown"}, None),
        ({"status": "#DOTA_RP_INIT"}, None),
        ({}, None),
    ],
)
def test_format(
    localization: steam.RichPresenceLocalization, rich_presence: dict[str, str], expected: str | None
) -> None:
    assert localization.format(rich_presence) == expected


def test_lookup(localization: steam.RichPresenceLocalization) -> None:
    assert len(localization) == len(TOKENS)
    assert "#dota_rp_init" in localization
    assert "#unknown" not in localization
    assert localization.get("#Level") == TOKENS["#Level"]
    assert localization.get("#unknown") is None


@pytest.mark.asyncio
async def test_fetch() -> None:
    requests: list[community.GetAppRichPresenceLocalizationRequest] = []

    def on_message(socket: FakeSocket, message: ProtobufMessage) -> bool:
        if not isinstance(message, community.GetAppRichPresenceLocalizationRequest):
            return False
        requests.append(message)
        tokens = [Response.Token(name, value) for name, value in TOKENS.items()]
        socket.reply(message, Response(appid=570, token_lists=[Response.TokenList("english", tokens)]))
        return True

    client = steam.Client()
    async with connect(client) as cm:
        cm.on_message = on_message
        localization = await client.get_app(570).rich_presence_localization()

    assert [(request.appid, request.language) for request in requests] == [(570, "english")]
    assert localization.app == steam.DOTA2
    assert localization.format({"steam_display": "#DOTA_RP_INIT"}) == "Main Menu"
