"""The reset command: recovery's last step ("contacting support"), run by the
site's owner on the box.

    python -m auth.reset <email>

(On fe-pro, through `docker compose -f <the stack's compose file> exec <service>`.)

Invariants: run only as a command, never imported by the app, and never
reached through the web or by an agent (on fe-pro, `stackctl` must never gain
an `exec` verb for the stack: that would put this in an agent's reach). For one
account it removes the password, the authenticator, every passkey and
recovery code, turns emailed codes on, ends every sign-in, sends the security
email, and prints a 15-minute single-use link that sets a new password. What a
repo keeps besides (machine tokens, say) it keeps.
"""

import sys
from contextlib import closing

from auth import accounts, keys, mail, settings, store

LINK_SECONDS = 15 * 60


def run(cfg, mailer, email, out=print):
    """Returns the exit status."""
    cfg.check()
    store.migrate(cfg.db_path)
    with closing(store.connect(cfg.db_path)) as conn:
        row = store.find_account(conn, accounts.email_key(email))
        if row is None:
            out("No account has that address. Nothing was changed.")
            return 1
        token = keys.new_token()
        store.reset_account(conn, row["id"], keys.digest(token), LINK_SECONDS)
        sent = accounts.notify(conn, mailer, row["id"], "The reset command was run")
    out("The account is reset: password, authenticator app, passkeys and recovery codes "
        "removed, every sign-in ended.")
    out(f"Set a new password within {LINK_SECONDS // 60} minutes (the link works once):")
    out(f"{cfg.origin}/reset/{token}")
    if not sent:
        out("Couldn't send the security email.")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: python -m auth.reset <email>", file=sys.stderr)
        return 2
    cfg = settings.Settings.from_config()
    return run(cfg, mail.make_mailer(cfg), argv[0])


if __name__ == "__main__":
    sys.exit(main())
