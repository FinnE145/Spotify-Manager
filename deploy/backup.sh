#!/bin/sh
set -eu

# docs/specs/host-on-fe-pro-Q.md §7. Runs on the HOST via a systemd timer
# (symr-backup.timer + symr-backup.service), not in the container: it uses
# the host's own stdlib Python 3.12 (SQLite 3.45.1) to run VACUUM INTO. The
# sqlite3 CLI is not installed on fe-pro and this script does not need it.
#
# VACUUM INTO writes a fresh, compacted, transactionally-consistent copy
# while the app keeps running. A plain `cp` against symr.db would be wrong:
# the database is in WAL mode, so live data is split across symr.db and
# symr.db-wal, and a bare copy mid-write would silently produce a torn file.

# Overridable only so the script can be tested as an unprivileged user; the unit sets neither.
DATA_DIR="${SYMR_BACKUP_DATA_DIR:-/srv/stacks/symr/data}"
BACKUP_DIR="${SYMR_BACKUP_DIR:-/var/backups/symr}"
RETENTION_DAYS=30

# accounts-AB2.md §3.2: since AB2 the library is catalog.db plus one file per account
# under accounts/ (and symr.db, the pre-AB2 file, stays beside them as the backup of
# record until the owner deletes it, so it is still dumped while it exists).
# accounts-AB1.md §6: the sign-in tables are their own file. The TOTP key
# (data/auth-key) is deliberately NOT copied, and neither is anything under
# accounts/ but its .db files: a backup must not be able to produce codes, and an
# account file holds its Spotify secret and token only sealed with that key.
DB_PATH="$DATA_DIR/symr.db"
CATALOG_PATH="$DATA_DIR/catalog.db"
ACCOUNTS_DIR="$DATA_DIR/accounts"
AUTH_DB_PATH="$DATA_DIR/auth.db"

DATE="$(date -u +%Y-%m-%d)"

mkdir -p "$BACKUP_DIR"

# sqlite3.connect() silently creates a new, empty database at a path that
# doesn't exist rather than erroring -- so every file is checked first, and the
# library itself must exist in one of its two layouts: a missing or misconfigured
# path would otherwise "succeed" with an empty backup instead of failing loudly.
if [ ! -f "$CATALOG_PATH" ] && [ ! -f "$DB_PATH" ]; then
    echo "backup.sh: neither $CATALOG_PATH nor $DB_PATH exists" >&2
    exit 1
fi

dump() {
python3 - "$1" "$2" <<'PYEOF'
import sqlite3
import sys

db_path, out_path = sys.argv[1], sys.argv[2]
conn = sqlite3.connect(db_path)
try:
    conn.execute("VACUUM INTO ?", (out_path,))
finally:
    conn.close()
PYEOF
}

# One file, dumped and checked. VACUUM INTO refuses to write over an existing
# file, so a same-day re-run (manual test, or a systemd retry after a transient
# failure) would otherwise hard-fail against its own earlier output. A failed or
# empty dump stops the script before the prune below: pruning after one is how you
# end up with thirty days of nothing to restore from.
backup_one() {
    rm -f "$2"
    dump "$1" "$2"
    if [ ! -s "$2" ]; then
        echo "backup.sh: $2 was not written" >&2
        exit 1
    fi
    echo "backup.sh: wrote $2"
}

if [ -f "$DB_PATH" ]; then
    backup_one "$DB_PATH" "$BACKUP_DIR/symr-$DATE.db"
fi
if [ -f "$CATALOG_PATH" ]; then
    backup_one "$CATALOG_PATH" "$BACKUP_DIR/catalog-$DATE.db"
fi
if [ -d "$ACCOUNTS_DIR" ]; then
    for account in "$ACCOUNTS_DIR"/*.db; do
        [ -f "$account" ] || continue
        backup_one "$account" "$BACKUP_DIR/account-$(basename "$account" .db)-$DATE.db"
    done
fi
if [ -f "$AUTH_DB_PATH" ]; then
    backup_one "$AUTH_DB_PATH" "$BACKUP_DIR/auth-$DATE.db"
else
    echo "backup.sh: $AUTH_DB_PATH does not exist yet, skipping it"
fi

find "$BACKUP_DIR" \( -name 'symr-*.db' -o -name 'auth-*.db' -o -name 'catalog-*.db' -o -name 'account-*.db' \) \
    -mtime "+${RETENTION_DAYS}" -delete
