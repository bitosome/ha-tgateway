# tGateway changelog

## 0.4.0

- Pause torrent payload transfers after the last playback stream has been idle for `stream_idle_timeout_seconds`.
- Resume downloads automatically when playback starts again.
- Keep downloads active while any concurrent viewer is still streaming.
- Pause metadata-ready torrents until a player actually requests content.

## 0.3.1

- Renamed the application to tGateway across Home Assistant, the web UI, API and Stremio metadata, container labels, and documentation.

## 0.3.0

- Added persistent cache-size and inactive-retention controls to the Ingress web UI.
- Apply cleanup immediately after saving storage settings.
- Documented the automatic 15-minute expiry and least-recently-played eviction policy.

## 0.2.1

- Fixed zero-byte playback responses by mapping file offsets through libtorrent's `torrent_info` API.
- Restored range streaming for selected episodes in multi-file torrent packs.

## 0.2.0

- Added a responsive Home Assistant Ingress web UI.
- Added live torrent progress, transfer rates, peer counts, and cache usage.
- Added UI actions for adding torrents, removing torrents, and running cleanup.
- Added signed Stremio manifest generation with copy and install actions.
- Added the CORS response required by Stremio add-on clients.
- Synchronized the runtime and container version metadata with the add-on version.

## 0.1.1

- Fix startup with libtorrent 2.0 by configuring PEX as a session extension instead of an invalid settings key.
- Preserve `enable_pex: false` by loading only the metadata and smart-ban extensions.
- Remove deprecated `build.yaml`; current Home Assistant builds use the Dockerfile directly.

## 0.1.0

- Initial libtorrent engine with persistent state and best-effort fast-resume.
- HTTP Range/HEAD streaming with seek-aware piece deadlines and read-ahead.
- Deterministic multi-file episode selection with ambiguity diagnostics.
- Authenticated torrent API, signed playback links, cleanup, and SSRF controls.
- Stremio adapter backed by AIOStreams 2.32.1's supported Search API.
