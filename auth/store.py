"""The auth tables and every query on them.

Invariants: the only module in `auth` that runs SQL. It stores credentials
only in forms that are useless if read: Argon2id password hashes, SHA-256 of
every random token, code and link, the TOTP secret encrypted by a key that is
never in the database. A raw token, code, password or secret never reaches a
query. Every use-once and every try-limit is one UPDATE whose row count says
who won, because requests run on several threads.

Every row that belongs to someone carries `account_id`, and every query that
acts on such a row by its id also takes the account, so one account can never
reach another's sign-ins, passkeys, codes or invites by guessing an id.

The tables are prefixed `auth_` and versioned on their own (`auth_schema`), so
they never collide with the repo's tables or fight its migrations; an
extension (machine tokens) versions its own tables under its own name. Connections
are this module's own, in autocommit mode: the use-once rules depend on every
statement committing as it runs.
"""

import re
import sqlite3
from datetime import datetime, timedelta, timezone

#: Ordered SQL scripts; auth_schema.version holds how many have run. Change the
#: schema only by appending one, never by editing one that shipped: a deployed
#: database has already run the old text.
MIGRATIONS = [
    # 1: accounts, sign-ins, second factors, recovery, passkeys, invites.
    """
    CREATE TABLE auth_accounts (
        id INTEGER PRIMARY KEY,
        email TEXT NOT NULL,
        -- The address as compared (trimmed, lower-cased): one account per address.
        email_key TEXT NOT NULL UNIQUE,
        -- Null after the reset command, until a new one is set.
        password_hash TEXT,
        totp_secret_enc TEXT,
        totp_pending_enc TEXT,
        totp_last_step INTEGER,
        emailed_codes INTEGER NOT NULL DEFAULT 1 CHECK (emailed_codes IN (0, 1)),
        -- WebAuthn's user handle: random, so it says nothing about the account.
        passkey_handle BLOB NOT NULL UNIQUE,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE auth_sign_ins (
        id INTEGER PRIMARY KEY,
        account_id INTEGER NOT NULL REFERENCES auth_accounts(id) ON DELETE CASCADE,
        token_hash TEXT NOT NULL UNIQUE,
        user_agent TEXT,
        created_at TEXT NOT NULL,
        last_used_at TEXT NOT NULL,
        last_fresh_at TEXT,
        revoked_at TEXT
    );
    CREATE TABLE auth_pending_logins (
        token_hash TEXT PRIMARY KEY,
        account_id INTEGER NOT NULL REFERENCES auth_accounts(id) ON DELETE CASCADE,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL
    );
    CREATE TABLE auth_pending_signups (
        id INTEGER PRIMARY KEY,
        token_hash TEXT NOT NULL UNIQUE,
        email TEXT NOT NULL,
        email_key TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        invite_hash TEXT,
        expires_at TEXT NOT NULL
    );
    CREATE TABLE auth_email_codes (
        id INTEGER PRIMARY KEY,
        purpose TEXT NOT NULL CHECK (purpose IN ('sign_up', 'sign_in', 'fresh')),
        account_id INTEGER REFERENCES auth_accounts(id) ON DELETE CASCADE,
        signup_id INTEGER REFERENCES auth_pending_signups(id) ON DELETE CASCADE,
        code_hash TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        tries INTEGER NOT NULL DEFAULT 0,
        used_at TEXT,
        -- A code belongs to exactly one account or one pending sign-up.
        CHECK ((account_id IS NULL) != (signup_id IS NULL))
    );
    CREATE TABLE auth_mail_sends (
        id INTEGER PRIMARY KEY,
        -- SHA-256 of the address as compared: the caps count per address
        -- without keeping a list of who was mailed.
        to_key TEXT NOT NULL,
        kind TEXT NOT NULL,
        sent_at TEXT NOT NULL
    );
    CREATE TABLE auth_reset_links (
        id INTEGER PRIMARY KEY,
        account_id INTEGER NOT NULL REFERENCES auth_accounts(id) ON DELETE CASCADE,
        token_hash TEXT NOT NULL UNIQUE,
        purpose TEXT NOT NULL CHECK (purpose IN ('forgot', 'command')),
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        used_at TEXT
    );
    CREATE TABLE auth_recovery_codes (
        id INTEGER PRIMARY KEY,
        account_id INTEGER NOT NULL REFERENCES auth_accounts(id) ON DELETE CASCADE,
        code_hash TEXT NOT NULL,
        created_at TEXT NOT NULL,
        used_at TEXT,
        UNIQUE (account_id, code_hash)
    );
    CREATE TABLE auth_passkeys (
        id INTEGER PRIMARY KEY,
        account_id INTEGER NOT NULL REFERENCES auth_accounts(id) ON DELETE CASCADE,
        credential_id BLOB NOT NULL UNIQUE,
        public_key BLOB NOT NULL,
        sign_count INTEGER NOT NULL,
        name TEXT NOT NULL,
        created_at TEXT NOT NULL,
        last_used_at TEXT
    );
    CREATE TABLE auth_challenges (
        id INTEGER PRIMARY KEY,
        challenge BLOB NOT NULL UNIQUE,
        ceremony TEXT NOT NULL CHECK (ceremony IN ('register', 'login', 'fresh')),
        sign_in_id INTEGER REFERENCES auth_sign_ins(id) ON DELETE CASCADE,
        expires_at TEXT NOT NULL,
        used_at TEXT
    );
    CREATE TABLE auth_throttle (
        -- "password:<digest of the address typed>" or "code:<account id>".
        key TEXT PRIMARY KEY,
        failures INTEGER NOT NULL,
        last_failure_at TEXT NOT NULL
    );
    CREATE TABLE auth_invites (
        id INTEGER PRIMARY KEY,
        code_hash TEXT NOT NULL UNIQUE,
        made_by INTEGER REFERENCES auth_accounts(id) ON DELETE SET NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        used_at TEXT,
        used_by INTEGER REFERENCES auth_accounts(id) ON DELETE SET NULL
    );
    """,
    # 2 (Symr, AB2): who may invite, and later what the admin portal is for. Set
    # only by a command on the box (set_admin, called by migrate_accounts), never
    # through the web: an account that could make itself admin would make the flag
    # worth nothing.
    """
    ALTER TABLE auth_accounts ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0
        CHECK (is_admin IN (0, 1));
    """,
    # 3 (Symr, AF2): suspending an account, and the admin portal's log. The log has
    # no foreign keys on purpose: it is kept forever and must outlive an account's
    # deletion (AB4). It never holds a secret: an invite's row carries the invite's id.
    """
    ALTER TABLE auth_accounts ADD COLUMN suspended_at TEXT;
    CREATE TABLE auth_admin_log (
        id INTEGER PRIMARY KEY,
        at TEXT NOT NULL,
        actor_id INTEGER,
        -- The dev sign-in acted (as the lowest-id admin account).
        dev INTEGER NOT NULL DEFAULT 0 CHECK (dev IN (0, 1)),
        action TEXT NOT NULL,
        target_id INTEGER,
        detail TEXT NOT NULL DEFAULT ''
    );
    """,
    # 4 (Symr, AD1 §3.1): the privacy agreement, as the time it was given and the
    # version of the text it was given to. Carried through the pending sign-up onto the
    # account; NULL for every account that predates it.
    """
    ALTER TABLE auth_pending_signups ADD COLUMN agreed_at TEXT;
    ALTER TABLE auth_pending_signups ADD COLUMN agreed_version TEXT;
    ALTER TABLE auth_accounts ADD COLUMN agreed_at TEXT;
    ALTER TABLE auth_accounts ADD COLUMN agreed_version TEXT;
    """,
]


class SchemaTooNew(Exception):
    """The database has run more auth migrations than this code knows."""


# -- time ---------------------------------------------------------------------

def utcnow():
    """The current time, whole seconds. Everything that needs "now" calls this
    through the module, so a test freezes the clock in one place."""
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def now():
    return iso(utcnow())


def later(seconds):
    """`seconds` from now (negative for the past). Times sort as text, so
    every expiry check is a plain string comparison."""
    return iso(utcnow() + timedelta(seconds=seconds))


def parse_time(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


# -- connections and migrations -------------------------------------------------

def connect(path):
    # Autocommit: transactions are explicit (BEGIN IMMEDIATE below) or one statement.
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    # SQLite's default is foreign keys OFF, which would silently turn off every
    # CASCADE above. It is per connection, so it is set here.
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def migrate(path, name="core", migrations=None):
    """Apply the missing migrations of one set (the core's, or an extension's
    under its own name) in order; returns the versions applied. Each runs in
    one transaction with its version bump, so a failed one leaves the database
    at the last good version."""
    migrations = MIGRATIONS if migrations is None else migrations
    if not re.fullmatch(r"[a-z_]+", name):
        # Spliced into the script below (executescript takes no parameters).
        raise ValueError(f"bad migration set name: {name!r}")
    conn = connect(path)
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS auth_schema ("
                     "name TEXT PRIMARY KEY, version INTEGER NOT NULL)")
        row = conn.execute("SELECT version FROM auth_schema WHERE name = ?", (name,)).fetchone()
        version = row[0] if row else 0
        if version > len(migrations):
            raise SchemaTooNew(
                f"the auth tables ({name}) are at version {version}, this code knows "
                f"{len(migrations)}: refusing to start (older code must never "
                "write a newer schema)")
        applied = []
        for number in range(version + 1, len(migrations) + 1):
            # A failure leaves the transaction open; closing the connection
            # (the finally below) rolls it back.
            conn.executescript(
                f"BEGIN;\n{migrations[number - 1]}\n"
                f"INSERT OR REPLACE INTO auth_schema (name, version) VALUES ('{name}', {number});\n"
                "COMMIT;")
            applied.append(number)
        return applied
    finally:
        conn.close()


def _claimed(cursor):
    """True when the statement touched exactly one row: the one winner of a use-once."""
    return cursor.rowcount == 1


def _transaction(conn, work):
    """Run `work(conn)` all or nothing; returns what it returns."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        result = work(conn)
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
    return result


# -- accounts -----------------------------------------------------------------

#: Columns `set_account` may change. Spliced into the statement, so a name
#: here and nowhere else.
ACCOUNT_COLUMNS = frozenset({
    "password_hash", "totp_secret_enc", "totp_pending_enc", "totp_last_step", "emailed_codes",
})


def get_account(conn, account_id):
    return conn.execute("SELECT * FROM auth_accounts WHERE id = ?", (account_id,)).fetchone()


def find_account(conn, email_key):
    return conn.execute("SELECT * FROM auth_accounts WHERE email_key = ?",
                        (email_key,)).fetchone()


def admin_account_id(conn):
    """The one admin account's id, or None. The v1 API acts as it until each
    account has its own keys (accounts-AB2.md D9)."""
    row = conn.execute("SELECT id FROM auth_accounts WHERE is_admin = 1 ORDER BY id LIMIT 1").fetchone()
    return row["id"] if row else None


def set_admin(conn, account_id):
    """Marks an account admin. Reachable from nothing in the web UI: only
    migrate_accounts.py (and a test) calls it."""
    conn.execute("UPDATE auth_accounts SET is_admin = 1 WHERE id = ?", (account_id,))


def account_suspended(conn, account_id):
    """True while the account is suspended (admin-portal-AF2.md §6). An unknown id is not."""
    row = conn.execute("SELECT suspended_at FROM auth_accounts WHERE id = ?",
                       (account_id,)).fetchone()
    return row is not None and row["suspended_at"] is not None


def set_suspended(conn, account_id, suspended):
    """Suspends or unsuspends; True if the state changed. Suspending also ends every
    sign-in and half-way sign-in of the account in the same transaction, so nothing
    it held before keeps working. Never touches an admin: that guard is the caller's
    (`admin.py`), which also tells the owner why."""
    def work(conn):
        if suspended:
            changed = _claimed(conn.execute(
                "UPDATE auth_accounts SET suspended_at = ? WHERE id = ? AND suspended_at IS NULL",
                (now(), account_id)))
            if changed:
                conn.execute("UPDATE auth_sign_ins SET revoked_at = ? WHERE account_id = ? "
                             "AND revoked_at IS NULL", (now(), account_id))
                conn.execute("DELETE FROM auth_pending_logins WHERE account_id = ?", (account_id,))
            return changed
        return _claimed(conn.execute(
            "UPDATE auth_accounts SET suspended_at = NULL WHERE id = ? AND suspended_at IS NOT NULL",
            (account_id,)))
    return _transaction(conn, work)


def account_ids(conn, active_only=False):
    """Every account id, oldest first; without the suspended ones if `active_only`
    (what the background work visits)."""
    where = " WHERE suspended_at IS NULL" if active_only else ""
    return [row["id"] for row in conn.execute(f"SELECT id FROM auth_accounts{where} ORDER BY id")]


def list_accounts(conn):
    """The portal's Accounts table: every account, oldest first, with the time of its
    latest sign-in use (NULL for none). No credential column is selected."""
    return conn.execute(
        "SELECT a.id, a.email, a.is_admin, a.suspended_at, a.created_at, "
        "(SELECT MAX(last_used_at) FROM auth_sign_ins s WHERE s.account_id = a.id) AS last_sign_in "
        "FROM auth_accounts a ORDER BY a.id").fetchall()


def account_exists(conn):
    return conn.execute("SELECT 1 FROM auth_accounts LIMIT 1").fetchone() is not None


def create_account(conn, email, email_key, password_hash, handle, only_if_none=False, agreed=None):
    """The new account's id, or None when the address is taken, or (with
    `only_if_none`, the owner mode) when any account exists. One statement, so
    two racing sign-ups can't both pass the check. `agreed` is the privacy
    agreement as `(time, version)`, or None for an account made without one."""
    stamp = now()
    at, version = agreed or (None, None)
    guard = " WHERE NOT EXISTS (SELECT 1 FROM auth_accounts)" if only_if_none else ""
    try:
        cursor = conn.execute(
            "INSERT INTO auth_accounts (email, email_key, password_hash, passkey_handle, "
            f"created_at, updated_at, agreed_at, agreed_version) SELECT ?, ?, ?, ?, ?, ?, ?, ?{guard}",
            (email, email_key, password_hash, handle, stamp, stamp, at, version))
    except sqlite3.IntegrityError:
        return None
    return cursor.lastrowid if cursor.rowcount == 1 else None


def create_account_with_invite(conn, email, email_key, password_hash, handle, invite_hash, agreed=None):
    """Spend the invite and create the account together; None (and nothing
    changed) when the invite is used, expired or revoked, or the address is taken."""
    at, version = agreed or (None, None)
    def work(conn):
        if not _claimed(conn.execute(
                "UPDATE auth_invites SET used_at = ? WHERE code_hash = ? AND used_at IS NULL "
                "AND expires_at > ?", (now(), invite_hash, now()))):
            return None
        stamp = now()
        account_id = conn.execute(
            "INSERT INTO auth_accounts (email, email_key, password_hash, passkey_handle, "
            "created_at, updated_at, agreed_at, agreed_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (email, email_key, password_hash, handle, stamp, stamp, at, version)).lastrowid
        conn.execute("UPDATE auth_invites SET used_by = ? WHERE code_hash = ?",
                     (account_id, invite_hash))
        return account_id
    try:
        return _transaction(conn, work)
    except sqlite3.IntegrityError:
        return None


def set_account(conn, account_id, **values):
    for column in values:
        if column not in ACCOUNT_COLUMNS:
            raise ValueError(f"unknown account column: {column}")
    sets = ", ".join(f"{column} = ?" for column in values)
    conn.execute(f"UPDATE auth_accounts SET {sets}, updated_at = ? WHERE id = ?",
                 (*values.values(), now(), account_id))


def advance_totp_step(conn, account_id, step):
    """Record `step` as accepted unless it is at or before the last accepted
    one. False means refuse the code: a code is never accepted twice."""
    return _claimed(conn.execute(
        "UPDATE auth_accounts SET totp_last_step = ? WHERE id = ? "
        "AND (totp_last_step IS NULL OR totp_last_step < ?)", (step, account_id, step)))


# -- sign-ins -----------------------------------------------------------------

def insert_sign_in(conn, account_id, token_hash, user_agent):
    """A new sign-in, which counts as a fresh check."""
    stamp = now()
    return conn.execute(
        "INSERT INTO auth_sign_ins (account_id, token_hash, user_agent, created_at, "
        "last_used_at, last_fresh_at) VALUES (?, ?, ?, ?, ?, ?)",
        (account_id, token_hash, user_agent, stamp, stamp, stamp)).lastrowid


def get_sign_in(conn, token_hash, lifetime):
    """A sign-in that is not revoked and was last used within `lifetime` (a use
    exactly `lifetime` ago still counts)."""
    return conn.execute(
        "SELECT * FROM auth_sign_ins WHERE token_hash = ? AND revoked_at IS NULL "
        "AND last_used_at >= ?", (token_hash, later(-lifetime))).fetchone()


def touch_sign_in(conn, sign_in_id, min_gap):
    """Move last use to now, at most once per `min_gap` seconds; True if moved."""
    return _claimed(conn.execute(
        "UPDATE auth_sign_ins SET last_used_at = ? WHERE id = ? AND last_used_at <= ?",
        (now(), sign_in_id, later(-min_gap))))


def mark_fresh(conn, sign_in_id):
    conn.execute("UPDATE auth_sign_ins SET last_fresh_at = ? WHERE id = ?", (now(), sign_in_id))


def list_sign_ins(conn, account_id, lifetime):
    return conn.execute(
        "SELECT * FROM auth_sign_ins WHERE account_id = ? AND revoked_at IS NULL "
        "AND last_used_at >= ? ORDER BY last_used_at DESC, id DESC",
        (account_id, later(-lifetime))).fetchall()


def revoke_sign_in(conn, account_id, sign_in_id):
    return _claimed(conn.execute(
        "UPDATE auth_sign_ins SET revoked_at = ? WHERE id = ? AND account_id = ? "
        "AND revoked_at IS NULL", (now(), sign_in_id, account_id)))


def revoke_sign_ins(conn, account_id, except_id=None):
    """Every sign-in of the account, or every one but `except_id`."""
    conn.execute(
        "UPDATE auth_sign_ins SET revoked_at = ? WHERE account_id = ? AND revoked_at IS NULL "
        "AND id IS NOT ?", (now(), account_id, except_id))


# -- the half-way states --------------------------------------------------------

def insert_pending_login(conn, account_id, token_hash, seconds):
    conn.execute("DELETE FROM auth_pending_logins WHERE expires_at <= ?", (now(),))
    conn.execute("INSERT INTO auth_pending_logins (token_hash, account_id, created_at, "
                 "expires_at) VALUES (?, ?, ?, ?)", (token_hash, account_id, now(), later(seconds)))


def get_pending_login(conn, token_hash):
    """The account id waiting on its second factor, or None."""
    row = conn.execute(
        "SELECT account_id FROM auth_pending_logins WHERE token_hash = ? AND expires_at > ?",
        (token_hash, now())).fetchone()
    return row["account_id"] if row else None


def consume_pending_login(conn, token_hash):
    """Use the pending sign-in up (a second factor succeeded); True if it was live."""
    return _claimed(conn.execute(
        "DELETE FROM auth_pending_logins WHERE token_hash = ? AND expires_at > ?",
        (token_hash, now())))


def insert_pending_signup(conn, token_hash, email, email_key, password_hash, invite_hash, seconds,
                          agreed_version=None):
    """A pending sign-up. `agreed_version` is the privacy text agreed to, stamped with
    now: the moment of agreement is this insert, which nothing precedes."""
    conn.execute("DELETE FROM auth_pending_signups WHERE expires_at <= ?", (now(),))
    return conn.execute(
        "INSERT INTO auth_pending_signups (token_hash, email, email_key, password_hash, "
        "invite_hash, expires_at, agreed_at, agreed_version) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (token_hash, email, email_key, password_hash, invite_hash, later(seconds),
         now() if agreed_version else None, agreed_version)).lastrowid


def get_pending_signup(conn, token_hash):
    return conn.execute("SELECT * FROM auth_pending_signups WHERE token_hash = ? "
                        "AND expires_at > ?", (token_hash, now())).fetchone()


def delete_pending_signup(conn, signup_id):
    conn.execute("DELETE FROM auth_pending_signups WHERE id = ?", (signup_id,))


# -- emailed codes and the mail caps -------------------------------------------------

def _owner(account_id, signup_id):
    """The WHERE clause and values naming one code's owner."""
    if account_id is not None:
        return "account_id = ?", account_id
    return "signup_id = ?", signup_id


def insert_code(conn, purpose, code_hash, seconds, account_id=None, signup_id=None):
    """A new code; every earlier live one for the same owner and purpose is void."""
    stamp = now()
    clause, owner = _owner(account_id, signup_id)
    conn.execute(f"UPDATE auth_email_codes SET used_at = ? WHERE purpose = ? AND {clause} "
                 "AND used_at IS NULL", (stamp, purpose, owner))
    conn.execute("DELETE FROM auth_email_codes WHERE created_at <= ?", (later(-86400),))
    conn.execute(
        "INSERT INTO auth_email_codes (purpose, account_id, signup_id, code_hash, created_at, "
        "expires_at) VALUES (?, ?, ?, ?, ?, ?)",
        (purpose, account_id, signup_id, code_hash, stamp, later(seconds)))


def spend_code_try(conn, purpose, max_tries, account_id=None, signup_id=None):
    """Count one try against the owner's live code for `purpose`; returns its
    row as it was, or None when there is none (none sent, expired, used,
    voided) or it has used its tries. The UPDATE is what enforces the tries."""
    clause, owner = _owner(account_id, signup_id)
    row = conn.execute(
        f"SELECT * FROM auth_email_codes WHERE purpose = ? AND {clause} AND used_at IS NULL "
        "AND expires_at > ? LIMIT 1", (purpose, owner, now())).fetchone()
    if row is None:
        return None
    won = _claimed(conn.execute(
        "UPDATE auth_email_codes SET tries = tries + 1 WHERE id = ? AND tries < ? "
        "AND used_at IS NULL", (row["id"], max_tries)))
    return row if won else None


def use_code(conn, code_id):
    return _claimed(conn.execute(
        "UPDATE auth_email_codes SET used_at = ? WHERE id = ? AND used_at IS NULL",
        (now(), code_id)))


def record_send(conn, to_key, kind):
    conn.execute("DELETE FROM auth_mail_sends WHERE sent_at <= ?", (later(-86400),))
    conn.execute("INSERT INTO auth_mail_sends (to_key, kind, sent_at) VALUES (?, ?, ?)",
                 (to_key, kind, now()))


def count_sends_since(conn, since, to_key=None):
    if to_key is None:
        return conn.execute("SELECT COUNT(*) FROM auth_mail_sends WHERE sent_at > ?",
                            (since,)).fetchone()[0]
    return conn.execute("SELECT COUNT(*) FROM auth_mail_sends WHERE to_key = ? AND sent_at > ?",
                        (to_key, since)).fetchone()[0]


# -- reset links ----------------------------------------------------------------

def insert_reset_link(conn, account_id, token_hash, purpose, seconds):
    conn.execute(
        "INSERT INTO auth_reset_links (account_id, token_hash, purpose, created_at, expires_at) "
        "VALUES (?, ?, ?, ?, ?)", (account_id, token_hash, purpose, now(), later(seconds)))


def reset_link_valid(conn, token_hash):
    return conn.execute(
        "SELECT 1 FROM auth_reset_links WHERE token_hash = ? AND used_at IS NULL "
        "AND expires_at > ?", (token_hash, now())).fetchone() is not None


def use_reset_link(conn, token_hash):
    """Spend the link; the account it was for, or None if it wasn't live."""
    row = conn.execute(
        "UPDATE auth_reset_links SET used_at = ? WHERE token_hash = ? AND used_at IS NULL "
        "AND expires_at > ? RETURNING account_id", (now(), token_hash, now())).fetchone()
    return row["account_id"] if row else None


def void_reset_links(conn, account_id):
    conn.execute("UPDATE auth_reset_links SET used_at = ? WHERE account_id = ? "
                 "AND used_at IS NULL", (now(), account_id))


# -- recovery codes ---------------------------------------------------------------

def replace_recovery_codes(conn, account_id, code_hashes):
    def work(conn):
        conn.execute("DELETE FROM auth_recovery_codes WHERE account_id = ?", (account_id,))
        conn.executemany(
            "INSERT INTO auth_recovery_codes (account_id, code_hash, created_at) VALUES (?, ?, ?)",
            [(account_id, h, now()) for h in code_hashes])
    _transaction(conn, work)


def use_recovery_code(conn, account_id, code_hash):
    return _claimed(conn.execute(
        "UPDATE auth_recovery_codes SET used_at = ? WHERE account_id = ? AND code_hash = ? "
        "AND used_at IS NULL", (now(), account_id, code_hash)))


def count_recovery_codes(conn, account_id):
    return conn.execute("SELECT COUNT(*) FROM auth_recovery_codes WHERE account_id = ? "
                        "AND used_at IS NULL", (account_id,)).fetchone()[0]


# -- passkeys -----------------------------------------------------------------------

def insert_passkey(conn, account_id, credential_id, public_key, sign_count, name):
    return conn.execute(
        "INSERT INTO auth_passkeys (account_id, credential_id, public_key, sign_count, name, "
        "created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (account_id, credential_id, public_key, sign_count, name, now())).lastrowid


def list_passkeys(conn, account_id):
    return conn.execute("SELECT * FROM auth_passkeys WHERE account_id = ? "
                        "ORDER BY created_at, id", (account_id,)).fetchall()


def get_passkey(conn, credential_id):
    return conn.execute("SELECT * FROM auth_passkeys WHERE credential_id = ?",
                        (credential_id,)).fetchone()


def use_passkey(conn, passkey_id, old_count, new_count):
    """Record a use with its new sign count; False if the count moved under us."""
    return _claimed(conn.execute(
        "UPDATE auth_passkeys SET sign_count = ?, last_used_at = ? WHERE id = ? "
        "AND sign_count = ?", (new_count, now(), passkey_id, old_count)))


def delete_passkey(conn, account_id, passkey_id):
    return _claimed(conn.execute("DELETE FROM auth_passkeys WHERE id = ? AND account_id = ?",
                                 (passkey_id, account_id)))


def insert_challenge(conn, challenge, ceremony, sign_in_id, seconds):
    conn.execute("DELETE FROM auth_challenges WHERE expires_at <= ?", (now(),))
    conn.execute(
        "INSERT INTO auth_challenges (challenge, ceremony, sign_in_id, expires_at) "
        "VALUES (?, ?, ?, ?)", (challenge, ceremony, sign_in_id, later(seconds)))


def claim_challenge(conn, challenge, ceremony, sign_in_id):
    """Use a challenge up, once, for the ceremony (and the sign-in, when it was
    bound to one) that asked for it. True if it was live."""
    return _claimed(conn.execute(
        "UPDATE auth_challenges SET used_at = ? WHERE challenge = ? AND ceremony = ? "
        "AND used_at IS NULL AND expires_at > ? AND sign_in_id IS ?",
        (now(), challenge, ceremony, now(), sign_in_id)))


# -- throttling ---------------------------------------------------------------------

def get_throttle(conn, key):
    """(consecutive failures, time of the last one), or (0, None)."""
    row = conn.execute("SELECT failures, last_failure_at FROM auth_throttle WHERE key = ?",
                       (key,)).fetchone()
    return (row["failures"], row["last_failure_at"]) if row else (0, None)


def add_failure(conn, key):
    conn.execute(
        "INSERT INTO auth_throttle (key, failures, last_failure_at) VALUES (?, 1, ?) "
        "ON CONFLICT (key) DO UPDATE SET failures = failures + 1, "
        "last_failure_at = excluded.last_failure_at", (key, now()))


def clear_throttle(conn, key):
    conn.execute("DELETE FROM auth_throttle WHERE key = ?", (key,))


# -- invites --------------------------------------------------------------------------

def insert_invite(conn, made_by, code_hash, seconds):
    return conn.execute(
        "INSERT INTO auth_invites (code_hash, made_by, created_at, expires_at) "
        "VALUES (?, ?, ?, ?)", (code_hash, made_by, now(), later(seconds))).lastrowid


def invite_valid(conn, code_hash):
    return conn.execute(
        "SELECT 1 FROM auth_invites WHERE code_hash = ? AND used_at IS NULL AND expires_at > ?",
        (code_hash, now())).fetchone() is not None


def list_open_invites(conn):
    """Every invite still open, whoever made it, newest first, with the maker's address."""
    return conn.execute(
        "SELECT i.id, i.created_at, i.expires_at, i.made_by, a.email AS made_by_email "
        "FROM auth_invites i LEFT JOIN auth_accounts a ON a.id = i.made_by "
        "WHERE i.used_at IS NULL AND i.expires_at > ? ORDER BY i.created_at DESC, i.id DESC",
        (now(),)).fetchall()


def revoke_invite(conn, invite_id):
    """Voids an open invite, whoever made it (admin-portal-AF2.md §5.3); True if it was open."""
    return _claimed(conn.execute(
        "UPDATE auth_invites SET used_at = ? WHERE id = ? AND used_at IS NULL AND expires_at > ?",
        (now(), invite_id, now())))


# -- the admin log ------------------------------------------------------------------------

def log_admin(conn, actor_id, dev, action, target_id=None, detail=""):
    """One row for one portal action (admin-portal-AF2.md §8). Never takes a secret:
    callers pass ids, counts and uris."""
    return conn.execute(
        "INSERT INTO auth_admin_log (at, actor_id, dev, action, target_id, detail) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (now(), actor_id, int(bool(dev)), action, target_id, str(detail))).lastrowid


def count_admin_log(conn):
    return conn.execute("SELECT COUNT(*) FROM auth_admin_log").fetchone()[0]


def list_admin_log(conn, limit, offset=0):
    """Newest first, with the acting and target accounts' addresses (NULL once an
    account is gone)."""
    return conn.execute(
        "SELECT l.id, l.at, l.actor_id, l.dev, l.action, l.target_id, l.detail, "
        "actor.email AS actor_email, target.email AS target_email "
        "FROM auth_admin_log l "
        "LEFT JOIN auth_accounts actor ON actor.id = l.actor_id "
        "LEFT JOIN auth_accounts target ON target.id = l.target_id "
        "ORDER BY l.id DESC LIMIT ? OFFSET ?", (limit, offset)).fetchall()


# -- the reset command --------------------------------------------------------------

def reset_account(conn, account_id, link_hash, link_seconds):
    """What `auth/reset.py` does, all or nothing, to one account: the password,
    TOTP, every passkey and recovery code gone, emailed codes back on, every
    sign-in and half-way sign-in ended, any old link void, one new link made."""
    def work(conn):
        stamp = now()
        conn.execute(
            "UPDATE auth_accounts SET password_hash = NULL, totp_secret_enc = NULL, "
            "totp_pending_enc = NULL, totp_last_step = NULL, emailed_codes = 1, "
            "updated_at = ? WHERE id = ?", (stamp, account_id))
        conn.execute("DELETE FROM auth_passkeys WHERE account_id = ?", (account_id,))
        conn.execute("DELETE FROM auth_recovery_codes WHERE account_id = ?", (account_id,))
        conn.execute("DELETE FROM auth_pending_logins WHERE account_id = ?", (account_id,))
        conn.execute("UPDATE auth_sign_ins SET revoked_at = ? WHERE account_id = ? "
                     "AND revoked_at IS NULL", (stamp, account_id))
        conn.execute("UPDATE auth_reset_links SET used_at = ? WHERE account_id = ? "
                     "AND used_at IS NULL", (stamp, account_id))
        conn.execute(
            "INSERT INTO auth_reset_links (account_id, token_hash, purpose, created_at, "
            "expires_at) VALUES (?, ?, 'command', ?, ?)",
            (account_id, link_hash, stamp, later(link_seconds)))
    _transaction(conn, work)
