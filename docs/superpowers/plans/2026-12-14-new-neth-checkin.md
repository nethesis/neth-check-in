# New neth-checkin Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the new neth-checkin: one attendee list synced from Eventbrite, desk check-in with label printing, and a token-protected lookup API for the event app.

**Architecture:** One Go program serves a JSON API and the built Vue page from the same origin, with a SQLite file as database. The Eventbrite sync runs inside the program on a timer. All attendee rules (email holder, conflict, cancel, lock) live in one Go package used by the sync, the desk API and the lookup, so that they cannot disagree.

**Tech Stack:** Go 1.27 (stdlib `net/http` routing, `log/slog`), `modernc.org/sqlite` (no cgo), `golang.org/x/crypto/bcrypt`, `golang.org/x/time/rate`. Vue 3 + Vite + vue-router + Tailwind + `@nethesis/vue-components`, `jspdf`, `qrcode-generator`, Vitest. Podman/Docker image.

**Spec:** `docs/superpowers/specs/2026-12-14-new-neth-checkin-design.md` and `openapi.yaml`. Read both before any task.

## Global Constraints

- The attendee `id` is given by the database, never reused, never changed. Use `INTEGER PRIMARY KEY AUTOINCREMENT`. Ids start at 1001 (plan's choice, so that all badges carry four digits or more).
- The sync never deletes a row and never writes a field listed in `locked_fields`.
- Emails are stored lower-case and trimmed. Every comparison goes through `attendee.NormalizeEmail`.
- One email has at most one holder (`email_conflict = 0`). No sync moves an email to another attendee.
- Nothing answers without a session or a bearer token, except `GET /healthz`, `POST /api/ui/login` and the static files of the page.
- A bearer token works only under `/api/v1`. A session cookie works only under `/api/ui`.
- `openapi.yaml` is the contract of `/api/v1`. Do not change it in this plan.
- Interface text in Italian. Code, comments, logs, commit messages in English.
- Tests use invented people only. Never read the `*.csv` / `*.sql` files in the repository root from code or tests.
- SQL always with placeholders.
- Commits follow Conventional Commits, subject ≤ 50 chars, body wrapped at 72, trailer `Assisted-by: Claude Code:<model>`.
- Run from the repository root: `go test ./...` and `npm --prefix ui test`.

## Review Focus

1. **Eventbrite fails in the middle of a fetch** (network error, 429, 5xx on page 3 of 5): nobody must be marked cancelled and no half state must remain. Test in Task 5.
2. **Email written differently** (`" Mario.Rossi@Example.COM "`, `mario.rossi+x@example.com`) in the lookup, the walk-in form and the edit form: it must match the same attendee. Tests in Tasks 3 and 8.
3. **Two desks act on the same attendee at once** (double check-in, check-in while another desk edits): one check-in, the first time and user are kept, no error page. Test in Task 9.
4. **Eventbrite attendee with missing data** (empty email, empty name, no barcode: one such row exists in the real export): it is imported, flagged as email to fix, and never returned by the lookup. Tests in Tasks 3 and 5.
5. **Long or accented names on the label** (`Maria Antonietta Degli Esposti-Brambilla`, `Niccolò`, `Müller`): the text stays inside 62 mm and the letters are not garbled. Test in Task 13.

---

## File Structure

```
go.mod
cmd/neth-checkin/main.go          start-up, wiring, subcommands
internal/config/config.go         environment → Config
internal/store/store.go           open SQLite, run migrations
internal/store/migrations/*.sql   schema
internal/attendee/model.go        Attendee type, NormalizeEmail, NormalizeName
internal/attendee/repo.go         all SQL on attendees, the email rules
internal/eventbrite/client.go     paginated fetch of attendees
internal/eventbrite/mapping.go    Eventbrite JSON → attendee.Incoming
internal/syncer/syncer.go         one sync run, the timer, sync_runs
internal/auth/users.go            users, passwords, lockout, first admin
internal/auth/sessions.go         session cookie
internal/auth/tokens.go           bearer tokens
internal/httpapi/server.go        routes, middleware, error format, static files
internal/httpapi/lookup.go        /api/v1/registrations (the only vendor-facing file)
internal/httpapi/desk.go          attendees, check-in, walk-in, stats, CSV
internal/httpapi/events.go        server-sent events
internal/httpapi/admin.go         users, tokens, sync, designer export
internal/httpapi/clientip.go      real client address behind the proxy
ui/                               Vue application (see Task 11)
ui/embed.go                       embeds ui/dist into the Go program
Containerfile, compose.yml, Makefile
```

Each Go package has its `_test.go` files beside the code. Tests open a fresh database with `store.OpenMemory(t)`.

---

### Task 1: Skeleton that starts and answers

**Files:**
- Create: `go.mod` (module `github.com/nethesis/neth-check-in`, `go 1.27`), `cmd/neth-checkin/main.go`, `internal/config/config.go`, `internal/config/config_test.go`, `internal/httpapi/server.go`, `internal/httpapi/server_test.go`, `ui/embed.go`, `ui/dist/.gitkeep`, `Makefile`
- Modify: `.gitignore` (replace `dist/` with `ui/dist/*` and `!ui/dist/.gitkeep`)

**Interfaces:**
- Produces:
  - `config.Load(getenv func(string) string) (Config, error)`
  - `type Config struct { Listen, DBPath, EventID, EventbriteToken, EventbriteEventID string; SyncInterval time.Duration; AdminUser, AdminPassword string; LookupAllowedIPs, TrustedProxies []netip.Prefix; QuestionCompany, QuestionPrivacy, QuestionSponsor string; ConsentYes []string }`
  - `httpapi.New(deps Deps) http.Handler` with `type Deps struct { Config config.Config; Log *slog.Logger; ... }` (later tasks add fields)
  - `httpapi.WriteError(w http.ResponseWriter, status int, code, message string)` writing `{"code":..., "message":...}`
  - `ui.Dist fs.FS` (embedded `dist`)

Environment variables and defaults:

| Variable | Default | Meaning |
| --- | --- | --- |
| `NCK_LISTEN` | `:8080` | listen address |
| `NCK_DB_PATH` | `/data/neth-checkin.db` | SQLite file |
| `NCK_EVENT_ID` | required | value the lookup accepts as `event_id` |
| `NCK_EVENTBRITE_TOKEN` | empty = sync off | Eventbrite private token |
| `NCK_EVENTBRITE_EVENT_ID` | required if token set | Eventbrite event |
| `NCK_SYNC_INTERVAL` | `5m` | sync period |
| `NCK_ADMIN_USER` / `NCK_ADMIN_PASSWORD` | `admin` / required on empty database | first admin |
| `NCK_LOOKUP_ALLOWED_IPS` | empty = any | comma list of CIDR for `/api/v1` |
| `NCK_TRUSTED_PROXIES` | empty | comma list of CIDR whose `X-Forwarded-For` is trusted |
| `NCK_EB_QUESTION_COMPANY` | `Azienda` | start of the Eventbrite question text for company |
| `NCK_EB_QUESTION_PRIVACY` | `Privacy Policy` | same, privacy consent |
| `NCK_EB_QUESTION_SPONSOR` | `Vorrei incontrare i seguenti sponsor` | same, sponsor consent |
| `NCK_EB_CONSENT_YES` | `si,sì,yes,true,accetto,autorizzo` | answers that mean yes (case-insensitive prefix) |

- [ ] **Step 1: Write the failing tests**

```go
// internal/config/config_test.go
func TestLoadDefaults(t *testing.T) {
	c, err := config.Load(env(map[string]string{"NCK_EVENT_ID": "med2027"}))
	require(t, err == nil)
	equal(t, c.Listen, ":8080")
	equal(t, c.SyncInterval, 5*time.Minute)
	equal(t, c.QuestionCompany, "Azienda")
}
func TestLoadRequiresEventID(t *testing.T)            { /* Load(env{}) returns an error naming NCK_EVENT_ID */ }
func TestLoadRequiresEventbriteEventWithToken(t *testing.T) { /* token set, event id empty → error */ }
func TestLoadRejectsBadCIDR(t *testing.T)             { /* NCK_LOOKUP_ALLOWED_IPS="nope" → error */ }

// internal/httpapi/server_test.go
func TestHealthz(t *testing.T)          { /* GET /healthz → 200, body "ok" */ }
func TestUnknownAPIPathIsJSON404(t *testing.T) { /* GET /api/nope → 404, {"code":"not_found",...} */ }
func TestPageFallback(t *testing.T)     { /* GET /qualunque → 200 serving dist/index.html when present */ }
```

- [ ] **Step 2: Run** `go test ./...` — expected: FAIL, packages do not exist.
- [ ] **Step 3: Implement** `config.Load`, `httpapi.New` (stdlib mux; any path not under `/api/` or `/healthz` serves `ui.Dist`, falling back to `index.html`), `main.go` (load config, `slog` JSON logger, `http.Server` with read/write timeouts, graceful stop on SIGTERM). `Makefile` targets: `ui` (`npm --prefix ui ci && npm --prefix ui run build`), `build` (`ui` then `go build ./cmd/neth-checkin`), `test`.
- [ ] **Step 4: Run** `go test ./...` — expected: PASS.
- [ ] **Step 5: Commit** `feat: add server skeleton and configuration`

---

### Task 2: Database and schema

**Files:**
- Create: `internal/store/store.go`, `internal/store/store_test.go`, `internal/store/migrations/0001_init.sql`

**Interfaces:**
- Produces: `store.Open(path string) (*sql.DB, error)` (WAL, `foreign_keys=ON`, `busy_timeout=5000`, runs migrations in order, records them in `schema_migrations`); `store.OpenMemory(t testing.TB) *sql.DB`.

`0001_init.sql`:

```sql
CREATE TABLE users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('admin','desk')),
  disabled INTEGER NOT NULL DEFAULT 0,
  failed_logins INTEGER NOT NULL DEFAULT 0,
  locked_until TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE sessions (
  id_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  expires_at TEXT NOT NULL
);
CREATE TABLE api_tokens (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id),
  name TEXT NOT NULL,
  token_hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  last_used_at TEXT,
  revoked_at TEXT
);
CREATE TABLE badge_exports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at TEXT NOT NULL,
  created_by INTEGER NOT NULL REFERENCES users(id),
  attendees INTEGER NOT NULL
);
CREATE TABLE attendees (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT NOT NULL CHECK (source IN ('eventbrite','walkin')),
  eventbrite_attendee_id TEXT UNIQUE,
  eventbrite_order_id TEXT,
  eventbrite_barcode TEXT,
  eventbrite_created_at TEXT,
  ticket_type TEXT,
  first_name TEXT NOT NULL,
  last_name TEXT NOT NULL,
  company TEXT,
  email TEXT NOT NULL,
  email_conflict INTEGER NOT NULL DEFAULT 0,
  privacy_consent INTEGER NOT NULL DEFAULT 0,
  sponsor_consent INTEGER NOT NULL DEFAULT 0,
  badge_export_id INTEGER REFERENCES badge_exports(id),
  checked_in_at TEXT,
  checked_in_by INTEGER REFERENCES users(id),
  cancelled INTEGER NOT NULL DEFAULT 0,
  locked_fields TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  updated_by INTEGER REFERENCES users(id)
);
CREATE UNIQUE INDEX attendees_email_holder ON attendees(email) WHERE email_conflict = 0;
INSERT INTO sqlite_sequence (name, seq) VALUES ('attendees', 1000);
CREATE TABLE sync_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  fetched INTEGER NOT NULL DEFAULT 0,
  inserted INTEGER NOT NULL DEFAULT 0,
  updated INTEGER NOT NULL DEFAULT 0,
  cancelled INTEGER NOT NULL DEFAULT 0,
  error TEXT
);
```

`badge_preprinted` of the design is `badge_export_id IS NOT NULL`. Times are UTC RFC 3339 text.

- [ ] **Step 1: Write the failing tests**

```go
func TestOpenRunsMigrationsOnce(t *testing.T)   { /* Open twice on the same file: no error, one row per migration */ }
func TestFirstAttendeeIDIs1001(t *testing.T)    { /* insert one attendee → id == 1001 */ }
func TestDeletedIDIsNotReused(t *testing.T)     { /* insert, delete by hand, insert → id == 1002 */ }
func TestOnlyOneHolderPerEmail(t *testing.T)    { /* two rows, same email, both email_conflict=0 → second insert fails; with 1 on the second → ok */ }
```

- [ ] **Step 2: Run** `go test ./internal/store/` — FAIL.
- [ ] **Step 3: Implement** `store.Open`, `store.OpenMemory` with `//go:embed migrations/*.sql`.
- [ ] **Step 4: Run** `go test ./internal/store/` — PASS.
- [ ] **Step 5: Commit** `feat(store): add SQLite schema and migrations`

---

### Task 3: Attendee rules

The heart of the application. Every write to `attendees` goes through this package.

**Files:**
- Create: `internal/attendee/model.go`, `internal/attendee/repo.go`, `internal/attendee/model_test.go`, `internal/attendee/repo_test.go`

**Interfaces:**
- Produces:
  - `type Attendee struct { ID int64; Source string; EventbriteAttendeeID, EventbriteOrderID, EventbriteBarcode, TicketType *string; EventbriteCreatedAt *time.Time; FirstName, LastName string; Company *string; Email string; EmailConflict, PrivacyConsent, SponsorConsent, BadgePreprinted, Cancelled bool; CheckedInAt *time.Time; CheckedInBy *int64; LockedFields []string; CreatedAt, UpdatedAt time.Time }` with JSON tags in snake_case.
  - `type Incoming struct { EventbriteAttendeeID, OrderID, Barcode, TicketType string; CreatedAt time.Time; FirstName, LastName, Company, Email string; PrivacyConsent, SponsorConsent, Cancelled bool }`
  - `NormalizeEmail(s string) string` (trim, lower-case)
  - `NormalizeName(s string) string` (trim, collapse spaces; a word all upper-case or all lower-case becomes capitalised, also after `-` and `'`; mixed-case words are left as typed — port of `normalize_name` in `legacy/import/eventbrite_hubspot_merge.py`, check that file for the exact rule)
  - `type Repo struct{ DB *sql.DB; Now func() time.Time; OnChange func() }` — `OnChange` is called after every successful write.
  - `(*Repo) List(ctx) ([]Attendee, error)`; `Get(ctx, id int64) (Attendee, error)`; `ErrNotFound`
  - `(*Repo) UpsertFromEventbrite(ctx, in []Incoming) (inserted, updated, cancelled int, err error)` — one transaction; `in` is the complete list of the event
  - `(*Repo) CreateWalkin(ctx, w Walkin, by int64) (Attendee, error)`; `type Walkin struct{ FirstName, LastName, Company, Email string; PrivacyConsent, SponsorConsent bool }`; `type EmailTakenError struct{ Existing Attendee }`
  - `(*Repo) Edit(ctx, id int64, e Edit, by int64) (Attendee, error)`; `type Edit struct{ FirstName, LastName, Company, Email *string }` (nil = unchanged)
  - `(*Repo) CheckIn(ctx, id, by int64, confirmCancelled bool) (Attendee, error)`; `ErrCancelled`
  - `(*Repo) UndoCheckIn(ctx, id, by int64) (Attendee, error)`
  - `(*Repo) Reinstate(ctx, id, by int64) (Attendee, error)`
  - `(*Repo) LookupByEmail(ctx, email string) (Attendee, error)` — holder only, not cancelled; else `ErrNotFound`
  - `(*Repo) ListLookupable(ctx) ([]Attendee, error)` — every row `LookupByEmail` would return, ordered by id
  - `(*Repo) Stats(ctx) (Stats, error)`; `type Stats struct{ Registered, CheckedIn, Walkins, Cancelled, EmailConflicts int }` (`Registered` excludes cancelled)
  - `(*Repo) ExportForDesigner(ctx, by int64) (exportID int64, rows []Attendee, err error)` — not cancelled, `badge_export_id IS NULL`; marks them in the same transaction

Rules to implement (from the spec sections "Eventbrite sync", "Duplicate emails", "Cancelled attendees"):

- **Holder:** when a row gets email `E`: if `E` is empty, or another row holds `E` (`email_conflict = 0`, cancelled or not), the row gets `email_conflict = 1`; otherwise `0`.
- **Upsert order:** process `in` sorted by `CreatedAt` ascending, then by `EventbriteAttendeeID`, so that on the first import the earliest sign-up becomes the holder.
- **Upsert of a known row:** update every field not in `locked_fields`. If the incoming email differs from the stored one and `email` is not locked, apply the holder rule for the new email. Never promote another row to holder.
- **Cancelled:** `Incoming.Cancelled`, or a stored Eventbrite row missing from `in`, sets `cancelled = 1` unless `cancelled` is locked. A row cancelled before and present and active now goes back to `0`.
- **Edit:** each changed field is added to `locked_fields`. Email change applies the holder rule; if the new email is held by another row, return `EmailTakenError` and change nothing.
- **CreateWalkin:** `source = 'walkin'`, checked in now by `by`. If the email is held by any row, return `EmailTakenError{Existing}`.
- **CheckIn:** if already checked in, return the row unchanged (first time and user kept). If cancelled and `confirmCancelled` is false, return `ErrCancelled`; if true, reinstate (lock `cancelled`) and check in. Use one `UPDATE ... WHERE checked_in_at IS NULL` so that two desks cannot both win.
- **Reinstate:** `cancelled = 0`, lock `cancelled`.

- [ ] **Step 1: Write the failing tests**

```go
// model_test.go
func TestNormalizeEmail(t *testing.T) {
	equal(t, NormalizeEmail("  Mario.Rossi@Example.COM "), "mario.rossi@example.com")
	equal(t, NormalizeEmail("mario.rossi+x@example.com"), "mario.rossi+x@example.com")
}
func TestNormalizeName(t *testing.T) {
	equal(t, NormalizeName("  MARIO   rossi "), "Mario Rossi")
	equal(t, NormalizeName("d'amico"), "D'Amico")
	equal(t, NormalizeName("ANNA-MARIA"), "Anna-Maria")
	equal(t, NormalizeName("McDonald"), "McDonald")
	equal(t, NormalizeName("niccolò"), "Niccolò")
}

// repo_test.go — in(...) builds an Incoming; day(n) is a fixed time + n days
func TestFirstImportEarliestSignupHoldsEmail(t *testing.T) {
	r.UpsertFromEventbrite(ctx, []Incoming{in("b", "x@example.com", day(2)), in("a", "x@example.com", day(1))})
	equal(t, byEB(t, r, "a").EmailConflict, false)
	equal(t, byEB(t, r, "b").EmailConflict, true)
}
func TestIDStableAcrossSyncs(t *testing.T)              { /* upsert twice with changed names → same id, names updated */ }
func TestSyncNeverDeletes(t *testing.T)                 { /* second upsert without "a" → row "a" still there, Cancelled == true */ }
func TestCancelledComesBack(t *testing.T)               { /* cancelled, then present and active → Cancelled == false */ }
func TestLockedFieldSurvivesSync(t *testing.T)          { /* Edit email; upsert with the old email → edited email kept */ }
func TestHolderNotPromotedWhenHolderChangesEmail(t *testing.T) { /* a holds x, b in conflict; a's email becomes y → b still EmailConflict */ }
func TestHolderNotPromotedWhenHolderCancelled(t *testing.T)    { /* same, a cancelled → b still in conflict; LookupByEmail(x) → ErrNotFound */ }
func TestWalkinKeepsEmailAgainstLaterSignup(t *testing.T)      { /* walk-in holds x; upsert a new row with x → new row EmailConflict, walk-in not */ }
func TestTicketTransferKeepsID(t *testing.T)            { /* same eventbrite id, new name and email → same id; conflict if the new email is held */ }
func TestEmptyEmailIsConflictAndNotFound(t *testing.T)  { /* two incoming with "" → both imported, both EmailConflict; LookupByEmail("") → ErrNotFound */ }
func TestEditEmailClearsConflict(t *testing.T)          { /* b in conflict; Edit email to a free one → EmailConflict false, "email" in LockedFields */ }
func TestEditEmailTaken(t *testing.T)                   { /* Edit to a held email → EmailTakenError, row unchanged */ }
func TestWalkinEmailTaken(t *testing.T)                 { /* CreateWalkin with "X@Example.com" when x@example.com is held → EmailTakenError{Existing.ID} */ }
func TestWalkinIsCheckedIn(t *testing.T)                { /* CheckedInAt set, CheckedInBy == by, Source "walkin" */ }
func TestCheckInTwiceKeepsFirst(t *testing.T)           { /* user 1 then user 2 → CheckedInBy == 1, time of the first */ }
func TestCheckInCancelledNeedsConfirm(t *testing.T)     { /* false → ErrCancelled; true → checked in, Cancelled false, "cancelled" locked */ }
func TestReinstateSurvivesSync(t *testing.T)            { /* Reinstate; upsert with Cancelled true → still not cancelled */ }
func TestLookupByEmailIgnoresCase(t *testing.T)         { /* LookupByEmail(" Mario.Rossi@Example.COM ") finds the row */ }
func TestListLookupableMatchesLookupByEmail(t *testing.T) { /* holders, a cancelled row, an email_conflict row → each listed row equals LookupByEmail(its email); the other two are not listed */ }
func TestExportForDesignerOnlyNew(t *testing.T)         { /* first export returns 2 and marks them; add one; second export returns 1 */ }
func TestStats(t *testing.T)                            { /* 3 eventbrite (1 cancelled, 1 checked in, 1 conflict) + 1 walk-in → {Registered:3, CheckedIn:2, Walkins:1, Cancelled:1, EmailConflicts:1} */ }
func TestOnChangeCalledAfterWrite(t *testing.T)         { /* counter grows on CheckIn, Edit, CreateWalkin, UpsertFromEventbrite with changes */ }
```

- [ ] **Step 2: Run** `go test ./internal/attendee/` — FAIL.
- [ ] **Step 3: Implement** `model.go` and `repo.go` following the rules above.
- [ ] **Step 4: Run** `go test ./internal/attendee/` — PASS.
- [ ] **Step 5: Commit** `feat(attendee): add attendee rules`

---

### Task 4: Eventbrite client

**Files:**
- Create: `internal/eventbrite/client.go`, `internal/eventbrite/mapping.go`, `internal/eventbrite/client_test.go`, `internal/eventbrite/mapping_test.go`, `internal/eventbrite/testdata/page1.json`, `page2.json`

**Interfaces:**
- Consumes: `attendee.Incoming`, `attendee.NormalizeEmail`, `attendee.NormalizeName`, `config.Config` question settings.
- Produces:
  - `type Client struct{ BaseURL, Token, EventID string; HTTP *http.Client }` (`BaseURL` default `https://www.eventbriteapi.com/v3`)
  - `(*Client) Attendees(ctx) ([]RawAttendee, error)` — `GET {BaseURL}/events/{EventID}/attendees/` with `Authorization: Bearer`, follows `pagination.has_more_items` with `?continuation=`. Any non-200 or decode error returns an error and no partial list. Timeout 30 s per page.
  - `type Mapper struct{ QuestionCompany, QuestionPrivacy, QuestionSponsor string; ConsentYes []string }`; `(Mapper) Map(r RawAttendee) attendee.Incoming`
  - `Questions(rs []RawAttendee) []QuestionSummary` for the discovery command below.

Mapping: `id`, `order_id`, `created`, `ticket_class_name`, `barcodes[0].barcode`, `profile.first_name|last_name|email`. Company = answer to the question whose text starts with `QuestionCompany`, else `profile.company`. A consent is true when the answer to its question starts (case-insensitive) with one of `ConsentYes`; for the sponsor question any non-empty answer is yes. `Cancelled = cancelled || refunded`. Names go through `NormalizeName`, email through `NormalizeEmail`.

The field names above come from the Eventbrite v3 documentation and are **not verified against this account**. Step 5 checks them.

- [ ] **Step 1: Write the failing tests** with `httptest.Server` and the two fixture pages (invented people).

```go
func TestAttendeesFollowsPagination(t *testing.T)   { /* 2 pages → 3 attendees, second request carries continuation=abc */ }
func TestAttendeesSendsBearer(t *testing.T)         { /* Authorization == "Bearer tok" */ }
func TestAttendeesErrorOnSecondPage(t *testing.T)   { /* page 2 answers 429 → error, nil list */ }
func TestMapBasic(t *testing.T)                     { /* "MARIO"/"rossi"/"Mario.Rossi@Example.com" → "Mario","Rossi","mario.rossi@example.com", ticket, barcode, created */ }
func TestMapCompanyFromQuestion(t *testing.T)       { /* answers [{question:"Azienda", answer:"Example Srl"}] → Company "Example Srl" */ }
func TestMapConsents(t *testing.T)                  { /* privacy answer "Sì, autorizzo" → true; "No" → false; question absent → false */ }
func TestMapRefundedIsCancelled(t *testing.T)       { /* refunded:true → Cancelled */ }
func TestMapMissingBarcodeAndEmail(t *testing.T)    { /* barcodes:[] and email "" → no panic, empty strings */ }
```

- [ ] **Step 2: Run** `go test ./internal/eventbrite/` — FAIL.
- [ ] **Step 3: Implement** client and mapper.
- [ ] **Step 4: Run** `go test ./internal/eventbrite/` — PASS.
- [ ] **Step 5: Add the subcommand** `neth-checkin eventbrite-questions` in `main.go`: fetches the attendees and prints, per distinct question text, the number of answers and the distinct answers only when they are 5 or fewer. It prints no names and no emails. Run it once with the real token (ask the project owner for it; do not store it in the repository). If the JSON field names differ from the mapping, fix mapping and fixtures. Write the three real question texts as the defaults of `NCK_EB_QUESTION_*` and the real yes-answers in `NCK_EB_CONSENT_YES`.
- [ ] **Step 6: Commit** `feat(eventbrite): add attendee fetch and mapping`

---

### Task 5: Sync

**Files:**
- Create: `internal/syncer/syncer.go`, `internal/syncer/syncer_test.go`
- Modify: `cmd/neth-checkin/main.go` (start the loop when the Eventbrite token is set)

**Interfaces:**
- Consumes: `eventbrite.Client.Attendees`, `eventbrite.Mapper.Map`, `attendee.Repo.UpsertFromEventbrite`.
- Produces:
  - `type Syncer struct{ Fetch func(ctx) ([]attendee.Incoming, error); Repo *attendee.Repo; DB *sql.DB; Log *slog.Logger; Now func() time.Time }`
  - `(*Syncer) RunOnce(ctx) (Run, error)` — writes one `sync_runs` row, also on failure. Only one run at a time: a second call while one runs returns `ErrBusy`.
  - `(*Syncer) Loop(ctx, every time.Duration)` — runs at start, then on each tick.
  - `(*Syncer) Recent(ctx, n int) ([]Run, error)`; `type Run struct{ ID int64; StartedAt time.Time; FinishedAt *time.Time; Fetched, Inserted, Updated, Cancelled int; Error *string }`

- [ ] **Step 1: Write the failing tests**

```go
func TestRunOnceRecordsCounts(t *testing.T)        { /* fetch returns 3 → Run{Fetched:3, Inserted:3}, one sync_runs row with finished_at */ }
func TestFetchErrorChangesNothing(t *testing.T) {
	// two attendees already imported; Fetch returns errors.New("429")
	// → RunOnce returns the error, sync_runs row has error "429",
	//   both attendees still not cancelled
}
func TestEmptyListDoesNotCancelEverybody(t *testing.T) {
	// two attendees imported; Fetch returns an empty list and no error
	// → error "empty attendee list", nobody cancelled
}
func TestRunOnceBusy(t *testing.T)                 { /* Fetch blocks on a channel; second RunOnce → ErrBusy */ }
func TestRecentNewestFirst(t *testing.T)           { /* three runs → Recent(2) gives the last two, newest first */ }
```

- [ ] **Step 2: Run** `go test ./internal/syncer/` — FAIL.
- [ ] **Step 3: Implement.** An empty list with attendees already in the database is treated as a failed fetch (plan's choice: safer than cancelling the whole event).
- [ ] **Step 4: Run** `go test ./internal/syncer/` — PASS.
- [ ] **Step 5: Commit** `feat(sync): add periodic Eventbrite sync`

---

### Task 6: Users, login, sessions

**Files:**
- Create: `internal/auth/users.go`, `internal/auth/sessions.go`, `internal/auth/users_test.go`, `internal/auth/sessions_test.go`, `internal/httpapi/auth.go`, `internal/httpapi/auth_test.go`
- Modify: `internal/httpapi/server.go`, `cmd/neth-checkin/main.go`

**Interfaces:**
- Produces:
  - `type User struct{ ID int64; Username, Role string; Disabled bool }`
  - `type Users struct{ DB *sql.DB; Now func() time.Time }`
  - `(*Users) Create(ctx, username, password, role string) (User, error)`; `ErrWeakPassword` (shorter than 12), `ErrUsernameTaken`
  - `(*Users) Authenticate(ctx, username, password string) (User, error)`; `ErrBadCredentials`, `ErrLocked`
  - `(*Users) List(ctx) ([]User, error)`; `(*Users) Update(ctx, id int64, role *string, disabled *bool, password *string) (User, error)`; `ErrLastAdmin`
  - `(*Users) EnsureFirstAdmin(ctx, username, password string) error` — only when `users` is empty
  - `type Sessions struct{ DB *sql.DB; Now func() time.Time }`; `(*Sessions) Start(ctx, userID int64) (cookieValue string, err error)`; `(*Sessions) User(ctx, cookieValue string) (User, error)`; `(*Sessions) End(ctx, cookieValue string) error`
  - HTTP: `POST /api/ui/login` `{username,password}` → 200 `{id,username,role}` + cookie; `POST /api/ui/logout` → 204; `GET /api/ui/me` → 200 user
  - Middleware `requireSession(next) http.Handler` and `requireAdmin(next)`; `userFrom(ctx) auth.User`

Fixed values: bcrypt cost 12. Lockout: 5 wrong passwords in a row → locked for 15 minutes; a correct login resets the count. Unknown username and wrong password give the same answer and take the same time (hash a dummy password). Session: 32 random bytes, base64url, stored as SHA-256; lifetime 12 hours; cookie `nck_session`, `HttpOnly`, `Secure`, `SameSite=Strict`, `Path=/`. Disabling a user, or changing their password, deletes their sessions. Every non-GET request under `/api/ui` must carry the header `X-Requested-With: neth-checkin`, otherwise 403 (protection against forged cross-site requests).

- [ ] **Step 1: Write the failing tests**

```go
func TestCreateRejectsShortPassword(t *testing.T)  { /* 11 chars → ErrWeakPassword */ }
func TestAuthenticateOK(t *testing.T)              {}
func TestAuthenticateUnknownUserSameError(t *testing.T) { /* ErrBadCredentials for both unknown user and wrong password */ }
func TestLockAfterFiveFailures(t *testing.T)       { /* 5 wrong → 6th with the right password gives ErrLocked; after Now += 15m → ok */ }
func TestDisabledUserCannotLogin(t *testing.T)     {}
func TestCannotDisableOrDemoteLastAdmin(t *testing.T) { /* ErrLastAdmin */ }
func TestEnsureFirstAdminOnlyOnEmptyTable(t *testing.T) {}
func TestSessionRoundTripAndExpiry(t *testing.T)   { /* Start → User ok; Now += 12h1m → error */ }
func TestDisableEndsSessions(t *testing.T)         {}
// httpapi/auth_test.go
func TestLoginSetsCookieFlags(t *testing.T)        { /* HttpOnly, Secure, SameSite=Strict */ }
func TestMeWithoutSessionIs401(t *testing.T)       { /* {"code":"unauthorized"} */ }
func TestPostWithoutHeaderIs403(t *testing.T)      { /* logged in, POST /api/ui/logout without X-Requested-With → 403 */ }
func TestDeskCannotReachAdminRoute(t *testing.T)   { /* requireAdmin → 403 for role desk */ }
func TestBearerTokenRejectedOnUI(t *testing.T)     { /* GET /api/ui/me with Authorization: Bearer x and no cookie → 401 */ }
```

- [ ] **Step 2: Run** `go test ./internal/auth/ ./internal/httpapi/` — FAIL.
- [ ] **Step 3: Implement.** `main.go` calls `EnsureFirstAdmin` and stops with a clear message if the table is empty and `NCK_ADMIN_PASSWORD` is empty or weak.
- [ ] **Step 4: Run** the same command — PASS.
- [ ] **Step 5: Commit** `feat(auth): add users, login and sessions`

---

### Task 7: Bearer tokens

**Files:**
- Create: `internal/auth/tokens.go`, `internal/auth/tokens_test.go`
- Modify: `internal/httpapi/admin.go` (create), `internal/httpapi/admin_test.go` (create), `internal/httpapi/server.go`

**Interfaces:**
- Consumes: `auth.User`, `requireSession`, `userFrom`.
- Produces:
  - `type Token struct{ ID, UserID int64; Username, Name string; CreatedAt time.Time; LastUsedAt, RevokedAt *time.Time }`
  - `type Tokens struct{ DB *sql.DB; Now func() time.Time }`
  - `(*Tokens) Create(ctx, userID int64, name string) (plain string, t Token, err error)` — `plain` is `nck_` + 43 chars base64url of 32 random bytes; only its SHA-256 is stored
  - `(*Tokens) Verify(ctx, plain string) (Token, error)` — fails when unknown, revoked, or the user is disabled; updates `last_used_at`
  - `(*Tokens) List(ctx, userID *int64) ([]Token, error)` (nil = all)
  - `(*Tokens) Revoke(ctx, id int64, by auth.User) error` — own token, or any token for an admin; else `ErrForbidden`
  - HTTP: `GET /api/ui/tokens` (own; `?all=1` for admin), `POST /api/ui/tokens` `{name}` → 201 `{token:"nck_...", ...}`, `DELETE /api/ui/tokens/{id}` → 204

- [ ] **Step 1: Write the failing tests**

```go
func TestCreateReturnsPlainOnceAndStoresHash(t *testing.T) { /* plain has prefix "nck_"; no column in api_tokens equals plain */ }
func TestUserCanHaveSeveralTokens(t *testing.T)   { /* two Create → both Verify */ }
func TestVerifyRevoked(t *testing.T)              {}
func TestVerifyDisabledUser(t *testing.T)         {}
func TestRevokeOthersTokenNeedsAdmin(t *testing.T) { /* desk user → ErrForbidden; admin → ok */ }
func TestListNeverContainsHashOrPlain(t *testing.T) { /* JSON of GET /api/ui/tokens has no "token" and no "token_hash" key */ }
func TestDeskCannotListAllTokens(t *testing.T)    { /* ?all=1 as desk → 403 */ }
```

- [ ] **Step 2: Run** `go test ./internal/auth/ ./internal/httpapi/` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `feat(auth): add bearer tokens owned by users`

---

### Task 8: Lookup API

**Files:**
- Create: `internal/httpapi/lookup.go`, `internal/httpapi/lookup_test.go`, `internal/httpapi/clientip.go`, `internal/httpapi/clientip_test.go`
- Modify: `internal/httpapi/server.go`

**Interfaces:**
- Consumes: `auth.Tokens.Verify`, `attendee.Repo.LookupByEmail`, `config.Config{EventID, LookupAllowedIPs, TrustedProxies}`, `WriteError`.
- Produces: `GET /api/v1/registrations` and `GET /api/v1/registrations/all` (with `attendee.Repo.ListLookupable`) exactly as in `openapi.yaml`; `clientIP(r *http.Request, trusted []netip.Prefix) netip.Addr` (if the peer is in `trusted`, the right-most address of `X-Forwarded-For` that is not in `trusted`; else the peer).

Order of checks: source address (403) → token (401 with `WWW-Authenticate: Bearer`) → rate limit (429 with `Retry-After`) → parameters (400) → event id and lookup (404). Rate limit: 60 calls per minute per token, burst 20. Log one line per call: token id, token name, status; never the token, never the email.

- [ ] **Step 1: Write the failing tests**

```go
func TestLookupFound(t *testing.T) {
	// attendee Mario Rossi, mario.rossi@example.com, Example Srl, ticket "Partner"
	// GET ?email=Mario.Rossi%40Example.COM&event_id=med2027 with a valid token → 200
	// body == {"id":1001,"first_name":"Mario","last_name":"Rossi","email":"mario.rossi@example.com",
	//          "company":"Example Srl","ticket_type":"Partner","source":"eventbrite",
	//          "privacy_consent":true,"sponsor_consent":false,
	//          "checked_in":false,"checked_in_at":null}   (exactly these eleven keys)
}
func TestLookupWalkinHasNullTicketType(t *testing.T) {}
func TestLookupCheckedInHasTime(t *testing.T)      { /* after a check-in: checked_in true, checked_in_at in RFC 3339 UTC */ }
func TestLookupAfterUndoIsNotCheckedIn(t *testing.T) { /* check-in then undo → checked_in false, checked_in_at null */ }
func TestListReturnsOnlyHolders(t *testing.T)      { /* /all excludes cancelled and email_conflict rows, ordered by id */ }
func TestListWrongEventIs404(t *testing.T)         { /* /all?event_id=x → 404 not_found */ }
func TestLookupPlusSign(t *testing.T)              { /* email=mario.rossi%2Bx%40example.com finds mario.rossi+x@example.com */ }
func TestLookupNotFoundCases(t *testing.T)         { /* unknown email, cancelled, email_conflict, wrong event_id → all 404 {"code":"not_found"} with the same body */ }
func TestLookupBadRequest(t *testing.T)            { /* missing email, missing event_id, email "abc" → 400 bad_request */ }
func TestLookupNoToken(t *testing.T)               { /* 401 unauthorized, header WWW-Authenticate: Bearer */ }
func TestLookupRevokedToken(t *testing.T)          { /* 401 */ }
func TestLookupSessionCookieNotAccepted(t *testing.T) { /* valid session cookie, no token → 401 */ }
func TestLookupIPNotAllowed(t *testing.T)          { /* allow 203.0.113.0/24, call from 198.51.100.7 → 403 forbidden */ }
func TestLookupRateLimit(t *testing.T)             { /* 21 calls at once → the last is 429 rate_limited with Retry-After >= 1 */ }
func TestClientIPBehindTrustedProxy(t *testing.T)  { /* peer 10.0.0.2 trusted, XFF "198.51.100.7, 10.0.0.1" → 198.51.100.7 */ }
func TestClientIPIgnoresXFFFromUntrustedPeer(t *testing.T) {}
func TestResponsesMatchOpenAPI(t *testing.T)       { /* load openapi.yaml; every status code and error code the handler can produce is declared there; the 200 keys equal the Registration required list */ }
```

- [ ] **Step 2: Run** `go test ./internal/httpapi/` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `feat(api): add registration lookup for the event app`

---

### Task 9: Desk API and live refresh

**Files:**
- Create: `internal/httpapi/desk.go`, `internal/httpapi/desk_test.go`, `internal/httpapi/events.go`, `internal/httpapi/events_test.go`
- Modify: `internal/httpapi/server.go`, `cmd/neth-checkin/main.go` (wire `Repo.OnChange` to the hub)

**Interfaces:**
- Consumes: everything `attendee.Repo` produces; `requireSession`.
- Produces (all under `requireSession`, JSON, attendee objects as `attendee.Attendee`):
  - `GET /api/ui/attendees` → `{"attendees":[...]}` (all rows; the page filters)
  - `GET /api/ui/attendees/{id}` → attendee, 404
  - `POST /api/ui/attendees` (walk-in body: `first_name,last_name,company,email,privacy_consent,sponsor_consent`) → 201 attendee; 409 `{"code":"email_taken","message":...,"existing":{attendee}}`; 400 when first name, last name or email is empty or the email is not valid
  - `PATCH /api/ui/attendees/{id}` (`first_name,last_name,company,email`, all optional) → 200; 409 `email_taken` as above
  - `POST /api/ui/attendees/{id}/checkin` (`{"confirm_cancelled":bool}`) → 200 attendee; 409 `{"code":"cancelled"}` when cancelled and not confirmed
  - `DELETE /api/ui/attendees/{id}/checkin` → 200 attendee
  - `POST /api/ui/attendees/{id}/reinstate` → 200 attendee
  - `GET /api/ui/stats` → `attendee.Stats` in snake_case
  - `GET /api/ui/attendees.csv` → `text/csv`, UTF-8 with BOM, header `id,source,first_name,last_name,company,email,email_conflict,ticket_type,privacy_consent,sponsor_consent,badge_preprinted,checked_in_at,cancelled`
  - `GET /api/ui/events` → server-sent events; sends `event: attendees` with empty data after every change, and a comment line every 25 s to keep the connection open
  - `type Hub struct{...}`; `(*Hub) Notify()`; `(*Hub) Subscribe() (ch <-chan struct{}, cancel func())` — a slow client never blocks `Notify` (buffer of 1, drop when full)

CSV safety: a cell starting with `=`, `+`, `-`, `@` is written with a leading `'`, so that a spreadsheet does not run it as a formula.

- [ ] **Step 1: Write the failing tests**

```go
func TestListNeedsSession(t *testing.T)            { /* 401 */ }
func TestWalkinCreatedAndCheckedIn(t *testing.T)   { /* 201; checked_in_at set; checked_in_by == session user */ }
func TestWalkinEmailTakenShowsExisting(t *testing.T) { /* 409, existing.id == holder id; also when the holder is cancelled */ }
func TestWalkinValidation(t *testing.T)            { /* empty first_name → 400; email "abc" → 400 */ }
func TestEditLocksAndAnswers(t *testing.T)         { /* PATCH email → 200, locked_fields contains "email" */ }
func TestCheckinAndUndo(t *testing.T)              {}
func TestCheckinCancelledAsksConfirm(t *testing.T) { /* 409 cancelled; with confirm_cancelled:true → 200 */ }
func TestTwoDesksCheckInTogether(t *testing.T) {
	// 20 goroutines, two different users, POST checkin on the same id at once
	// → every answer is 200 and carries the same checked_in_at and checked_in_by
}
func TestEditDuringCheckinKeepsBoth(t *testing.T)  { /* PATCH company and POST checkin in parallel → final row has both */ }
func TestStats(t *testing.T)                       {}
func TestCSVHeaderAndFormulaGuard(t *testing.T)    { /* company "=cmd()" is written as "'=cmd()" */ }
func TestEventsSentOnChange(t *testing.T)          { /* open /api/ui/events, do a check-in → "event: attendees" arrives within 1 s */ }
func TestHubSlowClientDoesNotBlock(t *testing.T)   { /* subscribe, never read, Notify 100 times → returns at once */ }
```

- [ ] **Step 2: Run** `go test -race ./internal/httpapi/` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `go test -race ./internal/httpapi/` — PASS.
- [ ] **Step 5: Commit** `feat(desk): add desk API and live refresh`

---

### Task 10: Admin API

**Files:**
- Modify: `internal/httpapi/admin.go`, `internal/httpapi/admin_test.go`, `internal/httpapi/server.go`

**Interfaces:**
- Consumes: `auth.Users`, `syncer.Syncer`, `attendee.Repo.ExportForDesigner`, `requireAdmin`.
- Produces (all under `requireAdmin`):
  - `GET /api/ui/users` → `{"users":[...]}`; `POST /api/ui/users` `{username,password,role}` → 201; `PATCH /api/ui/users/{id}` `{role?,disabled?,password?}` → 200; errors 400 `weak_password`, 409 `username_taken`, 409 `last_admin`
  - `GET /api/ui/sync` → `{"enabled":bool,"interval_seconds":int,"runs":[last 20]}`; `POST /api/ui/sync` → 202, or 409 `busy`, or 409 `disabled` when no Eventbrite token
  - `POST /api/ui/badge-exports` → `text/csv` (`id,first_name,last_name,company`, BOM, formula guard) with header `Content-Disposition: attachment; filename="badge-export-<n>.csv"`; 409 `nothing_to_export` when no attendee is waiting (and no export row is created)
  - `GET /api/ui/badge-exports` → `{"exports":[{id,created_at,created_by,attendees}]}`

- [ ] **Step 1: Write the failing tests**

```go
func TestUsersRoutesNeedAdmin(t *testing.T)        { /* desk → 403 on each route above */ }
func TestCreateUserErrors(t *testing.T)            { /* short password → 400 weak_password; same username → 409 */ }
func TestCannotDisableLastAdmin(t *testing.T)      { /* 409 last_admin */ }
func TestUsersListHasNoPasswordHash(t *testing.T)  {}
func TestSyncStatusAndTrigger(t *testing.T)        { /* POST → 202 and a new run appears in GET */ }
func TestSyncDisabledWithoutToken(t *testing.T)    { /* 409 disabled */ }
func TestBadgeExportTwice(t *testing.T)            { /* first CSV has 2 rows; second call → 409 nothing_to_export; after a new attendee → 1 row */ }
func TestBadgeExportSkipsCancelled(t *testing.T)   {}
```

- [ ] **Step 2: Run** `go test ./internal/httpapi/` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** `feat(admin): add users, sync and designer export`

---

### Task 11: Page skeleton and login

Before this task read the skill `frontend-skills:nebula-frontend`: it sets components, colours, icons and the wording of the interface.

**Files:**
- Create: `ui/package.json`, `ui/vite.config.js`, `ui/index.html`, `ui/tailwind` setup as the skill says, `ui/src/main.js`, `ui/src/App.vue`, `ui/src/router.js`, `ui/src/lib/api.js`, `ui/src/lib/api.test.js`, `ui/src/lib/session.js`, `ui/src/views/LoginView.vue`, `ui/src/components/AppShell.vue`, `ui/src/i18n/it.json`

**Interfaces:**
- Consumes: `/api/ui/login`, `/api/ui/logout`, `/api/ui/me`.
- Produces:
  - `api.get(path)`, `api.post(path, body)`, `api.patch(path, body)`, `api.del(path)` — send `credentials: 'same-origin'` and `X-Requested-With: neth-checkin`; throw `ApiError { status, code, message, body }` on a non-2xx answer; on 401 clear the session and go to `/login`
  - `useSession()` → `{ user, isAdmin, login(username, password), logout(), load() }`
  - Routes: `/login`, `/` (desk), `/numeri`, `/account`, `/admin/utenti`, `/admin/sync`, `/admin/badge`. A guard sends anonymous users to `/login` and non-admins away from `/admin/*`.
  - `AppShell.vue`: top bar with the links allowed to the role, the user name and the logout.
  - Vite dev server proxies `/api` to `http://localhost:8080`. Build output: `ui/dist`.

All interface text goes through `it.json` (vue-i18n), also for one language.

- [ ] **Step 1: Write the failing tests** (Vitest, `fetch` mocked)

```js
test('post sends the anti-forgery header', ...)        // X-Requested-With: neth-checkin
test('error answer becomes ApiError with code', ...)   // 409 {"code":"email_taken"} → e.status 409, e.code 'email_taken', e.body.existing kept
test('401 clears the session', ...)
test('guard sends anonymous user to /login', ...)
test('guard keeps desk user out of /admin/utenti', ...)
```

- [ ] **Step 2: Run** `npm --prefix ui test` — FAIL.
- [ ] **Step 3: Implement** the skeleton and the login page (wrong password and locked account show two different messages).
- [ ] **Step 4: Run** `npm --prefix ui test` — PASS. Run `make build` and `go test ./...` — PASS.
- [ ] **Step 5: Check by hand:** start the server with a temporary database and `NCK_ADMIN_PASSWORD`, open the page, log in, log out.
- [ ] **Step 6: Commit** `feat(ui): add page skeleton and login`

---

### Task 12: Desk page

**Files:**
- Create: `ui/src/views/DeskView.vue`, `ui/src/components/AttendeeTable.vue`, `ui/src/components/AttendeeDialog.vue`, `ui/src/components/WalkinDialog.vue`, `ui/src/lib/attendees.js`, `ui/src/lib/attendees.test.js`, `ui/src/lib/search.js`, `ui/src/lib/search.test.js`

**Interfaces:**
- Consumes: the desk API of Task 9; `printBadge` of Task 13 (until Task 13 lands, call a stub `printBadge` exported from `ui/src/lib/badge.js` that does nothing).
- Produces:
  - `useAttendees()` → `{ list, loading, error, reload(), checkIn(id, confirmCancelled), undoCheckIn(id), edit(id, fields), reinstate(id), createWalkin(fields) }`; opens `EventSource('/api/ui/events')` and calls `reload()` on each `attendees` event, at most once every 500 ms; reconnects by itself and reloads after a reconnection
  - `filterAttendees(list, query)` → rows where every word of the query is found, without regard to case and accents, in first name, last name, company or email
  - `matchScannedId(list, query)` → the attendee whose `id` equals the query when the query is only digits, else `null`

Behaviour:
- One search box, focused when the page opens and again after every dialog closes, so that a USB scanner can type into it. Enter with a query that is only digits opens that attendee (`matchScannedId`); if none, a message says the code is unknown.
- Each row shows name, company, email and marks: checked in, badge already printed, email to fix (warning colour), cancelled.
- Row action "Check-in": calls `checkIn`; if `badge_preprinted` is false, then `printBadge`. For a cancelled attendee, first ask for confirmation.
- The attendee dialog: edit the four fields, print again, undo the check-in, bring back a cancelled attendee. An attendee with "email to fix" shows the email field first with an explanation.
- The walk-in dialog: the four fields and the two consents. On `email_taken` show the existing attendee with a button that opens it.
- A row changed by another desk updates without losing the text typed in the search box.

- [ ] **Step 1: Write the failing tests**

```js
test('filter ignores case and accents', ...)        // "nicolo ROSSI" finds { first_name: 'Nicolò', last_name: 'Rossi' }
test('filter matches company and email', ...)
test('scanned id matches exactly', ...)             // "1042" → id 1042, not 10421
test('scanned id ignores non digits', ...)          // "10a2" → null
test('events trigger one reload when many arrive', ...)   // 10 events in 100 ms → reload called once
test('checkIn prints only when badge not preprinted', ...)
test('walk-in email_taken exposes the existing attendee', ...)
```

- [ ] **Step 2: Run** `npm --prefix ui test` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm --prefix ui test` — PASS.
- [ ] **Step 5: Check by hand** with two browser windows and invented attendees: a check-in in one window appears in the other within a second.
- [ ] **Step 6: Commit** `feat(ui): add desk page`

---

### Task 13: Label

**Files:**
- Create: `ui/src/lib/badge.js` (replaces the stub), `ui/src/lib/badge.test.js`, `ui/src/lib/fonts/changa.js`, `ui/src/lib/fonts/cuprum.js`
- Delete at the end: `legacy/badge/` (and its lines in `legacy/README.md`)

**Interfaces:**
- Consumes: `jspdf`, `qrcode-generator` (same library as `legacy/badge/lib/qrcode.min.js`); `legacy/badge/main.js` function `printBadge` as the model for sizes and positions.
- Produces:
  - `buildBadge({ id, first_name, last_name, company }) → jsPDF`
  - `printBadge(attendee)` → `buildBadge`, `autoPrint()`, opens the blob URL in a new window
  - `fitText(pdf, text, maxWidthMm) → string` — returns the text, cut and ended with `..` when wider than `maxWidthMm` in the current font

Fixed values, copied from the old code: page 62×50 mm, landscape, two identical pages. QR code: `qrcode(0, 'H')`, data = `String(id)`, at x 2, y 0, size 24 mm. First name at (3, 29) and last name at (3, 36), Changa 21 pt. Company at (3, 42), Cuprum 12 pt. Maximum text width 56 mm. No type marks, no room. The fonts become ES modules: `export default '<base64>'`, taken from `legacy/badge/fonts/Changa.js` and `Cuprum.js` (`Roboto-Regular.js` is not used: do not copy it).

- [ ] **Step 1: Write the failing tests**

```js
test('badge has two pages of 62x50 mm', ...)                 // getNumberOfPages() === 2; page width 62, height 50
test('QR code encodes the id', ...)                          // spy on qrcode addData → called with '1042'
test('walk-in gets a QR code too', ...)
test('long company is cut inside 56 mm', ...)                // 'Società Cooperativa Sociale Onlus Servizi Informatici Integrati' → ends with '..', getTextWidth <= 56
test('long name is cut inside 56 mm', ...)                   // last_name 'Degli Esposti-Brambilla Della Rovere'
test('accented letters are in the fonts', ...)               // 'Niccolò Müller' → fitText returns it unchanged; pdf.getTextWidth > 0 for 'ò' and 'ü'
test('empty company prints no text and does not throw', ...)
```

- [ ] **Step 2: Run** `npm --prefix ui test` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm --prefix ui test` — PASS.
- [ ] **Step 5: Check by hand:** print one label for `Mario Rossi / Example Srl` and one for the long names above; compare with a label from the old application if one is at hand. If a glyph is missing in Changa or Cuprum, stop and report it: the fonts must then be rebuilt from the full font files.
- [ ] **Step 6: Commit** `feat(ui): add label printing`

---

### Task 14: Numbers, account and admin pages

**Files:**
- Create: `ui/src/views/NumbersView.vue`, `ui/src/views/AccountView.vue`, `ui/src/views/admin/UsersView.vue`, `ui/src/views/admin/SyncView.vue`, `ui/src/views/admin/BadgeExportView.vue`, `ui/src/lib/download.js`, tests beside each `lib` file

**Interfaces:**
- Consumes: `/api/ui/stats`, `/api/ui/attendees.csv`, `/api/ui/tokens`, `/api/ui/users`, `/api/ui/sync`, `/api/ui/badge-exports`.
- Produces: `downloadFromApi(method, path)` — fetches with the session and saves the file under the name given by `Content-Disposition`.

Behaviour:
- **Numeri:** the five counters of `Stats`, refreshed on the `attendees` event; a button downloads the CSV of all attendees.
- **Account:** list of the user's own tokens (name, created, last used, revoked). Creating one shows the value once, with a copy button and a warning that it will not be shown again. Revoke asks for confirmation. Admins get a switch to see the tokens of all users.
- **Utenti (admin):** list, create, change role, disable, set a new password.
- **Sync (admin):** whether the sync is on, the period, the last 20 runs with counts and error, a button "Sincronizza ora".
- **Badge (admin):** number of attendees waiting for a badge, a button that downloads the designer CSV after a confirmation that explains they will be marked as printed, and the list of past exports.

- [ ] **Step 1: Write the failing tests** for `downloadFromApi` (file name from the header; `nothing_to_export` becomes an `ApiError`) and for the token view logic (the plain token is kept only in the component state and cleared when the dialog closes).
- [ ] **Step 2: Run** `npm --prefix ui test` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm --prefix ui test` — PASS.
- [ ] **Step 5: Check by hand** each page as admin and as desk user.
- [ ] **Step 6: Commit** `feat(ui): add numbers, account and admin pages`

---

### Task 15: Image, deployment files and documents

**Files:**
- Create: `Containerfile`, `compose.yml`, `Caddyfile`, `.env.example`, `.github/workflows/test.yml`
- Modify: `README.md`, `AGENTS.md`, `legacy/README.md` (or delete `legacy/` if empty)

**Interfaces:**
- Consumes: `make build`, all environment variables of Task 1.
- Produces: image `ghcr.io/nethesis/neth-check-in`; `compose.yml` with two services: `app` (volume `data:/data`, no published port) and `caddy` (ports 80/443, automatic certificate for `${NCK_HOSTNAME}`, proxy to `app:8080`, compression off for `/api/ui/events`). `app` sets `NCK_TRUSTED_PROXIES` to the compose network.

`Containerfile`: stage 1 `node:22` builds `ui/dist`; stage 2 `golang:1.27` builds a static binary (`CGO_ENABLED=0`); final stage a minimal base image, user not root, `VOLUME /data`, `EXPOSE 8080`, `HEALTHCHECK` on `/healthz`.

`README.md` gets: how to run for development (`make build`, variables, `npm --prefix ui run dev`), how to deploy with compose, how to back up (`sqlite3 /data/neth-checkin.db ".backup ..."` — not a plain copy of the file while the server runs), how to create the token for the event app, and the checklist "before sending the list to the designer" (sync green, emails to fix reviewed, backup taken). `AGENTS.md` gets the real build, run and test commands and loses the line "no application code yet".

- [ ] **Step 1: Build the image** `podman build -t neth-checkin -f Containerfile .` — expected: success.
- [ ] **Step 2: Run it** with `NCK_EVENT_ID=med2027`, a strong `NCK_ADMIN_PASSWORD`, no Eventbrite token and a temporary volume. `curl -fsS localhost:8080/healthz` → `ok`. Log in from the browser, add a walk-in, print its label, create a token, call the lookup with `curl` and get the walk-in back.
- [ ] **Step 3: Restart the container** on the same volume: the walk-in is still there with the same id.
- [ ] **Step 4: Workflow** `test.yml`: on push and pull request run `go vet ./...`, `go test -race ./...`, `npm --prefix ui ci`, `npm --prefix ui test`, and the image build.
- [ ] **Step 5: Update the documents.**
- [ ] **Step 6: Commit** `build: add image, compose files and documents`

---

## Not in this plan

- Putting the application on a real server and DNS name: it needs decisions on hosting that the spec leaves open.
- Agreement with the vendor on `openapi.yaml`. If the contract changes, Task 8 changes with it.
- Wording of the consents on the walk-in form: placeholder text until the final wording arrives.
- An id that is hard to guess (kept as an idea in the spec).
