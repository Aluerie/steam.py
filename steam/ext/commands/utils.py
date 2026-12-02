"""Licensed under The MIT License (MIT) - Copyright (c) 2020-present James H-B. See LICENSE"""

from __future__ import annotations

from collections import deque
from collections.abc import Coroutine
from typing import TYPE_CHECKING, Any, Final, TypeAlias, TypeVar, overload

from .errors import MissingClosingQuotation

if TYPE_CHECKING:
    from collections.abc import Generator

_T = TypeVar("_T")
_VT = TypeVar("_VT")

Coro: TypeAlias = Coroutine[Any, Any, _T]


class CaseInsensitiveDict(dict[str, _VT]):
    """A dictionary where keys are case insensitive."""

    def __init__(self, **kwargs: _VT):
        super().__init__(**{k.lower(): v for k, v in kwargs.items()})

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}({', '.join(f'{k}={v!r}' for k, v in self.items())})"

    def __contains__(self, k: object, /) -> bool:
        if not isinstance(k, str):
            return False
        return super().__contains__(k.lower())

    def __delitem__(self, k: str, /) -> None:
        super().__delitem__(k.lower())

    def __getitem__(self, k: str, /) -> _VT:
        return super().__getitem__(k.lower())

    def __setitem__(self, k: str, v: _VT, /) -> None:
        super().__setitem__(k.lower(), v)

    @overload
    def get(self, k: str, default: None = None, /) -> _VT | None: ...

    @overload
    def get(self, k: str, default: _VT, /) -> _VT: ...

    @overload
    def get(self, k: str, default: _T, /) -> _VT | _T: ...

    def get(self, k: str, default: Any = None, /) -> Any:  # ty: ignore[incompatible-method-override]
        return super().get(k.lower(), default)

    @overload
    def pop(self, k: str, /) -> _VT: ...

    @overload
    def pop(self, k: str, default: _VT, /) -> _VT: ...

    @overload
    def pop(self, k: str, default: _T, /) -> _VT | _T: ...

    def pop(self, k: str, /, *default: Any) -> Any:  # ty: ignore[incompatible-method-override]
        return super().pop(k.lower(), *default)


QUOTES: Final = ('"', "“", "”")


class Shlex:
    """A simple lexical analyser.
    This should be a simpler and faster version of :class:`shlex.shlex` in posix mode.

    A quote only groups words together at the start of a word, anywhere else it's a normal character. An escaped quote
    is always a normal character.
    """

    __slots__ = ("in_stream", "position", "end", "_undo_pushback")

    def __init__(self, in_stream: str):
        self.in_stream = in_stream.strip()
        self.position = 0
        self.end = len(self.in_stream)
        self._undo_pushback: deque[int] = deque()

    def _skip_whitespace(self, position: int) -> int:
        while position < self.end and self.in_stream[position].isspace():
            position += 1
        return position

    def read(self) -> str | None:
        start = position = self._skip_whitespace(self.position)
        if start >= self.end:
            return None

        quoted = self.in_stream[start] in QUOTES
        if quoted:
            position += 1

        characters: list[str] = []
        while position < self.end:
            character = self.in_stream[position]
            if character == "\\" and self.in_stream.startswith(QUOTES, position + 1):
                characters.append(self.in_stream[position + 1])
                position += 2
                continue
            if character in QUOTES if quoted else character.isspace():
                break
            characters.append(character)
            position += 1
        else:
            if quoted:
                raise MissingClosingQuotation(start + 1)

        if quoted:
            position += 1  # the closing quote

        self._undo_pushback.append(start)
        self.position = self._skip_whitespace(position)
        return "".join(characters)

    def undo(self) -> None:
        try:
            self.position = self._undo_pushback.pop()
        except IndexError:
            pass

    @property
    def rest(self) -> str:
        return self.in_stream[self.position :]

    def __repr__(self) -> str:
        attrs = ("in_stream", "position", "end")
        resolved = [f"{attr}={getattr(self, attr)!r}" for attr in attrs]
        return f"<{self.__class__.__name__} {' '.join(resolved)}>"

    def __iter__(self) -> Generator[str, None, None]:
        while (token := self.read()) is not None:
            yield token
