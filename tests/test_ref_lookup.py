import json
import logging
from types import SimpleNamespace

import pytest

from droppedneedle_plugin import DownloadFailure, EnqueueRequest, Response
from plugin import QBittorrent, REF_CACHE_KEY, _ref_key, encode_ref

from test_enqueue_ref import TORRENT
from test_plugin import FakeQBit


def release(**overrides):
    found = {
        "title": "Artist - Album FLAC",
        "guid": "g1",
        "indexerId": 4,
        "size": 300,
        "seeders": 10,
        "protocol": "torrent",
        "downloadUrl": "http://prowlarr:9696/4/download?link=fresh",
    }
    found.update(overrides)
    return found


class FakeProwlarr:
    def __init__(self, releases=None, handler=None):
        self.releases = list(releases or [])
        self.handler = handler
        self.searches = []
        self.gets = []

    async def get(self, url, **kwargs):
        self.gets.append((url, kwargs))
        if self.handler:
            return await self.handler(url, kwargs)
        if url.endswith("/api/v1/search"):
            self.searches.append(kwargs.get("params") or {})
            return Response(200, {}, json.dumps(self.releases).encode(), url)
        return Response(200, {}, TORRENT, url)


@pytest.fixture
def env(tmp_path):
    qbit = FakeQBit()
    prowlarr = FakeProwlarr()
    state = {}

    async def state_get(key):
        return state.get(key)

    async def state_set(key, value):
        state[key] = value

    ctx = SimpleNamespace(
        settings={
            "url": "http://qb:8080",
            "username": "u",
            "password": "p",
            "downloads_dir": str(tmp_path),
            "prowlarr_url": "http://prowlarr:9696",
            "prowlarr_api_key": "k",
        },
        http=SimpleNamespace(
            get=prowlarr.get, request=qbit.request, post=lambda url, **kw: qbit.request("POST", url, **kw)
        ),
        logger=logging.getLogger("test"),
        data_dir=tmp_path,
        state_get=state_get,
        state_set=state_set,
    )
    return QBittorrent(ctx), qbit, prowlarr, state


async def _enqueue(plugin, payload):
    return await plugin.enqueue(EnqueueRequest(task_id="t1", source="plugin:qbittorrent", payload=payload))


async def test_search_remembers_download_link(env):
    plugin, qbit, prowlarr, state = env
    prowlarr.releases = [release()]

    found = await plugin.search_album("Artist", "Album")

    payload = found[0].plugin.payload
    assert payload.startswith("prowlarr:")
    assert json.loads(state[REF_CACHE_KEY]) == {_ref_key(payload): release()["downloadUrl"]}


async def test_release_gone_from_search_uses_remembered_link(env):
    plugin, qbit, prowlarr, state = env
    prowlarr.releases = [release()]
    found = await plugin.search_album("Artist", "Album")
    payload = found[0].plugin.payload

    prowlarr.releases = []  # the release drops out of Prowlarr's search
    before = len(prowlarr.searches)

    await _enqueue(plugin, payload)

    assert len(prowlarr.searches) == before  # no re-search was needed
    assert prowlarr.gets[-1][0] == release()["downloadUrl"]
    add = next(c for c in qbit.calls if c[1] == "torrents/add")[2]
    assert TORRENT in add["_file"]


async def test_stale_link_falls_back_to_fresh_search(env):
    plugin, qbit, prowlarr, state = env
    download = None
    stale = "http://prowlarr:9696/4/download?link=stale"

    async def handler(url, kwargs):
        if "stale" in url:
            return Response(404, {}, b"gone", url)
        if url.endswith("/api/v1/search"):
            prowlarr.searches.append(kwargs.get("params") or {})
            return Response(200, {}, json.dumps([download]).encode(), url)
        return Response(200, {}, TORRENT, url)

    prowlarr.handler = handler
    download = release(downloadUrl="http://prowlarr:9696/4/download?link=fresh2")
    found = await plugin.search_album("Artist", "Album")
    payload = found[0].plugin.payload
    state[REF_CACHE_KEY] = json.dumps({_ref_key(payload): stale})
    first_get = len(prowlarr.gets)

    await _enqueue(plugin, payload)

    assert prowlarr.gets[first_get][0] == stale
    assert prowlarr.gets[-1][0] == download["downloadUrl"]
    assert json.loads(state[REF_CACHE_KEY])[_ref_key(payload)] == download["downloadUrl"]


async def test_changed_guid_and_title_still_matches_by_release_hash(env):
    plugin, qbit, prowlarr, state = env
    original = release(releaseHash="rh-1")
    prowlarr.releases = [original]
    payload = (await plugin.search_album("Artist", "Album"))[0].plugin.payload

    prowlarr.releases = [
        release(
            title="Artist - Album (2020) [FLAC]",
            guid="different-guid",
            releaseHash="rh-1",
            downloadUrl="http://prowlarr:9696/4/download?link=again",
        )
    ]

    await _enqueue(plugin, payload)

    add = next(c for c in qbit.calls if c[1] == "torrents/add")[2]
    assert TORRENT in add["_file"]


async def test_nothing_matching_still_fails_as_source(env):
    plugin, qbit, prowlarr, state = env
    prowlarr.releases = [release()]
    payload = (await plugin.search_album("Artist", "Album"))[0].plugin.payload
    state.clear()
    prowlarr.releases = [release(title="Someone Else - Different", guid="g2")]

    with pytest.raises(DownloadFailure) as err:
        await _enqueue(plugin, payload)

    assert err.value.fault == "source"
    assert "no remembered download link" in str(err.value)
