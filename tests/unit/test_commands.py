import asyncio
import contextlib
import sys
import traceback
from collections.abc import AsyncGenerator
from copy import copy
from pathlib import Path
from typing import Any, Literal, TypeAlias, TypeVar, cast

import pytest

import steam
from steam._const import TaskGroup
from steam.ext import commands
from tests.unit.mocks import GROUP_MESSAGE

T = TypeVar("T")
IsInstanceable: TypeAlias = type[T] | tuple[type[T], ...]
SomeCoolType = int
UserTypes = steam.User | int | str
FAILS: list[Exception] = []


@pytest.mark.asyncio
async def test_commands():
    with pytest.raises(TypeError):

        @commands.command  # type: ignore
        async def not_valid() -> None: ...

    class MyCog(commands.Cog):
        with pytest.raises(TypeError):

            @commands.command  # type: ignore
            async def not_even_close() -> None: ...

    async with TheTestBot() as bot:

        class MyCog2(commands.Cog):
            @commands.command  # type: ignore
            async def not_valid(self) -> None: ...

        with pytest.raises(TypeError):
            await bot.add_cog(MyCog2())


def test_annotations() -> None:
    @commands.command
    async def some_cool_command(_, cool_type: SomeCoolType) -> None: ...

    assert some_cool_command.clean_params.popitem()[1].annotation is SomeCoolType  # should be evaluated

    @commands.command
    async def get_an_user(_, user: "UserTypes") -> None: ...

    assert get_an_user.clean_params.popitem()[1].annotation == UserTypes


param_type_: Any  # set by test_greedy


class CustomConverter(commands.Converter[tuple[Any, ...]]):
    async def convert(self, ctx: commands.Context, argument: str) -> tuple[Any, ...]:
        raise NotImplementedError


@pytest.mark.parametrize(
    "param_type, result",
    [
        (None, pytest.raises(TypeError)),
        (str, pytest.raises(TypeError)),
        (int, contextlib.nullcontext(int)),
        (CustomConverter, contextlib.nullcontext(CustomConverter)),
    ]
    + (
        [
            ("None", pytest.raises(TypeError)),
            ("str", pytest.raises(TypeError)),
            ("int", contextlib.nullcontext(int)),
        ]
        if sys.version_info
        >= (
            3,
            11,
        )  # honestly considering how broken the 3.10 behaviour is I CBA fixing it, don't put your args in strings people
        else []
    ),
)
def test_greedy(param_type: type | str, result: contextlib.AbstractContextManager[Any]) -> None:
    global param_type_  # hack to make typing.get_type_hints work with locals
    param_type_ = param_type
    with result as expected:

        @commands.command
        async def greedy(_, param: commands.Greedy[param_type_]) -> None:  # type: ignore
            ...

        if isinstance(expected, type):
            assert greedy.params["param"].annotation.converter is expected


class TheTestBot(commands.Bot):
    def __init__(self) -> None:
        super().__init__(command_prefix="")
        self.MESSAGE = GROUP_MESSAGE
        self.to_finish: list[str] = []
        self._tg = TaskGroup()
        self.entered_tg = False

    @contextlib.asynccontextmanager
    async def raises_command_error(
        self, expected_errors: type[commands.CommandError] | tuple[type[commands.CommandError], ...], content: str
    ) -> AsyncGenerator[None, None]:
        if not isinstance(expected_errors, tuple):
            expected_errors = (expected_errors,)

        async def on_command_error(ctx: commands.Context, error: commands.CommandError) -> None:
            if ctx.message.content == content:
                if type(error) not in expected_errors:
                    raise error

                self.to_finish.remove(content)

        async def on_command_completion(ctx: commands.Context) -> None:
            if ctx.message.content == content:
                self.to_finish.remove(content)

        self.add_listener(on_command_error)
        self.add_listener(on_command_completion)

        yield

        self.remove_listener(on_command_error)
        self.remove_listener(on_command_completion)

    @contextlib.asynccontextmanager
    async def returns_command_completion(self, content: str) -> AsyncGenerator[None, None]:
        async def on_command_error(ctx: commands.Context, error: commands.CommandError) -> None:
            if ctx.message.content == content:
                raise error

        async def on_command_completion(ctx: commands.Context) -> None:
            if ctx.message.content == content:
                self.to_finish.remove(content)

        self.add_listener(on_command_error)
        self.add_listener(on_command_completion)

        yield

        self.remove_listener(on_command_error)
        self.remove_listener(on_command_completion)

    async def process_commands(  # type: ignore
        self,
        arguments: str | None = None,
        exception: type[commands.CommandError] | None = None,
        command: commands.Command | None = None,
    ) -> None:
        command = command or list(self.__commands__.values())[-1]
        message = copy(self.MESSAGE)
        message.content = message.clean_content = steam.utils.BBCodeStr(
            f"{command.qualified_name} {arguments or ''}".strip(), []
        )
        self.to_finish.append(message.content)

        if exception is not None:
            async with self.raises_command_error(exception, message.content):
                await super().process_commands(message)

        else:
            async with self.returns_command_completion(message.content):
                await super().process_commands(message)

    async def on_error(self, event: str, error: Exception, *args: Any, **kwargs: Any) -> None:
        FAILS.append(error)

    def __del__(self):
        if self.to_finish:
            FAILS.append(
                Exception(f"{len(self.to_finish)} commands still being processed: {', '.join(self.to_finish)}")
            )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "input, excepted_exception",
    [
        ("", commands.MissingRequiredArgument),
        ("1234", None),
        ("1234 1234", None),
        ("string", commands.BadArgument),
    ],
)
async def test_positional_or_keyword_commands(
    input: str, excepted_exception: type[commands.CommandError] | None
) -> None:
    async with TheTestBot() as bot:

        @bot.command
        async def test_positional(_, number: int) -> None:
            assert isinstance(number, int)
            assert len(str(number)) == 4

        await bot.process_commands(input, excepted_exception)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "input, expected_exception",
    [
        ("", None),
        ("1234", None),
        ("1234 1234", None),
        ("1234        1234        1234        1234        1234", None),
        ("string", commands.BadArgument),
    ],
)
async def test_variadic_commands(input: str, expected_exception: type[commands.CommandError] | None) -> None:
    async with TheTestBot() as bot:

        @bot.command
        async def test_var(_, *numbers: int) -> None:
            assert isinstance(numbers, tuple)
            for number in numbers:
                assert isinstance(number, int)
                assert len(str(number)) == 4

        await bot.process_commands(input, expected_exception)


@pytest.mark.asyncio
async def test_optional_falls_back_to_default() -> None:
    received = []

    async with TheTestBot() as bot:

        @bot.command
        async def test_optional(_, number: int | None = 1234) -> None:
            received.append(number)

        await bot.process_commands("5678")
        await bot.process_commands("string")

    assert received == [5678, 1234]


@pytest.mark.asyncio
async def test_default_author() -> None:
    received = []

    async with TheTestBot() as bot:

        @bot.command
        async def test_default(_, user: steam.User = commands.DefaultAuthor) -> None:  # type: ignore
            received.append(user)

        await bot.process_commands()

    assert received == [bot.MESSAGE.author]


@pytest.mark.asyncio
async def test_positional_only_commands():
    async with TheTestBot() as bot:

        @bot.command
        async def test_consume_rest_int(_, *, number: int) -> None:
            assert isinstance(number, int)

        inputs = [
            ("", commands.MissingRequiredArgument),
            ("1234", None),
            ("123412341234", None),
            ("string", commands.BadArgument),
        ]

        for args, excepted_exception in inputs:
            await bot.process_commands(args, excepted_exception)

        @bot.command
        async def test_consume_rest_str(_, *, string: str) -> None:
            assert isinstance(string, str)
            assert len(string.split()) == 3

        inputs = [
            ("", commands.MissingRequiredArgument),
            ("string string string", None),
            ("1234 1234 1234", None),
        ]

        for args, excepted_exception in inputs:
            await bot.process_commands(args, excepted_exception)

        @bot.group
        async def test_sub(_) -> None:
            pass

        inputs = [
            ("", None),
            ("string string string", None),
            ("1234123412134", None),
            ("string", None),
        ]

        for args, excepted_exception in inputs:
            await bot.process_commands(args, excepted_exception)

        @test_sub.command
        async def sub(_, *, string: str) -> None:
            assert string == "cool string string string"

        inputs = [
            ("", commands.MissingRequiredArgument),
            ("cool string string string", None),
        ]

        for args, excepted_exception in inputs:
            await bot.process_commands(args, excepted_exception, command=sub)


@pytest.mark.asyncio
async def test_group_commands() -> None:
    @commands.group
    async def foo(_): ...

    assert isinstance(foo, commands.Group)

    @foo.command
    async def bar(_): ...

    assert isinstance(bar, commands.Command)

    async with TheTestBot() as bot:
        cmd = None

        async def call(command: commands.Command):
            nonlocal cmd
            await bot.process_commands(command=command)
            assert cmd == command

        @bot.group
        async def parent(_) -> None:
            nonlocal cmd
            cmd = parent

        @parent.group
        async def child(_) -> None:
            nonlocal cmd
            cmd = child

        @child.command
        async def grand_child(_) -> None:
            nonlocal cmd
            cmd = grand_child

        @parent.group
        async def other_child(_) -> None:
            nonlocal cmd
            cmd = other_child

        assert bot.get_command("parent") is parent
        await call(parent)

        assert bot.get_command("child") is None
        assert bot.get_command("parent child") is child
        await call(child)

        assert bot.get_command("grand_child") is None
        assert bot.get_command("child grand_child") is None
        assert bot.get_command("parent child grand_child") is grand_child
        await call(grand_child)

        assert bot.get_command("other_child") is None
        assert bot.get_command("parent other_child") is other_child
        await call(other_child)


called_image_converter = False
called_command_converter = False


@commands.converter
def command_converter(argument: str) -> commands.Command:
    global called_command_converter
    called_command_converter = True
    return cast(commands.Command, None)


class MediaConverter(commands.Converter[steam.Media]):
    async def convert(self, ctx: commands.Context, argument: str) -> steam.Media:
        global called_image_converter
        called_image_converter = True
        return cast(steam.Media, None)


@pytest.mark.asyncio
async def test_converters() -> None:
    async with TheTestBot() as bot:

        @bot.command
        async def source(_, command: commands.Command): ...

        assert command_converter.converter_for == commands.Command
        assert commands.Command in bot.converters
        await bot.process_commands("not a command", None)
        assert called_command_converter

        @bot.command
        async def set_avatar(_, image: steam.Media): ...

        assert MediaConverter.converter_for is steam.Media
        assert steam.Media in bot.converters
        await bot.process_commands("https://not_an_image.com", None)
        assert called_image_converter


async def invoke(bot: commands.Bot, content: str, clean_content: str | None = None) -> commands.Context:
    """Invoke a command the way a message does and wait for it to finish."""
    message = copy(GROUP_MESSAGE)
    message.content = steam.utils.parse_bb_code(content)
    message.clean_content = clean_content or content
    ctx = await bot.get_context(message)
    await bot.invoke(ctx)
    await asyncio.sleep(0.01)
    return ctx


class RecordingBot(commands.Bot):
    """A bot that keeps the errors of its commands."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**{"command_prefix": "!"} | kwargs)  # ty: ignore[invalid-argument-type]
        self.errors: list[Exception] = []

    async def on_command_error(self, ctx: commands.Context, error: Exception) -> None:
        self.errors.append(error)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content, expected",
    [
        ('two "x"', commands.MissingRequiredArgument),
        ('two "x" "y"', ("x", "y")),
        ('default "x"', ("x", GROUP_MESSAGE.author)),
        ("default x y", ("x", "y")),
        ("greedy 1 2", ((1, 2),)),
        ("greedy", ((),)),
        ("greedy_rest 1 2 x", ((1, 2), "x")),
        ("greedy_rest x", ((), "x")),
        ("literal a", ("a",)),
        ("literal 2", (2,)),
        ("literal c", commands.BadArgument),
        ("typed_kwargs a=1", {"a": 1}),
        ("typed_kwargs a=x", commands.BadArgument),
        ("typed_kwargs a=1 a=2", commands.DuplicateKeywordArgument),
        ("typed_kwargs a", commands.UnmatchedKeyValuePair),
        ("kwargs url=https://a.b/?c=d", {"url": "https://a.b/?c=d"}),
        ('rest   5" don’t', {"rest": '5" don’t'}),
        ('two "x', commands.CommandError),
    ],
)
async def test_parsing(content: str, expected: Any) -> None:
    async with RecordingBot() as bot:

        @bot.command
        async def two(_, a, b) -> None: ...

        @bot.command
        async def default(_, a, b=commands.DefaultAuthor) -> None: ...

        @bot.command
        async def greedy(_, numbers: commands.Greedy[int]) -> None: ...

        @bot.command
        async def greedy_rest(_, numbers: commands.Greedy[int], rest: str) -> None: ...

        @bot.command
        async def literal(_, value: Literal["a", 2]) -> None: ...

        @bot.command
        async def typed_kwargs(_, **kwargs: int) -> None: ...

        @bot.command(name="kwargs")
        async def kwargs_(_, **kwargs) -> None: ...

        @bot.command(name="rest")
        async def rest_(_, *, rest) -> None: ...

        ctx = await invoke(bot, f"!{content}")

    if isinstance(expected, type):
        (error,) = bot.errors
        assert isinstance(error, expected)
    else:
        assert not bot.errors
        assert (ctx.kwargs if isinstance(expected, dict) else ctx.args) == expected


@pytest.mark.asyncio
async def test_converter_keeps_the_error_message() -> None:
    async with RecordingBot() as bot:

        @bot.command
        async def toggle(_, value: bool) -> None: ...

        await invoke(bot, "!toggle maybe")

    assert [str(error) for error in bot.errors] == ["'maybe' is not a recognised boolean option"]


@pytest.mark.asyncio
async def test_prefixes() -> None:
    mention = "[mention=1]@the bot[/mention]"
    async with RecordingBot(command_prefix=(mention, "!"), case_insensitive=True) as bot:

        @bot.command
        async def ping(_, value: int) -> None: ...

        for content, clean_content in (("!ping 1", None), ("!PING 1", None), (f"{mention} ping 1", "@the bot ping 1")):
            assert (await invoke(bot, content, clean_content)).args == (1,)

        for content in ("!", '!"ping', "ping 1"):
            assert (await invoke(bot, content)).command is None

    assert not bot.errors


@pytest.mark.asyncio
async def test_cooldown(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    monkeypatch.setattr("time.time", lambda: now)

    async with RecordingBot() as bot:

        @bot.command
        @commands.cooldown(rate=2, per=100)  # ty: ignore[not-callable]
        async def slow(_) -> None: ...

        # calls at the same time still count as two, and the rejected ones don't make the cooldown any longer
        for now, retry_after in ((1000, 0), (1000, 0), (1050, 50), (1099, 1), (1100, 0), (1100, 0), (1101, 99)):
            bot.errors.clear()
            await invoke(bot, "!slow")
            assert [error.retry_after for error in bot.errors] == ([retry_after] if retry_after else [])  # type: ignore
        assert str(bot.errors[0]) == "Command is on cooldown for 99.00 more seconds"


@pytest.mark.asyncio
async def test_cog() -> None:
    calls: list[Any] = []

    class MyCog(commands.Cog):
        @commands.group
        async def parent(self, ctx: commands.Context) -> None:
            calls.append("parent")

        @parent.command
        async def child(self, ctx: commands.Context, number: int) -> None:
            assert isinstance(self, MyCog)
            calls.append(number)

        @commands.command(name="renamed")
        async def original(self, ctx: commands.Context) -> None:
            raise RuntimeError

        @commands.Cog.listener("on_thing")
        async def named(self) -> None:
            calls.append("named")

        @commands.Cog.listener()
        async def on_thing(self) -> None:
            calls.append("unnamed")

        async def cog_check(self, ctx: commands.Context) -> bool:
            calls.append("cog_check")
            return True

        async def bot_check(self, ctx: commands.Context) -> bool:
            return True

        async def cog_command_error(self, ctx: commands.Context, error: Exception) -> None:
            calls.append(type(error))

    async with commands.Bot(command_prefix="!") as bot:
        for _ in range(2):  # it can be added again after it was removed
            cog = MyCog()
            await bot.add_cog(cog)
            assert bot.__commands__.keys() == {"help", "parent", "renamed"}
            assert {command.name for command in cog.commands} == {"parent", "renamed"}

            calls.clear()
            await invoke(bot, "!parent")
            await invoke(bot, "!parent child 3")
            await invoke(bot, "!renamed")
            assert calls == ["cog_check", "parent", "cog_check", 3, "cog_check", RuntimeError]

            calls.clear()
            bot.dispatch("thing")
            await asyncio.sleep(0.01)
            assert sorted(calls) == ["named", "unnamed"]

            await bot.remove_cog(cog)
            assert bot.__commands__.keys() == {"help"}
            assert not bot.checks
            assert not any(bot.__listeners__.values())


@pytest.mark.asyncio
async def test_commands_in_a_bot_subclass() -> None:
    calls: list[int] = []

    class MyBot(RecordingBot):
        @commands.group
        async def parent(self, ctx: commands.Context) -> None: ...

        @parent.command
        async def child(self, ctx: commands.Context, number: int) -> None:
            calls.append(number)

    async with MyBot() as bot:
        assert bot.__commands__.keys() == {"help", "parent"}
        await invoke(bot, "!parent child 3")

    assert calls == [3]
    assert not bot.errors


@pytest.mark.asyncio
async def test_help(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []

    async def send(self: commands.Context, content: str) -> None:
        sent.append(content)

    monkeypatch.setattr(commands.Context, "send", send)

    class MyCog(commands.Cog):
        @commands.command(name="renamed")
        async def original(self, ctx: commands.Context) -> None:
            """Does something."""

        @commands.command(hidden=True)
        async def secret(self, ctx: commands.Context) -> None: ...

    class MyBot(RecordingBot):
        @commands.command
        async def own(self, ctx: commands.Context) -> None: ...

    async with MyBot() as bot:
        bot.help_command = commands.DefaultHelpCommand()  # replaces the first one
        await bot.add_cog(MyCog())
        await invoke(bot, "!help")
        await invoke(bot, "!help MyCog")
        await invoke(bot, "!help renamed")
        bot.help_command = None
        assert "help" not in bot.__commands__

    assert not bot.errors
    everything, cog, command = sent
    assert "renamed: Does something." in everything
    assert "own" in everything
    assert "secret" not in everything + cog
    assert "renamed: Does something." in cog
    assert "Does something." in command


@pytest.mark.asyncio
async def test_extensions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    package = tmp_path / "steam_test_extension"
    package.mkdir()
    init = """
from .cog import MyCog

async def setup(bot):
    await bot.add_cog(MyCog())
    {}

async def teardown(bot):
    bot.torn_down = True
"""
    cog = """
from steam.ext import commands

class MyCog(commands.Cog):
    version = {}
"""

    def write(version: int, after_setup: str = "") -> None:
        (package / "__init__.py").write_text(init.format(after_setup))
        (package / "cog.py").write_text(cog.format(version))

    monkeypatch.syspath_prepend(tmp_path)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    name = package.name

    async with RecordingBot() as bot:
        write(1)
        await bot.load_extension(name)
        assert bot.cogs["MyCog"].version == 1  # type: ignore

        write(22)
        await bot.reload_extension(name)  # the cog's own module is executed again too
        assert bot.cogs["MyCog"].version == 22  # type: ignore

        write(333, "raise RuntimeError")
        with pytest.raises(RuntimeError):
            await bot.reload_extension(name)
        assert bot.cogs["MyCog"].version == 22  # type: ignore
        assert name in sys.modules

        await bot.unload_extension(name)
        assert bot.torn_down  # type: ignore
        assert not bot.cogs

        with pytest.raises(RuntimeError):
            await bot.load_extension(name)
        assert not bot.cogs
        assert not bot.extensions
        assert not any(module.startswith(name) for module in sys.modules)


def teardown_module(_) -> None:
    for error in FAILS:
        traceback.print_exception(error)
    if FAILS:
        pytest.fail("failed to finish tests")
