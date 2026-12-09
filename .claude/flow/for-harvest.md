# For the next `/flow harvest`

Not a phase file: notes for the flow skill (`FinnE145/Repo-setup`), raised at the next `/flow harvest`, settled with Finn there and then moved into the skill. Harvest clears each item once it has landed or been turned down.

What goes here: anything learned in this repo that other repos should start with (a rule, a trap, a better way to run a phase or a kind of work), and anything Finn asks to have raised at the next harvest. Strip nothing yet; harvest does that. Facts about this project stay in the repo's own docs.

Each note goes under a dated heading saying where it came from (the step and phase, or "Finn"), with a proposed home in the skill if one is obvious.

## 2026-12-08 — `/flow update` (Finn)
- **Adding `flow-auth` to a repo whose auth step hasn't been planned yet.** Update would copy `files/` in unwired and put *Auth and public pages* into CLAUDE.md, whose bullets state as fact rules the app doesn't follow yet. Symr deferred the module to its auth step's Plan session and only pointed the roadmap step at it. Proposed home: `modules/flow-auth/MODULE.md`, *How it moves* — "a repo whose auth is a future step takes the module in that step's Plan, not at update".
- **The public-repo line meets a repo that already committed its identifiers.** Symr is public and already carries its tailnet name and IP in deploy docs and a spec; Finn chose "secrets only" for the line rather than scrubbing. Proposed home: `commands/update.md` step 4, so update greps for what the line would forbid before asking what it should.
