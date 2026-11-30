import hashlib
import logging
from types import SimpleNamespace

import pytest

from droppedneedle_plugin import DownloadFailure, EnqueueRequest
from plugin import QBittorrent

from test_enqueue_ref import TORRENT
from test_plugin import FakeQBit


@pytest.fixture
def setup(tmp_path):
    qbit = FakeQBit()
    ctx = SimpleNamespace(
        settings={"url": "http://qb:8080", "username": "u", "password": "p", "downloads_dir": str(tmp_path)},
        http=SimpleNamespace(request=qbit.request, post=lambda url, **kw: qbit.request("POST", url, **kw)),
        logger=logging.getLogger("test"),
        data_dir=tmp_path,
    )
    return QBittorrent(ctx), qbit, tmp_path


def _request(payload, task_id="t1"):
    return EnqueueRequest(task_id=task_id, source="plugin:qbittorrent", payload=payload)


def _add_call(qbit):
    return next(c for c in qbit.calls if c[1] == "torrents/add")[2]


async def test_local_torrent_path_is_uploaded(setup):
    plugin, qbit, tmp_path = setup
    path = tmp_path / "release.torrent"
    path.write_bytes(TORRENT)

    handle = await plugin.enqueue(_request(str(path)))

    add = _add_call(qbit)
    assert TORRENT in add["_file"]
    assert add["category"] == "music"
    assert add["tags"] == "droppedneedle-t1"
    assert add["_headers"]["Content-Type"].startswith("multipart/form-data")
    assert "urls" not in add
    assert (await plugin._find(handle))["hash"] == "a" * 40


async def test_relative_torrent_path_is_read_from_data_dir(setup):
    plugin, qbit, tmp_path = setup
    (tmp_path / "release.torrent").write_bytes(TORRENT)

    await plugin.enqueue(_request("release.torrent"))

    assert TORRENT in _add_call(qbit)["_file"]


async def test_file_url_torrent_is_uploaded(setup):
    plugin, qbit, tmp_path = setup
    path = tmp_path / "my release.torrent"
    path.write_bytes(TORRENT)

    await plugin.enqueue(_request(path.as_uri()))

    assert TORRENT in _add_call(qbit)["_file"]


async def test_torrent_url_stays_a_url(setup):
    plugin, qbit, _ = setup
    url = "http://indexer.test/download/a.torrent"

    await plugin.enqueue(_request(url))

    add = _add_call(qbit)
    assert add["urls"] == url
    assert "_file" not in add


async def test_missing_torrent_file_is_local_failure(setup):
    plugin, qbit, tmp_path = setup
    with pytest.raises(DownloadFailure) as err:
        await plugin.enqueue(_request(str(tmp_path / "gone.torrent")))
    assert err.value.fault == "local"


async def test_invalid_torrent_file_is_source_failure(setup):
    plugin, qbit, tmp_path = setup
    path = tmp_path / "broken.torrent"
    path.write_bytes(b"<html>not a torrent</html>")
    with pytest.raises(DownloadFailure) as err:
        await plugin.enqueue(_request(str(path)))
    assert err.value.fault == "source"


async def test_existing_torrent_is_adopted_by_info_hash(setup):
    plugin, qbit, tmp_path = setup
    path = tmp_path / "release.torrent"
    path.write_bytes(TORRENT)
    info_hash = hashlib.sha1(b"d6:lengthi3e4:name1:xe").hexdigest()
    qbit.torrents[info_hash] = {"hash": info_hash, "state": "uploading", "progress": 1.0, "tags": "", "category": ""}
    qbit.add_result = "Fails."

    handle = await plugin.enqueue(_request(str(path)))

    assert qbit.torrents[info_hash]["category"] == "music"
    assert (await plugin._find(handle))["hash"] == info_hash
