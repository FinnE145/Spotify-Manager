"""Machine tokens: an example, not core. Contributed by switchyard (step O).

Copy this only if the repo wants tokens, and rewrite the permission model for
what the repo has: switchyard's is three areas, each none, read or write
(write includes read), and a token may do something if ANY area allows it:
- everything;
- chosen things (switchyard: projects), picked when the token is made;
- only what this token created, which also allows creating new things.
A repo with a different model (symr's per-account API keys, say) keeps the
mechanics below and replaces `allowed`, the level columns and the form. A
model other repos would want goes back to flow as another example.

The mechanics that hold whatever the model: a token is `TOKEN_PREFIX` plus 256
random bits, shown once and stored as its SHA-256; it belongs to one account
and acts for it; it is never edited (to change one, make a new one and revoke
the old, so a token's access never widens after it is made); making one needs
the fresh check and sends a security email; revoking needs neither; a revoked
or expired token is refused exactly like an unknown one; a token never reaches
an account page (the gate refuses any principal but a signed-in account there).

Invariants: the only module that runs SQL on the token tables, versioned under
their own name. Never logs or stores a raw token.

    flask_layer.init_app(app, extensions=[machine_tokens])
"""

from dataclasses import dataclass

from auth import accounts, flows, gate, keys, store

TOKEN_PREFIX = "tok_"
LEVELS = ("none", "read", "write")
LEVEL_RANK = {"none": 0, "read": 1, "write": 2}
#: What the form offers for an expiry: its value -> days (None: never).
EXPIRIES = {"never": None, "30": 30, "90": 90, "365": 365}
#: Last use is written at most this often (seconds).
TOUCH_GAP = 60

MIGRATIONS = [
    """
    CREATE TABLE auth_tokens (
        id INTEGER PRIMARY KEY,
        account_id INTEGER NOT NULL REFERENCES auth_accounts(id) ON DELETE CASCADE,
        token_hash TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        level_everything TEXT NOT NULL CHECK (level_everything IN ('none', 'read', 'write')),
        level_chosen TEXT NOT NULL CHECK (level_chosen IN ('none', 'read', 'write')),
        level_own TEXT NOT NULL CHECK (level_own IN ('none', 'read', 'write')),
        expires_at TEXT,
        created_at TEXT NOT NULL,
        last_used_at TEXT,
        revoked_at TEXT
    );
    -- The chosen things. No foreign key here, since what they are is the repo's;
    -- a repo adds one to its own table (switchyard: projects).
    CREATE TABLE auth_token_choices (
        token_id INTEGER NOT NULL REFERENCES auth_tokens(id) ON DELETE CASCADE,
        thing_id INTEGER NOT NULL,
        PRIMARY KEY (token_id, thing_id)
    );
    """,
]


def choices(conn, account_id):
    """What "chosen things" may pick from, as [(id, label)]. This repo's to
    fill (switchyard: the projects not hidden); none until it does."""
    return []


@dataclass(frozen=True)
class Token:
    id: int
    name: str
    everything: str
    chosen: str
    own: str
    chosen_ids: tuple


# -- storage ----------------------------------------------------------------------

def _with_choices(conn, row):
    ids = [r["thing_id"] for r in conn.execute(
        "SELECT thing_id FROM auth_token_choices WHERE token_id = ? ORDER BY thing_id",
        (row["id"],))]
    token = dict(row)
    del token["token_hash"]
    token["chosen_ids"] = ids
    return token


def insert_token(conn, account_id, token_hash, name, everything, chosen, own, expires_at,
                 chosen_ids):
    conn.execute("BEGIN IMMEDIATE")
    try:
        token_id = conn.execute(
            "INSERT INTO auth_tokens (account_id, token_hash, name, level_everything, "
            "level_chosen, level_own, expires_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (account_id, token_hash, name, everything, chosen, own, expires_at,
             store.now())).lastrowid
        conn.executemany("INSERT INTO auth_token_choices (token_id, thing_id) VALUES (?, ?)",
                         [(token_id, t) for t in sorted(set(chosen_ids))])
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return token_id


def get_live_token(conn, token_hash):
    """A token that is neither revoked nor expired, with its chosen ids."""
    row = conn.execute(
        "SELECT * FROM auth_tokens WHERE token_hash = ? AND revoked_at IS NULL "
        "AND (expires_at IS NULL OR expires_at > ?)", (token_hash, store.now())).fetchone()
    return _with_choices(conn, row) if row else None


def touch_token(conn, token_id):
    conn.execute(
        "UPDATE auth_tokens SET last_used_at = ? WHERE id = ? "
        "AND (last_used_at IS NULL OR last_used_at <= ?)",
        (store.now(), token_id, store.later(-TOUCH_GAP)))


def list_tokens(conn, account_id):
    rows = conn.execute("SELECT * FROM auth_tokens WHERE account_id = ? AND revoked_at IS NULL "
                        "ORDER BY created_at DESC, id DESC", (account_id,)).fetchall()
    return [_with_choices(conn, row) for row in rows]


def revoke_token(conn, account_id, token_id):
    cursor = conn.execute(
        "UPDATE auth_tokens SET revoked_at = ? WHERE id = ? AND account_id = ? "
        "AND revoked_at IS NULL", (store.now(), token_id, account_id))
    return cursor.rowcount == 1


# -- the gate and the check -------------------------------------------------------------

def resolve(auth, conn, raw):
    """The gate's resolver for `TOKEN_PREFIX` tokens."""
    token = get_live_token(conn, keys.digest(raw))
    if token is None:
        return None
    touch_token(conn, token["id"])
    return gate.Principal("machine", account_id=token["account_id"], extra=Token(
        token["id"], token["name"], token["level_everything"], token["level_chosen"],
        token["level_own"], tuple(token["chosen_ids"])))


def allowed(principal, need, thing_id, created_by_token_id):
    """The one check every endpoint calls, for a thing in the principal's own
    account. `need` is "read" or "write"; `thing_id` and `created_by_token_id`
    are those of the thing touched, or of where a new thing goes (None for
    nowhere, or a thing no token made). A signed-in account and the dev
    sign-in pass; a token passes if ANY of its areas allows it."""
    if principal.kind in ("user", "dev"):
        return True
    if principal.kind != "machine":
        return False
    token, wanted = principal.extra, LEVEL_RANK[need]
    if LEVEL_RANK[token.everything] >= wanted:
        return True
    if (LEVEL_RANK[token.chosen] >= wanted and thing_id is not None
            and thing_id in token.chosen_ids):
        return True
    return (LEVEL_RANK[token.own] >= wanted and created_by_token_id is not None
            and created_by_token_id == token.id)


def allowed_anywhere(principal, need):
    """Whether any area reaches `need`: for creating a thing that goes nowhere
    in particular."""
    if principal.kind in ("user", "dev"):
        return True
    if principal.kind != "machine":
        return False
    token, wanted = principal.extra, LEVEL_RANK[need]
    return any(LEVEL_RANK[level] >= wanted for level in (token.everything, token.chosen, token.own))


# -- the token page ---------------------------------------------------------------------

def _page(a, conn, account_id, new_token=None, problem="", status=200):
    return flows.page("auth/tokens.html", status, tokens=list_tokens(conn, account_id),
                      choices=choices(conn, account_id), new_token=new_token, problem=problem,
                      levels=LEVELS, expiries=list(EXPIRIES))


def tokens_page(a, req):
    if (refused := flows.need_fresh(req, "/account/tokens")):
        return refused
    with a.conn() as conn:
        return _page(a, conn, req.principal.account_id)


def make_token(a, req):
    if (refused := flows.need_fresh(req, "/account/tokens")):
        return refused
    form, account_id = req.form, req.principal.account_id
    name = form.get("name", "").strip()
    levels = [form.get("everything", ""), form.get("chosen", ""), form.get("own", "")]
    with a.conn() as conn:
        problem = None
        try:
            wanted = [int(v) for v in req.form_lists.get("thing", [])]
        except ValueError:
            wanted, problem = [], "Unknown choice."
        offered = {thing_id for thing_id, _ in choices(conn, account_id)}
        if not name or len(name) > 100:
            problem = "Give the token a name of up to 100 characters."
        elif any(level not in LEVELS for level in levels) or form.get("expiry") not in EXPIRIES:
            problem = "Invalid choice."
        elif levels[1] != "none" and not set(wanted) <= offered:
            problem = "Unknown choice."
        if problem:
            return _page(a, conn, account_id, problem=problem, status=400)
        raw = TOKEN_PREFIX + keys.new_token()
        days = EXPIRIES[form["expiry"]]
        insert_token(conn, account_id, keys.digest(raw), name, *levels,
                     None if days is None else store.later(days * 86400),
                     wanted if levels[1] != "none" else [])
        sent = accounts.notify(conn, a.mailer, account_id, f"A machine token was made: {name}")
        return _page(a, conn, account_id, new_token=raw,
                     problem="" if sent else flows.MAIL_FAILED)


def revoke(a, req, token_id):
    # No fresh check: making things safer is never made harder.
    with a.conn() as conn:
        if not revoke_token(conn, req.principal.account_id, token_id):
            return flows.not_found()
    return flows.go("/account?msg=token_revoked")


ROUTES = [
    (("GET",), "/account/tokens", tokens_page),
    (("POST",), "/account/tokens", make_token),
    (("POST",), "/account/tokens/<int:token_id>/revoke", revoke),
]


def setup(a):
    store.migrate(a.settings.db_path, "machine_tokens", MIGRATIONS)
    gate.register_bearer(TOKEN_PREFIX, resolve)
    flows.MESSAGES["token_revoked"] = "Token revoked."
    if ("Machine tokens", "/account/tokens") not in flows.ACCOUNT_LINKS:
        flows.ACCOUNT_LINKS.append(("Machine tokens", "/account/tokens"))
