# AIOStreams 2.32.1 integration report

Inspection date: 2026-08-08. Installed version: **2.32.1**, read from the locally supplied AIOStreams configuration screenshot. The implementation was checked against the exact upstream [`v2.32.1` tag](https://github.com/Viren070/AIOStreams/tree/v2.32.1), not an assumed API.

## Locally observed configuration

The two local configuration exports were inspected without copying credentials. The newer export has:

- Real-Debrid enabled.
- Prowlarr enabled at the local `:9696` service, plus Torrentio, Comet, MediaFusion, Knaben, and StremThru Store.
- Cached-first global sorting, then language, resolution, quality, and other attributes.
- Russian before English.
- Deduplication enabled.
- `excludeUncached: true` globally.
- Comet `includeP2P: false`; MediaFusion `useCachedResultsOnly: true` and `includeP2P: false`.
- No configured stream proxy and no enabled StremThru Torz preset in this export.

The last four facts matter: the current configuration removes most fallback candidates before an external resolver can see them. Installation therefore requires allowing uncached/P2P results from the chosen source(s); the gateway does not change the user's configuration automatically.

## Stream representation in 2.32.1

The upstream [`StreamSchema`](https://github.com/Viren070/AIOStreams/blob/v2.32.1/packages/core/src/db/schemas.ts) accepts Stremio fields including:

- `url`, `infoHash`, `fileIdx`, and `externalUrl`;
- `name`, `title`, `description`, subtitles, and tracker `sources`;
- behavior hints including `filename`, `videoSize`, `videoHash`, `bingeGroup`, `notWebReady`, and proxy request/response headers.

After parsing, `ParsedStream` stores torrent values under `torrent.infoHash`, `torrent.fileIdx`, `torrent.seeders`, `torrent.sources`, and `torrent.private`. It separately keeps `filename`, `folderName`, parsed release/container/language metadata, parsed seasons/episodes/episode title, add-on identity, indexer, service ID, and `service.cached`.

The built-in [Prowlarr source](https://github.com/Viren070/AIOStreams/blob/v2.32.1/packages/core/src/builtins/prowlarr/addon.ts) reads `infoHash` directly or extracts it from a magnet, retains magnet trackers as `sources`, and otherwise keeps a download URL. A per-video `fileIdx` is available only when the upstream result/resolver knows it; a raw Prowlarr release normally needs metadata-time selection.

## Evaluated integration points

| Candidate | Exists in 2.32.1 | Finding |
|---|---:|---|
| Built-in/external stream proxy | Yes | Proxies an existing HTTP URL. It does not add a torrent engine or resolve a magnet/info hash. |
| Service Wrap | Yes | Converts P2P through a fixed set of built-in debrid services. There is no custom service registration contract. |
| StremThru Torz | Yes | A preset that generates StremThru manifests for supported stores/P2P. It is a torrent source plus known stores, not a user-defined post-result resolver. |
| Torrin | Yes | A fixed supported debrid service via StremThru, requiring Torrin credentials. It is not an endpoint template for arbitrary local implementations. |
| Failover | Yes | Limited to built-in owned debrid/Usenet and optional external debrid URLs. P2P is not a supported failover target type. |
| Custom add-on | Yes | A standard Stremio source. It cannot receive the already filtered/sorted output of its parent AIOStreams request without recursion. |
| Search API | **Yes** | Supported authenticated API; invokes `AIOStreams.getStreams`, then returns the processed ordered results and optional Stremio formatting. This is the clean external adapter boundary. |

The decisive endpoint is documented upstream as [`GET /api/v1/search`](https://github.com/Viren070/AIOStreams/blob/v2.32.1/packages/docs/content/docs/apis/search.mdx). Its implementation calls the same `AIOStreams.getStreams(id, type)` pipeline and `ApiTransformer`; [`SearchApiResult`](https://github.com/Viren070/AIOStreams/blob/v2.32.1/packages/core/src/transformers/api.ts) includes `infoHash`, `fileIdx`, URL, filename/folder, parsed media fields, add-on/indexer, service, and cache state.

## Chosen integration

Fusion installs the gateway's Stremio manifest. For each stream request the gateway calls the configured AIOStreams Search API with `format=true`, using the AIOStreams configuration UUID/password. AIOStreams still performs discovery, Real-Debrid processing, language preference, matching, filtering, deduplication, ranking, limits, and formatting.

The adapter preserves every playable cached result URL. It rewrites only:

1. `type == "p2p"` with `infoHash`; or
2. `cached == false` with `infoHash`.

This produces a normal signed local HTTP URL. No AIOStreams file is modified, no undocumented service API is emulated, and already-cached Real-Debrid playback is unaffected.
