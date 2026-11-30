# DroppedNeedle Prowlarr + qBittorrent plugin

A [DroppedNeedle](https://github.com/DroppedNeedle/DroppedNeedle) plugin
(`plugin:qbittorrent`) that:

1. **Searches** torrent indexers through Prowlarr (`indexer` capability).
2. **Sends** the chosen torrent or magnet link to qBittorrent, **always setting
   the category to `music`** (configurable; created if missing).
3. **Monitors** progress and completion, then hands the finished files to
   DroppedNeedle's normal import pipeline (`download_client` capability).

Results carry a score and a quality tier (`lossless`, `mp3_320`, ...) inferred
from the release title, so DroppedNeedle's own quality settings, score
thresholds and source priority decide what downloads automatically.

## Install

Paste this repository's URL into **Settings > Plugins**, or copy `plugin.toml`
and `plugin.py` into the server's plugins folder. Enable it and fill in the
settings.

| Setting | Meaning |
|---|---|
| Prowlarr URL / API key | Prowlarr address and key (Settings > General). Leave empty to use a different indexer plugin |
| Prowlarr categories | Newznab ids, default `3000` (Audio) |
| Minimum seeders | Default `1` |
| Allow 24-bit / hi-res releases | On or Off. On by default. Set to Off to skip 24-bit / hi-res FLAC releases |
| qBittorrent URL | Web UI address, e.g. `http://qbittorrent:8080` |
| API key | qBittorrent API key (Options > WebUI), sent as a Bearer token; no login needed. Overrides username/password |
| Username / Password | Web UI credentials (leave empty if auth is bypassed) |
| Category | Defaults to `music` |
| Downloads directory | Where DroppedNeedle sees qBittorrent's completed files. Finished files must be inside it |
| qBittorrent path | Only if qBittorrent sees that folder under a different path (e.g. `/downloads`) |
| When a download is discarded | `keep`, `remove` (default, torrent only) or `remove_with_files` |

## How it works

- Release titles naming 24-bit or hi-res audio (`FLAC 24-96`, `24bit`,
  `Hi-Res`, ...) are allowed by default. Set *Allow 24-bit / hi-res releases*
  to `false` to skip them. DroppedNeedle's plugin quality tier only
  distinguishes `lossless` from MP3 bands, so the plugin uses this title check
  to keep a 16-bit-only quality list from receiving 24-bit FLACs.
- Only torrent results (not usenet) are returned; the payload is the magnet
  link, or a stable reference to the release when the indexer only offers a
  `.torrent` file. The plugin remembers Prowlarr's short-lived download link
  for that reference at search time, so the release can still be grabbed if a
  later search no longer lists it. It fetches the `.torrent` itself and uploads
  it to qBittorrent, so qBittorrent never needs to reach Prowlarr and no API
  key is stored in a link. If a remembered link has expired, the plugin searches
  again and matches by release id/hash, title, indexer and size.
- Another indexer plugin can still feed this client: set its
  `target_source = "plugin:qbittorrent"` and put a magnet link, `.torrent` URL
  or a path to a local `.torrent` file in the result payload. Local paths may
  be absolute, relative to the plugin's data folder, or `file://` URLs; the
  plugin reads the file (up to 8 MiB) and uploads it to qBittorrent.
- Track-level search is not supported (torrents are albums).
- Each torrent gets a `droppedneedle-<task id>` tag, which is how later status
  calls find it. The plugin keeps no per-download state, only a small cache of
  Prowlarr download links in its plugin state.
- Folder mode: when the torrent finishes, the files qBittorrent reports are
  translated through the path mapping and handed to DroppedNeedle.
- Aborted downloads are deleted together with their partial files.

## Development

```bash
uv sync
uv run pytest
```

`vendor/droppedneedle_plugin.py` is a copy of the DroppedNeedle SDK for tests and
editor completion; DroppedNeedle provides the real one at runtime.

## Troubleshooting "no sources have this release"

The server log (tagged `plugin=qbittorrent`) shows, per search, the queries
sent to Prowlarr, how many raw results came back, and why results were
skipped (usenet, no link, too few seeders). Check that:

- the plugin card is healthy and `plugin:qbittorrent` is in the source priority list;
- Prowlarr answers in time (the host allows 35 s; disable slow indexers in Prowlarr);
- the same query returns results in Prowlarr's own search page.

Releases with no seeder count are kept; lower *Minimum seeders* to `0` for indexers that report zero.

### "Prowlarr no longer lists this release"

The plugin remembers Prowlarr's download link when it searches and uses it at
download time, even if the release drops out of a later search. If you still
see this error, the remembered link has expired or the release was removed
before this plugin searched for it (for example, a payload from another
indexer). The log lines `remembered Prowlarr link failed` and `Prowlarr lookup
failed` say which; run the search again to refresh the link.

### "has no automatic candidate"

DroppedNeedle re-runs the search itself and only downloads automatically a
release scoring at least `preflight_score_auto_accept` (0.70 by default) that
passes your quality, size and term settings. Releases between 0.50 and 0.70
are offered for a manual pick only. The log line `Prowlarr: ... best: ...`
lists the top scores; the plugin ignores edition tags like "(Deluxe Edition)",
accents, `&`/`and` and "The" when scoring, and marks down discographies.
A release that already failed for the same task is not retried.
