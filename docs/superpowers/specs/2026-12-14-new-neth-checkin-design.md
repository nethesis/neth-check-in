# New neth-checkin: design

Date: 2026-12-14. Status: approved by the project owner on 2026-12-14.

Lines marked **(call)** were decided by the author of this document, not by the
project owner. They can be changed.

## Intent

The Nethesis partner meeting gets a gamification app this year, made by an outside
vendor (makeitapp.com). The app must know who is registered, and every attendee must
carry one id that is the same on the paper badge and inside the app.

Eventbrite stays the place where people sign up, but its API is read-only, and the
vendor does not want to copy the attendee list. So the new neth-checkin becomes the
single source of truth for attendees: it copies sign-ups from Eventbrite, takes
walk-ins at the desk, records check-ins, prints labels, and answers the vendor's
question "is this email registered?".

It is a brand new application. It lives in this repository on the branch
`reboot_2027` and replaces the old tree there (decided by the project owner). The
old one (AngularJS 1, Express, MySQL) is not adapted, because it has no login, builds SQL by string concatenation
and uses an unmaintained frontend framework. Only its badge printing code is reused.

## Goals

- Hold all attendees in one local database: Eventbrite sign-ups and walk-ins.
- Keep the Eventbrite copy fresh with a periodic sync that updates rows in place.
- Let desk staff search or scan, check in, print a label, add a walk-in, fix an email.
- Give every attendee one id that never changes.
- Expose one lookup API for makeitapp.
- Require a login for everything. The application is on the public internet.
- Show basic check-in numbers.

## Non-goals

- Writing anything to Eventbrite.
- Webhooks towards the app backend. The list operation of the lookup API is for
  testers, not a feed for the app.
- Attendee type (Partner / Prospect), HubSpot import, rooms (`sala`). Sponsors are
  the one exception: see "Sponsors" below.
- CodeREADr push.
- Eventbrite webhooks. The periodic sync is enough for now.
- Several events in one installation.

## Anti-goals

- An id that changes after badges are printed. Printed badges would stop matching the app.
- Any page or API reachable without login or key.
- A sync that deletes rows, or overwrites what staff corrected at the desk.

## Constraints

- About 1000 attendees, a handful of desks open at the same time.
- Badges for early sign-ups are printed by a designer about 15 days before the event,
  from an export of this application. The application must be online with real data
  before that export.
- Eventbrite API: read-only, rate limit around 2000 calls per hour.
- The vendor calls the lookup a few hundred times in total, a few per minute at peak.
- Hosted in the cloud. The desk needs internet during the event; this is accepted.
- Event: Meeting Eroi Digitali 2027, Palacongressi di Rimini
  (https://www.nethesis.it/landing/meeting-eroi-digitali-2027). Friday 26 February
  2027 is the main day. Thursday 25 February has a pre-meeting in the afternoon
  only. Confirmed by the project owner.
- The desk therefore opens on Thursday afternoon, with fewer people, and has its
  peak on Friday morning.
- The designer export is therefore expected around 10 February 2027 (not confirmed).
  The application must be in production with real data before that day. From then
  on the database cannot be reset.
- **(call)** One check-in per attendee, whichever of the two days they arrive.

## Approaches considered

1. **Go server + Vue 3 page + SQLite (chosen).** One program, one database file, easy
   to host and back up. Vue 3 with Tailwind and `@nethesis/vue-components` matches
   other Nethesis products. The badge code is browser JavaScript and moves into the
   Vue page almost unchanged. SQLite is plenty for 1000 rows.
2. **Node server + Vue 3 page.** One language everywhere, but nothing of the old
   server is worth keeping, so there is no gain.
3. **Server-rendered pages, no Vue.** Least code, but live refresh between desks and
   printing in the browser become clumsy.

Chosen by the project owner: 1.

Changed by the project owner on 2026-12-15: the application is written in PHP with
CodeIgniter 4, and hosted on shared PHP hosting (most probably SiteGround). Shared
hosting cannot run a long-lived Go program. Database: MariaDB/MySQL when the hosting
includes it at no extra cost, otherwise SQLite; the application supports both. Vue 3 for the page
and the reuse of the badge code do not change.

## Design

### Attendee

One table. Fields:

- `id`: the public id. A counter given by the database, so two attendees can never
  get the same one. Never reused, never changed. This is what the QR code contains
  and what the lookup returns. Decided by the project owner: no random digits,
  because of the risk of clashes.
  Idea kept for later, not built now: make the id hard to guess. One way without
  clashes is the counter followed by a few check digits computed from a secret.
- `source`: `eventbrite` or `walkin`.
- `eventbrite_attendee_id`: the attendee id from the Eventbrite API. Unique when
  present. This is the key the sync matches on.
- `eventbrite_order_id`, `eventbrite_barcode`, `ticket_type`: kept for reference.
  `ticket_type` is not in the lookup API: `source` already tells Eventbrite from
  walk-in (decided by the project owner on 2026-12-15).
- `first_name`, `last_name`, `company`, `email`. On Eventbrite `company` is the
  standard profile field (`profile.company`), not a custom question.
- `company_role`, `vat_number`: text, can be empty. From the Eventbrite answers
  ("Ruolo aziendale", "P.IVA Aziendale / personale"); the VAT number is kept as typed.
- `registered_at`: the Eventbrite creation time, or for a walk-in the time it was added.
- `email_conflict`: true when another attendee already holds this email (see below).
- `privacy_consent`, `sponsor_consent`, `photo_consent`, `marketing_consent`: yes/no.
  From the Eventbrite answers, or from the walk-in form.
- Eventbrite answers are matched by question id, never by question text (marketing
  can reword a question). The question ids and the answer that means "yes" are
  configuration. Decided by the project owner on 2026-12-15: allergies, sponsors to
  meet, sessions the attendee will join, city, province and phone numbers are not
  kept.
- `sponsor`: true when the domain of the email is in the sponsor domain list (see
  "Sponsors").
- `badge_preprinted`: true when the attendee was in the export sent to the designer,
  or in a batch of A4 badge sheets (see "Badge sheets").
- `checked_in_at`, `checked_in_by`: empty until check-in.
- `cancelled`: true when Eventbrite reports the attendee as cancelled or refunded.
- `created_at`, `updated_at`.
- A list of field names edited by staff (`locked_fields`), so the sync leaves them alone.

### Eventbrite sync

- Runs as a cron job. **(call)** Every 5 minutes. An admin can also start it by hand.
  Two runs never overlap.
- Reads all attendees of the configured event with the Eventbrite API token.
- Matches on `eventbrite_attendee_id`. New attendee: insert, the database gives the next id.
  Known attendee: update fields in place, never the id, never a locked field.
- Never deletes. An attendee gone or cancelled on Eventbrite is marked `cancelled`.
- Cleans data on the way in: trims spaces, normalises capitalisation of names (same
  rule as `legacy/import/eventbrite_hubspot_merge.py`), lower-cases emails.
- Records each run (time, counts, error) so an admin can see that it works.
- If Eventbrite is down, the desk keeps working on the local data.

Whether the API attendee id equals the "Partecipante n." of the CSV export is not
verified. The sync uses the API id only, so it does not matter.

### Duplicate emails

The vendor needs one registration per email. Last year 25 emails were shared by 53
people (orders with several tickets).

Decided by the project owner: import everybody. The first attendee with an email
keeps it (first = earliest Eventbrite creation time). Later ones get
`email_conflict = true`. They are shown with a clear warning at the desk, where staff
type the correct personal email. Editing the email clears the conflict if the new one
is free, and locks the field against the sync.

Emails are compared without regard to case everywhere.

**(call)** The link between an email and an id is sticky. Once an attendee holds an
email, no sync ever gives that email to someone else. Only a staff edit can move it.

- The holder is the attendee that had the email first in our database. On the very
  first import, ties are broken by earliest Eventbrite creation time.
- A walk-in that holds an email keeps it when an Eventbrite sign-up with the same
  email arrives later. The newcomer gets `email_conflict`.
- If the holder changes email on Eventbrite or is cancelled, the attendees in
  conflict are not promoted automatically. They stay flagged until staff edit them.
- A ticket transferred on Eventbrite (same `eventbrite_attendee_id`, new person)
  updates the row and keeps the id. If the new email is already held, the row gets
  `email_conflict`.

### Cancelled attendees

**(call)**

- A cancelled attendee stays in the list, shown as cancelled, and keeps the email.
- Staff can reinstate one. Checking in a cancelled attendee asks for confirmation and
  reinstates. A reinstatement locks `cancelled` against the sync.
- A walk-in typed with the email of a cancelled attendee is not created: the existing
  row is shown, with the offer to reinstate it.

### Sponsors

Added by the project owner on 2026-12-15: an attendee can be identified as a
sponsor, from the domain of their email. Marketing gives a list of sponsor email
domains (the first one, of 2026-12-15, has 39 domains, only domains, no sponsor
names).

- The list is a plain text file, one domain per line, loaded by an admin. Loading a
  new list replaces the old one. **(call)** No admin page to edit single domains: a
  new file from marketing replaces the list.
- **(call)** A domain matches only exactly, without regard to case: `example.com`
  does not cover `it.example.com`. Add subdomains to the list when needed.
- `sponsor` is worked out again whenever the email changes (sync or staff edit) and
  for every attendee when a new list is loaded.
- **(call)** Staff can set or clear `sponsor` by hand (a sponsor with a personal
  mailbox, a shared mailbox of a non-sponsor). A hand-set value is locked against
  the list, like other staff edits.
- The desk shows a sponsor mark; the numbers page counts sponsors; the CSV
  downloads have a `sponsor` column.
- Not decided yet: a `sponsor` field in the lookup API (contract change, to agree
  with the vendor) and a mark on the badge (with the badge designer).

### Desk

Pages, all behind login:

- **List**: search by name, surname, company or email. Shows check-in state,
  pre-printed mark, email conflict warning. Refreshes live when another desk changes
  something. **(call)** Live refresh by asking the server every few seconds whether
  anything changed: server-sent events would keep one PHP process busy per open page,
  which shared hosting does not allow.
- **Scan**: a QR code read by a USB scanner or typed in the search box finds the
  attendee by id.
- **Check-in**: one click. If the badge is not pre-printed, the label print opens.
  Staff can undo a check-in and can print again at any time.
- **Walk-in**: form with name, surname, company, email. The walk-in signs a paper
  consent to the processing of their data by neth-checkin only (decided by the
  project owner on 2026-12-15). **(call)** The form has a required checkbox
  confirming the paper was signed. Stored as `privacy_consent` true and the sponsor,
  photo and marketing consents false. Saved as already checked in, then the label
  prints without QR code. Refused if the email is already used; the existing
  attendee is shown instead. The lookup returns walk-ins by email, like everybody.
- **Edit**: name, surname, company, email.
- **Numbers**: registered, checked in, walk-ins, cancelled, emails still in conflict.
  **(call)** Plus a CSV download of all attendees, for after the event.

### Label

Reuse the badge code from `legacy/badge/main.js` (jsPDF, 62×50 mm, two pages per
badge, fonts in `legacy/badge/fonts/*.js`, QR from `legacy/badge/lib/qrcode.min.js`).
Changes:

- content is name, surname, company and the QR code with the attendee `id`
- no type marks (no underline, no `(S)`), no room
- walk-ins get no QR code: they gave no consent beyond neth-checkin (decided by the
  project owner on 2026-12-15)

The PDF opens with the browser print dialog, as today.

### Export for the designer

An admin action: download a CSV (id, name, surname, company) of attendees not yet
marked, and mark them `badge_preprinted`. **(call)** Each export is recorded, so a
second export gives only the people added since.

### Badge sheets

Added by the project owner on 2026-12-22: people who sign up after the designer
export (about the last 15 days) get a badge printed in the office before the event,
on A4 sheets to cut by hand.

- An admin action prints in one go the badges of all attendees who have no badge yet.
  **(call)** Cancelled and already checked-in attendees are left out.
- Each badge has the same content, size and two copies as the desk label.
  **(call)** A4 landscape, 8 attendees per sheet, the two copies one above the other,
  with thin cut lines, ordered by surname. To be printed at 100% scale.
- **(call)** The attendees in the batch are marked `badge_preprinted`, so the desk does
  not print their label again at check-in. A second batch gives only the people added
  since.
- **(call)** Each batch is recorded and can be printed again (paper jam, closed window).
- **(call)** Refused until a designer export exists. Otherwise it would mark everybody
  and leave the designer with an empty list.

### Lookup API for makeitapp

The contract is written in `openapi.yaml` in the repository root. That file is what
we send to the vendor and it wins over this section if they differ.

- `GET /api/v1/registrations?email=...&event_id=...` **(call)** on the path.
- Authentication: bearer token (`Authorization: Bearer <token>`). Decided by the
  project owner.
- Event id must equal the configured one, otherwise "not found".
- Found: id, first name, last name, email, company, source, the two consents,
  and whether and when the attendee was checked in (`checked_in`, `checked_in_at`:
  decided by the project owner on 2026-12-14). Added by the project owner on
  2026-12-15: company role, VAT number, photo and marketing consents, registration
  time, and the Eventbrite attendee id, order id and barcode.
- Not found (404) when: no such email, attendee cancelled, or attendee has
  `email_conflict`.
- `GET /api/v1/registrations/all?event_id=...`, same token: every registration the
  lookup would find, ordered by id, as `{"registrations": [...]}`. Decided by the
  project owner (requested 2026-12-14, for testers). Not meant to be called on every
  activation.
- **(call)** Whether the list stays enabled in production is to be decided: one token
  then reads every attendee in one call.
- Optional list of allowed source IPs.
- Rate limited. Each call is logged with the token name, never the token itself.

The exact field names are to be agreed with the vendor. Keep this API in one module
so that it can change without touching the rest.

### API tokens

Decided by the project owner: every user can create one or more bearer tokens.

- A user creates a token from their own page, gives it a name, and sees the value
  only once. Only a hash is stored.
- A user can list and revoke their own tokens. An admin can revoke any token.
- A token stops working when it is revoked or when its user is disabled.
- **(call)** A token works only on `/api/v1`. It does not open the desk pages and
  cannot change data.
- **(call)** The token for makeitapp is created by an admin under a user made for
  that purpose, so that its calls are easy to tell apart.

### Login

Decided by the project owner: accounts inside the application.

- Users have a username, a hashed password and a role.
- `admin`: everything, plus users, all tokens, sync settings and status, the
  designer export, the badge sheets.
- `desk`: list, scan, check-in, print, walk-in, edit.
- Repeated wrong passwords block the login for a while.
- The first admin is created from configuration at first start.
- **(call)** Check-ins, edits and walk-ins record which user did them.

### Hosting

- Shared PHP hosting with cron (most probably SiteGround). MariaDB/MySQL if the
  hosting includes it, otherwise SQLite in a file outside the web root. The
  built Vue page is served as static files by the same PHP application.
- HTTPS is required; the hosting provides the certificate.
- Secrets (Eventbrite token, database password, first admin password) live in the
  application's `.env` file, outside the web root.
- **(call)** The interface text is in Italian.

## Left to the builder

- PHP libraries, project layout, migration details.
- Password hashing and session mechanism, within current good practice.
- Exact page layout, following the Nebula design system.
- The backup of the database.
- Test strategy. The sync, the duplicate email rule and the lookup need automated tests.

## Open with other people

- Final shape of the lookup answer: with the vendor.
- Whether the app needs an id that is hard to guess: with the vendor.
- Whether the lookup returns `sponsor`: with the vendor. Whether the badge shows
  it: with the badge designer.
- Text of the paper consent for walk-ins: with marketing.
