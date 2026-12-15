# To do

Requests not yet in the design (`docs/superpowers/specs/`) or the plan
(`docs/superpowers/plans/`). Move an item into them once it is decided.

## Sponsors

- An attendee can be identified as a sponsor.
- Sponsorship is decided by the domain of the attendee's email.
- There will be a list of domains for each sponsor.

To decide:

- This goes against "no attendee type (Partner/Prospect/Sponsor)" in `AGENTS.md`
  and the design's non-goals: update both.
- Who keeps the list of sponsors and domains (admin page, configuration file) and
  when it arrives.
- What a sponsor changes: lookup API field (contract change, agree with the
  vendor), badge mark, desk display, numbers.
- Whether a staff edit can override the domain rule (shared or personal mailboxes).
- Whether subdomains match (`it.example.com` for `example.com`).

## Shared emails cleanup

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
