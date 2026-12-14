"""The command that reopens onboarding for an account (docs/specs/onboarding-AD1.md §4.4):

    python -m setup_reopen <email>

(On fe-pro, through `docker compose -f /srv/stacks/symr/repo/deploy/docker-compose.yml
exec symr python -m setup_reopen <email>`, exactly like `auth.reset`.)

Invariants: run only as a command by the site's owner, **never imported by the app and
never reachable through the web or by an agent** (a test reads the imports; `stackctl`
never gains an `exec` verb for the stack). It clears `setup_done` and puts the account back
at page 7, so everything after sign-up is asked again. It deletes nothing: the answers, the
settings they set, the Spotify app and an export already imported all stay, and the pages
show them as done. It refuses an address with no account.
"""

import sys
from contextlib import closing

import db
import setup
from auth import accounts, settings, store


def run(cfg, email, out=print):
    """Returns the exit status."""
    cfg.check()
    store.migrate(cfg.db_path)
    with closing(store.connect(cfg.db_path)) as auth_conn:
        row = store.find_account(auth_conn, accounts.email_key(email))
    if row is None:
        out("No account has that address. Nothing was changed.")
        return 1
    with closing(db.connect(row["id"])) as conn:
        setup.reopen(conn)
        conn.commit()
    out("Setup is open again at page 7 (the streaming history export). Nothing was deleted.")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: python -m setup_reopen <email>", file=sys.stderr)
        return 2
    return run(settings.Settings.from_config(), argv[0])


if __name__ == "__main__":
    sys.exit(main())
