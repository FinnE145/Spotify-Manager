# Spotify API Constraints

Hard limits of the Spotify Web API that shape what Symr can and can't do. Check this before designing any feature that reads or writes the library. Verify anything marked (unverified) against current API docs before relying on it.

## Playlist folders — NOT accessible
- The Web API returns playlists as a **flat list**. The folder hierarchy (e.g. `Old Playlists > 'All of the songs. ive. loved. beforeee'`) is **not exposed** for reading or writing.
- Consequence: folder organization can't be automated via the official API. Options are (a) track intended folder placement in Symr's own DB and surface a manual to-do list, or (b) fragile unofficial approaches (reading desktop-client local state). Default to (a); ask before pursuing (b).

## Playlist cover images — partial support
- **Read:** cover images for any playlist are available via the API.
- **Write/upload:** custom covers can be uploaded — base64-encoded **JPEG**, **≤256 KB**, scope `ugc-image-upload`.

## Liked Songs
- Exposed as **Saved Tracks**; readable and writable (add/remove) via the API.

## Redirect URI — HTTPS required except loopback (verified 2026-08-23, `docs/specs/host-on-fe-pro-Q.md` §3.2)
- HTTPS is required for the OAuth redirect URI **unless** the address is loopback, where HTTP is permitted.
- `localhost` is **not allowed at all** as a redirect host — loopback must be the literal `127.0.0.1` or `[::1]`.
- Enforcement began 2025-04-09 for new apps; all apps had to migrate by 2025-11.
- An app may register **several** redirect URIs; which one is used is decided per-environment by `SPOTIFY_REDIRECT_URI`. Symr's laptop dev loop uses the loopback form (`http://127.0.0.1:45660/callback`, already compliant); its `fe-pro` server deployment uses an HTTPS URI (`https://symr.fmje.dev/callback` since 2026-09-15; `https://fe-pro.tail78f5ec.ts.net/callback` before that) since neither name is loopback.

## Auth / scopes (verified against developer.spotify.com/documentation/web-api/concepts/scopes)
- Reading private playlists: `playlist-read-private` (and `playlist-read-collaborative` for collaborative ones).
- Modifying playlists: `playlist-modify-private`, `playlist-modify-public` (note: adding tracks to a *public* playlist still needs `playlist-modify-public`).
- Saved tracks (Liked Songs): `user-library-read`, `user-library-modify`.
- Cover upload: `ugc-image-upload`.
- **Symr's token currently carries four scopes** (`config.py`): `playlist-read-private`, `playlist-read-collaborative`, `user-library-read`, and — since 2026-08-06 — **`playlist-modify-private`**, granted for the foreign-track round-trip. It is the only write scope, and `roundtrip.py` is the only module that uses it.
- **Adding a scope needs no cache deletion — corrected 2026-08-23.** The cached token does not gain scopes on its own, but spotipy's `SpotifyOAuth.validate_token` rejects any cached token whose scope is not a superset of the requested one, so widening `SPOTIFY_SCOPES` makes the next request re-auth by itself. Deleting `.spotipy_cache` is unnecessary (the earlier claim here was untested). Each token cache re-consents independently, so the laptop and `fe-pro` owe one browser consent each.
- **`user-read-recently-played`** — required by `/v1/me/player/recently-played`. Read-only. Probed 2026-08-23, see below.

## Playlist writes (verified Aug 2026, `docs/specs/foreign-roundtrip-D.md`)
- **Add: 100 items per request maximum** (`POST /playlists/{id}/tracks`, Spotipy `playlist_add_items()`). Adds **append**.
- **Replace costs the same one request and also takes 100 URIs**: `PUT /playlists/{id}/tracks` with a `uris` array (Spotipy `playlist_replace_items()`) makes the playlist hold *exactly* those items. With an empty array it clears a playlist of any length.
- **For batch work, prefer replace over add.** Same price, and it removes the need to track an offset: the playlist holds exactly the current batch, so the read-back is always `offset=0`. Appending forces you to maintain a running offset that must stay in lockstep with the playlist's true length, and if it ever drifts, a read still returns a plausible full page of 100 — the error is invisible. Symr shipped the append version once and it silently mis-mapped 1,250 URIs on its first real run (`docs/specs/foreign-roundtrip-D.md` §4.3).
- Playlists cap at **10,000 items** — irrelevant if you replace per batch.
- **One dead URI 400s the whole write** — the request is all-or-nothing, so a single withdrawn track costs the entire batch of 100.
- **Never let urllib3 auto-retry a playlist write.** Spotipy's session retries on 5xx, and `allowed_methods` includes `POST`/`PUT` by default; a write that 5xx'd may already have been applied, so the replay duplicates it and the playlist silently diverges from what the caller thinks it wrote. `spotify_client.py` restricts retries to `GET` (token refresh POSTs go through `SpotifyOAuth`'s own session and are unaffected).
- **There is no free way to learn the current user's id**; `GET /v1/me` (`current_user()`) is a request like any other. An owner check therefore costs one request on top of the playlist read.

## Track relinking (verified Aug 2026)
- Spotify serves market-specific catalogs, so one recording can exist under different ids per market. Request an unavailable id and Spotify substitutes the equivalent, returning the **playable** track with `linked_from` holding what was asked for.
- **The `linked_from` object is a stub**: `id`, `uri`, `type`, `href`, `external_urls` and nothing else — no `name`, `artists`, `album` or `duration_ms`. So the requested id can never become a `track` row of its own, and a relink is not a pair of rows that could be grouped. Symr records the relationship in `track_uri_alias` (requested URI → resolved `track_id`) instead; **many requested URIs can collapse onto one track**, which is why that is a table and not a column.
- **`linked_from` is the only trustworthy evidence that a substitution happened**, and it names the requested URI outright — so a batch read-back never needs to infer the pairing from position. A returned track that matches nothing you asked for and carries *no* `linked_from` is not a relink; it means the read is wrong.
- **Measured frequency: 0 relinks in 1,800 URIs** (Aug 2026, this account/market). Not zero in principle, but rare enough that a design must not depend on relinks to validate itself.
- Consequence: anything resolving a played URI to a track must go through the `played_uri_track` view, never a bare `track.uri` join, or relinked plays silently fail to resolve.

## `open.spotify.com` — the public web page, not the Web API (verified 2026-08-06)
- `https://open.spotify.com/track/<id>` returns **200** for a live track and **404** for a non-existent id. `HEAD` returns the same codes as `GET`, so existence can be checked without pulling ~290 KB of HTML.
- **This is the web frontend, not the Web API: it costs no API quota and needs no token.** That makes it the cheap way to narrow down which URI poisoned a 400'd batch add, instead of bisecting via the API and spending the very quota the batching exists to save.
- `open.spotify.com/robots.txt` allows `/track/` under `User-agent: *` (only `/local/`, `/download/` and `/embed/` are disallowed). Symr probes at ~10/s with an honest user-agent and a 5s timeout, and only on a failed batch.
- **Caveat:** verified against *fabricated* ids, not a genuinely withdrawn track. A delisted track may well still render a page and return 200, so treat the probe as best-effort narrowing and always keep a real backstop. Any non-200/404 (timeout, 5xx, 429) is inconclusive and must not be read as "dead".

## Development mode since February 2026 (read 2026-12-14, not tested)
- **Every development-mode app needs its owner to have an active Premium subscription.** If it lapses the app stops working, and works again once the owner resubscribes. Applied to new client ids from 2026-02-11 and to existing ones from 2026-03-09. Each Symr account owns its own app, so each person signing up needs Premium (AD1's first question).
- **At most 5 authenticated Spotify users per development-mode app.** No limit for Symr, where each account is its app's only user.
- **Client ids per developer account:** one from February 2026, raised to 25 in July 2026, when quota counting also moved from per client id to per developer account.
- Sources: Spotify's February 2026 migration guide and its 2026-02-06 and 2026-07-23 developer blog posts, read through a web search; the user cap was not confirmed as still current after July.

## Rate limits (verified)
- Calculated over a **rolling 30-second window**. On `429`, honor the **`Retry-After`** header (seconds) and back off — don't retry before it elapses.
- Spotify does **not** publish an exact numeric limit; it differs between *development mode* and *extended quota mode*. Community testing suggests ≈180 requests/min before `429`. Treat as a guideline, not a guarantee — batch and cache.
- **App-level quota exhaustion is a different, much bigger thing than the rolling 30s limit.** Confirmed empirically (Jul 2026, dev-mode app, no extended-quota grant): after two full 149-playlist pulls plus several refreshes in quick succession (a few hundred requests each), a `429` came back with **`Retry-After` in the tens of thousands of seconds (~24h)**. This is Symr's real quota-enforcement mechanism in dev mode, not the rolling window.
- **Spotipy's default retry blindly sleeps through whatever `Retry-After` says, however long.** Worse: urllib3's `Retry` treats `429` specially via a hardcoded `RETRY_AFTER_STATUS_CODES` set — it honors `Retry-After` on a `429` **regardless of `status_forcelist`**, so excluding 429 from `status_forcelist` alone does *not* stop the auto-sleep. The only way to stop it is `respect_retry_after_header=False` on the `Retry` object (`spotify_client.py` builds its own `requests.Session` with this set, and `snapshot.py`'s `_call()` helper does its own short-retry-then-fail-fast handling instead). Forgetting this makes a background pull thread hang invisibly for up to a day with zero UI feedback — happened once during this feature's own build/verification.

## Algorithmic / editorial playlists — NOT retrievable (verified against community reports, Jul 2026)
- `GET /me/playlists` (Spotipy's `current_user_playlists()`) only returns playlists the user actually owns or follows as real playlist objects.
- Since a Spotify API policy change on **2024-11-27**, apps without a pre-existing extended-quota grant (any new app, including Symr) **cannot** get algorithmic/Spotify-editorial playlists via this endpoint at all — Daily Mixes, personalized "genre Mix" playlists (e.g. "Indie Mix"), Blends, "Top Songs of 202X", Discover Weekly, Release Radar, etc. are invisible regardless of whether the user follows them.
- Confirmed empirically: Finn's real 149-playlist pull (Jul 2026) included playlists made *for* him by other real accounts, AI-playlist-maker output, and manually-curated "choose the songs" playlists, but none of his algorithmic/personalized mixes.
- Consequence: the "Spotify Playlists auto-sort" backlog idea (splitting Mixes/Blends/curated) doesn't apply to true algorithmic Mixes since they're not fetchable at all; it still applies to Blends and Spotify-curated genre playlists (e.g. "Summer Indie"), which are real followed playlist objects and do come through.

## Playlist item reads — some followed (not-owned) playlists 403
- `GET /playlists/{id}/items` (Spotipy `playlist_items()`) returns **403 Forbidden** for a subset of playlists Finn follows but doesn't own, even though those same playlists appear fine in `current_user_playlists()` (name/owner/track count readable) and are `public: true`, non-collaborative — same attributes as other followed playlists that read fine. No distinguishing flag found (checked `public`/`collaborative`); root cause unconfirmed (owner-side account restriction? per-playlist Spotify content policy? Filtr US, one of the affected owners, appears to be a Spotify-adjacent branded/marketing account, which hints at a curated-content restriction — but other affected owners are ordinary personal accounts).
- Confirmed empirically: Finn's real 149-playlist full pull (Jul 2026) — 7 playlists 403'd on item reads, all owned by other users (`since11music`, `Atul Gokhale` x2, `Filtr US`, `yuva`, `jasmine.`, `claire ♫˚.🎧`); other non-Finn-owned followed playlists read fine.
- Consequence: Symr's snapshot pull treats a per-playlist track-read failure as **skip and continue** (see `docs/specs/snapshot.md`), not a fatal error — logs which playlists failed and why, keeps the rest of the pull going.

## Bulk track reads — `GET /v1/tracks` 403s, single-track reads work (verified Jul 2026)
- **`GET /v1/tracks?ids=…` (Spotipy `sp.tracks()`) returns 403 Forbidden**, with or without a `market` parameter, at any batch size. The endpoint needs no scope, and the token used was valid, unexpired, and carried the app's normal scopes — so this is an app-level restriction on the dev-mode app, not an auth failure.
- **`GET /v1/tracks/{id}` (Spotipy `sp.track()`) works fine** and returns the full track object, including `external_ids.isrc` and `album.images`.
- Consequence: there is **no 50-per-request batch path** for topping up track metadata. Backfilling *N* tracks costs *N* requests, which for a full library (~3,600) is far past the burst that triggers app-level quota exhaustion. Get bulk track metadata from **playlist item reads instead** — `GET /playlists/{id}/items` returns full track objects carrying `external_ids` and `album.images` (verified Jul 2026), so a normal snapshot pull populates them ~10x cheaper. Reserve single-track reads for small mop-up passes.
- **`popularity` is NULL everywhere**, from both the playlist-items and single-track endpoints — Spotify no longer populates it for this app. Don't design anything that depends on it (`docs/specs/canonical-tracks.md` drops it from its representative tie-break for this reason).

## Enrichment endpoints — every *bulk* form 403s (verified Jul 2026, corrected Aug 2026)

Probed directly against Symr's dev-mode app with a valid, unexpired token carrying the app's normal scopes:

| Endpoint | Spotipy | Result |
|---|---|---|
| `GET /v1/tracks/{id}` | `sp.track()` | **works** |
| `GET /v1/playlists/{id}/items` | `sp.playlist_items()` | **works** |
| `GET /v1/tracks?ids=` | `sp.tracks()` | **403** |
| `GET /v1/artists?ids=` | `sp.artists()` | **403** |
| `GET /v1/albums?ids=` | `sp.albums()` | **403** |
| `GET /v1/audio-features` | `sp.audio_features()` | **403** |
| `GET /v1/artists/{id}/related-artists` | `sp.artist_related_artists()` | **403** |

- The `audio-features` and `related-artists` 403s are the **2024-11-27 deprecation** (withdrawn for apps without a pre-existing extended-quota grant). The `/artists` and `/albums` 403s are the same app-level restriction that blocks `/v1/tracks?ids=`.
- **The track object is the complete and final universe of Spotify metadata Symr can ever hold *about a track*.** Capture it whole (raw JSON) rather than parsing a fixed field list and re-pulling later for a field nobody thought of. The Aug 2026 correction below adds exactly two things beyond it, both one-request-per-entity and both outside the track object: an artist's image and an album's tracklist. Nothing else is fetchable.

### The singular forms work — corrected Aug 2026

The table above probed only the **bulk** artist and album endpoints. The singular forms behave
like `GET /v1/tracks/{id}` and **work**, which changes what is obtainable:

| Endpoint | Spotipy | Result |
|---|---|---|
| `GET /v1/artists/{id}` | `sp.artist()` | **works** — returns `images` (640/320/160) |
| `GET /v1/albums/{id}` | `sp.album()` | **works** — returns `copyrights`, `external_ids`, and **the tracklist inline** |
| `GET /v1/albums/{id}/tracks` | `sp.album_tracks()` | **works** — simplified track objects |

- **Artist images are available after all**, one request per artist. Still absent from the
  artist object: `genres`, `followers`, `popularity` — those keys are not returned at all.
- **Album objects carry their full tracklist inline**, up to 50 items per page, so one request
  gets album metadata *and* the tracklist. Absent: `label`, `popularity`; `genres` comes back
  as an empty array.
- **Album tracklist items are the *simplified* track object**: `artists`, `disc_number`,
  `duration_ms`, `explicit`, `id`, `name`, `track_number`, `uri`, `is_local`, `external_urls`.
  No `album`, **no `external_ids`/ISRC**, no `is_playable`, no `linked_from` — so they cannot
  become complete `track` rows without a `GET /v1/tracks/{id}` each (see
  `docs/specs/entity-pages-K.md` §5.3).
- Consequence: Symr can obtain artist images and album tracklists, but still **no genres, no
  popularity, no followers, no album label**, and **no audio features** (tempo, key, energy,
  valence, danceability, loudness). Genre- or audio-feature-based analytics must still come
  from a non-Spotify source (MusicBrainz / Last.fm tags) or not be built.

## Recently-played — works, but returns a *simplified* track (verified 2026-08-23, `docs/specs/scrobbling-R.md` §1)

`GET /v1/me/player/recently-played` (Spotipy `current_user_recently_played()`) **works** with
`user-read-recently-played` — it is not in the dev-mode 403 set above.

- **The `track` in each item is the simplified object with an `album` attached, NOT the full track
  object.** Keys returned: `album`, `artists`, `disc_number`, `duration_ms`, `explicit`,
  `external_urls`, `href`, `id`, `is_local`, `name`, `preview_url`, `track_number`, `type`, `uri`.
  **Absent: `external_ids` (so no ISRC), `is_playable`, `linked_from`, `popularity`,
  `available_markets`.** A track row built from this endpoint alone therefore has a NULL `isrc`,
  which matters because `canonical_detect._same_recording_identity` keys recording identity on it.
- **`played_at` is when the track STOPPED**, matching the export's `ts`. Measured, not assumed:
  across 12 consecutive items `played_at[i] - played_at[i+1]` equalled the **newer** track's
  `duration_ms` to within 0.2s, which holds only for stop-stamps. Format is millisecond-precision
  (`2026-08-23T19:00:54.813Z`); the export's `ts` is second-precision.
- **The `next` link is a lie.** It is always present, but following it returns **zero items**. The
  endpoint serves only the **last 50 plays**, full stop — there is no paging back and no history
  beyond the window. A missed window is unrecoverable by any number of requests.
- Consequently the `after` / `before` cursors only filter that same 50-item window; they are a
  convenience, never a way to reach older data.
- `limit=50` is the maximum. The envelope carries `cursors`, `href`, `items`, `limit`, `next` — and
  **no `total`**.
- Each item also carries `context` (the playlist/album/artist uri played from), which the export
  does not have.
- The same uri recurs within a single window (41 unique uris in 50 items when probed), so a play's
  identity needs `played_at`, not just the uri.

## Dead track-object fields (verified Jul 2026)
- **`popularity`** — NULL for all 3,589 library tracks, from both working endpoints (see above).
- **`preview_url`** — **absent from the response entirely**, not merely null: it is not among the track object's keys. 0 of 3,589 rows populated. There is no 30-second sample access, so **nothing on Symr's side can analyze the audio itself** — this rules out locally-computed audio features or any audio-trained classifier.
- **`available_markets`** — also absent; the market is inferred from the user token.
- Track-object keys actually returned: `album`, `artists`, `disc_number`, `duration_ms`, `explicit`, `external_ids`, `external_urls`, `href`, `id`, `is_local`, `is_playable`, `name`, `track_number`, `type`, `uri`. The nested `album` carries `album_type`, `artists` (with ids), `id`, `images`, `is_playable`, `name`, `release_date`, `release_date_precision`, `total_tracks`. Measured size ~1,756 bytes per track.

## Playlist item track/episode key — schema quirk (verified Jul 2026)
- `GET /playlists/{id}/items` items key the track/episode object as **`"item"`**, not `"track"` (Spotipy's raw dict). This differs from `GET /me/tracks` (Saved Tracks / Liked Songs), whose items still use `"track"`. Likely because playlist items can hold either a track or an episode (`additional_types=track,episode`) while saved tracks are track-only. Easy to miss since most docs/examples assume `"track"` everywhere — verify against a live response before trusting either key name.

## Creating a playlist (AE1 §7, 2026-12-11)
- **`POST /v1/me/playlists`** creates a playlist for the current user. Spotify's February 2026 migration for development-mode apps **removed `POST /v1/users/{id}/playlists`** (and renamed a playlist's `/tracks` endpoints to `/items`). Spotipy 2.26.0's `current_user_playlist_create()` already uses `me/playlists`. Scope: `playlist-modify-private` for a private one, which Symr already holds. Source: Spotify's migration guide (read 2026-12-11 through a web-fetch agent, not tested against the live API).
- `roundtrip.create_loader` makes exactly one such request (private, not collaborative, empty description), never retries it (a create that 5xx'd may already exist, and a retry would make a second) and writes nothing else.
- **Measured 2026-12-11** (AE1 verify's one permitted creation, §7.3, on the dev account): `current_user_playlist_create("<Play History Loader>", public=False, collaborative=False, description="")` sent one `POST /v1/me/playlists` and got **201**. The answer is the full playlist object: `id`, `name`, `public: false`, `collaborative: false`, `description: ""` (as sent, not null), `images: []`, `followers: {href: null, total: 0}`, `primary_color: null`, `snapshot_id`, `href`, `uri`, `type: "playlist"`, `external_urls`, an `owner` whose **`display_name` is null** (with `id`, `href`, `uri`, `type: "user"`, `external_urls`), and the tracks as an empty page under **`items`** (`href` = `/v1/playlists/{id}/items`, `items: []`, `limit: 100`, `offset: 0`, `total: 0`, `next`/`previous` null), with **no `tracks` key**. `create_loader` reads only `id`. `tests/fakes.py`'s `current_user_playlist_create` returns exactly this shape.

## Data sources beyond the API
- Spotify GDPR "extended streaming history" export (per-play timestamps).
- ListenBrainz (live play tracking / storage) — potential integration.
