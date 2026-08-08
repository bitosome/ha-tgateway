# tGateway

tGateway is a local fallback for lawful/public-domain or otherwise user-authorized torrents. It does not replace AIOStreams or Prowlarr and does not transcode.

## Installation

1. In Home Assistant, open **Settings → Add-ons → Add-on Store → Repositories** and add `https://github.com/bitosome/ha-tgateway`. For local development, you can instead copy `local_torrent_stream` into the Home Assistant `/addons` directory.
2. In **Settings → Add-ons → Add-on Store**, add the repository, refresh, and install **tGateway**.
3. Set a long random `api_token`. Keep `auth_enabled: true`.
4. Set `public_base_url` to the tGateway URL your player can reach. Stremio requires HTTPS except on `127.0.0.1`; use a TLS reverse proxy for Stremio clients on other devices.
5. Set `aiostreams_url` to AIOStreams' direct internal/LAN URL, not its public configure-page URL. Set the configuration UUID and password used by AIOStreams' Search API.
6. Start the add-on. Enable Watchdog and auto-start.
7. Select **Open Web UI**, enter the public tGateway URL under **Create manifest**, and use **Copy URL** or **Open in Stremio**. The configured `public_base_url` is filled automatically.
8. As an API alternative, retrieve the adapter manifest URL with:

   ```bash
   curl -H 'Authorization: Bearer YOUR_TOKEN' \
     http://192.168.0.13:8099/api/integration
   ```

9. Install the returned `stremioManifestUrl` in Fusion/Stremio. Remove or disable the old direct AIOStreams manifest in Fusion to avoid duplicate lists.

Home Assistant now calls these add-ons "apps" in current developer documentation; Supervisor continues to support existing add-on repository/config conventions. `/data` is persistent and included in add-on backups.

## Web UI

Home Assistant Ingress exposes a responsive dashboard through **Open Web UI**. It shows live torrent progress, aggregate transfer rates, peers, seeds, active streams, and cache usage. You can add a magnet link, info hash, or authorized torrent URL; remove inactive torrents; run cleanup; configure the maximum cache and inactive retention period; and generate the private Stremio manifest URL.

Automatic cleanup runs every 15 minutes. Torrents with no active stream are removed after the configured retention period. If the cache is over its configured limit, the least-recently-played inactive torrents are removed until usage is within the limit. Active streams are never evicted. Saving storage settings in the web UI also runs cleanup immediately, and these persistent UI values take precedence over `max_cache_gb` and `cleanup_after_hours` from the add-on Configuration tab.

tGateway also stops network transfer without deleting the torrent when playback ends. It pauses the torrent after the last HTTP stream has been idle for `stream_idle_timeout_seconds` (30 seconds by default), which groups Stremio's consecutive range requests into one playback session. A new request cancels the pending pause or resumes the torrent automatically. Concurrent viewers are tracked independently, so one viewer disconnecting cannot pause another viewer's stream. Torrents remain available for later playback until the normal cleanup policy removes them.

Home Assistant authenticates the Ingress UI. UI management routes only accept traffic from the Ingress proxy or container loopback. The separately exposed tGateway API continues to require `api_token` when authentication is enabled.

Treat the generated manifest URL as a secret: it contains a derived access token for the Stremio adapter. Stremio add-on clients receive the required CORS header on adapter routes.

## Required AIOStreams change

The inspected local export globally sets `excludeUncached: true`, Comet P2P off, and MediaFusion cached-only. Those settings prevent fallback candidates reaching the Search API.

In the AIOStreams configuration UI:

1. Keep Real-Debrid enabled and keep `cached` first in sorting.
2. Under cache/uncached filtering, allow uncached results globally or narrowly for the Prowlarr/add-ons intended for local fallback.
3. Enable P2P output on selected upstream add-ons where available.
4. Keep existing Russian/language, resolution, quality, matching, deduplication, and result-limit rules.
5. Save the configuration used by the UUID/password supplied to tGateway.

Do not add this adapter back into the same AIOStreams configuration as a custom source: that would recurse. Fusion installs the adapter; the adapter calls AIOStreams' supported Search API.

## Recommended configuration

```yaml
port: 8099
bind_interface: 0.0.0.0
public_base_url: https://torrent.example.com
download_path: /data/torrents
max_cache_gb: 50
max_active_torrents: 5
cleanup_after_hours: 24
initial_buffer_mb: 48
read_ahead_mb: 192
seek_buffer_mb: 24
upload_rate_limit_kbps: 0
download_rate_limit_kbps: 0
max_connections: 200
enable_dht: true
enable_lsd: true
enable_pex: true
auth_enabled: true
api_token: use-a-long-random-value
aiostreams_url: http://AIOSTREAMS-DIRECT-HOST:PORT
aiostreams_uuid: your-configuration-uuid
aiostreams_password: your-configuration-password
metadata_timeout_seconds: 90
stream_idle_timeout_seconds: 30
playback_token_ttl_seconds: 86400
allow_private_torrent_urls: false
allowed_torrent_url_hosts: []
max_torrent_metadata_mb: 5
```

The port is exposed to the LAN through Supervisor. Authentication is still required. Do not port-forward 8099 to the internet. If remote playback is required, use a properly authenticated TLS reverse proxy and understand that signed playback URLs are bearer links until they expire.

## File selection

An explicit `fileIndex` wins. Otherwise candidates are scored by exact preferred filename, explicit `SxxEyy`/`1x11`, single or absolute episode number (including `001.mkv` style packs), season directory, and normalized episode-title tokens. Unicode is normalized with NFKC and compared case-insensitively. Unsupported extensions are ignored.

If multiple videos have close top scores, playback returns `409` with candidates and reasons. Use `POST /api/torrents/{id}/select` with a file index or more specific metadata; tGateway never silently chooses the largest arbitrary file in an ambiguous pack.

## Storage and traffic

- Payload: `/data/torrents/<torrent UUID>`
- State: `/data/state/gateway.sqlite3`, saved `.torrent` metadata, and libtorrent fast-resume blobs
- Upload/download limits use KiB/s; `0` is unlimited.
- Cleanup never removes an active stream.
- Private trackers may require cookies or passkeys not present in an info hash. Use a fully authorized magnet or an explicitly allowlisted `torrentUrl`; do not expose indexer credentials in logs or public URLs.

## Troubleshooting

**Only Real-Debrid results appear:** AIOStreams is still excluding uncached/P2P results. Review the required AIOStreams change above. Query its Search API directly and confirm at least one result has `type: p2p` or `cached: false` plus `infoHash`.

**AIOStreams returns 401/invalid details:** `aiostreams_uuid` and `aiostreams_password` must identify the saved AIOStreams configuration, not Home Assistant credentials. tGateway never needs a Home Assistant token.

**Fusion/Stremio cannot connect:** `public_base_url` must be a URL the player can reach, not a Docker hostname or Home Assistant Ingress URL. Stremio normally requires HTTPS unless the host is `127.0.0.1`. Test `/health` from the player network and verify the TLS reverse proxy forwards the Stremio and stream paths.

**Metadata timeout:** the magnet has no reachable peers/DHT metadata, the torrent is private, or trackers are missing. Check `/api/torrents/{id}/debug` and logs.

**409 ambiguous selection:** inspect `/files`, then select the exact index. For large Russian absolute-numbered packs, provide `absoluteEpisode`; for conventional shows provide both season and episode.

**Seeking stalls:** raise `seek_buffer_mb` and `read_ahead_mb`, confirm enough peers exist, and avoid setting a restrictive download limit. Logs show range and piece reprioritization.

**Video downloads but will not play:** tGateway does not transcode. Fusion/Apple TV must support the source codecs/container even when the extension is supported by tGateway.

## Security notes

Magnets and metadata are untrusted. The implementation limits request/metadata sizes, validates payload paths, rejects symlinks, constrains payload reads to each torrent directory, validates every `torrentUrl` redirect against SSRF rules, rate-limits management requests, signs playback paths, and avoids all Home Assistant APIs/credentials. Keep authentication enabled and the service on a trusted LAN.

See [the API](../docs/API.md), [architecture](../docs/ARCHITECTURE.md), and [AIOStreams integration report](../docs/AIOSTREAMS_INTEGRATION.md).
