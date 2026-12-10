# AB1 — Accounts and login

Step AB1 of `docs/Planning/roadmap.md` (§ *AB — Accounts and real authentication*, § *AB1*). Planned
2026-12-09, on `feat/accounts-AB` (AB2–AB4 stay on this branch, each with its own spec).

**Estimate** (nothing in this repo records a step's duration yet; scaled from switchyard's step O,
whose implement took about 1 h and verify with its first deploy about 1.5 h, plus Symr's ~70 routes
and a suite whose every request now needs a signed-in client):
- Implement: about 1.5 h wall, about 10 min of Finn's (questions).
- Verify, including the deploy: about 2 h wall, 45 min–1 h of Finn's — one `run-reviewed` script that
  asks for the SMTP2GO key, the redeploy, then signing up, TOTP, passkeys on the phone and a laptop,
  real mail, and the browser checks (§9).

## Where the implementation departed (2026-12-09)

- **`check()`'s refusal (§3.1) is a constant, `settings.ALLOWED_SIGNUP_MODES = ("owner",)`**, rather than a
  hardcoded test, so flow's invite and open sign-up code stays and its tests keep running: an autouse
  fixture (`every_signup_mode_is_allowed`) widens it for the core suite, and the `signup_check` marker keeps
  it narrow for the one test of the refusal. AB2 changes one line.
- **`Settings.from_env` became `Settings.from_config()`** (§3.1): `config.py` already reads every other
  setting and a second reader of `os.environ` could disagree with it. The dev defaults for the outbox and
  the dev sign-in file apply **only on a plain-HTTP origin** (§3.1 said only "config.py grows the
  defaults"): a production container that lost its env file must not fall into dev mode.
- **`SIGN_IN_LIFETIME` is `settings.SIGN_IN_LIFETIME`** and `gate.SIGN_IN_LIFETIME` no longer exists (§3.1).
- **The theme script is one file, `auth/templates/auth/theme_init.js`**, included by both
  `templates/base.html` and `auth/base.html` (§3.3); `gate.py` hashes that file at import, dropping the one
  trailing newline Jinja drops, and a test hashes the text actually rendered.
- **`refresh_scores` still runs for v1** (§4.1 said its exemption "follows `require_spotify`'s"): v1 reads
  scores and would otherwise serve stale ones. It skips what `require_spotify` skips *except* the v1
  Blueprint. `require_spotify` also skips a request with no matched endpoint, so a signed-in unknown path
  is a 404 and not a redirect to Spotify.
- **A refused cross-site form post is the gate's JSON 403**, not `error.html` (cross-site-writes §2.5's page
  shape): the gate has no error page and a real browser form post from Symr's own page never meets it.
- **`/account/fresh` with no `next` lands on `/`** (flow's `safe_next` fallback applies there too, §3.2).
- **`SECURITY_FOOTER` ends "then tell the site's owner"** (§3.1 named a person): the repo is public and names no
  one, and flow's own copy now says the same.
- **`symr-AB1-auth-env.sh` rewrites the four lines rather than refusing when they exist** (§8), as switchyard's
  did: a re-run replaces a mistyped key, or keeps the one in the file on an empty answer. It still refuses before
  changing anything on a dev-only variable, a wrong `SPOTIFY_REDIRECT_URI` or `SYMR_DB_PATH`, or a `data/` not
  owned by `svc`.
- **Symr runs as its own account, `symr` (2011), not `svc`** (decided at Verify, after the deploy): `data/` now
  holds password hashes and the key that decrypts second-factor secrets, which SERVER.md's first rule for a
  separate account covers, since every `svc` service can read every other's data. The container, `data/`,
  `/var/backups/symr` and the backup unit moved with `review/symr-AB1-account.sh`; §3.1 and §8's `svc` read as
  `symr` from then on.
- **`tests/auth/conftest.py` is `tests/auth/auth_fixtures.py`** (§4.7): two modules named `conftest` can't both
  be imported, so `tests/conftest.py` imports the fixtures from it and `pytest.ini` puts `tests/auth` on the
  path. `tmp_path` is shadowed in the root conftest so flow's databases sit under the run's temp directory,
  the only place the `sqlite3` guard lets one open. Flow's `no_network` fixture is dropped (the root's block
  is in force). `routes_catalog.py` gained the 38 auth routes, last, the two sign-out cases at the very end.

## 1. What this step is

Symr gets accounts and a real sign-in, from flow-auth's standard code: the `auth/` package copied
verbatim into the repo in this plan session (its own commit, so Implement's changes read as a diff
against flow's copy), then changed to fit Symr. **Browser sign-ins only** — v1 API keys are AB3. **No
data split** — after AB1 there is exactly one account, and the one library is its library (AB2).

What changes for Finn: every page and every internal endpoint needs a signed-in account; the
Spotify sign-in moves behind it; there is an account page with password, second factors, passkeys,
recovery codes and sign-ins; security email arrives from `symr@fmje.dev`.

What does **not** change: the data, the jobs, the scrobbler (no request, so no gate), v1 (§4.3), the
Spotify OAuth's state check, and the tailnet-only exposure (AB4).

**Start from the standard code.** Everything not named in this spec as a departure is flow-auth's
behaviour, read and understood rather than re-designed: the gate, the flows, the store, throttling,
the mail caps, the fresh check, the security emails, the reset command. The departures below are
Finn's decisions (2026-12-09) or follow directly from Symr's existing code.

## 2. Decisions

| # | Decision | Whose |
|---|---|---|
| D1 | **Sign-up mode `owner`**: `/signup` exists only until the first account does, then answers like any gated path. A second account is impossible before AB2. Startup **refuses** `invite` and `open` (§5) until AB2 lifts that; AB4 replaces it with invite codes typed at the sign-in screen | Finn |
| D2 | **v1 stays open** without a sign-in until AB3 gives desk-music a key (desk-music calls `http://127.0.0.1:45660/api/v1/…`, GET only, no credentials). The internal `/api/*` endpoints are gated | Finn |
| D3 | **Switchyard's factors**: password plus a second factor (TOTP or an emailed code); a passkey on its own; recovery codes; `python -m auth.reset` on the box as the last step | Finn |
| D4 | **A sign-in lasts 40 days**, sliding (renewed on use, as flow-auth's `TOUCH_GAP` already does), against flow-auth's 7: Symr is lower-consequence than switchyard, and someone may open it once a month for a monthly recap (AG) | Finn |
| D5 | **The auth tables live in their own file, `auth.db`**, beside `symr.db`, not inside it: a sign-in never waits on a pull or a recompute holding `symr.db`'s write lock, and AB2's storage split never has to account for them. It joins the nightly backup | Finn |
| D6 | **Account menu**: a person icon in the navbar's utility slot, beside the theme toggle and the dev gear, opening a small menu with *Account* and *Sign out*. G will redo the navbar anyway (roadmap § G) | Finn |
| D7 | **Mail** from `symr@fmje.dev` through SMTP2GO, with a send-only key of Symr's own (already a whitelisted sender; the sender list is account-wide, so switchyard's key could send as Symr and back — accepted, no subaccounts for now) | Finn |
| D8 | `docs/specs/cross-site-writes.md`'s hook is **replaced** by the gate's origin check (§4.4) | follows |
| D9 | The auth origin is **derived** from `SPOTIFY_REDIRECT_URI` (`config.SPOTIFY_CANONICAL_ORIGIN`), not a second setting, so AB4's move to `symr.ca` changes one value | follows |

## 3. The code, and where it goes

Copied from `~/.claude/skills/flow/modules/flow-auth/files/` at template `6c75f4e`, paths
mirrored and **byte-identical**: `auth/` (core + `flask_layer.py` + `templates/auth/` +
`static/passkey.js`) and `tests/auth/`. That copy includes the `machine_tokens` example
(`auth/machine_tokens.py`, `templates/auth/tokens.html`, `tests/auth/test_machine_tokens.py`),
because `tests/auth/conftest.py` imports it; **Implement's first change deletes the example** and its
use in that conftest — AB3 copies it again from flow when it needs it. The requirements
(`argon2-cffi`, `pyotp`, `webauthn`, `segno`, `cryptography`, `httpx`, with their transitive pins)
are merged into `requirements.txt`; Symr keeps its own `pytest` pin.

From then on it is Symr's code: change it in place, never wrap it. A fix any project would want goes
in `.claude/flow/for-harvest.md`.

### 3.1 `auth/settings.py` — Symr's values

- `APP_NAME = "Symr"`, `ENV_PREFIX = "SYMR_"`, `COOKIE_BASE = "symr"` (production cookie
  `__Host-symr`; dev `symr_session` — no clash with Flask's own `session` cookie, which keeps
  carrying the Spotify OAuth state), `TIME_ZONE = "America/Toronto"`, `TOTP_AAD` left at flow's
  default (nothing to stay compatible with).
- `SECURITY_FOOTER`: "If this wasn't you, reset your password from the sign-in page, then tell Finn."
- **`SIGN_IN_LIFETIME` becomes a settings constant** (40 days, D4) rather than living in `gate.py`,
  since it is exactly the kind of value a repo picks. Harvest note (§10).
- **Environment** (every name under `SYMR_`):

  | variable | dev checkout | production (`symr.env`) |
  |---|---|---|
  | `SYMR_AUTH_DB` (flow's `DB`) | `auth.db` beside `symr.db` | `/data/auth.db` |
  | `SYMR_AUTH_KEY_FILE` (flow's `SECRET_KEY_FILE`, renamed beside Symr's unrelated `SYMR_SECRET_KEY`) | `data/auth-key` | `/data/auth-key` |
  | `SYMR_MAIL_FROM` | `symr@fmje.dev` | `symr@fmje.dev` |
  | `SYMR_SMTP2GO_KEY` | unset | the secret, typed on the box (§8) |
  | `SYMR_MAIL_OUTBOX` | `data/auth-outbox` | unset (startup refuses it) |
  | `SYMR_DEV_LOGIN_FILE` | `data/auth-dev-login` | unset (production mode) |
  | `SYMR_SIGNUP_MODE` | unset → `owner` | unset → `owner` |

  There is **no `SYMR_ORIGIN`**: `Settings.origin` is `config.SPOTIFY_CANONICAL_ORIGIN` (D9) —
  `http://127.0.0.1:45661` in the dev checkout, `https://symr.fmje.dev` in production, both exactly
  what a browser sends as `Origin` there. `config.py` grows the defaults for the dev paths, so a
  fresh checkout works from `.env` alone; every new file is gitignored.
- **`check()` adds one refusal:** a signup mode other than `owner` (D1), with a message naming AB2.

### 3.2 `auth/gate.py` — Symr's allowlist

- `ALLOWED_ALWAYS = {"/health", "/login", "/forgot"}` (unchanged), `ALLOWED_PREFIXES =
  ("/login/", "/reset/", "/auth/static/", "/static/", "/api/v1/")`, plus the exact path `/api/v1`
  if Flask serves the index there. `/static/` is open because the sign-in pages need Bootstrap and
  everything under it is in the public repo already. `/api/v1/` is D2, **temporary until AB3**, with
  a comment saying so.
- `safe_next`'s fallback is **`/`**, not `/account`: after signing in Finn lands on the home page.
- The canonical-host redirect (§4.2) is put before the gate deliberately, as `flask_layer.init_app`'s
  own comment allows.

### 3.3 Templates

The auth pages render Symr's look — Bootstrap's form markup, Symr's `style.css` — in a **minimal
shell of their own** (`templates/auth/base.html`): no navbar, no search, no scoring banner, since
none of it works without a sign-in. The theme follows the site's: the shell carries the same
no-flash inline `<head>` script as `templates/base.html` (one source, both templates render it), and
`gate.PAGE_HEADERS`' CSP admits **that one script by its SHA-256 hash**, computed once at import —
never `'unsafe-inline'`. The CSP also gains `font-src 'self'` (Bootstrap Icons' font, which
`default-src 'none'` blocks). UI copy per CLAUDE.md's *Frontend*: terse, no hint text, an
explanation only where the page can't speak for itself. In owner mode the account page shows no
invite section.

The site's own pages keep no CSP (unchanged); they gain `gate.SECURITY_HEADERS` (`nosniff`,
`Referrer-Policy: same-origin`) through the layer's `after_request`.

## 4. Wiring it into `app.py`

### 4.1 The hooks, in order

`flask_layer.init_app(app)` is called in `create_app()`, which inserts the gate at the front. The
resulting `before_request` order:

1. **`canonical_host`** (new, §4.2) — reveals nothing, so it may precede the gate.
2. **`auth_gate`** (flow-auth) — origin check, allowlist, principal. Refuses with 403 / 401 JSON /
   303 to `/login?next=…`.
3. `set_api_context` (unchanged).
4. **`require_spotify`** (was `require_login`, §4.5).
5. `refresh_scores` (unchanged; its exemption follows `require_spotify`'s).

`reject_cross_origin_writes` and `_cross_origin_rejection` are deleted (D8, §4.4).

### 4.2 Canonical host

T §1's redirect moves out of Spotify's route into a hook covering **GET `/login` and GET
`/spotify/login`**: when `SPOTIFY_CANONICAL_HOST` is set, the request's hostname (hostname only —
never scheme or port, T §1.3's rule, kept) differs and `canonical` is not among the args, redirect
to `SPOTIFY_CANONICAL_ORIGIN` + the same path + the same query with `canonical=1` added. Why both:
the sign-in cookie is per host exactly as Flask's session is, and the origin check compares against
the canonical origin, so a sign-in started on `localhost` would fail its own POST. Everything else
follows: a gated page on a non-canonical host has no cookie, goes to `/login`, and lands on the
canonical host.

### 4.3 v1

Unchanged in behaviour (D2): the gate lets `/api/v1/…` through with no principal; `require_spotify`
keeps the Blueprint exemption it has today (Z1 §4.1, still before `get_spotify_client()`).
**One real change:** the gate's origin check runs *before* its allowlist, so a v1 **write** with
neither `Origin` nor `Sec-Fetch-Site` (curl, a script) is now refused 403 — it used to pass under
cross-site-writes §2.4. Nothing calls v1's writes that way today (desk-music is GET only); AB3's
bearer keys are exempt from the origin check by construction.

### 4.4 The origin check replaces `cross-site-writes.md`

The gate's `origin_ok` is strictly tighter for every request Symr serves: `Origin`, when present,
must equal the configured origin exactly (scheme included — fine now, because the origin is
configured rather than read from `Host`); with no `Origin`, only `Sec-Fetch-Site: same-origin`
passes. Two rules of the old hook are **dropped**: `Sec-Fetch-Site: none` no longer passes a write,
and neither header no longer passes. `cross-site-writes.md` gets a superseded line pointing here;
its §1 reasoning (why a write needs the check at all) stays true.

### 4.5 The Spotify guard

`require_login` becomes **`require_spotify`**: it now runs only for a request the gate let through
with a principal, and asks only whether Symr's Spotify connection exists.

- `_PUBLIC_ENDPOINTS = {"login", "callback", "static"}` is **gone**. `/callback` and
  `/spotify/login` are gated like everything else: **only a signed-in account can connect Symr's
  Spotify**, where today anyone on the tailnet can. The hook skips exactly the endpoints that exist
  to make the connection (`spotify_login`, `callback`), the `static` endpoint, the auth Blueprint,
  `health`, and the v1 Blueprint.
- No Spotify token: a page redirects to `/spotify/login`, as today. An internal `/api/*` call answers
  **503 `spotify_not_connected`**, no longer **401 `not_authenticated`** — 401 now means only "not
  signed in" (the gate's), which Z1 §4.4 reserved it for. Every route-level `api_error(
  "not_authenticated", 401)` for a missing Spotify client changes the same way, and the JS that
  reads them is checked for a 401 special case.

### 4.6 Routes

- Spotify's `/login` → **`/spotify/login`** (endpoint `spotify_login`). `/callback` keeps its path:
  it is the redirect URI registered in the Spotify app for all three origins.
- **`/health`** — new, allowlisted, `200` with a plain `ok`, touching nothing. `deploy/deploy.sh`
  health-checks it instead of `/login` (which now serves the sign-in page with a 200 to anyone, so it
  no longer proves the app is wired).
- **Account menu** (D6) in `templates/base.html`'s utility slot, shown for a signed-in account: a
  Bootstrap dropdown (click, which is fine here — it is not the hover-to-`/dev` gear) with *Account*
  (`/account`) and *Sign out*, a POST form to `/account/sign-ins/<own id>/revoke`. With the dev
  sign-in (dev checkout only) the icon shows a plain *dev* label instead, since `/account` refuses
  it.

**Every route and the check it goes through.** There is one permission in AB1: a signed-in
account (or the dev sign-in, dev checkout only) may do everything. So:

| routes | check |
|---|---|
| `/health`; `/login`, `/login/*`, `/forgot`, `/reset/*`; `/static/*`, `/auth/static/*` | none (allowlist) |
| `/signup`, `/signup/*` | none while no account exists; gated after (D1) |
| `/api/v1`, `/api/v1/*` (the `api` Blueprint) | none until AB3 (D2); writes still need the origin check |
| `/account`, `/account/*` | an account's own sign-in only (no dev sign-in); credential changes behind the fresh check |
| `/spotify/login`, `/callback` | gate |
| every other page: `/`, `/search`, the entity pages, `/canvas`, `/dev` and every `/dev/*`, the stubs | gate, then `require_spotify` |
| every internal `/api/*`: snapshot, roundtrip, canonical, backfill, history, scrobble, scoring, search, artists, label, card, board, export | gate, then `require_spotify` |
| any unknown path | gate — answers exactly like a gated known one |

### 4.7 Tests infrastructure

`tests/conftest.py`'s top sets the auth environment beside the existing redirects (`SYMR_AUTH_DB`
and the key, outbox and dev-login files in the run's temp directory, dev mode) before any project
import. `client` becomes **signed in as a real account** (a fixture account made through
`auth.signup`'s module, with cheap hashing per `lessons/testing.md`), so every existing test keeps
working unchanged; a new `anon_client` is the unauthenticated one. `tests/auth/`'s own `conftest.py`
is reconciled with Symr's root one (the socket block and the connect guard stay in force; flow's
fake SMTP2GO transport is how mail is observed). `routes_catalog.py` gains the auth routes and
`/health`, and its both-ways check still holds.

## 5. What must never happen

- **No second account before AB2.** `owner` is the only mode `check()` accepts, and owner mode closes
  `/signup` the moment an account exists.
- **Nothing reaches Spotify for a request nobody signed in for.** The gate runs before
  `require_spotify` (whose `get_spotify_client()` can POST a token refresh) and before
  `refresh_scores`; v1's existing exemption ordering is unchanged.
- **The Spotify state check is untouched** (T §1): `/callback` still refuses a missing or wrong state
  before the token exchange.
- **No secret in a log, the DB backup, the repo or the chat.** The TOTP key file is not in either
  backup (it lives in `/data`, the backups copy only the two databases), so a backup can't produce
  codes; the SMTP2GO key is typed on the box (§8).

## 6. The deploy side

- `deploy/backup.sh` backs up **both** databases with `VACUUM INTO` (`symr-<date>.db` and
  `auth-<date>.db`, same directory, same 30-day retention), refusing as today if `symr.db` is
  missing; a missing `auth.db` is skipped with a line saying so (it does not exist until the first
  start after deploy).
- `deploy/symr.env.example` gains the production rows of §3.1's table (the key as a placeholder).
- `deploy/deploy.sh`'s health check moves to `/health` (§4.6).
- **The reset command**, run by Finn only:
  `docker compose -f /srv/stacks/symr/repo/deploy/docker-compose.yml exec symr python -m auth.reset <email>`.
  `stackctl` never gains an `exec` verb for the stack. Goes in `deploy/bootstrap.md`'s operations
  notes and `/srv/fe-pro/services/symr.md`.
- `docker-compose.yml`'s port comment (Symr "unauthenticated at the app level") and Q §12's "no
  application login" wording are updated to say pages need a sign-in while v1 doesn't until AB3.
  Q §12's tripwire itself stays as it is: the exposure is still tailnet-only, and AB4 rewords it.
- **Passkeys are bound to the domain.** Any added on `symr.fmje.dev` stop working at AB4's move to
  `symr.ca`; AB4 re-adds them (password plus code keeps working through the move). Recorded in the
  roadmap's AB4 section.

## 7. Docs this step changes

- `CLAUDE.md`: the flow-auth module's *Auth and public pages* section, the Keep It Simple line, the
  `auth/` Codebase Map bullets and the Tech Stack pins land **in this plan session** with the copy.
  Implement then updates the `app.py` map entry (the four hooks, the Spotify guard's new meaning,
  `/spotify/login`, `/health`), the `config.py` entry, `deploy/`'s, and the `auth/` bullets wherever
  Symr's copy departs from flow's.
- `docs/specs/cross-site-writes.md`: superseded line (§4.4).
- At Verify, after the deploy: `/srv/fe-pro/services/symr.md` (no longer "no application-level
  login"; sign-in, reset command, mail, the new env rows, `auth.db` and `auth-key` in `data/`) and
  `SERVER.md`'s service row (*exposure*: tailnet, login; v1 open until AB3), committed in
  `/srv/fe-pro`.

## 8. The production secrets

One `run-reviewed` script, `/srv/fe-pro/review/symr-AB1-auth-env.sh`, written and tested at
Verify (as `agent`: `bash -n`, every check it can run), before the redeploy (production refuses to
start without the key):
- refuses unless root, and unless `/srv/stacks/symr/symr.env` exists and holds none of the four
  `SYMR_AUTH_DB` / `SYMR_AUTH_KEY_FILE` / `SYMR_MAIL_FROM` / `SYMR_SMTP2GO_KEY` lines yet;
- backs the file up per SERVER.md's *Backups of changed files*
  (`/var/backups/retired/srv/stacks/symr/symr.env.bak-<date>-symr-AB1`, mode 600), deleted once
  Verify confirms the deploy;
- asks for the SMTP2GO key with `read -s`, refuses an empty one, appends the four lines, keeps
  `finne:finne 600`, and prints the variable names it wrote — never a value.

`auth.db` and `auth-key` are made by the app on first start, as `svc`, in `data/`.

## 9. Verify's production round

Plan-mandated (flow-auth): after the script and Finn's `deploy/deploy.sh`, with Finn at hand on his
phone and a laptop —
1. Sign up at `https://symr.fmje.dev/signup` (owner); the page is gone afterwards.
2. Real mail arrives from `symr@fmje.dev` (an emailed code).
3. Set up TOTP; sign out; sign in with password + TOTP; with password + emailed code; with a passkey
   added on the phone, and one on the laptop; with a recovery code (a security email arrives for it).
4. Connect Spotify through `/spotify/login` while signed in; the pages work.
5. From a browser that isn't signed in: every page redirects to `/login`, an internal `/api/*` call
   answers 401, an unknown path answers the same, and v1 still answers (desk-music keeps working —
   check its log).
6. `curl -sI` on production: the cookie's `__Host-symr` name and `Secure; HttpOnly; SameSite=Lax`,
   `Cache-Control: no-store` and the CSP on auth pages, `Referrer-Policy: same-origin` everywhere.
7. The next nightly backup holds `auth-<date>.db` (or Finn runs the backup service once).

Passkeys can't run on the plain-HTTP dev server, and WebAuthn refuses an IP address as an RP id, so
they are tested in the suite with a software authenticator and on production by hand (step 3).

## 10. Harvest notes (for `.claude/flow/for-harvest.md`, written in this plan session)

- `SIGN_IN_LIFETIME` belongs in `settings.py` (Symr 40 days, switchyard 7).
- `PAGE_HEADERS`' CSP has no `font-src`, which blocks an icon font, and no way to admit a site's
  inline theme script by hash.
- A repo that already has a canonical origin (Symr's Spotify redirect URI) should derive `origin`
  from it rather than set a second variable that can disagree.

## Tests

What the suite should assert. Where a clause replaces an existing rule, the rule it replaces is
named, so a fixture can't silently agree with the old one.

- **The gate by enumeration** (replaces `_PUBLIC_ENDPOINTS = {"login", "callback", "static"}`): for
  every case in `routes_catalog.py`, the anonymous client gets through exactly when the route is in
  §4.6's allowlist rows, and otherwise a 303 to `/login?next=…` (an HTML GET outside `/api/`) or a
  401 JSON; **`/callback` in particular is now refused anonymously**, and with a valid-looking
  state the token exchange is never reached (spy, as today's `/callback` tests). An unknown path
  answers exactly like a gated known one. The allowlist equals the spec's, as a set.
- **Internal `/api/*` refuses an anonymous caller even with a live Spotify token** (replaces "the
  guard passes whenever a token exists") — the fixture must have the token, or the test cannot tell
  the two rules apart.
- **Signed in, no Spotify token:** a page redirects to `/spotify/login`; an internal `/api/*` call
  answers 503 `spotify_not_connected` (replaces 401 `not_authenticated`).
- **v1 answers anonymously** (D2), and a v1 write with neither `Origin` nor `Sec-Fetch-Site` is
  refused 403 (replaces cross-site-writes §2.4, "neither header passes").
- **The origin check** (replaces cross-site-writes §2.2's `Sec-Fetch-Site: none` passing, and §2.3's
  scheme-blind host match): a write with `Origin` equal to the configured origin passes; with the
  right host but the wrong scheme is refused; `Sec-Fetch-Site: none` is refused; `same-origin`
  passes.
- **Owner mode:** `/signup` answers with no account and is gated once one exists; `check()` refuses
  `invite` and `open`.
- **40-day sign-ins** (replaces flow-auth's 7): a sign-in last used 39 days ago is accepted, 41 days
  refused — a fixture at 8 days must pass, or the test can't tell 40 from 7.
- **`next` falls back to `/`** (replaces `/account`).
- **Canonical host:** GET `/login` and `/spotify/login` on a non-canonical hostname redirect once to
  the canonical origin with path and query kept; a different port alone does not redirect (T §1.3);
  `canonical=1` stops a second hop; a gated page on the wrong host still ends at `/login`.
- **`/health`** answers 200 anonymously.
- **Auth origin is `SPOTIFY_CANONICAL_ORIGIN`** — changing `SPOTIFY_REDIRECT_URI` changes what the
  origin check accepts.
- **Auth page headers:** the CSP admits the theme script's actual hash (the hash of the text the
  shell renders, so editing the script without the hash fails) and `font-src 'self'`, and never
  `'unsafe-inline'`.
- **The account menu** renders for a signed-in account and posts *Sign out* to the current sign-in's
  revoke route; signing out then makes the next page request redirect to `/login`.
- **flow-auth's own suite** (`tests/auth/`) runs inside Symr's, adapted to Symr's values, including
  the software-authenticator passkey tests and the fake-transport mail-failure test.
- `deploy/backup.sh`: none in the suite — a shell script on the box, checked at Verify (§9 step 7).
