from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import aiohttp
import pytest

from steam import manifest as manifest_module
from steam.errors import HTTPException
from steam.manifest import ManifestPath
from steam.protobufs.content_manifest import PayloadFileMappingChunkData
from steam.state import ConnectionState

CONTENT = bytes(range(256)) * 4  # 1024 bytes
CHUNK_SIZE = 100  # chunks: [0, 100), [100, 200), ..., [1000, 1024)


class FakeServer:
    def __init__(self, chunks: dict[str, bytes]) -> None:
        self.chunks = chunks
        self.requested: list[str] = []

    async def get(self, path: str) -> bytes:
        self.requested.append(path)
        return self.chunks[path.rsplit("/", 1)[-1]]


def fake_path(*, key: bytes | None = b"key", directory: bool = False) -> tuple[Any, FakeServer]:
    chunks: list[PayloadFileMappingChunkData] = []
    data: dict[str, bytes] = {}
    for start in range(0, len(CONTENT), CHUNK_SIZE):
        piece = CONTENT[start : start + CHUNK_SIZE]
        sha = start.to_bytes(20, "big")
        chunks.append(PayloadFileMappingChunkData(sha=sha, offset=start, cb_original=len(piece)))
        data[sha.hex()] = piece
    server = FakeServer(data)
    path = SimpleNamespace(
        _manifest=SimpleNamespace(_key=key, server=server, depot_id=373301),
        size=len(CONTENT),
        chunks=chunks,
        is_dir=lambda: directory,
    )
    return path, server


@pytest.fixture(autouse=True)
def no_encryption(monkeypatch: pytest.MonkeyPatch) -> None:
    # The fake chunks are stored as plain bytes;
    monkeypatch.setattr(manifest_module.utils, "symmetric_decrypt", lambda data, key: data)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("offset", "size", "chunks_downloaded"),
    [
        (0, 10, 1),  # start of the first chunk
        (150, 20, 1),  # inside one chunk
        (190, 20, 2),  # across a chunk border
        (100, 100, 1),  # exactly one chunk
        (50, 500, 6),  # many chunks
        (1000, 100, 1),  # past the end: only what's there
        (0, 1024, 11),  # the whole file
    ],
)
async def test_read_range(offset: int, size: int, chunks_downloaded: int) -> None:
    path, server = fake_path()
    assert await ManifestPath.read_range(path, offset, size) == CONTENT[offset : offset + size]
    assert len(server.requested) == chunks_downloaded
    assert all(request.startswith("depot/373301/chunk/") for request in server.requested)


@pytest.mark.asyncio
@pytest.mark.parametrize(("offset", "size"), [(2000, 10), (10, 0)])
async def test_read_range_empty(offset: int, size: int) -> None:
    path, server = fake_path()
    assert await ManifestPath.read_range(path, offset, size) == b""
    assert server.requested == []


@pytest.mark.asyncio
async def test_read_range_errors() -> None:
    with pytest.raises(ValueError, match="negative"):
        await ManifestPath.read_range(fake_path()[0], -1, 10)
    with pytest.raises(RuntimeError, match="no key"):
        await ManifestPath.read_range(fake_path(key=None)[0], 0, 10)
    with pytest.raises(IsADirectoryError):
        await ManifestPath.read_range(fake_path(directory=True)[0], 0, 10)


def http_error(status: int) -> HTTPException:
    return HTTPException(cast("Any", SimpleNamespace(status=status, headers={}, reason="", method="GET", url="")), None)


class FakeContentServer:
    def __init__(self, name: str, result: object) -> None:
        self.url = name
        self.result = result
        self.calls = 0

    async def fetch_manifest(self, *args: object) -> object:
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def fake_state(*servers: FakeContentServer) -> Any:
    state = SimpleNamespace(_cs_servers=list(servers))

    async def cs_servers() -> list[FakeContentServer]:
        try:
            return state._cs_servers
        except AttributeError:
            state._cs_servers = [FakeContentServer("fresh", "fresh manifest")]
            return state._cs_servers

    state.cs_servers = cs_servers
    return state


async def fetch(state: Any) -> object:
    return await ConnectionState.fetch_manifest(state, cast("Any", 570), cast("Any", 1), cast("Any", 373301))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("Expecting protobuf payload"),
        aiohttp.ClientConnectionError("bad certificate"),
        TimeoutError(),
        http_error(503),
    ],
)
async def test_fetch_manifest_drops_broken_server(error: Exception) -> None:
    broken, good = FakeContentServer("broken", error), FakeContentServer("good", "manifest")
    state = fake_state(broken, good)
    assert await fetch(state) == "manifest"
    assert state._cs_servers == [good]


@pytest.mark.asyncio
async def test_fetch_manifest_keeps_server_on_client_error() -> None:
    missing, good = FakeContentServer("missing", http_error(404)), FakeContentServer("good", "manifest")
    state = fake_state(missing, good)
    assert await fetch(state) == "manifest"
    assert state._cs_servers == [missing, good]


@pytest.mark.asyncio
async def test_fetch_manifest_raises_last_error() -> None:
    error = http_error(403)
    state = fake_state(FakeContentServer("a", RuntimeError("bad")), FakeContentServer("b", error))
    with pytest.raises(HTTPException) as info:
        await fetch(state)
    assert info.value is error


@pytest.mark.asyncio
async def test_fetch_manifest_refetches_empty_list() -> None:
    assert await fetch(fake_state()) == "fresh manifest"


@pytest.mark.asyncio
async def test_fetch_manifest_does_not_swallow_steam_errors() -> None:
    # e.g. no access to the depot: every server would say the same
    state = fake_state(FakeContentServer("a", ValueError("denied")), FakeContentServer("b", "manifest"))
    with pytest.raises(ValueError, match="denied"):
        await fetch(state)
