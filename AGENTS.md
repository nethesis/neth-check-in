# AGENTS.md

Guidance for coding agents working in this repository.

## What this is

neth-checkin: desk check-in and badge printing for the Nethesis partner meeting.
The branch `reboot_2027` is a full rewrite for Meeting Eroi Digitali 2027 (Rimini,
25 February afternoon pre-meeting, 26 February main day).

**State of the branch: design approved, no application code yet.** There is nothing
to build, run or test. Update this file when that changes: add the real build, run
and test commands as soon as they exist.

The old application (AngularJS 1, Express, MySQL) was removed from this branch. It is
still on `master`. Do not bring it back or adapt it.

## Read first

- `docs/superpowers/specs/2026-12-14-new-neth-checkin-design.md`: the approved design.
  It is the source of truth for behaviour. Lines marked **(call)** were chosen by the
  writer, not by the project owner, and can be questioned. The others were decided.
- `openapi.yaml`: the contract of the lookup API given to the outside vendor. Any
  change to it must be agreed with the vendor first. It wins over the design if they
  differ.
- `legacy/README.md`: what is kept from the old application and why.

## Layout

- `docs/superpowers/specs/`: design documents.
- `openapi.yaml`: lookup API contract.
- `docs/superpowers/plans/`: build plans. `2026-12-15-new-neth-checkin-php.md` builds
  the application (it replaces the Go plan, removed from the tree).
- `TODO.md`: the plan as a short list for people, then the requests not yet in the
  design or the plan. Keep it in sync: when a task of the
  plan is added, removed, changed or finished, update both files in the same commit.
- `prototype/`: throwaway prototype of the lookup API (CodeIgniter 4 on FrankenPHP,
  reads the attendee JSON written by `tools/eventbrite_attendees.py`). Tests:
  `prototype/tests/run.sh` (needs podman). Same framework as the real application,
  but not its base: reuse its lookup logic and tests only by copying them. Delete it
  when the real lookup is in production.
- `tools/eventbrite_attendees.py`: downloads the attendees of an event from the
  Eventbrite API as raw JSON (token in `EVENTBRITE_TOKEN`). Its output is personal
  data: write it under `data/`.
- `legacy/badge/`: old badge code (jsPDF, fonts, QR library). Source to copy from,
  nothing here runs. Delete a piece once the new application has its own version.
- `legacy/import/eventbrite_hubspot_merge.py`: old CSV merge, kept only for its name
  capitalisation rule.
- `drivers/qd570w550cita.exe`: Windows driver of the desk label printer.

## Decisions that must not be broken

- neth-checkin is the single source of truth for attendees. Eventbrite is only read.
- The attendee `id` is a counter given by the database. It is never reused and never
  changes: it is printed on badges and stored by the event app.
- The Eventbrite sync updates rows in place, matched on the Eventbrite attendee id.
  It never deletes a row and never overwrites a field corrected by staff.
- One email, one registration for the lookup. The link between an email and an id is
  sticky: no sync moves an email to another attendee, only a staff edit does.
- Nothing is reachable without a login or a bearer token.
- No attendee type (Partner/Prospect), no HubSpot, no rooms, no CodeREADr. The one
  exception is the sponsor flag, set from the email domain (see the design).

## Planned stack

Changed by the project owner on 2026-12-15 (it replaces Go + SQLite + container):

- PHP with CodeIgniter 4 on shared PHP hosting: most probably SiteGround, or
  another PHP host. Database: MariaDB/MySQL when the hosting includes it at no extra
  cost, otherwise SQLite. The code and its tests support both. No long-running process, no container,
  no root access: the app must run as plain PHP behind Apache/Nginx.
- The Eventbrite sync runs as a cron job (Eventbrite webhooks can make it faster;
  they are not signed, so the endpoint needs a secret URL and must re-fetch from the
  API). Secrets live in the app's `.env`, outside the web root.
- Vue 3 + Tailwind + `@nethesis/vue-components`, built once and served as static
  files. Labels are built in the browser with jsPDF (62×50 mm, two pages per badge).
- On SiteGround, check before the vendor goes live: the anti-bot challenge can
  answer API calls with HTTP 202 and `sg-captcha: challenge`, the dynamic cache must
  be off for the app, and the `Authorization` header must reach PHP.
- The design doc still describes the Go stack in places; the attendee rules in it
  are stack-independent and stay valid.

Interface text is in Italian; code, comments and documents are in English.

## Vendor

- The event app is made by makeitapp.com. Its requests are vendor requirements.
- Never write names of people in the files of this repository: it is public.
  Refer to roles instead (the vendor, the project owner, marketing).

## Attendee data

The untracked `*.csv` and `*.sql` files in the repository root are real exports with
personal data. Never commit them, never send their content to an outside service,
and never delete them: they are not in git and cannot be recovered. Use invented
data in tests, examples and documents.

Personal data is never committed, also not lists built from it (such as the
shared-email list in `data/`). `.gitignore` excludes `data/`, the root `*.csv`,
`*.sql` and `*.json` and key files. `tools/check-personal-data.sh` refuses a
commit with those files or with email addresses outside `example.com`,
`example.org` and `example.net`. Install it once per clone with
`ln -s ../../tools/check-personal-data.sh .git/hooks/pre-commit`.

`load.py`, `export.py`, `nuovo.md` and `todo` are untracked working files of the
project owner. Leave them alone.

## Dates

The list for the badge designer is expected around 10 February 2027 (not confirmed).
The application must be in production with real data before that day. After it, ids
are on printed badges and the database cannot be reset.
