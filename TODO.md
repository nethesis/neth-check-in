# To do

What is left to build, in plain words. The number in brackets is the task in the
[build plan](docs/superpowers/plans/2026-12-15-new-neth-checkin-php.md), which has the
details. When the plan changes or a task is finished, update this list in the same commit.

## Foundations

- [ ] Empty application that starts and answers (1)
- [ ] Database, working on both MariaDB and SQLite (2)
- [ ] Attendee rules: fixed ids, duplicate emails, cancelled people, sponsors (3)

## Eventbrite

- [ ] Read the attendees from Eventbrite (4)
- [ ] Automatic import every 5 minutes, without touching staff corrections (5)

## Access

- [ ] Login with two roles, admin and desk (6)
- [ ] Access tokens for outside apps (7)
- [ ] Email lookup for the event app (8)

## Server side of the pages

- [ ] Desk: list, edit, walk-ins, check-in and undo, numbers, final CSV (9)
- [ ] Admin: users, import status, CSV for the badge designer, A4 badge sheets (10)

## Pages

- [ ] Page layout and login page (11)
- [ ] Desk page: search, QR scan, check-in, walk-in, edit (12)
- [ ] Desk label, and A4 sheets with 8 people each, to cut (13)
- [ ] Numbers, account and admin pages (14)

## Release

- [ ] Release package, hosting guide, updated documents (15)

## Outside the plan

- [ ] Choose the hosting and open the account
- [ ] Agree on the final lookup answer with the vendor
- [ ] Settle the open sponsor questions (see below)
- [ ] Ask buyers to fix shared emails on Eventbrite (see below)
- [ ] Decide whether to flag double sign-ups (see below)
- [ ] Get the walk-in paper consent text from marketing
- [ ] Confirm the date of the designer export (expected around 10 February 2027)
- [ ] Go online with real data before that export
- [ ] Send the list to the badge designer
- [ ] Print and cut the A4 sheets for late sign-ups, just before the event (25-26 February 2027)

## Not yet in the design or the plan

Requests not yet in the design (`docs/superpowers/specs/`) or the plan
(`docs/superpowers/plans/`). Move an item into them once it is decided.

### Sponsors

In the design and the plan since 2026-12-15 (flag from the email domain, list loaded
from a file). The list of marketing is in `data/sponsor-domains.txt` (not
committed). Still open:

- `sponsor` in the lookup API: agree with the vendor, then change `openapi.yaml`.
- A sponsor mark on the badge: ask the badge designer.
- The list has no sponsor names. Ask marketing if the desk or the numbers need them.

### Shared emails cleanup

The Eventbrite export of 2026-12-15 has 19 emails on more than one ticket (58
tickets). Eventbrite cannot block an email already used in another order, and its
API cannot change attendee data. Three kinds of case: one email with different
names, the same person signed up more than once, the buyer's name on every ticket
of an order.

- Ask the buyers to fix the tickets on Eventbrite. Write to the buyers of the
  orders with different names or the buyer's name on every ticket (Eventbrite can
  email chosen orders) and ask for each person's real name and email. The sync
  then clears the conflict by itself when the new email is free. Needs no code:
  only the list of affected orders, built from the attendee JSON. Check whether
  buyers can edit attendee details on their own or the organiser must enable it.
  For next time: set the order form to collect name and email from each attendee,
  answered before checkout.
- Flag double sign-ups in neth-checkin. Same email, same name, separate orders,
  all active: the sync marks the later tickets as possible duplicates, and an admin
  confirms with one click. A confirmed duplicate is left out of the lookup, the
  badge export and the numbers. Never automatic: two people with the same name and
  a shared mailbox are possible. Refunds stay manual on Eventbrite.

Not planned: a self-service link sent by neth-checkin for people to type their
personal email. It needs outgoing mail and a page reachable without login, and it
fixes the same cases as asking the buyers.
