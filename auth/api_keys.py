"""API keys for the v1 JSON API (docs/specs/accounts-AB3.md): flow-auth's
`machine_tokens` with its mechanics kept and its permission model replaced.

The mechanics that hold: a key is `KEY_PREFIX` plus 256 random bits, shown once
and stored as its SHA-256; it belongs to one account and acts for it; it is
never edited (to change one, make a new one and revoke the old, so a key's
access never widens after it is made); making one needs the fresh check and
sends a security email; revoking needs neither; a revoked or expired key is
refused exactly like an unknown one.

The permission model is Symr's: *access* (read-only or read-and-write) and a
separate "can make Spotify requests" switch, which is a different thing because
it spends a quota that is shared with everything else on the account's app.
`permits` is the only place a v1 permission is decided. A key reaches only v1;
that is the gate's rule (`gate.decide`), so a route added later is closed to
keys by default, and a key can never make, list or revoke keys because
`/account` admits only an account's own sign-in.

Invariants: the only module that runs SQL on `auth_api_keys`, versioned under
its own name. Never logs or stores a raw key.

    flask_layer.init_app(app, extensions=[api_keys])
"""

from dataclasses import dataclass

from auth import accounts, flows, gate, keys, store

KEY_PREFIX = "symr_"
#: What the form offers for an expiry: its value -> days (None: never).
EXPIRIES = {"never": None, "30": 30, "90": 90, "365": 365}
ACCESS = ("read", "write")
NAME_LIMIT = 100
#: Last use is written at most this often (seconds).
TOUCH_GAP = 60

MIGRATIONS = [
    """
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
    """,
]


@dataclass(frozen=True)
class Key:
    id: int
    name: str
    can_write: bool
    can_spend: bool


# -- storage ----------------------------------------------------------------------

def insert_key(conn, account_id, key_hash, name, can_write, can_spend, expires_at):
    return conn.execute(
        "INSERT INTO auth_api_keys (account_id, key_hash, name, can_write, can_spend, "
        "expires_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (account_id, key_hash, name, int(can_write), int(can_spend), expires_at,
         store.now())).lastrowid


def get_live_key(conn, key_hash):
    """A key that is neither revoked nor expired."""
    return conn.execute(
        "SELECT * FROM auth_api_keys WHERE key_hash = ? AND revoked_at IS NULL "
        "AND (expires_at IS NULL OR expires_at > ?)", (key_hash, store.now())).fetchone()


def touch_key(conn, key_id):
    conn.execute(
        "UPDATE auth_api_keys SET last_used_at = ? WHERE id = ? "
        "AND (last_used_at IS NULL OR last_used_at <= ?)",
        (store.now(), key_id, store.later(-TOUCH_GAP)))


def list_keys(conn, account_id):
    """The account's unrevoked keys, newest first. Never the hash."""
    rows = conn.execute(
        "SELECT id, name, can_write, can_spend, expires_at, created_at, last_used_at "
        "FROM auth_api_keys WHERE account_id = ? AND revoked_at IS NULL "
        "ORDER BY created_at DESC, id DESC", (account_id,)).fetchall()
    now = store.now()
    return [dict(row, expired=row["expires_at"] is not None and row["expires_at"] <= now)
            for row in rows]


def revoke_key(conn, account_id, key_id):
    cursor = conn.execute(
        "UPDATE auth_api_keys SET revoked_at = ? WHERE id = ? AND account_id = ? "
        "AND revoked_at IS NULL", (store.now(), key_id, account_id))
    return cursor.rowcount == 1


# -- the gate and the check -------------------------------------------------------------

def resolve(auth, conn, raw):
    """The gate's resolver for `KEY_PREFIX` keys. A revoked, expired or unknown
    key is the same None, with the same work done."""
    row = get_live_key(conn, keys.digest(raw))
    # A suspended account's keys are the same 401 as an unknown one (admin-portal-AF2.md §6).
    if row is None or store.account_suspended(conn, row["account_id"]):
        return None
    touch_key(conn, row["id"])
    return gate.Principal("key", account_id=row["account_id"], extra=Key(
        row["id"], row["name"], bool(row["can_write"]), bool(row["can_spend"])))


def permits(principal, need):
    """The one check a v1 permission goes through. `need` is "read", "write" or
    "spend". A key has what it was made with; a signed-in account (the cookie)
    and the dev sign-in have everything; anything else nothing."""
    if need not in ("read", "write", "spend"):
        raise ValueError(f"unknown permission: {need!r}")
    if principal is None:
        return False
    if principal.kind in ("user", "dev"):
        return True
    if principal.kind != "key":
        return False
    if need == "read":
        return True
    return principal.extra.can_write if need == "write" else principal.extra.can_spend


# -- the keys page ----------------------------------------------------------------------

def _page(req, conn, new_key=None, problem="", status=200):
    return flows.page("auth/api_keys.html", status,
                      keys=list_keys(conn, req.principal.account_id), new_key=new_key,
                      problem=problem, expiries=list(EXPIRIES),
                      message=flows.MESSAGES.get(req.query.get("msg", ""), ""))


def keys_page(a, req):
    if (refused := flows.need_fresh(req, "/account/keys")):
        return refused
    with a.conn() as conn:
        return _page(req, conn)


def _problem(form):
    name = form.get("name", "").strip()
    if not name or len(name) > NAME_LIMIT:
        return f"Give the key a name of up to {NAME_LIMIT} characters."
    if form.get("access") not in ACCESS or form.get("expiry") not in EXPIRIES:
        return "Invalid choice."
    # An unchecked checkbox sends nothing; a checked one sends its value.
    if form.get("spend", "1") != "1":
        return "Invalid choice."
    return None


def make_key(a, req):
    if (refused := flows.need_fresh(req, "/account/keys")):
        return refused
    form = req.form
    with a.conn() as conn:
        if (problem := _problem(form)):
            return _page(req, conn, problem=problem, status=400)
        account_id, name = req.principal.account_id, form["name"].strip()
        raw = KEY_PREFIX + keys.new_token()
        days = EXPIRIES[form["expiry"]]
        insert_key(conn, account_id, keys.digest(raw), name, form["access"] == "write",
                   "spend" in form, None if days is None else store.later(days * 86400))
        sent = accounts.notify(conn, a.mailer, account_id, f"An API key was made: {name}")
        return _page(req, conn, new_key=raw, problem="" if sent else flows.MAIL_FAILED)


def revoke_api_key(a, req, key_id):
    # No fresh check: making things safer is never made harder.
    with a.conn() as conn:
        if not revoke_key(conn, req.principal.account_id, key_id):
            return flows.not_found()
    return flows.go("/account/keys?msg=key_revoked")


ROUTES = [
    (("GET",), "/account/keys", keys_page),
    (("POST",), "/account/keys", make_key),
    (("POST",), "/account/keys/<int:key_id>/revoke", revoke_api_key),
]


def setup(a):
    store.migrate(a.settings.db_path, "api_keys", MIGRATIONS)
    gate.register_bearer(KEY_PREFIX, resolve)
    flows.MESSAGES["key_revoked"] = "Key revoked."
    if ("API keys", "/account/keys") not in flows.ACCOUNT_LINKS:
        flows.ACCOUNT_LINKS.append(("API keys", "/account/keys"))
