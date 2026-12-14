"""The auth tables: their own versioning, foreign keys, and nothing stored raw."""

import sqlite3
from contextlib import closing

import pytest

from auth import store
from auth_helpers import PASSWORD, conn, sign_up


def test_the_auth_tables_version_on_their_own(tmp_path):
    # source: store -- "versioned on their own (auth_schema), so they never ... fight its migrations"
    path = str(tmp_path / "t.db")
    with closing(sqlite3.connect(path)) as c:
        c.execute("PRAGMA user_version = 7")
        c.execute("CREATE TABLE things (id INTEGER PRIMARY KEY)")
    # Four migrations: AB2 appended the admin flag (accounts-AB2.md §7), AF2 suspension
    # and the admin log (admin-portal-AF2.md §6, §8), AD1 the privacy agreement.
    assert store.migrate(path) == [1, 2, 3, 4]
    assert store.migrate(path) == []
    with closing(sqlite3.connect(path)) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == 7
        assert c.execute("SELECT name, version FROM auth_schema").fetchall() == [("core", 4)]


def test_a_newer_schema_is_refused(tmp_path):
    # source: store -- older code must never write a newer schema
    path = str(tmp_path / "t.db")
    store.migrate(path)
    with closing(sqlite3.connect(path)) as c:
        c.execute("UPDATE auth_schema SET version = 99")
        c.commit()
    with pytest.raises(store.SchemaTooNew):
        store.migrate(path)


def test_a_failed_migration_leaves_the_last_good_version(tmp_path):
    # source: store -- each runs in one transaction with its version bump
    path = str(tmp_path / "t.db")
    store.migrate(path)
    with pytest.raises(sqlite3.OperationalError):
        store.migrate(path, "core", [*store.MIGRATIONS, "CREATE TABLE x (a); NOT SQL;"])
    with closing(store.connect(path)) as c:
        assert c.execute("SELECT version FROM auth_schema").fetchone()[0] == len(store.MIGRATIONS)
        assert c.execute("SELECT name FROM sqlite_master WHERE name = 'x'").fetchone() is None


def test_foreign_keys_are_on(tmp_path):
    # source: store -- SQLite's default is foreign keys OFF, which would turn off every CASCADE
    path = str(tmp_path / "t.db")
    store.migrate(path)
    with closing(store.connect(path)) as c:
        with pytest.raises(sqlite3.IntegrityError):
            store.insert_sign_in(c, 99, "hash", "ua")


def test_nothing_secret_is_stored_raw(prod_app, prod_client, mailbox):
    # source: CLAUDE.md Auth and public pages -- "Credentials are stored only in forms that are useless if read"
    sign_up(prod_client, mailbox)
    code = mailbox.sent[0]["json"]["text_body"].split()[3].rstrip(".")
    cookie = prod_client.get_cookie("__Host-symr").value
    with conn(prod_app) as c:
        dump = "\n".join(c.iterdump())
    for secret in (PASSWORD, code, cookie):
        assert secret not in dump
    assert "$argon2id$" in dump


def test_the_bad_migration_name_is_refused(tmp_path):
    # source: store -- the set's name is spliced into the script, so only a plain name is accepted
    with pytest.raises(ValueError):
        store.migrate(str(tmp_path / "t.db"), "x'); DROP TABLE auth_accounts; --", [])
