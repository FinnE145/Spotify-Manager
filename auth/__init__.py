"""Accounts and sign-in: flow-auth's standard code, copied into this repo.

This is the repo's own copy. It started from the flow skill's
`modules/flow-auth/files/` and is this repo's to change; a fix any project
would want goes in `.claude/flow/for-harvest.md` so `/flow harvest` can carry
it back. The rules it keeps are CLAUDE.md's *Auth and public pages*.

The core doesn't know the web framework:
- `settings` — the constants this repo edits (its name, cookie name, time
  zone, the security mail's last line) and the configuration read from the
  environment, refused at startup if wrong.
- `store` — the auth tables and every query on them; the only module here
  that runs SQL. Its tables are versioned on their own, apart from the repo's.
- `keys` — hashing tokens, making them, the secret files, the TOTP secret's
  encryption.
- `accounts` — the account logic: passwords, second factors, recovery codes,
  passkeys, sign-ins, throttling, invites, security email. Runs no SQL,
  renders nothing.
- `mail` — the only module that sends mail.
- `gate` — who a request is, and whether it may go on.
- `flows` — every sign-in, sign-up, recovery and account step as a function
  from a request to an outcome (a page, a redirect, JSON, cookies).
- `signup` — sign-up in its three modes: the only module that creates an
  account.
- `reset` — the reset command, run on the box only, never imported by the app.

And one layer per framework: `flask_layer` (the gate as `before_request`, the
flows as routes, the pages as Jinja templates under `templates/auth/`).

`machine_tokens` is an example, not core: switchyard's tokens with its
permission model. Copy it only if this repo wants tokens, and rewrite its
permissions for what this repo has.
"""
