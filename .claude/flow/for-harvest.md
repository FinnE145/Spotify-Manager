# For the next `/flow harvest`

Not a phase file: notes for the flow skill (`FinnE145/Repo-setup`), raised at the next `/flow harvest`, settled with the owner there and then moved into the skill. Harvest clears each item once it has landed or been turned down.

What goes here: anything learned in this repo that other repos should start with (a rule, a trap, a better way to run a phase or a kind of work), and anything the owner asks to have raised at the next harvest. Strip nothing yet; harvest does that. Facts about this project stay in the repo's own docs.

Each note goes under a dated heading saying where it came from (the step and phase, or "the owner"), with a proposed home in the skill if one is obvious.

## 2026-12-10 — Symr, AB2 plan

- **flow-auth has no account deletion.** Symr's AB4 builds it (fresh second factor, a security email, the
  account's rows gone from every `auth_` table); contribute the auth half back as part of `files/`.
- **An admin flag and admin-only invites**, as a contributed example: `auth_accounts.is_admin` (set only by a
  command on the box, never through the web) and `flows.can_invite` returning "a signed-in admin". flow's
  default rule today is "every account may invite", with a comment saying a repo replaces it once it has an
  admin check.
