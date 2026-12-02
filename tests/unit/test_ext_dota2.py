from typing import Any

import pytest

from steam.ext import dota2

client = dota2.Client()
bot = dota2.Bot(command_prefix="!")


@pytest.mark.parametrize("enum", [dota2.GameMode, dota2.Hero, dota2.Item, dota2.LobbyType])
def test_display_names(enum: Any) -> None:
    assert all(member.display_name for member in enum)
    # Valve can add more at any time
    assert enum.try_value(999999).display_name == "Unknown (999999)"
