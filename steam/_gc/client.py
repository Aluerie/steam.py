"""Licensed under The MIT License (MIT) - Copyright (c) 2020-present James H-B. See LICENSE"""

from __future__ import annotations

import asyncio
import logging
from inspect import get_annotations
from typing import TYPE_CHECKING, Any, ClassVar, Final, cast, overload

from ..client import Client as Client_
from ..gateway import RAISED_EXCEPTIONS
from ..user import ClientUser as ClientUser_
from .state import GCState

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Self

    from ..app import App
    from ..enums import Language
    from ..trade import Inventory, Item
    from ..types.id import AppID
    from ..utils import cached_property

__all__ = ("Client",)

log = logging.getLogger(__name__)


class ClientUser(ClientUser_):
    _state: GCState[Any]

    async def inventory(
        self, app: App, *, context_id: int | None = None, language: Language | None = None
    ) -> Inventory[Item[Self], Self]:
        return (
            self._state.backpacks[app.id]
            if app.id in self._state.backpacks and self._state._gc_ready.is_set()
            else await super().inventory(app, context_id=context_id, language=language)  # ty: ignore[invalid-explicit-return]
        )


class Client(Client_):
    _state: GCState[Any]
    _GC_HEART_BEAT: ClassVar = 30.0
    _GC_FIRST_RETRY: ClassVar = 5.0

    _ClientUserCls: ClassVar[type[ClientUser]] = ClientUser  # ideally one day this will be a generic
    _GC_BASES: Final[tuple[type[GCState[Any]], ...]] = ()
    _GC_APPS: Final[Mapping[AppID, App]] = {}
    user: cached_property[Self, ClientUser]

    def __init_subclass__(cls) -> None:
        bases = [base for base in cls.__mro__ if issubclass(base, Client) and base is not Client]
        previous_state = None
        cls._GC_BASES = cast(  # type: ignore
            tuple[type[GCState[Any]], ...],
            tuple(
                dict.fromkeys(
                    previous_state := get_annotations(base, eval_str=True).get("_state", previous_state)
                    for base in reversed(bases)
                )
            ),
        )
        cls._GC_APPS = {  # type: ignore
            base._APP.id: base._APP for base in cls._GC_BASES
        }  # fmt: skip

        seen_methods = set[str]()
        for base in cls._GC_BASES:
            if (
                overridden_methods := seen_methods & base.__dict__.keys()
            ):  # How do we deal with subclasses of the same state overriding the method? Is anyone even going to do that?
                raise TypeError(f"Method(s) {', '.join(overridden_methods)} conflict inside of the state subclasses")
            seen_methods |= base.__dict__.keys()

    def _get_state(self, **options: Any) -> GCState[Any]:
        return type("GCState", self._GC_BASES, {})(self, **options)

    def _handle_login(self) -> None:
        super()._handle_login()
        # on the websocket's task group, so it ends together with the connection
        self._state.ws.tg.create_task(self._ping_gc(), name="steam.py: GC ping")

    async def _ping_gc(self) -> None:
        delay = self._GC_FIRST_RETRY
        while True:
            try:
                for base in self._GC_BASES:
                    if (msg := base._get_gc_message(self._state)) is not None:
                        await self._state.ws.send_gc_message(msg)
            except RAISED_EXCEPTIONS:
                return log.debug("Couldn't ping the GC, the connection to Steam dropped")
            except Exception:
                log.exception("Failed to ping the GC")

            # the GC can miss the first messages after launching the app, so don't wait for long until it answers
            if self.is_gc_ready():
                delay = self._GC_FIRST_RETRY
                await asyncio.sleep(self._GC_HEART_BEAT)
            else:
                await asyncio.sleep(delay)
                delay = min(delay * 2, self._GC_HEART_BEAT)

    def _apps_to_play(self, apps: list[App]) -> list[App]:
        # playing something else shouldn't end the GC session, only an empty list does
        return [*self._GC_APPS.values(), *(app for app in apps if app.id not in self._GC_APPS)] if apps else []

    def is_gc_ready(self) -> bool:
        """Specifies if the client is connected to the Game Coordinator.

        This is ``False`` while the client is disconnected from Steam and reconnecting, until the Game Coordinator
        welcomes it back and :meth:`on_gc_ready` is dispatched again.
        """
        return self._state._gc_ready.is_set()

    async def _handle_ready(self) -> None:
        current_user = self._state.user
        if not isinstance(current_user, self.__class__._ClientUserCls):  # it already is one after a reconnect
            us = self._state._original_client_user_msg
            assert us is not None
            user = self.http.user = self._state.user = self.__class__._ClientUserCls(self._state, us)
            user._friends = current_user._friends
            user._inventory_locks = current_user._inventory_locks
            self._state._users[user.id] = user  # type: ignore
        await super()._handle_ready()

    async def wait_until_gc_ready(self) -> None:
        """Wait for the :meth:`on_gc_ready` method to be dispatched.

        See Also
        --------
        :meth:`wait_for_ready`
        """
        await self._state._gc_ready.wait()

    # async def buy_item(self, def_index: int, price: int, def_indexes: list[int], prices: int) -> None:
    #     ...
