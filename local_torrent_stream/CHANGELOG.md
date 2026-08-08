# Changelog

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
