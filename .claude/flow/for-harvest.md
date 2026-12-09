# For the next `/flow harvest`

Not a phase file: notes for the flow skill (`FinnE145/Repo-setup`), raised at the next `/flow harvest`, settled with Finn there and then moved into the skill. Harvest clears each item once it has landed or been turned down.

What goes here: anything learned in this repo that other repos should start with (a rule, a trap, a better way to run a phase or a kind of work), and anything Finn asks to have raised at the next harvest. Strip nothing yet; harvest does that. Facts about this project stay in the repo's own docs.

Each note goes under a dated heading saying where it came from (the step and phase, or "Finn"), with a proposed home in the skill if one is obvious.

## 2026-12-08 — `/flow update` (Finn)
- **Adding `flow-auth` to a repo whose auth step hasn't been planned yet.** Update would copy `files/` in unwired and put *Auth and public pages* into CLAUDE.md, whose bullets state as fact rules the app doesn't follow yet. Symr deferred the module to its auth step's Plan session and only pointed the roadmap step at it. Proposed home: `modules/flow-auth/MODULE.md`, *How it moves* — "a repo whose auth is a future step takes the module in that step's Plan, not at update".
- **The public-repo line meets a repo that already committed its identifiers.** Symr is public and already carries its tailnet name and IP in deploy docs and a spec; Finn chose "secrets only" for the line rather than scrubbing. Proposed home: `commands/update.md` step 4, so update greps for what the line would forbid before asking what it should.

## 2026-12-09 — AB1 Plan (adding `flow-auth`)
- **`files/` can't be copied without its example.** `tests/auth/conftest.py` imports `machine_tokens` (for its production-settings app), so a repo that doesn't want tokens can't leave the example out of the copy without editing the copy. Symr copied all of `files/` verbatim and has Implement delete the example. Proposed home: `modules/flow-auth/files/tests/auth/conftest.py` — build the tokens app only in `test_machine_tokens.py`'s own fixtures, so the core suite stands alone.
- **`tests/auth/conftest.py` collides with a repo's root `conftest`.** Under pytest's default import mode both are the module `conftest`, so a repo test doing `from conftest import X` imports the auth one and fails to collect. Proposed home: `MODULE.md`'s *The tests* bullet, naming the merge as part of copying in, or `files/` putting its fixtures in a differently-named plugin module.
- **`SIGN_IN_LIFETIME` is a per-repo choice living in `gate.py`.** Symr wants 40 days (opened about monthly), switchyard 7. Proposed home: `files/auth/settings.py`, beside the other values a repo edits.
- **The auth pages' CSP has no `font-src`** (an icon font such as Bootstrap Icons is blocked by `default-src 'none'`) and no way to admit a site's no-flash inline theme script except by hash. Proposed home: `files/auth/gate.py`'s `PAGE_HEADERS`, with a hook for extra hashes.
- **A repo that already has a canonical origin** (Symr's Spotify redirect URI) should derive `Settings.origin` from it rather than add `<PREFIX>ORIGIN`, a second value that can disagree. Proposed home: `MODULE.md`, *What setup asks*.

## 2026-12-09 — AB1 Implement
- **flow-auth's tests assume they may open databases under pytest's `tmp_path`.** A repo with a `sqlite3.connect` guard confined to its own temp directory (Symr's, `tests/conftest.py`) refuses every one of them. Symr shadows `tmp_path` in its root conftest so everything sits under the run's temp directory; the 89 uses stayed untouched. Proposed home: `MODULE.md`'s *The tests* bullet.
- **`Settings.from_env` reads `os.environ` itself**, which suits a repo with no settings module and not one that already reads everything through `config.py` (Symr: `from_config()`). Proposed home: `files/auth/settings.py` — one constructor taking the values, `from_env` a thin wrapper over it.
- **A dev-mode default (a mail outbox, a dev sign-in file) must not be reachable by a production container that lost its env.** Symr's `config.py` defaults those paths only on a plain-HTTP origin. Proposed home: `MODULE.md` — state the rule beside "production refuses to start with an outbox set".
- **A mode the repo can't yet support** (Symr: invite and open sign-up before accounts own their data) is refused by a module constant, `ALLOWED_SIGNUP_MODES`, not by deleting the code, so flow's tests of those modes keep running (an autouse fixture widens it; one marker keeps it narrow for the test of the refusal). Proposed home: `files/auth/settings.py`.
