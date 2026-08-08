# tGateway architecture

## Data path

```text
Fusion (Apple TV)
  -> tGateway Stremio adapter
       -> AIOStreams 2.32.1 GET /api/v1/search
            -> Prowlarr / Torrentio / Comet / MediaFusion / other configured sources
            -> AIOStreams matching, filters, debrid checking, deduplication, sorting, formatting
       <- ordered SearchApiResult[]
       -> cached debrid result: preserve AIOStreams CDN URL exactly
       -> P2P or cached=false result with infoHash: signed lazy resolver URL
          (libtorrent is not started for results the user never clicks)
          on Play:
            -> libtorrent sparse download
            -> deterministic file selection
            -> signed local /stream URL
  <- normal Stremio stream response containing HTTP URLs only
```

The adapter is intentionally outside AIOStreams. AIOStreams 2.32.1 has a supported, authenticated Search API that returns its fully processed results, but it has no user-defined post-sort resolver/service interface. Putting the adapter outside preserves AIOStreams' ordering and avoids a core patch or a recursive custom-addon configuration.

## Components

- `api.py`: authenticated management API, Stremio manifest/stream resource, `Range` and `HEAD` responses.
- `adapter.py`: calls AIOStreams with `format=true`; cached URLs pass through, only P2P or `cached=false` results with an info hash are rewritten.
- `engine.py`: one libtorrent session, sparse per-torrent storage, metadata validation, file priorities, piece deadlines, streaming, cleanup, and fast-resume.
- `selection.py`: deterministic Unicode-aware multi-file scoring. It refuses close scores instead of picking arbitrarily.
- `state.py`: SQLite registry. Libtorrent resume blobs and `.torrent` metadata are separate files under `/data/state`.
- `security.py`: SSRF validation and HMAC playback links.

## Streaming and seeking

For a requested file byte range, libtorrent's file-to-piece mapping identifies the urgent pieces. Requested pieces receive priority 7 and deadlines; read-ahead pieces receive priority 6. A non-contiguous request is logged as a seek, reprioritizes around the new offset, and retains a smaller behind/ahead seek window. Distant pieces are deprioritized. Bytes are read with `pread` only after every covering piece is complete.

Each open HTTP response increments the torrent's active-stream count. When the final response closes or the client disconnects, tGateway starts an idle timer. Another range request cancels that timer; otherwise the torrent is paused after `stream_idle_timeout_seconds`. Playback later resumes it automatically. Metadata exchange is allowed before playback, but payload transfer pauses as soon as metadata validation completes unless a stream is already active.

No transcoding or container rewriting occurs. Fusion receives the original MKV, MP4, M4V, AVI, TS, M2TS, or WebM bytes.

## Persistence and cleanup

`/data/torrents/<uuid>` contains sparse torrent payloads. `/data/state/gateway.sqlite3` records source/request/selection/playback timestamps; best-effort `*.fastresume` files save libtorrent state. Restart restoration prefers fast-resume and falls back to the original magnet or saved `.torrent` metadata.

Cleanup first removes inactive torrents older than `cleanup_after_hours`, then evicts least-recently-played inactive torrents until usage is below `max_cache_gb`. An active stream increments a durable in-memory guard, and removal returns `409` while that guard is nonzero.

## Trust boundaries

- Management routes require a bearer token by default.
- Fusion playback uses path-bound, expiring HMAC signatures because Stremio clients cannot attach the tGateway bearer header.
- The Stremio manifest uses a derived, non-bearer access token in its path.
- Metadata paths must be relative POSIX paths without traversal; symlinks are rejected; reads use `O_NOFOLLOW` when available.
- `torrentUrl` follows at most five validated redirects, has a size cap, and blocks non-global addresses unless explicitly allowed.
- No Home Assistant API or credentials are used.
