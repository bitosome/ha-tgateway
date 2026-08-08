# tGateway

tGateway is a Home Assistant OS custom add-on that turns user-authorized BitTorrent content into seekable HTTP media streams. It is designed as a local fallback behind AIOStreams: cached debrid URLs pass through unchanged, while P2P/uncached results are resolved by libtorrent and served with HTTP byte ranges. Torrent payload downloads run only while playback is active and pause automatically when the stream session ends.

See [the add-on documentation](local_torrent_stream/DOCS.md), [architecture](docs/ARCHITECTURE.md), and [AIOStreams 2.32.1 integration report](docs/AIOSTREAMS_INTEGRATION.md).

Only use torrents you are legally authorized to access.
