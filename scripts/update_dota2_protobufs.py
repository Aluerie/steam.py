# /// script
# requires-python = ">=3.11"
# dependencies = ["grpcio-tools>=1.71"]
# ///
"""
A script to generate the Dota 2 protobuf modules from the ``.proto`` files tracked in SteamTracking/Protobufs.

Generates ``steam/ext/dota2/protobufs/*.py`` (except ``__init__.py``) and ``steam/ext/dota2/enums/emsg.py``.
Only the messages listed in ``MESSAGES`` and the types they need are generated.

Usage::

    uv run scripts/update_dota2_protobufs.py          # same Valve files as last time, e.g. after editing MESSAGES
    uv run scripts/update_dota2_protobufs.py master   # the newest Valve files, any commit or branch works

Prints a short summary of the changes as Markdown (empty when nothing changed).

Licensed under The MIT License (MIT) - Copyright (c) 2020-present James H-B. See LICENSE
"""

from __future__ import annotations

import io
import json
import keyword
import os
import re
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Final, NamedTuple

import grpc_tools
from google.protobuf.descriptor_pb2 import FieldDescriptorProto, FileDescriptorSet
from grpc_tools import protoc

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from google.protobuf.descriptor_pb2 import DescriptorProto, EnumDescriptorProto

DOTA2: Final = Path(__file__).parent.parent / "steam" / "ext" / "dota2"
PROTOBUFS: Final = DOTA2 / "protobufs"
EMSG_FILE: Final = DOTA2 / "enums" / "emsg.py"

REPOSITORY: Final = "SteamTracking/Protobufs"
LINE_LENGTH: Final = 120

# Messages sent to or received from the Game Coordinator: proto name -> EMsg member.
# To use a new message add it here and run the script, nested and referenced types are picked up automatically.
MESSAGES: Final = {
    # session
    "CMsgClientHello": "ClientHello",
    "CMsgClientWelcome": "ClientWelcome",
    "CMsgConnectionStatus": "ClientConnectionStatus",
    # profile
    "CMsgClientToGCGetProfileCard": "ClientToGCGetProfileCard",
    "CMsgDOTAProfileCard": "ClientToGCGetProfileCardResponse",
    "CMsgProfileRequest": "ProfileRequest",
    "CMsgProfileResponse": "ProfileResponse",
    "CMsgClientToGCRankRequest": "ClientToGCRankRequest",
    "CMsgGCToClientRankResponse": "GCToClientRankResponse",
    "CMsgClientToGCSocialFeedPostMessageRequest": "ClientToGCSocialFeedPostMessageRequest",
    "CMsgGCToClientSocialFeedPostMessageResponse": "GCToClientSocialFeedPostMessageResponse",
    # matches
    "CMsgDOTAMatchmakingStatsRequest": "MatchmakingStatsRequest",
    "CMsgDOTAMatchmakingStatsResponse": "MatchmakingStatsResponse",
    "CMsgGCMatchDetailsRequest": "MatchDetailsRequest",
    "CMsgGCMatchDetailsResponse": "MatchDetailsResponse",
    "CMsgDOTAGetPlayerMatchHistory": "GetPlayerMatchHistory",
    "CMsgDOTAGetPlayerMatchHistoryResponse": "GetPlayerMatchHistoryResponse",
    "CMsgClientToGCMatchesMinimalRequest": "ClientToGCMatchesMinimalRequest",
    "CMsgClientToGCMatchesMinimalResponse": "ClientToGCMatchesMinimalResponse",
    "CMsgClientToGCFindTopSourceTVGames": "ClientToGCFindTopSourceTVGames",
    "CMsgGCToClientFindTopSourceTVGamesResponse": "GCToClientFindTopSourceTVGamesResponse",
    "CMsgSpectateFriendGame": "SpectateFriendGame",
    "CMsgSpectateFriendGameResponse": "SpectateFriendGameResponse",
}

# Which module the types of each .proto file go to.
MODULES: Final = {
    "base_gcmessages.proto": "base",
    "dota_gcmessages_client.proto": "client_messages",
    "dota_gcmessages_client_watch.proto": "watch",
    "dota_gcmessages_common.proto": "common",
    "dota_shared_enums.proto": "shared_enums",
    "events.proto": "shared_enums",
    "gcsdk_gcmessages.proto": "sdk",
    "steammessages.proto": "sdk",
}

# The enums ``EMsg`` is made of and their .proto files.
EMSG_ENUMS: Final = {
    "EGCBaseClientMsg": "gcsystemmsgs.proto",
    "EDOTAGCMsg": "dota_gcmessages_msgid.proto",
}

# .proto files to compile, protoc finds the ones they import.
ENTRY_FILES: Final = (
    "dota_gcmessages_client.proto",
    "dota_gcmessages_client_watch.proto",
    "gcsdk_gcmessages.proto",
    *EMSG_ENUMS.values(),
)

# Fields that aren't worth the types they would pull in.
SKIPPED_FIELDS: Final = {
    "CMsgClientWelcome.steam_learn_server_info",
}

# Exceptions to the naming rules in ``class_name`` and ``member_names``.
CLASS_NAMES: Final = {
    "CMatchAdditionalUnitInventory": "AdditionalUnitInventory",
    "CMatchHeroSelectEvent": "HeroSelectEvent",
    "CMatchPlayerAbilityUpgrade": "AbilityUpgrade",
    "CMatchPlayerPermanentBuff": "PermanentBuff",
    "CMsgDOTAMatch.BroadcasterChannel": "BroadcasterChannel",
    "CMsgDOTAMatch.BroadcasterInfo": "BroadcasterInfo",
    "CMsgDOTAMatch.Coach": "Coach",
    "CMsgDOTAMatch.CustomGameData": "CustomGameData",
    "CMsgDOTAMatch.Player": "Player",
    "CMsgDOTAMatch.Player.HeroDamageReceived": "HeroDamageReceived",
    "CMsgDOTAMatch.Player.HeroDamageType": "HeroDamageType",
    "CMsgDOTAMatch.ReplayState": "ReplayState",
    "DOTA_GC_TEAM": "Team",
}
FIELD_NAMES: Final = {
    # `result` is a property of every message in this library, it reads `eresult`
    "CMsgGCMatchDetailsResponse.result": "eresult",
    "CMsgProfileResponse.result": "eresult",
    "CMsgGCToClientRankResponse.result": "result_enum",
}
MEMBER_NAMES: Final = {
    "DOTA_GAMEMODE_AP": "AllPick",
    "DOTA_GAMEMODE_CM": "CaptainsMode",
    "DOTA_GAMEMODE_RD": "RandomDraft",
    "DOTA_GAMEMODE_SD": "SingleDraft",
    "DOTA_GAMEMODE_AR": "AllRandom",
    "DOTA_GAMEMODE_HW": "Diretide",
    "DOTA_GAMEMODE_REVERSE_CM": "ReverseCaptainsMode",
    "DOTA_GAMEMODE_XMAS": "Frostivus",
    "DOTA_GAMEMODE_MO": "MidOnly",
    "DOTA_GAMEMODE_LP": "LeastPlayed",
    "DOTA_GAMEMODE_POOL1": "NewPlayerMode",
    "DOTA_GAMEMODE_FH": "CompendiumMatch",
    "DOTA_GAMEMODE_CD": "CaptainsDraft",
    "DOTA_GAMEMODE_BD": "BalancedDraft",
    "DOTA_GAMEMODE_ARDM": "AllRandomDeathMatch",
    "DOTA_GAMEMODE_1V1MID": "Mid1v1",
    "DOTA_GC_TEAM_NOTEAM": "NoTeam",
    "EVENT_ID_10TH_ANNIVERSARY": "TenthAnniversary",
    "k_EMatchOutcome_RadVictory": "RadiantVictory",
}

# Names the base classes of the messages already use.
RESERVED_FIELD_NAMES: Final = {"header", "result", "parse", "MSG", "UM_NAME", "APP_ID"}

# Valve's copy of descriptor.proto has its own options under numbers that protobuf has since given to other options,
# so a modern protoc fails on them. They mean nothing for the generated code, so move them to unused numbers.
VALVE_OPTIONS: Final = {"boxed_type": 990, "synthetic_default": 991, "additional_includes": 992}

INT_TYPES: Final = [f"{prefix}{size}" for prefix in ("int", "uint", "sint", "fixed", "sfixed") for size in (32, 64)]
PYTHON_TYPES: Final = dict.fromkeys(INT_TYPES, "int") | {
    "float": "float",
    "double": "float",
    "bool": "bool",
    "string": "str",
    "bytes": "bytes",
}


class ProtoType(NamedTuple):
    """A message or an enum from the .proto files."""

    file: str
    path: tuple[str, ...]
    """Names of the messages it's nested in and its own name."""
    descriptor: DescriptorProto | EnumDescriptorProto

    @property
    def proto_name(self) -> str:
        return ".".join(self.path)

    @property
    def is_enum(self) -> bool:
        return self.descriptor.DESCRIPTOR.name == "EnumDescriptorProto"


# Getting the .proto files


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "steam.py protobuf updater"})
    for attempts_left in (2, 1, 0):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read()
        except urllib.error.HTTPError:
            raise  # e.g. there is no such commit, trying again won't help
        except OSError:
            if not attempts_left:
                raise
    raise AssertionError("unreachable")


def resolve_commit(ref: str) -> str:
    """Return the last commit that changed the Dota 2 files as of ``ref``."""
    query = urllib.parse.urlencode({"sha": ref, "path": "dota2", "per_page": 1})
    commits = json.loads(download(f"https://api.github.com/repos/{REPOSITORY}/commits?{query}"))
    if not commits:
        raise RuntimeError(f"No commits with Dota 2 files at {ref!r}")
    return commits[0]["sha"]


def current_commit() -> str:
    """Return the commit the current files were generated from."""
    match = re.search(rf"{REPOSITORY}@(\w+)", EMSG_FILE.read_text("utf-8"))
    if match is None:
        raise RuntimeError("The current files don't say which commit they are from, pass one, e.g. master")
    return match[1]


def download_protos(commit: str, directory: Path) -> None:
    """Download the Dota 2 ``.proto`` files and make them compile with a modern protoc."""
    archive = download(f"https://codeload.github.com/{REPOSITORY}/tar.gz/{commit}")
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar:
            _, _, name = member.name.partition("/")  # everything is in a "Protobufs-<commit>" folder
            file = tar.extractfile(member) if name.startswith("dota2/") and name.endswith(".proto") else None
            if file is None:
                continue
            text = file.read().decode()
            if name.endswith("google/protobuf/descriptor.proto"):
                for option, number in VALVE_OPTIONS.items():
                    text = re.sub(rf"(\b{option} = )\d+;", rf"\g<1>{number};", text)
            if not re.search(r"^syntax\b", text, re.MULTILINE):
                text = f'syntax = "proto2";\n{text}'  # it's the default, but protoc warns about files without it
            path = directory / name.removeprefix("dota2/")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode())


def compile_protos(directory: Path) -> FileDescriptorSet:
    output = directory / "descriptors.pb"
    arguments = [
        "protoc",
        f"-I{directory}",
        f"-I{Path(grpc_tools.__file__).parent / '_proto'}",
        "--include_imports",
        f"--descriptor_set_out={output}",
        *ENTRY_FILES,
    ]
    if protoc.main(arguments) != 0:
        raise RuntimeError("protoc failed, see its output above")
    return FileDescriptorSet.FromString(output.read_bytes())


# Naming


def class_name(type: ProtoType) -> str:
    """Return the Python name, e.g. ``CMsgDOTAProfileCard.Slot`` -> ``ProfileCardSlot``."""
    if name := CLASS_NAMES.get(type.proto_name):
        return name
    if len(type.path) > 1:
        return class_name(type._replace(path=type.path[:-1])) + type.path[-1]
    name = re.sub(r"^(CMsg|C(?=[A-Z])|(?=DOTA))(GC(?!To[A-Z])|DOTA_?)?", "", type.path[0])
    return name.replace("_", "")


def pascal_case(text: str) -> str:
    """Turn ``"HAVE_SESSION"`` into ``"HaveSession"``."""
    return "".join(word.capitalize() for word in text.split("_"))


def member_names(type: ProtoType) -> dict[str, int]:
    """Return ``{name: value}`` of an enum, without the prefix its members share."""
    members = {value.name: value.number for value in type.descriptor.value}
    prefix, underscore, _ = os.path.commonprefix(list(members)).rpartition("_")  # noqa: RUF071 # not paths
    stripped = {name: name.removeprefix(prefix + underscore) for name in members}
    if all(re.match("e[A-Z]", name) for name in stripped.values()):  # e.g. `k_eSuccess`
        stripped = {name: short[1:] for name, short in stripped.items()}
    if all(name == name.upper() for name in stripped.values()):
        stripped = {name: pascal_case(short) for name, short in stripped.items()}

    result: dict[str, int] = {}
    for name, value in members.items():
        short = MEMBER_NAMES.get(name) or stripped[name].replace("_", "")
        add_unique(result, "NONE" if short == "None" else short, value, type.proto_name)
    return result


def emsg_name(name: str) -> str:
    """Return the ``EMsg`` member, e.g. ``k_EMsgGCMatchDetailsRequest`` -> ``MatchDetailsRequest``."""
    return re.sub(r"^k_EMsg(GC(?![Tt]o[A-Z])_?|DOTA(?!Base))?", "", name)


def add_unique(members: dict[str, int], name: str, value: int, owner: str) -> None:
    if not name.isidentifier() or keyword.iskeyword(name):
        raise ValueError(f"{name!r} in {owner} isn't a valid name, add a better one to MEMBER_NAMES")
    if name in members:
        raise ValueError(f"{owner} has several members called {name!r}, add one of them to MEMBER_NAMES")
    members[name] = value


# Generating the code


def walk_types(files: FileDescriptorSet) -> Iterator[tuple[str, ProtoType]]:
    """Yield every type with its full name, e.g. ``.CMsgDOTAMatch.Player``, parents before nested types."""

    def walk(
        file: str, parents: tuple[str, ...], messages: Iterable[DescriptorProto]
    ) -> Iterator[tuple[str, ProtoType]]:
        for message in messages:
            path = (*parents, message.name)
            yield f".{'.'.join(path)}", ProtoType(file, path, message)
            for enum in message.enum_type:
                yield f".{'.'.join(path)}.{enum.name}", ProtoType(file, (*path, enum.name), enum)
            yield from walk(file, path, message.nested_type)

    for file in files.file:
        if file.package:
            continue  # only google's own files have one
        for enum in file.enum_type:
            yield f".{enum.name}", ProtoType(file.name, (enum.name,), enum)
        yield from walk(file.name, (), file.message_type)


def used_fields(type: ProtoType) -> list[FieldDescriptorProto]:
    if type.is_enum:
        return []
    return [field for field in type.descriptor.field if f"{type.proto_name}.{field.name}" not in SKIPPED_FIELDS]


def collect(types: dict[str, ProtoType]) -> list[ProtoType]:
    """Return ``MESSAGES`` and all the types their fields need, in the order of the .proto files."""
    queue = [f".{name}" for name in MESSAGES]
    if missing := [name for name in queue if name not in types]:
        raise ValueError(f"Valve removed or renamed {', '.join(missing)}")
    needed = set(queue)
    while queue:
        for field in used_fields(types[queue.pop()]):
            if field.type_name and field.type_name not in needed:
                needed.add(field.type_name)
                queue.append(field.type_name)
    return [type for name, type in types.items() if name in needed]


def render_field(owner: ProtoType, field: FieldDescriptorProto, types: dict[str, ProtoType]) -> str:
    full_name = f"{owner.proto_name}.{field.name}"
    name = FIELD_NAMES.get(full_name, field.name)
    if keyword.iskeyword(name) or name in RESERVED_FIELD_NAMES:
        raise ValueError(f"{full_name} can't be a field name, add a better one to FIELD_NAMES")

    kind = FieldDescriptorProto.Type.Name(field.type).removeprefix("TYPE_").lower()
    if kind in {"message", "enum"}:
        annotation = class_name(types[field.type_name])
    elif kind in PYTHON_TYPES:
        annotation = PYTHON_TYPES[kind]
    else:
        raise NotImplementedError(f"{full_name} is a {kind}, the script doesn't support them yet")
    if field.HasField("oneof_index"):
        raise NotImplementedError(f"{full_name} is in a oneof, the script doesn't support them yet")

    if field.label == FieldDescriptorProto.LABEL_REPEATED:
        annotation = f"list[{annotation}]"
    return f"    {name}: {annotation} = betterproto.{kind}_field({field.number})"


def render_type(type: ProtoType, types: dict[str, ProtoType]) -> str:
    name = class_name(type)
    if type.is_enum:
        lines = [f"class {name}(betterproto.Enum):"]
        lines += [f"    {member} = {value}" for member, value in member_names(type).items()]
        return "\n".join(lines)

    if type.descriptor.options.map_entry:
        raise NotImplementedError(f"{type.proto_name} is a map, the script doesn't support them yet")
    if emsg := MESSAGES.get(type.proto_name):
        bases = f"GCProtobufMessage, msg=EMsg.{emsg}"
        line = f"class {name}({bases}):"
        lines = [line] if len(line) <= LINE_LENGTH else [f"class {name}(", f"    {bases}", "):"]
    else:
        lines = ["@dataclass(eq=False, repr=False)", f"class {name}(betterproto.Message):"]
    lines += [render_field(type, field, types) for field in used_fields(type)] or ["    pass"]
    return "\n".join(lines)


def render_import(module: str, names: Iterable[str]) -> str:
    names = sorted(names)
    line = f"from .{module} import {', '.join(names)}"
    if len(line) <= LINE_LENGTH:
        return line
    return "\n".join([f"from .{module} import (", *(f"    {name}," for name in names), ")"])


def render_header(commit: str, files: Iterable[str]) -> str:
    return (
        '"""Licensed under The MIT License (MIT) - Copyright (c) 2020-present James H-B. See LICENSE\n\n'
        "Generated by ``scripts/update_dota2_protobufs.py``, don't edit it by hand.\n\n"
        f"Source: {REPOSITORY}@{commit}\n"
        f"Files: {', '.join(files)}\n"
        '"""\n\n'
    )


def render_module(module: str, module_types: list[ProtoType], types: dict[str, ProtoType], commit: str) -> str:
    names = [class_name(type) for type in module_types]
    if duplicates := {name for name in names if names.count(name) > 1}:
        raise ValueError(f"Several types in {module} are called {', '.join(duplicates)}, add them to CLASS_NAMES")

    imports: defaultdict[str, set[str]] = defaultdict(set)
    for type in module_types:
        for field in used_fields(type):
            if field.type_name and (source := MODULES[types[field.type_name].file]) != module:
                imports[source].add(class_name(types[field.type_name]))

    blocks = ["from __future__ import annotations"]
    if any(not type.is_enum and type.proto_name not in MESSAGES for type in module_types):
        blocks.append("from dataclasses import dataclass")
    blocks.append("import betterproto")
    local: list[str] = []
    if any(type.proto_name in MESSAGES for type in module_types):
        local += ["from ....protobufs.msg import GCProtobufMessage", "from ..enums import EMsg"]
    local += [render_import(source, imported) for source, imported in sorted(imports.items())]
    if local:
        blocks.append("\n".join(local))

    header = render_header(commit, sorted({type.file for type in module_types}))
    if imports:
        # betterproto resolves the annotations at runtime, so the imports can't go under TYPE_CHECKING
        header += "# ruff: noqa: TC001\n\n"
    classes = [render_type(type, types) for type in module_types]
    return header + "\n\n".join(blocks) + "\n\n\n" + "\n\n\n".join(classes) + "\n"


def render_modules(types: dict[str, ProtoType], commit: str) -> dict[Path, str]:
    """Make the sources of the modules in ``protobufs``."""
    by_module: defaultdict[str, list[ProtoType]] = defaultdict(list)
    for type in collect(types):
        if type.file not in MODULES:
            raise ValueError(f"{type.proto_name} is in {type.file}, add this file to MODULES")
        by_module[MODULES[type.file]].append(type)
    return {
        PROTOBUFS / f"{module}.py": render_module(module, module_types, types, commit)
        for module, module_types in sorted(by_module.items())
    }


def render_emsg(types: dict[str, ProtoType], commit: str) -> str:
    members: dict[str, int] = {}
    blocks: list[str] = []
    for enum, file in EMSG_ENUMS.items():
        lines = [f"    # {enum} - source: {file}"]
        for value in types[f".{enum}"].descriptor.value:
            name = emsg_name(value.name)
            add_unique(members, name, value.number, "EMsg")
            lines.append(f"    {name} = {value.number}")
        blocks.append("\n".join(lines))
    if unknown := set(MESSAGES.values()) - members.keys():
        raise ValueError(f"EMsg doesn't have {', '.join(sorted(unknown))}")
    return (
        render_header(commit, EMSG_ENUMS.values())
        + "from __future__ import annotations\n\nfrom ....enums import IntEnum\n\n"
        + '__all__ = ("EMsg",)\n\n\nclass EMsg(IntEnum):\n'
        + "\n\n".join(blocks)
        + "\n"
    )


# Summary


def parse_classes(source: str) -> dict[str, dict[str, str]]:
    """Return ``{class: {field or member: its definition}}`` of a generated module."""
    result: dict[str, dict[str, str]] = {}
    fields: dict[str, str] = {}
    for line in source.split("\n"):
        if match := re.match(r"class (\w+)\(", line):
            fields = result[match[1]] = {}
        elif match := re.match(r"    (\w+)(?:: | = )(.+)", line):
            fields[match[1]] = match[2].replace("betterproto.", "")
    return result


def summarize(old: str, new: str) -> Iterator[str]:
    """Describe the differences between two versions of a module."""
    old_classes, new_classes = parse_classes(old), parse_classes(new)
    for name, old_fields in old_classes.items():
        if name not in new_classes:
            yield f"- Removed `{name}`"
            continue
        fields = new_classes[name]
        for field, definition in old_fields.items():
            if field not in fields:
                yield f"- Removed `{name}.{field}`: `{definition}`"
            elif fields[field] != definition:
                yield f"- Changed `{name}.{field}`: `{definition}` -> `{fields[field]}`"
        for field, definition in fields.items():
            if field not in old_fields:
                yield f"- Added `{name}.{field}`: `{definition}`"
    for name in new_classes:
        if name not in old_classes:
            yield f"- Added `{name}`"


def main() -> None:
    commit = resolve_commit(sys.argv[1]) if len(sys.argv) > 1 else current_commit()
    with tempfile.TemporaryDirectory() as directory:
        download_protos(commit, Path(directory))
        types = dict(walk_types(compile_protos(Path(directory))))

    # nothing is written unless everything could be generated
    sources = render_modules(types, commit) | {EMSG_FILE: render_emsg(types, commit)}
    for path, source in sources.items():
        compile(source, str(path), "exec")

    for path, source in sources.items():
        old = path.read_bytes().decode() if path.exists() else ""
        if changes := list(summarize(old, source)):
            sys.stdout.write(f"### {path.stem}\n\n" + "\n".join(changes) + "\n\n")
        if source != old:
            path.write_bytes(source.encode())


if __name__ == "__main__":
    main()
