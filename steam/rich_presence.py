"""Licensed under The MIT License (MIT) - Copyright (c) 2020-present James H-B. See LICENSE"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from .app import PartialApp

__all__ = ("RichPresenceLocalization",)

VARIABLE_RE: Final = re.compile(r"%([^%\s{}]+)%")
PLACEHOLDER_RE: Final = re.compile(r"{([^{}]*)}|%([^%\s{}]+)%")
MAX_DEPTH: Final = 5  # the strings can refer to each other


class RichPresenceLocalization:
    """The strings an app's rich presence is displayed with, in one language.

    .. container:: operations

        .. describe:: len(x)

            The number of strings.

        .. describe:: token in x

            Checks if there is a string for the token.
    """

    __slots__ = ("app", "_tokens")

    def __init__(self, app: PartialApp, tokens: Iterable[tuple[str, str]]) -> None:
        self.app = app
        """The app the strings are for."""
        self._tokens = {name.casefold(): value for name, value in tokens}

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} app={self.app!r} tokens={len(self)}>"

    def __len__(self) -> int:
        return len(self._tokens)

    def __contains__(self, token: object) -> bool:
        return isinstance(token, str) and token.casefold() in self._tokens

    def get(self, token: str, /) -> str | None:
        """The string for a token with its placeholders left as they are. Is ``None`` if the app has no such string.

        Parameters
        ----------
        token
            The token to look up, e.g. ``"#DOTA_RP_INIT"``. Casing doesn't matter.
        """
        return self._tokens.get(token.casefold())

    def format(self, rich_presence: Mapping[str, str], /) -> str | None:
        """The text Steam displays for a rich presence, e.g. ``"Ranked: Lvl 12 Juggernaut"``.

        Is ``None`` if there is no ``steam_display`` in the rich presence or the app has no string for it. Placeholders
        which can't be filled in are left as they are.

        Parameters
        ----------
        rich_presence
            The rich presence of a user.
        """
        template = self.get(rich_presence.get("steam_display", ""))
        if template is None:
            return None
        values = {key.casefold(): value for key, value in rich_presence.items()}
        return self._fill(template, values, MAX_DEPTH)

    def _fill(self, template: str, values: Mapping[str, str], depth: int) -> str:
        def fill_variable(match: re.Match[str]) -> str:
            return values.get(match[0].strip("%").casefold(), match[0])

        def fill_placeholder(match: re.Match[str]) -> str:
            if match[1] is None:
                return fill_variable(match)
            # {#token}, where any part of the token can come from a variable
            token = VARIABLE_RE.sub(fill_variable, match[1])
            string = self.get(token)
            if string is None or not depth:
                return token
            return self._fill(string, values, depth - 1)

        return PLACEHOLDER_RE.sub(fill_placeholder, template)
