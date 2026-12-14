# Bootstrap: hosting Symr on `fe-pro`

One-time setup, run by hand (`docs/specs/host-on-fe-pro-Q.md` §8). Deliberately not a
script: most of this is Finn's to do, and a repeatable script that silently re-did it
would be dangerous — step 6 in particular stops the laptop app and moves its database.

Machine facts this assumes (measured 2026-08-23, don't re-derive): `fe-pro` is reachable
over Tailscale as `fe-pro.tail78f5ec.ts.net` / `100.64.132.111`, `finne` is uid:gid `1000:1000`,
`/srv` has 864 G free and is where Symr lives, and port 45660 is free on the host.

**Since AB1 (2026-12-09) the container and the backup run as `symr` (uid:gid `2011:2011`),
Symr's own account, not the shared `svc`, because `data/` holds the sign-in database and its
key; from 2026-11 until then they ran as `svc`.** `symr` owns `data/` and `/var/backups/symr`; the stack directory,
`repo/` and `symr.env` stay `finne`'s. The `chown`s below are written for that. `~/SERVER.md`
("Accounts") is the reference.
On a fresh box, make the account before anything below:
`sudo groupadd --system --gid 2011 symr && sudo useradd --system --uid 2011 --gid 2011 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin symr`.

Steps 1, 2, 9 and 10 describe the Caddy front (2026-09-15). The original bootstrap on 2026-08-23
used `tailscale serve` instead — `docs/specs/host-on-fe-pro-Q.md` §3.1 records both and why it
changed; nothing in the Symr container differs between the two.

## 1. Point `symr.fmje.dev` at the tailnet IP

In Cloudflare's DNS for `fmje.dev`, add an **A record** `symr` → `100.64.132.111`, **DNS-only**
(grey cloud, not proxied). The name is public but the address is CGNAT space (`100.64.0.0/10`)
that only routes inside the tailnet, so anyone off it resolves the name and then can't connect —
which is the whole reachability story, and why proxying it through Cloudflare's edge would trip
Q §12 on the spot. Confirm from a tailnet device:

```bash
dig +short symr.fmje.dev
```

Exactly `100.64.132.111`, nothing else.

Also create a Cloudflare **API token** scoped to *Zone → DNS → Edit* on the `fmje.dev` zone only.
Caddy uses it for the DNS-01 challenge in step 9 — the machine isn't reachable from the internet,
so the HTTP-01 challenge can never work here, and DNS-01 is what lets a tailnet-only host carry a
real Let's Encrypt certificate.

## 2. Register the server's redirect URI with Spotify

In the Spotify developer dashboard, add `https://symr.fmje.dev/callback` as a second redirect
URI on the app — **keep the existing loopback one** (`http://127.0.0.1:45660/callback`), which
the laptop still uses.

## 3. Create `/srv/stacks/symr`

The one privileged step — `/srv/stacks` is root-owned. Use `ssh -t`, since `sudo` prompts.

```bash
ssh -t fe-pro "sudo mkdir -p /srv/stacks/symr && sudo chown 1000:1000 /srv/stacks/symr"
```

**`/srv/stacks/<service>/` is the machine's convention, not Symr's choice** — one directory per
hosted service, each with a `data/` subdirectory bind-mounted to `/data` in its container. The
Minecraft stack at `/srv/stacks/minecraft/` is the same shape, and Docker's own `data-root` is
moved to `/srv/docker` by `/etc/docker/daemon.json`. `~/SERVER.md` on the machine is the full
description. Symr diverges in two ways on purpose: its stack directory is `finne`-owned rather
than root-owned, so `deploy.sh` needs no `sudo`; and its compose file stays inside `repo/deploy/`
rather than at the stack root, because Symr is built from source and the compose belongs with the
commit it builds.

## 4. Clone the repo

```bash
ssh fe-pro "git clone https://github.com/FinnE145/Spotify-Manager /srv/stacks/symr/repo"
```

## 5. Write `symr.env`

Copy `deploy/symr.env.example` to `/srv/stacks/symr/symr.env` on the server (mode 600), and fill
in the real values — same Spotify client id/secret as the laptop, the server's own
redirect URI (already in the example), and a **fresh** `SYMR_SECRET_KEY`:

```bash
ssh fe-pro "python3 -c 'import secrets; print(secrets.token_hex(32))'"
```

Do not reuse the laptop's `SYMR_SECRET_KEY`.

```bash
scp deploy/symr.env.example fe-pro:/srv/stacks/symr/symr.env
ssh fe-pro "chmod 600 /srv/stacks/symr/symr.env"
# then edit /srv/stacks/symr/symr.env on the server by hand
```

## 6. Copy the database across

**Stop the laptop app first.** Then send the database through `VACUUM INTO` rather than
rsyncing `symr.db` directly — stopping the app is *not* on its own enough to make a bare file
copy safe. The database is in WAL mode, and a stopped app routinely leaves a populated
`symr.db-wal` beside it (there was 3.1 MB of it on 2026-08-23); copying only the `.db` silently
drops every transaction still sitting in that WAL. `VACUUM INTO` writes one consistent,
compacted file with no `-wal`/`-shm` to carry across, which is the same reason §7.1 uses it for
the nightly backup.

```bash
ssh fe-pro "mkdir -p /srv/stacks/symr/data"

python3 -c "import sqlite3; c = sqlite3.connect('symr.db'); c.execute('VACUUM INTO ?', ('/tmp/symr-transfer.db',)); c.close()"
rsync -az /tmp/symr-transfer.db fe-pro:/srv/stacks/symr/data/symr.db
rm /tmp/symr-transfer.db

rsync -az .spotipy_cache fe-pro:/srv/stacks/symr/data/.spotipy_cache
rsync -az data/streaming_history fe-pro:/srv/stacks/symr/data/
ssh -t fe-pro "sudo chown -R symr:symr /srv/stacks/symr/data && sudo chmod 750 /srv/stacks/symr/data"
```

Check the row counts match on both sides before going further — `track`, `play`,
`reviewed_pair`, `generation`, `membership`, `snapshot` and `canonical_group` are a good
spread, and a truncated transfer shows up immediately.

No trailing slash on `data/streaming_history` — with one, rsync copies the folder's
*contents* into `/srv/stacks/symr/data/` and the timestamped export folders land loose there
instead of under `/srv/stacks/symr/data/streaming_history/`, which is where `SYMR_UPLOAD_ROOT`
points.

Copying `.spotipy_cache` means no re-login is needed on first boot — see step 10.

Then repoint the existing `play_import.folder` values, which are laptop-relative
(`data/streaming_history/<ts>`) and would resolve against the container's `/app` working
directory — where there is no `data/`, since `.dockerignore` excludes it. Without this the
re-import button on `/dev/import` fails for every export copied across; fresh uploads are
unaffected, as they store the container path.

Run this **on the server** (`ssh fe-pro` first), so the quoting stays readable:

```bash
python3 - <<'EOF'
import sqlite3

conn = sqlite3.connect("/srv/stacks/symr/data/symr.db")
n = conn.execute(
    "UPDATE play_import SET folder = '/data/streaming_history/' || "
    "substr(folder, length('data/streaming_history/') + 1) "
    "WHERE folder LIKE 'data/streaming_history/%'"
).rowcount
conn.commit()
conn.close()
print("repointed", n, "rows")
EOF
```

## 7. Set up the backup timer

The repo is already on the server from step 4, so the units are copied from there — no `scp`
from the laptop. Use `ssh -t`: every `sudo` here prompts for a password.

```bash
ssh -t fe-pro "sudo install -d -m 750 -o symr -g symr /var/backups/symr"
ssh -t fe-pro "sudo cp /srv/stacks/symr/repo/deploy/symr-backup.{service,timer} /etc/systemd/system/ && \
  sudo systemctl daemon-reload && \
  sudo systemctl enable --now symr-backup.timer"
```

Confirm with `systemctl list-timers symr-backup.timer` — it should show the next run at
00:00 UTC.

## 8. Build and start the container

```bash
ssh fe-pro "cd /srv/stacks/symr/repo/deploy && docker compose up -d --build"
```

## 9. Start the `caddy` stack

Caddy is its own stack at `/srv/stacks/caddy/` — a machine-level service, not part of Symr's
deployment, so its files live on the box (and are described in `~/SERVER.md`), not in this repo.
They are small enough to reproduce from here. `finne`-owned like Symr's, so no `sudo`:

`Dockerfile` — the stock image has no Cloudflare DNS module, so it is built in:

```dockerfile
FROM caddy:2-builder AS builder
RUN xcaddy build --with github.com/caddy-dns/cloudflare
FROM caddy:2
COPY --from=builder /usr/bin/caddy /usr/bin/caddy
RUN setcap cap_net_bind_service=+ep /usr/bin/caddy
```

(The `setcap` line since 2026-11: Caddy runs as `svc` with only `NET_BIND_SERVICE`, and copying
the binary over drops the stock image's file capability.)

`Caddyfile` — **the `bind` line is the security boundary.** Caddy runs with `network_mode: host`
so it can reach Symr's loopback-only port, which also means it could listen on every interface;
binding to the tailnet IP is what keeps `symr.fmje.dev` tailnet-only. Never widen it to `0.0.0.0`
without reading Q §12 first:

```caddyfile
symr.fmje.dev {
	bind 100.64.132.111

	tls {
		dns cloudflare {env.CF_API_TOKEN}
	}

	reverse_proxy 127.0.0.1:45660
}
```

`cloudflare.env` — one line, `CF_API_TOKEN=<the step 1 token>`, mode 600, never in git.

`docker-compose.yml`:

```yaml
services:
  caddy:
    build: .
    container_name: caddy
    restart: unless-stopped
    network_mode: host
    env_file:
      - ./cloudflare.env
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - ./data:/data
      - ./config:/config
```

Then:

```bash
ssh fe-pro "cd /srv/stacks/caddy && docker compose up -d --build"
```

Confirm the bind took before anything else: `ss -ltn | grep -E ':443|:80 '` on the box must show
`100.64.132.111:443` and `100.64.132.111:80` — **not** `0.0.0.0` or `*`. Then
`curl -I https://symr.fmje.dev/` from a tailnet device should answer with a Let's Encrypt
certificate (a `curl: (60)` means the DNS-01 challenge hasn't completed — `docker logs caddy`).

`reverse_proxy` passes the browser's `Host` header through unchanged, which the canonical-host
check on `/login` and `/spotify/login` depends on (`docs/specs/small-fixes-T.md` §1) — step 10 proves it.

## 10. Verify

From a tailnet device, browse to `https://symr.fmje.dev/`. Confirm:

- it asks you to sign in first (AB1, `docs/specs/accounts-AB1.md`); once signed in, it loads
  already connected to Spotify (the copied token cache) — no redirect to `/spotify/login`;
- `/dev/snapshot` shows the expected playlist counts, matching the laptop's before step 6;
- the scoring-failure banner is absent.

The new redirect URI still has to be exercised once for future logins to work — click
through `/spotify/login` manually to confirm it round-trips, even though the copied cache means
today's session doesn't need it. If you're already signed in to Spotify the whole bounce is two
invisible redirects; the proof is a fresh `.spotipy_cache` in `/srv/stacks/symr/data/` and a
`POST accounts.spotify.com/api/token` row with context `callback` in `api_request`.

Also check the proxy forwards `Host`, which nothing above exercises on its own:

```bash
curl -sI https://symr.fmje.dev/spotify/login | grep -i location
```

Signed out, that is a redirect to the sign-in page, which proves the gate. Run it from a browser's
session instead (or read the app log) to see Spotify's side: it must point straight at
`accounts.spotify.com`. A `Location: https://symr.fmje.dev/spotify/login?canonical=1`
means the proxy rewrote `Host` and the app never sees its canonical hostname — T §1.3 says what to
do about that (trust the forwarded host; do not widen the comparison).

---

Bootstrap is done. From here on, redeploys go through `deploy/deploy.sh`
(`CLAUDE.md`'s `## Commands` → Deploy).

## Operations notes

- **Account recovery** is a command Finn runs on the box, never reachable through the web or by an
  agent (`stackctl` has no `exec` verb for this stack, on purpose):

  ```bash
  docker compose -f /srv/stacks/symr/repo/deploy/docker-compose.yml exec symr python -m auth.reset <email>
  ```

  It removes the password, authenticator app, passkeys and recovery codes, ends every sign-in and
  prints a one-use link to set a new password within 15 minutes.
- **Reopening onboarding for an account** (`docs/specs/onboarding-AD1.md` §4.4) is a command too, run the
  same way and never reachable through the web:

  ```bash
  docker compose -f /srv/stacks/symr/repo/deploy/docker-compose.yml exec symr python -m setup_reopen <email>
  ```

  It puts the account back at page 7 of setup (the streaming history export) and deletes nothing.
- **First deploy after AB1** needs the four auth lines in `symr.env` first (production refuses to
  start without the mail key): `/srv/fe-pro/review/symr-AB1-auth-env.sh`. `auth.db` and `auth-key`
  are then made by the app on first start, in `/srv/stacks/symr/data/`.
- **First deploy after AB2** (accounts-AB2.md §12) splits `symr.db` into `catalog.db` and
  `accounts/<account id>.db`. The app refuses to start while `symr.db` exists and `catalog.db` does
  not, so the migration runs first, once, in a one-off container, after a backup and with the old
  `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` still in `symr.env`:

  ```bash
  docker compose -f /srv/stacks/symr/repo/deploy/docker-compose.yml run --rm symr python -m migrate_accounts
  ```

  It never writes `symr.db`, builds the new files under staging names and renames them into place
  only after every row count matches, and deletes what it made if anything fails. `symr.db` stays
  where it is as the backup of record until the owner deletes it; the nightly backup dumps it too
  while it exists. Afterwards remove the two `SPOTIFY_*` lines from `symr.env` (each account sets its
  own Spotify app on `/settings`) and set `SYMR_SIGNUP_MODE=invite`.
