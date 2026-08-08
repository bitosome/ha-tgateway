# tGateway HTTP API

`GET /health` and `GET /version` are public and contain no secrets. All `/api/*` management routes require `Authorization: Bearer <api_token>` when authentication is enabled.

## Torrent lifecycle

```http
POST /api/torrents
Content-Type: application/json
Authorization: Bearer …

{
  "infoHash": "0123456789abcdef0123456789abcdef01234567",
  "preferredFile": "Show.S01E11.mkv",
  "season": 1,
  "episode": 11,
  "absoluteEpisode": 11
}
```

Exactly one of `magnet`, `infoHash`, or `torrentUrl` is accepted. Optional `fileIndex`, `preferredFile`, season/episode/absolute episode, episode title, media ID, and trackers guide selection.

Raw `.torrent` metadata can also be uploaded without multipart parsing:

```bash
curl -X POST -H 'Authorization: Bearer …' \
  -H 'Content-Type: application/x-bittorrent' \
  --data-binary @release.torrent \
  'http://homeassistant.local:8099/api/torrents/file?season=1&episode=11'
```

- `GET /api/torrents/{id}` — status.
- `DELETE /api/torrents/{id}` — remove torrent and payload; `409` while streaming.
- `GET /api/torrents/{id}/files` — wait for metadata and enumerate files.
- `POST /api/torrents/{id}/select` — deterministic selection; ambiguous results return `409` with scored candidates.
- `GET /api/torrents/{id}/debug` — progress, rates, peers, seeds, and recent byte ranges.
- `POST /api/cleanup` — run cleanup immediately.
- `GET /api/integration` — return the tokenized Stremio manifest URL.

## Playback

`GET|HEAD /stream/{torrent_id}/{file_index}?expires=…&signature=…` accepts one byte range. A valid range returns `206`, `Accept-Ranges`, `Content-Range`, `Content-Length`, and a detected video `Content-Type`. An invalid range returns `416` and `Content-Range: bytes */<size>`.

`GET /play/{torrent_id}` is the deferred-selection entry point used when AIOStreams has no file index. It waits for metadata, selects deterministically, and returns a `307` to the signed `/stream` URL. An ambiguous pack returns diagnostics instead of redirecting.

`GET /resolve/{info_hash}` is a signed internal adapter route. It decodes the signed selection hints, adds only the torrent Fusion actually clicked, and redirects to `/play` or `/stream`. Search results therefore do not consume torrent slots or join swarms before playback.
