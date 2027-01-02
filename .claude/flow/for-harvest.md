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

## 2026-12-10 — Symr, AB2 verify (the owner asked for this one)

- **A `run-reviewed` script that stops or changes a service rolls back by itself on any failure.** The owner's
  rule, after AB2's production script failed twice with Symr left stopped and a hand recovery the only way back.
  The shape that worked: flags set just before each step (`CLONE_MOVED`, `STOPPED`, `MIGRATED`, `ENV_CHANGED`, …),
  an `EXIT` trap that runs the rollback when the status is non-zero, the checks done and nothing finished yet, and a
  rollback that undoes exactly the flagged steps, then restarts the old service and checks its health; every
  rollback line logged, and any part that could not be undone printed as `ROLLBACK PROBLEM`. Test it the way the
  script itself is tested: a sandbox mode plus a `FAIL_AT=<step>` switch, run once per step. Proposed home: the
  fe-pro module's rules for review scripts (beside "its correctness is yours").
- **Never set a restrictive `umask` at the top of a script that runs git or a build.** AB2's script began with
  `umask 077` for its secret files; `sudo -u finne git merge` inherited it and rewrote every changed file 640/750,
  so the service account could not run `backup.sh` and the image copied unreadable code. Use `umask 022` and make
  the secret files 600 explicitly. A repair needs `chmod go+rX` (capital X), not `go+r`, or an executable stays
  unexecutable for others. Proposed home: the same place, as a trap.

## 2026-12-10 — Symr, AB3 implement

- **A permission model for machine keys on an API that can spend an external quota** (replaces the
  `machine_tokens` example's three areas for repos like this): two permissions per key, *access* (read-only or
  read-and-write, where "write" includes any option that writes on a GET) and a **separate** "may spend the
  external quota" switch, off by default, since spending a shared third-party quota is not the same risk as
  writing local data. One function, `permits(principal, need)`, decides it, always asked before the handler runs.
- **A GET with a side effect must refuse a cookie arriving cross-site.** SameSite=Lax sends the cookie on another
  site's top-level link, so `?spotify_request=1` on a plain GET could be fired by a link elsewhere. Guard it on
  `Sec-Fetch-Site` being `same-origin` or `none` (an absent header is refused). A bearer key needs no such guard,
  having no ambient credential.
- **Confine a key to one prefix in the gate, not in each route.** `decide()` answers 403 for a key principal on
  any path outside the API prefix, so a route added later is closed to keys by default, and "a key can't make,
  list or revoke keys" follows from `/account` admitting only a sign-in. Match the prefix as the exact path or the
  path plus `/` (`/api/v1x` must not pass).

## 2026-12-11 — Symr, AE1 implement

- **When a spec says "measure, then stop and ask the owner which formula ships", make the measurement
  re-runnable cheaply and let the owner's away time pay for exploration.** Gather per-item features once into a
  pickle (a few seconds), then every candidate formula is a function over that cache (a batch of 40 scored in 2 s)
  and a coordinate-descent fit takes 5 to 20 s. Compare candidates by **band** (error and bias at the top, middle
  and bottom of the target's scores), not one overall number: the middle band showed the real defect (a baseline
  bucket that depended on the thing being removed) while rank correlation read 0.995 for every candidate.
- **Fit on the scarce, informative case and test on the degraded ones.** Libraries simulating poorer data
  (one liked-songs list) showed which candidate term carried information when playlist history was absent.
- **Waiting on background processes from a session tool:** `pgrep -f <name>` in a Monitor loop matches the
  Monitor's own shell command line and never ends. Wait on the PID (`kill -0 $pid`), or anchor the pattern to the
  start of the command line. `nohup … &` inside a tool call returns at once; its "completed" notice is the
  wrapper's, not the job's.
- **A browser extension on the owner's laptop cannot reach a dev server on the box** without their `ssh -L`
  tunnel; try one navigation, and if the server's log shows no request, stop and leave the check for when the
  tunnel is up (the repo rule is not to substitute the test client).

- **ssh commands given to the owner use one of the two key-based host aliases the owner's laptop has (the owner's
  own account's or the agent's, per `SERVER.md`), never the plain Tailscale-SSH alias.** The laptop has keys for
  those two, so they connect without Tailscale SSH's browser approval. Applies to tunnels too:
  `ssh -L 45661:127.0.0.1:45661 <alias>`. (Relaxes the repo `CLAUDE.md` line that says to always use the agent's.)

## 2026-12-11 — Symr, AE1 verify

- **flow-auth's dev sign-in page should link to the account sign-in page** (`/login`), and the app's navbar
  "dev" label should link to `/dev-login`, which is where the dev sign-in signs out. Without those, leaving the
  dev sign-in meant typing the address or deleting the cookie by hand; and with both a dev cookie and an
  account's sign-in in one browser, the gate picks dev, so the account pages answer 403 with no visible reason.
- **A top-level `{% set %}` in a Jinja base template is visible inside every child's blocks** and silently
  replaces a context variable of the same name. Adding `{% set signed_in = … %}` to `auth/base.html` made the dev
  sign-in page (whose own context has `signed_in`) always render signed out. Give base-template variables names
  no page would use, and test a page's both states through the real base.
- **Mutation on a route test whose fixture already holds the value being saved:** "the id is saved and shown"
  passed with the save's commit removed, because the fixture had already set an id. Assert the value changed,
  not just that one is present.

## 2026-12-11 — Symr, AE2 plan

- **Flash messages in the page shell from the first notice, never query-string notices.** Symr's `/settings`
  grew `?msg=`, `?problem=`, `?status=` and `?mail=`, each needing a closed table so a link can't put words on
  the page, and each page doing its own. One flash partial included by every shell (the auth layer's too, under
  its CSP) serves every page; a background job's notice needs a stored condition read by a context processor
  instead, since a flash lives in a browser's session.

## 2026-12-12 — Symr, AF1 plan (the owner asked for this one)

- **A session that runs all three phases still runs them as three.** A roadmap step still gets its spec, written
  and committed at the end of Plan; then an explicit shift to Implement, then to Verify, each shift announced and
  confirmed by the owner before it starts. Before Implement, ask the owner to switch the model to Sonnet; before
  Verify, back to Opus. Trap: the environment block naming the model is written at session start, so after a
  mid-session switch it is stale; the phases already say to take the owner's word then, and this is the case
  where that rule is hit every time.
- **A `/flow all` command**, so the owner types that instead of `/flow plan implement verify …`. It starts as
  Plan; when Plan is done it loads `phases/implement.md` (whose model check is the reminder to switch to Sonnet),
  and when Implement is done it loads `phases/verify.md` (whose check is the reminder to switch back to Opus).
  The command file holds only the basics: that this is all three phases in one session, run as above; that it
  may object up front if the step looks too large for one session; the sequential loading of each phase file;
  and the model switches. Proposed home: `commands/all.md`, plus a row in `SKILL.md`'s route table and its
  session-naming rule (the existing `Plan implement verify A` form).

## 2026-12-12 — Symr, AF2 plan

- **Suspending an account**, as a flow-auth candidate: `auth_accounts.suspended_at`; suspending ends every
  sign-in, the gate treats a suspended account's sign-in as none, its machine tokens resolve to nothing, and the
  sign-in flows check it **only after every factor has passed**, answering a generic "Failed to sign in", so the
  answer reaches only someone who could have signed in and a wrong password still gets the usual message.
- **An admin log** (`auth_admin_log`: when, who, whether the dev sign-in, an action slug, a target account, a
  detail that never holds a secret), kept forever, written in the same request as the action and never swallowed.
- **The admin flag example from AB2 changes shape:** invites move to an admin portal (`/admin/invites`), any admin
  may revoke any admin's invite, and `flows.can_invite` is gone. If the AB2 note above is harvested, harvest it in
  this shape.

## 2026-12-14 — the owner, during Symr's AD1 plan

- **Quoted wording is not literal.** When the owner quotes a button label, a question or a sentence while
  planning, the meaning is decided, not the words: the spec says so and Implement writes the copy to the repo's
  copy rules. Ask only when the exact words clearly matter (legal text, a fixed term). Proposed home:
  `phases/plan.md`'s *How to ask* or *Writing the spec*.
- **Name the session after what it actually does, down to the number or sub-letter**, whatever the command said:
  `/flow plan AD` that turns out to be step AD1 is `Plan AD1`, and a sub-letter step is named in full (`Plan
  AB2b`). Rename once it is known. Proposed home: `SKILL.md`'s *Name the session*.

## 2026-12-14 — found while implementing Symr's AD1

- **A spec's "done" rule has to be read against the flow's own last steps.** AD1's rule ("no done flag and a
  completed pull counts as done", there to keep pre-existing accounts out of a new flow) would have released a new
  account the moment its pull finished, a few pages before the flow's end. The rule that works keys on the state
  the *new* flow always writes (a step), not on a side effect it produces midway. Proposed home: `phases/plan.md`,
  next to the migration-free "existing accounts stay out" advice, if there is one.
- **In SQLite, two connections writing the same attached database wait on each other.** A connection with
  another database attached and `isolation_level` IMMEDIATE takes *all* the files' write locks at its first write,
  so a second connection writing one of them (an error log written "on its own connection so it never blocks")
  waits out the busy timeout and, if it swallows its failures, silently loses the row. Commit first, or write
  through the same connection. Proposed home: `modules/python/MODULE.md` or a lessons note.
- **Jinja: a child template's `{% from ... import %}` is needed in every child**; a parent's import is not visible
  inside the child's blocks. Setup pages each import the macros they use.

## 2026-12-14 — the owner, during Symr's AD1 verify

- **flow-auth: the fresh window is 15 minutes, not 10, and the check comes before the form.** A page that will
  need a fresh second factor asks for it (a "Confirm it's you" button, the fields greyed out) before anything is
  typed, so nobody types a secret twice; the POST still checks. Ten minutes ran out in an onboarding flow between
  the sign-up's code and the first credential (12 minutes, measured), and 5 more minutes changes nothing anywhere
  else. Proposed home: `modules/flow-auth/` (`FRESH_SECONDS` and the module's rules), and the CLAUDE.md rule line
  it ships.
- **Verify's dev round should time a new flow from the server's request log**, not a stopwatch: every page's post
  is a timestamped line, so the measurement also shows where a person idled and how far a background job was when
  a page opened (the poll URL carried it). Proposed home: `phases/verify.md`'s rounds.
- **A multi-page flow that waits on a background job should ask whatever needs only the job's first output while
  the rest runs.** AD1's playlist questions needed the list of playlists, written in the pull's first seconds, not
  the contents. Proposed home: `phases/plan.md`, beside the one-decision-per-page advice.

## 2026-12-24 — found while implementing Symr's F

- **An implement session that writes UI needs a browser it can screenshot with.** On fe-pro `agent` has none
  (Playwright's Chromium lacks system libraries, which need root), so a font that did not apply, a global class name
  colliding with another page's, and a gradient that drew solid black were all found by the owner. Proposed home:
  `modules/fe-pro/` (install the libraries once) and `phases/implement.md` (look before handing over).

## 2027-01-02 — found while verifying Symr's G1a

- **Ask which browser, and how old, before the first look check.** The owner's Safari was about four versions behind;
  a newer CSS colour function drew nothing there and looked right in the headless Chromium. Prefer computing such a value
  on the server, or give a fallback. Proposed home: `phases/verify.md`'s rounds and the frontend rules.
- **An assertion joined with `or` is usually two tests, one of which never ran.** A page test accepted "drawn, or says it
  can't be", and its data only ever reached the second half. Proposed home: `lessons/testing.md`.
- **Check the test data for the owner's look beforehand**: enough recent data on the account they sign in with, and the
  admin flag if admin pages are in the list. Proposed home: `phases/verify.md`'s rounds, beside accounts and permissions.
