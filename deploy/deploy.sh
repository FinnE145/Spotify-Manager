#!/bin/sh
set -eu

# docs/specs/host-on-fe-pro-Q.md §9. Run on fe-pro, as finne, after the
# branch has been merged to main and pushed -- that's the Verify finish-up's
# job, not this script's. It used to run from the laptop over ssh and end by
# pulling the newest backup down (§7.4); since 2026-12-08 the main checkout
# is on fe-pro and the nightly backup on the box's other drive is the only
# copy, so neither the ssh nor the pull is left.

REPO="/srv/stacks/symr/repo"
COMPOSE="$REPO/deploy/docker-compose.yml"

echo "deploy.sh: pulling latest"
git -C "$REPO" pull --ff-only

echo "deploy.sh: rebuilding and restarting the container"
# Safe to run while a job is active and needs no guard: `up -d --build`
# replaces the old container, which delivers SIGTERM -- serve.py's handler,
# which stops the job at its own safe point (§6).
docker compose -f "$COMPOSE" up -d --build

echo "deploy.sh: waiting for the health check"
# `up -d` returns as soon as the container is *created*, not when waitress
# is listening, so this retries for up to 30s. /health is the target because
# the gate lets it through with no sign-in and it touches nothing: no Spotify
# request, no recompute -- a health check that spent either every time would
# be worse than none. (/login can't be: it now answers 200 to anyone, so it
# proves nothing about the app being wired, docs/specs/accounts-AB1.md §4.6.)
# The container's port is published to fe-pro's own loopback only (§3.3),
# which is where this runs.
healthy=0
i=1
while [ "$i" -le 30 ]; do
    code="$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:45660/health 2>/dev/null || true)"
    if [ "$code" = "200" ]; then
        healthy=1
        break
    fi
    sleep 1
    i=$((i + 1))
done

if [ "$healthy" != "1" ]; then
    echo "deploy.sh: health check failed -- /health did not return 200 within 30s" >&2
    exit 1
fi

echo "deploy.sh: healthy"
