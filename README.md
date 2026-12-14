# neth-checkin

Desk check-in and badge printing for the Nethesis partner meeting.

This branch (`reboot_2027`) is a rewrite for **Meeting Eroi Digitali 2027**
(Palacongressi di Rimini, pre-meeting on the afternoon of 25 February 2027, main day
on 26 February 2027).

> **Status: design approved, nothing built yet.** This branch holds the design, the
> API contract and the pieces of the old application that will be reused. The old
> application is on the `master` branch.

## What it does

neth-checkin is the single list of who attends the event.

- It copies the sign-ups from Eventbrite into its own database every few minutes.
- Staff add walk-ins at the desk.
- Staff search an attendee or scan the badge QR code, and mark the check-in.
- Attendees without a badge printed in advance get a label printed on the spot.
- The event app (made by an outside vendor) asks neth-checkin whether an email is
  registered, and gets the attendee back.
- Every attendee has one id. It is on the paper badge and in the app, and it never
  changes.

Everything requires a login. The application is reachable from the internet.

## Documents

| File | What it is |
| --- | --- |
| [`docs/superpowers/specs/2026-12-14-new-neth-checkin-design.md`](docs/superpowers/specs/2026-12-14-new-neth-checkin-design.md) | The approved design: goals, rules, decisions |
| [`openapi.yaml`](openapi.yaml) | The lookup API offered to the event app |
| [`docs/superpowers/plans/2026-12-14-new-neth-checkin.md`](docs/superpowers/plans/2026-12-14-new-neth-checkin.md) | The build plan, task by task |
| [`prototype/`](prototype/README.md) | Quick prototype of the lookup API, for the vendor to start with |
| [`legacy/`](legacy/README.md) | Badge printing code of the old application, to copy from |
| [`AGENTS.md`](AGENTS.md) | Guidance for coding agents working in this repository |

## Planned stack

- Server: Go, with a SQLite database in one file.
- Page: Vue 3, Tailwind CSS and `@nethesis/vue-components`.
- Labels: built in the browser with jsPDF and a QR code, 62×50 mm.
- Shipped as one container image. HTTPS is handled in front of it.

## Lookup API

Described in [`openapi.yaml`](openapi.yaml):

```
GET /api/v1/registrations?email=<email>&event_id=<event id>
Authorization: Bearer <token>
```

It returns the registration, or `404` when the email is not registered. A second
call, `GET /api/v1/registrations/all?event_id=<event id>` with the same token, lists
every registration the first call would find; it is for testers, not for the app. Each user
creates their own tokens from the web interface, and can have more than one.

## Label printer

`drivers/qd570w550cita.exe` is the Windows driver of the label printer used at the desk.

## Attendee data

Exports from Eventbrite and database dumps contain personal data. They must never be
committed. `.gitignore` excludes `*.csv` and `*.sql` in the repository root for this
reason.
