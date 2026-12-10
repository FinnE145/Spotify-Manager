# AB3 — Per-account v1 API keys

Step AB3 of `docs/Planning/roadmap.md` (§ *AB — Accounts and real authentication*, § *AB3*). Planned
2026-12-10, on `feat/accounts-AB` (AB1 and AB2 landed there; AB4 follows on it).

**Estimate.** From AB1's recorded times (implement ~25m, mostly a port of flow-auth; verify ~1h50m) and
AB2's lesson that its tests missed the real request path:
- Implement: ~45m wall; ~5m of the owner's (questions, if any).
- Verify: ~1h30m wall to the merge; ~20m of the owner's for the production round (§10): running
  `deploy.sh`, making desk-music's key and typing it in, a throwaway key made, used and revoked from
  the owner's shell, the security email.
- Outside this step: desk-music's change is its own short plan/implement/verify session in the
  desk-bridge repo (D8), ~40m wall and ~10m of the owner's, and must be deployed **before** this
  step's production round.

**Where the implementation departed (2026-12-10).**
- `permits` raises `ValueError` for a `need` other than `read`, `write` or `spend`, so a typo at a call site
  fails loudly rather than reading as a refusal.
- D6's cross-site check applies to the `user` principal only. The dev sign-in's cookie (dev mode only) is
  exempt, as §4's table gives `dev` every permission.
- The "Can make Spotify requests" checkbox sends `1`; any other value is a 400 like an out-of-list choice.
- `tests/routes_catalog.py`'s `issue()` sends `Sec-Fetch-Site: same-origin` on every case, as Symr's own pages
  do, so the sweep's `queue_unowned=1` variant still reaches its builder for a cookie.
- The Spotify switch governs API requests only; a token refresh caused by `GET /api/v1/status` is allowed for any
  key (§8, accepted at Verify).
- `/srv/fe-pro/services/symr.md` and `SERVER.md` are left for Verify's deploy: they describe the box, which
  does not change until `deploy.sh` runs.

## 1. What this step is

v1 (`/api/v1`, `docs/specs/api-Z1.md`) stops being open. Today it is on the gate's allowlist (AB1 D2)
and every v1 request acts as the admin account (AB2 D9). After this step a v1 request is answered only
for an **API key** sent as `Authorization: Bearer symr_…`, or for a signed-in browser's own cookie, and
acts as that key's (or that sign-in's) account, seeing only that account's library exactly as its pages
do (AB2 §8).

A key is flow-auth's machine token (`~/.claude/skills/flow/modules/flow-auth/files/auth/machine_tokens.py`,
whose copy AB1 deleted so this step could bring it back) with **its mechanics kept and its permission
model replaced** by one fitted to v1 (§4). Each departure from flow's example is a decision below.

What does **not** change: v1's routes, parameters and representations (Z1 stays authoritative for
them); the pages and the 45 internal `/api/*` endpoints (cookie only, as AB1 left them); the dev
sign-in (it still acts as the admin account, on v1 too).

## 2. Decisions

| # | Decision | By |
|---|---|---|
| D1 | **Two permissions per key**: *access*, read-only or read-and-write; and a separate **"Can make Spotify requests"** switch, off by default. Writes are v1's three writes (`PATCH /playlists/<id>`, `POST /generations/pending/confirm\|decline`, `PUT /songs/<id>/representative`) **and `queue_unowned=1`**, which writes the round-trip queue. The Spotify switch governs `spotify_request=1`. Replaces flow's three-area model (everything / chosen things / own things), which has no meaning for v1 | owner |
| D2 | Expiry is chosen when the key is made: **never, 30, 90 or 365 days** (flow's four). desk-music's key is "never" | owner |
| D3 | Keys are managed on the **account page**, at `/account/keys`, beside password and passkeys (flow's place). Flow's rule that only an account's own sign-in reaches `/account` (no key, no dev sign-in) therefore also means **a key can never make, list or revoke keys** | owner |
| D4 | **A key reaches only v1** (`/api/v1` and everything under it). On every other path, pages, internal `/api/*`, `/account` and unknown paths alike, the gate answers **403** (`{"error": "forbidden"}`), before routing | owner |
| D5 | **A signed-in browser may use v1 with its cookie**, acting as its account with every permission (read, write, Spotify requests). Writes still pass the gate's origin check, as they do today | owner |
| D6 | With a **cookie**, `spotify_request=1` and `queue_unowned=1` (the two v1 options that act on a plain GET) are answered only when `Sec-Fetch-Site` is `same-origin` or `none` (Symr's own pages, or a URL typed into the address bar); anything else, an absent header included, is **403 `cross_site_request`** and nothing is fetched or queued. Reason: SameSite=Lax sends the cookie on another site's top-level link, so without this a link elsewhere could spend a Spotify request or write the queue. A key needs no such check (no ambient credential) | owner (recommended, accepted) |
| D7 | **Rollout:** desk-music's change ships first (harmless: today the gate ignores an `Authorization` header on v1, since an allowlisted path returns before a principal is resolved); then this step's deploy; then the owner makes desk-music's key and types it in on the box; then desk-music restarts. A few minutes where desk-music sees Symr as unreachable, which it already handles (desk-bridge's add-to-playlist-W §4.5) | owner |
| D8 | **desk-music's change is not this step's work.** It is its own plan/implement/verify session in the desk-bridge repo, started from a context note the owner was given in AB3's plan chat | owner |
| D9 | **No loopback exemption.** Caddy reaches Symr from `127.0.0.1` too, so "from loopback" does not mean "from this box"; desk-music needs a key like anything else | agent (fact) |
| D10 | Keys are called **"API keys"** in the UI, and are `symr_` + `keys.new_token()` (flow's 256 bits). The prefix makes a leaked key easy to search for and is Symr's, not flow's generic `tok_` | agent |
| D11 | **Every v1 path needs credentials, the index `GET /api/v1/` included.** An unknown path under `/api/v1/` answers 401 exactly as a known one does | agent |
| D12 | **Any account can make keys**, not only the admin. A key acts as its own account only; there is no admin key | agent (from the roadmap: "a key acts as its account") |

## 3. The key

`auth/api_keys.py`, an extension installed through `flask_layer.init_app(app, extensions=[api_keys])`,
rewritten from flow's `machine_tokens.py`. It keeps flow's mechanics exactly:

- A key is `symr_` + `keys.new_token()`, **shown once** on the page that made it and stored only as
  `keys.digest(raw)` (SHA-256). The raw key never reaches a query, a log, a backup or a second page.
- It belongs to one account (`account_id REFERENCES auth_accounts(id) ON DELETE CASCADE`, so AB4's
  account deletion takes its keys with it) and acts for that account.
- **Never edited.** There is no route that changes a key; to change one, make a new one and revoke the
  old, so a key's access never widens after it is made.
- **Making one** needs the fresh second factor (`flows.need_fresh(req, "/account/keys")`) and sends the
  security email (`accounts.notify`, "An API key was made: <name>"); a failed send is shown on the page
  (`flows.MAIL_FAILED`) and never undoes the key. **Revoking** needs neither.
- A **revoked or expired key is refused exactly like an unknown one** (401, same body, same work).
- `last_used_at` is written at most once per 60 s (`TOUCH_GAP`).
- It is the **only module that runs SQL on its table**, versioned in `auth_schema` under its own name
  (`store.migrate(..., "api_keys", MIGRATIONS)`).

Its table, in `auth.db` (backed up nightly already; no new file):

```sql
CREATE TABLE auth_api_keys (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES auth_accounts(id) ON DELETE CASCADE,
    key_hash TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    can_write INTEGER NOT NULL CHECK (can_write IN (0, 1)),
    can_spend INTEGER NOT NULL CHECK (can_spend IN (0, 1)),
    expires_at TEXT,
    created_at TEXT NOT NULL,
    last_used_at TEXT,
    revoked_at TEXT
);
```

Flow's `auth_token_choices` table, `choices()`, `allowed()` and `allowed_anywhere()` are not carried
over (D1). The resolver returns `gate.Principal("key", account_id=…, extra=Key(id, name, can_write,
can_spend))`.

## 4. The permission check

One function, `api_keys.permits(principal, need)`, with `need` one of `"read"`, `"write"`, `"spend"`,
is the only place a v1 permission is decided:

| principal | read | write | spend |
|---|---|---|---|
| `key` | yes | `can_write` | `can_spend` |
| `user` (cookie, D5) | yes | yes | yes |
| `dev` | yes | yes | yes |
| anything else | no | no | no |

Where it is asked, all inside v1 and all **before** the builder runs, so a refusal writes nothing and
spends nothing:
- **Method**: v1's `before_request` asks `"write"` for any method other than GET/HEAD/OPTIONS. Today's
  v1 `before_request` does a grouping catch-up write (`ensure_track_groups` + commit); the permission
  check comes first in it.
- **`queue_unowned=1`** asks `"write"`; **`spotify_request=1`** asks `"spend"`. Both are checked in the
  album/artist detail view right after `parse_args` (so a malformed value is still the 400 Z1 documents)
  and before the 404 lookup or the builder. Both present: both checked, `spend` first.
- **D6** for a cookie principal on those same two options: refused unless `Sec-Fetch-Site` is
  `same-origin` or `none`.

Refusals use v1's own error body (`{"error", "detail"}`, Z1 §4): `403 key_read_only`,
`403 key_cannot_spend`, `403 cross_site_request`. The index (`GET /api/v1/`) gains a short
authentication note: the header, the two permissions and these three slugs.

## 5. The gate and the request's account

**Gate (`auth/gate.py`).**
- `/api/v1` leaves `ALLOWED_ALWAYS` and `/api/v1/` leaves `ALLOWED_PREFIXES`; the AB1 D2 comment goes.
  The allowlist is then `{"/health", "/login", "/forgot"}` and
  `("/login/", "/reset/", "/auth/static/", "/static/")`.
- The `symr_` bearer kind is registered with `register_bearer`. Nothing else in the gate knows about keys
  except D4: **a principal of kind `key` on a path that is neither `/api/v1` nor under `/api/v1/` is
  `"forbidden"`**, decided in `decide()` beside the existing account-path rule, so a route added later is
  closed to keys by default.
- Unchanged and load-bearing: a request with an `Authorization` header is decided by it alone (a bad key
  beside a valid cookie is 401); bearer requests are exempt from the origin check; an unauthenticated
  request to `/api/…` is `401 {"error": "unauthenticated"}`, never a redirect.

**Ordering.** The gate is the first `before_request` after `canonical_host`, so an unauthenticated v1
request is refused before `set_api_context`, `require_spotify`, `refresh_scores` (which enqueues
recomputes and rebuilds) and v1's own catch-up write. Z1 §4.1's reason, that nothing anonymous may cause
a Spotify request, now holds for v1 by the gate rather than by v1 never touching the client.

**The request's account (`app._request_account`).** `user` → its account; **`key` → the key's
account**; `dev` → the admin account; nothing else has one. **The v1 fallback to the admin account
(AB2 D9) is removed**, and with it v1's `no_admin_account` 503 (the dev sign-in keeps its own). The
`require_spotify` exemption for the v1 Blueprint stays as it is (a key can't reconnect Spotify, and a
lapsed token is still v1's 503 per Z1 §4.4).

## 6. The keys page

`/account/keys`, on flow's bare auth templates like the rest of `/account` (AB1 kept that markup;
converting the auth pages to Bootstrap is a separate follow-up). Linked from `/account` as **API keys**
through `flows.ACCOUNT_LINKS`.

- `GET /account/keys` (fresh check): the account's unrevoked keys, newest first, each with name, access
  (`Read only` / `Read and write`), Spotify requests (`Yes` / `No`), created, last used (or `Never`),
  expiry (`Never`, a date, or `Expired`), and a **Revoke** button. Below, the form.
- `POST /account/keys` (fresh check): name (1–100 characters), access (radio, *Read only* checked),
  *Can make Spotify requests* (checkbox, unchecked), expiry (select: Never / 30 days / 90 days /
  1 year). Anything outside those choices is a 400 with the page and its problem, and writes nothing. On
  success the page renders the raw key once, in a `<code>` with a copy button, above the list, with one
  terse line that it won't be shown again.
- `POST /account/keys/<id>/revoke` (no fresh check): revokes only a key of this account; another
  account's id, or an already-revoked one, is 404. Redirects to `/account/keys?msg=key_revoked`.

UI copy follows `CLAUDE.md`'s *Frontend* rules (terse, no em dashes, no loose hint text). Times render
through `_parts.html`'s `p.when`, as the passkey and sign-in tables do. The copy button is a small
script under `auth/static/` (the auth pages' CSP admits `'self'` scripts only, never inline).

## 7. desk-music (D7, D8)

Not built here. What this step relies on from the desk-bridge session: desk-music sends
`Authorization: Bearer <key>` on its four v1 GETs, reads the key from a file under its own
`secrets/music/`, written by a prompt the owner runs on the box (the agent never sees it); with no key
file it sends no header, and a 401 is "unreachable" like any other failure. Its key is made by the owner
as **Read only, no Spotify requests, never expires**, named `desk-music`.

## 8. What must never happen

- A v1 request without valid credentials causes a Spotify request, a database write, a recompute or a
  rebuild, or learns anything beyond `401 {"error": "unauthenticated"}`.
- A key reaches anything outside v1, or makes, lists or revokes keys.
- A key reads or writes another account's library; a v1 request acts as the admin without being the
  admin's key, the admin's sign-in or the dev sign-in.
- A read-only key changes anything; a key without the Spotify switch causes a Spotify API request. (A token
  refresh is not one: `GET /api/v1/status` may refresh the account's token at `accounts.spotify.com`, off the API
  quota, for any caller that may read, as a page load may. Accepted at Verify, 2026-12-10.)
- Another site's link spends a Spotify request or queues uris with the owner's cookie.
- The raw key is stored, logged, or shown on any response but the one that made it.
- A key's permissions widen after it is made.

## 9. Docs this step changes

- `CLAUDE.md`'s Codebase Map: `auth/` (the `api_keys` module, the allowlist without v1, the `key`
  principal's v1-only rule, "temporarily until AB3" gone), `app.py` (`require_spotify`'s v1 note,
  `_request_account` without the v1 fallback), `api.py` (the permission check in its `before_request`
  and detail views).
- `docs/specs/api-Z1.md` gets a one-line pointer at §4.1: access to v1 is AB3's.
- `/srv/fe-pro/services/symr.md`: v1 needs a key (or a sign-in); desk-music holds one. Its *exposure*
  line in `SERVER.md`'s index if it says v1 is open. Committed in `/srv/fe-pro`, the owner told.
  (desk-bridge's own `services/desk-bridge.md` row is the desk-bridge session's.)
- `.claude/flow/for-harvest.md`: the permission model (access + a separate "may spend an external
  quota" switch, the GET-with-side-effects guard of D6, the key principal confined to one prefix by the
  gate) as an example for flow-auth, under a dated heading.
- The roadmap's AB3 entry and *Spec index* row (the plan phase's second commit, and Verify's check-off).

## 10. Verify's production round

After desk-music's change is deployed (D7) and this branch is merged and pushed, the owner runs
`deploy/deploy.sh`. Then:
1. From the box (agent): `curl -i http://127.0.0.1:45660/api/v1/` and `/api/v1/tracks` → 401; desk-music's
   journal shows Symr unreachable.
2. Owner: `/account/keys` asks for the second factor; make `desk-music` (read only, no Spotify, never);
   the security email arrives; type the key in with desk-music's prompt; restart desk-music
   (`sudo stackctl unit desk-music restart`, agent); its journal shows a lookup answered.
3. Owner, from their own shell: a throwaway key (read only) → a v1 GET answers 200, a `PATCH` is
   `403 key_read_only`, `spotify_request=1` is `403 key_cannot_spend`, a page (`/`) is 403; revoke it →
   the same GET is 401.
4. In the browser, signed in: `https://symr.fmje.dev/api/v1/status` answers; a link from another origin
   to an album with `spotify_request=1` is 403 `cross_site_request` (or, if impractical, the agent shows
   the same with `curl` carrying `Sec-Fetch-Site: cross-site` on dev).

## Tests

- **v1 is closed (replaces AB1 D2, "v1 answers anonymously", and its allowlist rows):** the allowlist is
  exactly the three exact paths and four prefixes of §5; every v1 route in `routes_catalog.py`, the index
  and an unknown `/api/v1/nope` answer `401 {"error": "unauthenticated"}` with no credentials. The gate's
  existing every-route sweep now includes v1 with no exemption.
- **Refused before anything runs:** an unauthenticated v1 GET, PATCH and `?spotify_request=1` call no
  `get_spotify_client`, write no row (`track_group`, `wanted_uri`, `api_request`), and enqueue no
  recompute or rebuild.
- **Unknown, revoked and expired keys are indistinguishable:** same status and body; a malformed header
  likewise; a bad key beside a valid cookie is 401 (the header decides alone).
- **A key reaches only v1 (D4):** a valid key on every non-v1 route of `routes_catalog.py` (pages,
  internal `/api/*`, `/account`, `/account/keys`, `/settings`) and on an unknown path is 403, before
  routing.
- **A key acts as its account (replaces AB2 D9, "v1 acts as the admin", and the isolation sweep's
  `/api/v1` exemption):** the isolation sweep covers every v1 GET with account B's key and finds none of
  account A's ids, names or counts; the admin's key sees the admin's library.
- **Permissions (D1):** a read-only key gets `403 key_read_only` on each of the three writes and on
  `queue_unowned=1`, and the database is unchanged (the playlist's `excluded`, the generation row, the
  pin, `wanted_uri`); a read-and-write key succeeds at each. A key without the switch gets
  `403 key_cannot_spend` on `spotify_request=1` for album and artist and the fetch spy is not called; with
  the switch it fetches once. A malformed `spotify_request` value is still the 400.
- **Cookie (D5, D6):** a signed-in client reads v1 and makes the three writes; `spotify_request=1` /
  `queue_unowned=1` with `Sec-Fetch-Site: cross-site`, `same-site` or none at all is
  `403 cross_site_request` with no fetch and no queued row; with `same-origin` or `none` it proceeds.
  (Existing v1 tests that pass those two options through the signed-in `client` send `same-origin`, as
  Symr's own pages would.)
- **The key's life, through the real page (AB2's lesson):** a key is made by POSTing the form as a browser
  does, then used. A sign-in without a fresh second factor is sent to the fresh check and no row is
  written; the made key is shown once, a second `GET /account/keys` doesn't contain it, and its raw
  value appears nowhere in `auth.db`'s bytes; the security email is in the outbox; an out-of-list access,
  expiry or a 101-character name is a 400 writing nothing. Revoking needs no fresh check; revoking
  another account's key is 404 and that key still works. `last_used_at` moves on first use and not again
  within 60 s. An expired key (clock moved past `expires_at`) is 401.
- **Never edited:** no route under `/account/keys` other than the three of §6 exists (read off
  `app.url_map`).
