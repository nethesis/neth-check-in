# Prototype on Eventbrite API JSON Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The lookup API prototype reads the attendee JSON written by `tools/eventbrite_attendees.py` instead of the Eventbrite CSV export, and returns company, consents, role, VAT number, registration time and Eventbrite references.

**Architecture:** The prototype keeps its shape: one CodeIgniter controller reads a mounted file on every call, no database. Only the reader changes (CSV → API JSON), plus new fields in the contract. The sample generator writes the same JSON shape with invented people, so the deployed prototype keeps serving invented data.

**Tech Stack:** PHP 8.4, CodeIgniter 4, FrankenPHP, Podman. Python 3 standard library for the generator and the black-box tests.

**Spec:** `docs/superpowers/specs/2026-12-14-new-neth-checkin-design.md` and `openapi.yaml`. The decisions below were taken by the project owner on 2026-12-15 and extend both.

## Decisions

- New fields in the API: company role, photo consent, marketing consent, VAT number, registration time, Eventbrite attendee id, order id and barcode.
- Not in the API: food allergies, sponsors to meet, sessions the attendee will join, city, province, phone numbers.
- `company` comes from the standard Eventbrite field `profile.company`, not from a custom question.
- Answers are matched by `question_id`, never by question text (marketing can reword it).

## Global Constraints

- `openapi.yaml` is the contract given to the vendor. Any change must be agreed with the vendor first: do not push Task 1 before the project owner confirms the vendor agreed.
- All fields of `Registration` are always present (`required`); the ones that can be unknown are nullable.
- Emails are lower case and trimmed; compared without regard to case.
- The holder of an email is the earliest attendee with it, by (`created`, numeric `id`). A cancelled holder keeps the email: the lookup answers 404 for it and nobody else is promoted (design, "sticky" link).
- Lookup 404 when: no such email, holder cancelled. `/registrations/all` lists exactly what the lookup answers 200 for, ordered by id.
- Never write names of real people in the repository. Tests and samples use invented people and the domains `example.com`, `example.org`, `example.net` only.
- Never read the `*.csv`, `*.sql` or `*.json` files in the repository root from code or tests: they hold real personal data.
- Commits follow Conventional Commits, subject ≤ 50 chars, body wrapped at 72, trailer `Assisted-by: Claude Code:<model>`.

## Mapping (one Eventbrite attendee → one `Registration`)

| Field | Source | Rule |
|---|---|---|
| `id` | rank | `1000 +` 1-based rank of the attendee among **all** attendees of the file (cancelled and skipped ones too) sorted by (`created`, numeric `id`) |
| `first_name`, `last_name` | `profile.first_name`, `profile.last_name` | trimmed |
| `email` | `profile.email` | trimmed, lower case; empty → attendee skipped (its rank is still used) |
| `company` | `profile.company` | trimmed; missing or empty → `null` |
| `ticket_type` | `ticket_class_name` | trimmed; missing or empty → `null` |
| `source` | | always `eventbrite` |
| `privacy_consent` | answer to question `324896668` | `true` only if the answer is `Sì` |
| `photo_consent` | answer to question `324896716` | `true` only if the answer is `Autorizzo` |
| `marketing_consent` | answer to question `324896743` | `true` only if the answer is `Autorizzo` |
| `sponsor_consent` | answer to question `324896768` | `true` only if the answer is `Acconsento` |
| `company_role` | answer to question `324124247` | trimmed; missing or empty → `null` |
| `vat_number` | answer to question `324124248` | trimmed, as typed (not validated); missing or empty → `null` |
| `registered_at` | `created` | RFC 3339 UTC with `Z`, as Eventbrite gives it |
| `eventbrite_attendee_id` | `id` | string |
| `eventbrite_order_id` | `order_id` | string |
| `eventbrite_barcode` | `barcodes[0].barcode` | string; no barcode → `null` |
| `checked_in`, `checked_in_at` | check-in file joined on `eventbrite_barcode` | unchanged rule; no barcode → not checked in |

Cancelled: `cancelled` is `true`, or `refunded` is `true`, or `status` is `Not Attending` or `Deleted`.

An unanswered question has **no `answer` key** in the API output (it is not `null`). Consent answers are compared after trimming, exactly (case-sensitive).

## Review Focus

1. **The attendee file is malformed or replaced while being written** (half-written JSON, not an array): every call answers 500 and logs it; never a partial list. Test in Task 2 (`test_malformed_file_gives_500`).
2. **An attendee has no barcode** (`barcodes: []`): it is listed with `eventbrite_barcode: null` and not checked in, no 500. Fixture attendee A8.
3. **A question is reworded on Eventbrite** (same `question_id`, new text): the answer is still read. Fixture attendee A1 has a different role question text.
4. **An attendee has an empty email**: skipped without error, and it still consumes its rank, so the ids of the others do not move. Fixture attendee A9.
5. **The holder of an email is cancelled and a later attendee has the same email**: 404, the later one is not promoted. Fixture attendees A5, A6.

---

### Task 1: Contract and design

**Files:**
- Modify: `openapi.yaml` (schema `Registration`, both response examples)
- Modify: `docs/superpowers/specs/2026-12-14-new-neth-checkin-design.md` (attendee fields list near line 96, lookup "Found:" line near line 209)

**Interfaces:**
- Produces: the eight new `Registration` properties, names and types exactly as in the Mapping table: `company_role` (string|null), `vat_number` (string|null), `photo_consent` (boolean), `marketing_consent` (boolean), `registered_at` (string, date-time), `eventbrite_attendee_id`, `eventbrite_order_id`, `eventbrite_barcode` (string|null, `null` for walk-ins).

- [ ] **Step 1: Add the properties to `Registration`** with a one-line description each, add them to `required`, list the nullable ones in the schema description (`company`, `ticket_type`, `checked_in_at`, `company_role`, `vat_number`, `eventbrite_*`). `registered_at` for a walk-in is the time it was added at the desk. Add the new fields to every example with invented values.
- [ ] **Step 2: Validate the YAML and check examples match the schema**

Run: `python3 -c "import yaml,sys; d=yaml.safe_load(open('openapi.yaml')); r=d['components']['schemas']['Registration']; assert set(r['required'])==set(r['properties']), set(r['properties'])^set(r['required']); print(len(r['required']),'fields')"`
Expected: `19 fields`

- [ ] **Step 3: Update the design.** Attendee fields: add `company_role`, `vat_number`, `photo_consent`, `marketing_consent`; say `company` comes from `profile.company`; say answers are mapped by question id, kept in configuration. Lookup "Found:" line: add the new fields. Add one line listing what is deliberately not exposed (allergies, sponsors to meet, sessions, city, province, phones).
- [ ] **Step 4: Commit** (do not push: see Global Constraints)

```bash
git add openapi.yaml docs/superpowers/specs/2026-12-14-new-neth-checkin-design.md
git commit  # docs(api): add attendee fields from Eventbrite API
```

### Task 2: Black-box tests with an invented fixture

**Files:**
- Create: `prototype/tests/attendees.fixture.json`
- Create: `prototype/tests/checkins.fixture.csv`
- Create: `prototype/tests/test_api.py` (stdlib `unittest`)
- Create: `prototype/tests/run.sh`

**Interfaces:**
- Produces: `prototype/tests/run.sh` — builds the image, copies both fixtures to a temporary directory, starts the container on `127.0.0.1:18081` with that directory on `/attendees` (`:ro,Z`), `API_TOKENS=test-token`, `EVENT_ID=med2027`, waits for `/healthz`, runs `python3 -I prototype/tests/test_api.py` with `BASE_URL`, `TOKEN`, `DATA_DIR` in the environment, then removes the container and the directory (trap on exit). Exit code is the tests' exit code.

- [ ] **Step 1: Write the fixture.** API shape as written by `tools/eventbrite_attendees.py` (array of attendee objects). Nine attendees, `ticket_class_name: "Meeting Eroi Digitali"`, each with one barcode `"B<n>"` and order `"O<n>"` unless said otherwise. Ids `30000000001` … `30000000009`:

| | id | created | email | other |
|---|---|---|---|---|
| A1 | …01 | 2026-11-01T09:00:00Z | anna.verdi@example.com | company `Example Srl`, role `Tecnico` (question text `Ruolo in azienda`, id `324124247`), VAT `01234567890`, privacy `Sì`, photo `Autorizzo`, marketing `Autorizzo`, sponsor `Acconsento` |
| A2 | …02 | 2026-10-25T08:00:00Z | ` MARCO.NERI@example.org ` | no `company` key, every question without `answer` key |
| A3 | …03 | 2026-11-02T09:00:00Z | anna.verdi@example.com | later attendee with A1's email |
| A4 | …04 | 2026-11-03T09:00:00Z | paolo.gialli@example.net | `status: "Not Attending"`, `cancelled: true`, `refunded: true` |
| A5 | …05 | 2026-11-04T09:00:00Z | sara.blu@example.com | `status: "Deleted"`, `cancelled: true` |
| A6 | …06 | 2026-11-05T09:00:00Z | sara.blu@example.com | attending, same email as cancelled A5 |
| A7 | …07 | 2026-11-06T09:00:00Z | luca.rosa@example.com | company `  Sample Spa  `, role `Titolare`, VAT `"  "`, privacy `Sì`, photo `Non autorizzo`, marketing `Non autorizzo`, sponsor `Non acconsento` |
| A8 | …08 | 2026-11-07T09:00:00Z | nadia.viola@example.com | `barcodes: []` |
| A9 | …09 | 2026-11-08T09:00:00Z | `""` | empty email |

Check-in fixture: header `barcode,checked_in_at`, lines `B7,2027-02-26T08:41:07Z` and `B3,2027-02-26T08:50:00Z`.

- [ ] **Step 2: Write the tests** (`Authorization: Bearer $TOKEN`, `event_id=med2027`):

```python
def test_list_ids(self):            # GET /all → [r["id"] for r in registrations] == [1001, 1002, 1007, 1008]
def test_full_record(self):         # lookup anna.verdi@example.com == {"id": 1002, "first_name": ..., "email": "anna.verdi@example.com",
                                    #   "company": "Example Srl", "ticket_type": "Meeting Eroi Digitali", "source": "eventbrite",
                                    #   "privacy_consent": True, "photo_consent": True, "marketing_consent": True, "sponsor_consent": True,
                                    #   "company_role": "Tecnico", "vat_number": "01234567890", "registered_at": "2026-11-01T09:00:00Z",
                                    #   "eventbrite_attendee_id": "30000000001", "eventbrite_order_id": "O1", "eventbrite_barcode": "B1",
                                    #   "checked_in": False, "checked_in_at": None}   (exact dict: no extra keys)
def test_no_answers(self):          # lookup MARCO.NERI@example.org → id 1001, email "marco.neri@example.org", company None,
                                    #   company_role None, vat_number None, all four consents False
def test_negative_consents(self):   # luca.rosa → company "Sample Spa", vat_number None, privacy True, photo/marketing/sponsor False,
                                    #   checked_in True, checked_in_at "2027-02-26T08:41:07Z"
def test_later_same_email_hidden(self):  # anna.verdi lookup id is 1002, not 1003; B3 check-in does not show on anna
def test_cancelled_404(self):       # paolo.gialli and sara.blu → 404 (A6 not promoted)
def test_no_barcode(self):          # nadia.viola → eventbrite_barcode None, checked_in False
def test_malformed_file_gives_500(self):  # write "[{" to $DATA_DIR/attendees.json, GET /all → 500 and lookup → 500, then restore the file
```

- [ ] **Step 3: Run them against the current prototype**

Run: `prototype/tests/run.sh`
Expected: FAIL (the current prototype reads the CSV: every data call answers 500)

- [ ] **Step 4: Commit**

```bash
git add prototype/tests
git commit  # test(prototype): add API tests on Eventbrite JSON
```

### Task 3: Read the Eventbrite JSON

**Files:**
- Modify: `prototype/app/Controllers/Registrations.php` (`loadHolders`, the `COL_*` constants, class comment)
- Modify: `prototype/Containerfile` (`ENV`)
- Modify: `prototype/README.md` (intro, run examples, variables table, Limits)

**Interfaces:**
- Consumes: the fixture and `run.sh` from Task 2.
- Produces: env `ATTENDEES_JSON`, default `/attendees/attendees.json`, replacing `ATTENDEES_CSV`. `CHECKINS_CSV` unchanged.

- [ ] **Step 1: Replace `loadHolders(): array`.** Same return shape (email → registration, or `null` for an email whose holder is cancelled). Decode with `JSON_THROW_ON_ERROR`; not a list → `RuntimeException`. Apply the Mapping table. Question ids and yes-values as class constants. `index()` answers 404 when the entry is `null`; `all()` drops the `null` entries. `loadCheckins()` is not touched.
- [ ] **Step 2: Containerfile:** `ATTENDEES_CSV=/attendees/attendees.csv` → `ATTENDEES_JSON=/attendees/attendees.json`.
- [ ] **Step 3: Run the tests**

Run: `prototype/tests/run.sh`
Expected: all 8 tests PASS

- [ ] **Step 4: README.** The file is the output of `tools/eventbrite_attendees.py`. Limits: the id is the rank by Eventbrite creation time, stable while attendees are only added; cancelled attendees answer 404; `company`, consents, role and VAT number come from the file. Remove the CSV-only limits (company always null, total line).
- [ ] **Step 5: Commit**

```bash
git add prototype/app prototype/Containerfile prototype/README.md
git commit  # feat(prototype): read the Eventbrite API JSON
```

### Task 4: Sample data in the API shape

**Files:**
- Modify: `prototype/tools/make_sample.py`
- Create: `prototype/attendees.sample.json` (generated)
- Delete: `prototype/attendees.sample.csv`
- Modify: `prototype/checkins.sample.csv` (generated)

**Interfaces:**
- Consumes: the Mapping table (question ids, answer values, field names).
- Produces: `python3 prototype/tools/make_sample.py [ATTENDEES.json [CHECKINS.csv]]`, deterministic. Each attendee has `id`, `created`, `changed`, `status`, `cancelled`, `refunded`, `ticket_class_name`, `order_id`, `event_id`, `profile` (`first_name`, `last_name`, `name`, `email`, `company` when known), `barcodes` (one, `status: "unused"`), `answers` (the six questions of the Mapping table, unanswered ones without `answer` key), `checked_in: false`. No phones, no city or province.

- [ ] **Step 1: Keep the people, orders, emails and order times; replace the CSV writer with a JSON writer.** `created` is the order time converted from Europe/Rome to UTC. Attendee and order ids keep their current scheme. Remove the code that only fed dropped CSV columns (phones, buyer place, totals line) and its asserts.
- [ ] **Step 2: Give the new fields the shape measured on the real API output (213 attendees, 2026-12-15)** and assert it in the script:
  - 18% of attendees answered nothing (every question without `answer`) and have no `company` key; the others have a company (invented, from the existing company words).
  - Role among answerers: `Tecnico` 40%, `Titolare` 37%, `Commerciale` 23%.
  - VAT number: 90% of answerers an invented 11-digit number, 10% messy text (e.g. `0`, `IT 0123…`, a fiscal-code-like string).
  - Consent questions were added on 2026-11-25: only attendees created from that day answer them. Privacy always `Sì`; photo `Autorizzo` 94%; marketing `Autorizzo` 88%; sponsor `Acconsento` 75%; the rest the negative value. Assert at least 10 attendees have answered consents.
  - 7 cancelled attendees added on top of the current count: 4 with `status "Not Attending"`, `cancelled` and `refunded` true; 3 with `status "Deleted"`, `cancelled` true.
- [ ] **Step 3: `make_checkins` reads the JSON** and joins on `barcodes[0].barcode`; holders by (`created`, numeric `id`); cancelled attendees never checked in. The fixed tester cases in the docstring stay true (asserts kept).
- [ ] **Step 4: Regenerate and check**

Run: `python3 prototype/tools/make_sample.py prototype/attendees.sample.json prototype/checkins.sample.csv && git rm -q prototype/attendees.sample.csv && python3 prototype/tools/make_sample.py | cmp - prototype/attendees.sample.json && grep -c -E '@[a-z0-9.-]*example\.(com|org|net)"' prototype/attendees.sample.json`
Expected: no `cmp` output (deterministic); the count equals the number of attendees with an email.

- [ ] **Step 5: Serve the sample** with `run.sh`'s container but `prototype/attendees.sample.json` and `prototype/checkins.sample.csv` mounted; `GET /all` answers 200, some registrations have a non-null `company` and some a `true` consent.
- [ ] **Step 6: Update the generator docstring** (usage, output shape, measured numbers) and commit

```bash
git add prototype/tools/make_sample.py prototype/attendees.sample.json prototype/checkins.sample.csv
git commit  # feat(prototype): make sample data in API shape
```

### Task 5: Deployment and docs

**Files:**
- Modify: `prototype/deploy/install.sh` (lines 11-12, 27, 44-52)
- Modify: `prototype/deploy/README.md` (file table, sample and "load real data" sections, log hint)
- Modify: `AGENTS.md` (`prototype/` line: "reads a mounted CSV" → reads the JSON of `tools/eventbrite_attendees.py`)

**Interfaces:**
- Consumes: `prototype/attendees.sample.json` from Task 4, `ATTENDEES_JSON` default from Task 3.

- [ ] **Step 1: install.sh:** default `DATA=$SRC/attendees.sample.json`, installs to `$CONF/attendees/attendees.json` when missing; sample check-ins only when that file equals the sample JSON. If `$CONF/attendees/attendees.csv` exists, print that it is no longer read and can be removed (do not delete it).
- [ ] **Step 2: deploy README:** real data is loaded with `python3 tools/eventbrite_attendees.py <EVENT_ID> data/attendees.json` then `scp` to `/etc/neth-checkin-prototype/attendees/attendees.json`; upgrade note for a node that has the old CSV.
- [ ] **Step 3: Check the script**

Run: `bash -n prototype/deploy/install.sh && grep -n -i csv prototype/deploy/install.sh`
Expected: no syntax error; the only `csv` hits are `checkins.csv` and the old-file notice.

- [ ] **Step 4: Commit**

```bash
git add prototype/deploy AGENTS.md
git commit  # feat(prototype): deploy with the API JSON
```
