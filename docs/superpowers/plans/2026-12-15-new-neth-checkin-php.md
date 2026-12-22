# New neth-checkin (PHP) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the new neth-checkin: one attendee list synced from Eventbrite, desk check-in with label printing, and a token-protected lookup API for the event app, running on shared PHP hosting.

**Architecture:** One CodeIgniter 4 application serves a JSON API and the built Vue page from the same origin. The database is MariaDB/MySQL when the hosting includes it, otherwise SQLite: both are supported and tested. The Eventbrite sync is a `spark` command run by cron. All attendee rules (email holder, conflict, cancel, lock) live in one library used by the sync, the desk API and the lookup, so that they cannot disagree. No process runs between requests.

**Tech Stack:** PHP 8.3+, CodeIgniter 4.6 (appstarter at the repository root), CodeIgniter Shield (users, sessions, access tokens, groups), PHPUnit through CodeIgniter's test tools, drivers `MySQLi` (MariaDB 10.6+ / MySQL 8) and `SQLite3`. Vue 3 + Vite + vue-router + vue-i18n + Tailwind + `@nethesis/vue-components`, `jspdf`, `qrcode-generator`, Vitest.

**Spec:** `docs/superpowers/specs/2026-12-14-new-neth-checkin-design.md` and `openapi.yaml`. Read both before any task. The prototype in `prototype/` already implements the lookup mapping on the Eventbrite JSON; copy from it, do not import it.

## Global Constraints

- `TODO.md` mirrors the tasks of this plan. The commit that finishes a task ticks its line there; a change to the tasks changes it too.
- The attendee `id` is given by the database, never reused, never changed. Ids start at 1001 (plan's choice: all badges carry four digits or more). MySQL: `AUTO_INCREMENT=1001`; SQLite: `INTEGER PRIMARY KEY AUTOINCREMENT` and a `sqlite_sequence` row at 1000.
- Every query runs on both drivers. Portable SQL only; where the two differ (the attendees table DDL), the migration branches on `$this->db->DBDriver`. Times are stored as UTC `Y-m-d H:i:s` text/DATETIME and returned as RFC 3339 with `Z`.
- The sync never deletes a row and never writes a field listed in `locked_fields`.
- Emails are stored lower-case and trimmed. Every comparison goes through `Normalize::email()`.
- One email has at most one holder (`email_conflict = 0`), enforced by a unique index on a generated column. No sync moves an email to another attendee.
- Nothing answers without a session or a bearer token, except `GET /healthz`, `POST /api/ui/login` and the static files of the page.
- A bearer token works only under `/api/v1` and cannot change data. A session works only under `/api/ui`.
- `openapi.yaml` is the contract of `/api/v1` (18 fields per registration). Do not change it in this plan.
- Eventbrite answers are matched by question id, with the exact "yes" answer of each consent, both from configuration. `company` is `profile.company`.
- Not kept: allergies, sponsors to meet, sessions, city, province, phone numbers.
- Interface text in Italian. Code, comments, logs, commit messages in English.
- Tests use invented people only. Never read the `*.csv`, `*.sql`, `*.json` files in the repository root from code or tests.
- Query builder or bound parameters always; never SQL built from input.
- Commits follow Conventional Commits, subject ≤ 50 chars, body wrapped at 72, trailer `Assisted-by: Claude Code:<model>`.
- Run from the repository root: `composer test` (SQLite), `tests/mariadb.sh` (same suite on MariaDB in podman), `npm --prefix ui test`.

## Review Focus

1. **Eventbrite fails in the middle of a fetch** (network error, 429, 5xx on page 3 of 5): nobody is marked cancelled and no half state remains. Test in Task 5.
2. **Email written differently** (`" Mario.Rossi@Example.COM "`, `mario.rossi+x@example.com`) in the lookup, the walk-in form and the edit form: the same attendee matches. Tests in Tasks 3 and 8.
3. **Two desks act on the same attendee at once** (double check-in, check-in while another desk edits): one check-in, the first time and user are kept, no error page. Test in Task 9, on both drivers.
4. **Eventbrite attendee with missing data** (empty email, empty name, no barcode): imported, flagged as email to fix, never returned by the lookup. Tests in Tasks 3 and 4.
5. **Cron starts a sync while another still runs** (slow Eventbrite, or an admin pressing "Sincronizza ora"): the second exits at once without touching data. Test in Task 5.

---

## File Structure

```
composer.json, spark, phpunit.xml.dist, env (template of .env)
app/Config/Checkin.php                 configuration of this application (from .env)
app/Database/Migrations/*.php          schema (Shield's migrations run too)
app/Libraries/Attendees/Normalize.php  email and name rules
app/Libraries/Attendees/Attendee.php   value object, toLookup(), toDesk()
app/Libraries/Attendees/AttendeeRepo.php  all SQL on attendees, the email rules
app/Libraries/Eventbrite/Client.php    paginated fetch
app/Libraries/Eventbrite/Mapper.php    Eventbrite JSON → Incoming
app/Libraries/Sync/Syncer.php          one sync run, lock, sync_runs
app/Commands/Sync.php                  php spark checkin:sync
app/Commands/CreateAdmin.php           php spark checkin:create-admin
app/Commands/SponsorDomains.php        php spark checkin:sponsor-domains <file>
app/Filters/*.php                      token, session, admin, anti-forgery header, allowed IPs
app/Controllers/Api/V1/Registrations.php   the only vendor-facing controller
app/Controllers/Ui/*.php               login, attendees, stats, tokens, users, sync, badge exports
app/Controllers/Page.php               serves public/index.html for page routes
ui/                                    Vue application, builds into public/
tests/                                 PHPUnit, by area; tests/mariadb.sh
deploy/                                release build and hosting guide
```

`writable/` holds logs, the sync lock file and, with SQLite, the database file. With SQLite the file path must be outside `public/`.

---

### Task 1: Skeleton that starts and answers

**Files:**
- Create: CodeIgniter 4 appstarter at the repository root (`composer create-project codeigniter4/appstarter` into a temporary directory, then move `app/ public/ writable/ tests/ spark composer.json phpunit.xml.dist env` here), `app/Config/Checkin.php`, `app/Controllers/Health.php`, `app/Controllers/Page.php`, `tests/unit/ConfigTest.php`, `tests/feature/SkeletonTest.php`
- Modify: `.gitignore` (add `/vendor/`, `/writable/*` except `.gitkeep` and `.htaccess`, `/.env`, `/public/assets/`, `/public/index.html`), `composer.json` (script `test` = `phpunit`)

**Interfaces:**
- Produces:
  - `config('Checkin')` with properties `eventId`, `eventbriteToken`, `eventbriteEventId`, `lookupAllowedIps` (array of CIDR), `questionRole`, `questionVat`, `questionPrivacy`, `questionPhoto`, `questionMarketing`, `questionSponsor`, `yesPrivacy`, `yesPhoto`, `yesMarketing`, `yesSponsor`; `Checkin::validate(): void` throws `\RuntimeException` naming the bad key
  - Error body helper `App\Libraries\Http::error(ResponseInterface $r, int $status, string $code, string $message): ResponseInterface` writing `{"code":..., "message":...}`
  - Routes: `GET /healthz` → `ok`; any unknown `/api/*` → 404 JSON `not_found`; any other GET → `public/index.html` (the built page), 404 text when it is missing

Configuration keys in `.env` (CodeIgniter reads `checkin.<property>`):

| Key | Default | Meaning |
| --- | --- | --- |
| `checkin.eventId` | required | value the lookup accepts as `event_id` |
| `checkin.eventbriteToken` | empty = sync off | Eventbrite private token |
| `checkin.eventbriteEventId` | required if token set | Eventbrite event |
| `checkin.lookupAllowedIps` | empty = any | comma list of CIDR for `/api/v1` |
| `checkin.questionRole` / `questionVat` | `324124247` / `324124248` | question ids |
| `checkin.questionPrivacy` / `Photo` / `Marketing` / `Sponsor` | `324896668` / `324896716` / `324896743` / `324896768` | question ids |
| `checkin.yesPrivacy` / `yesPhoto` / `yesMarketing` / `yesSponsor` | `Sì` / `Autorizzo` / `Autorizzo` / `Acconsento` | the only answer that means yes |
| `database.default.DBDriver` | `SQLite3` | `MySQLi` or `SQLite3` |
| `database.default.database` | `../writable/neth-checkin.db` for SQLite | database name or SQLite path |
| `app.baseURL`, `app.proxyIPs` | | standard CodeIgniter keys; `proxyIPs` lists the hosting's proxies |

- [ ] **Step 1: Write the failing tests**

```php
// tests/unit/ConfigTest.php
public function testDefaults(): void          // eventId "med2027" set → questionPrivacy "324896668", yesSponsor "Acconsento"
public function testRequiresEventId(): void   // empty eventId → validate() throws, message contains "eventId"
public function testRequiresEventbriteEventWithToken(): void
public function testRejectsBadCidr(): void    // lookupAllowedIps "nope" → throws
// tests/feature/SkeletonTest.php
public function testHealthz(): void           // GET /healthz → 200 "ok"
public function testUnknownApiPathIsJson404(): void   // GET /api/nope → 404 {"code":"not_found",...}
public function testPageFallback(): void      // GET /qualunque → 200 with public/index.html when present
```

- [ ] **Step 2: Run** `composer test` — FAIL.
- [ ] **Step 3: Implement.** `Health` and `Page` controllers, routes, `Checkin` config, the error helper, 404 override returning JSON under `/api/`.
- [ ] **Step 4: Run** `composer test` — PASS.
- [ ] **Step 5: Commit** `feat: add CodeIgniter skeleton and configuration`

---

### Task 2: Database, schema, both drivers

**Files:**
- Create: `app/Database/Migrations/2026-12-16-000001_CreateCheckinTables.php`, `tests/database/SchemaTest.php`, `tests/mariadb.sh`, `.github/workflows/test.yml`
- Modify: `composer.json` (require `codeigniter4/shield`), `app/Config/Database.php` (`tests` group: SQLite `:memory:` by default; MariaDB when `database.tests.DBDriver=MySQLi` is set)

**Interfaces:**
- Produces: tables below plus Shield's (`php spark shield:setup` output committed: `app/Config/Auth.php`, `AuthGroups.php` with groups `admin` and `desk`, `minimumPasswordLength = 12`). `tests/mariadb.sh` starts `docker.io/library/mariadb:10.11` in podman on a random port, runs `composer test` with the MariaDB `tests` group, removes the container. The workflow runs `composer test`, the MariaDB suite (service container) and `npm --prefix ui ci && npm --prefix ui test`.

Tables (column types written portably; the migration uses raw DDL per driver for `attendees` only):

```
attendees
  id                      MySQL: INT UNSIGNED AUTO_INCREMENT PK, table AUTO_INCREMENT=1001
                          SQLite: INTEGER PRIMARY KEY AUTOINCREMENT, sqlite_sequence row ('attendees', 1000)
  source                  VARCHAR(10) NOT NULL  -- 'eventbrite' | 'walkin'
  eventbrite_attendee_id  VARCHAR(32) NULL UNIQUE
  eventbrite_order_id, eventbrite_barcode   VARCHAR(64) NULL
  ticket_type             VARCHAR(255) NULL     -- kept for reference, not in the API
  registered_at           DATETIME NOT NULL     -- Eventbrite created, or walk-in time
  first_name, last_name   VARCHAR(255) NOT NULL
  company, company_role   VARCHAR(255) NULL
  vat_number              VARCHAR(64) NULL
  email                   VARCHAR(254) NOT NULL
  email_conflict          TINYINT NOT NULL DEFAULT 0
  email_holder            generated: CASE WHEN email_conflict = 0 THEN email END
                          (MySQL: VARCHAR(254) AS (...) STORED; SQLite: GENERATED ALWAYS AS (...) VIRTUAL)
                          UNIQUE INDEX attendees_email_holder (email_holder)
  privacy_consent, sponsor_consent, photo_consent, marketing_consent  TINYINT NOT NULL DEFAULT 0
  sponsor                 TINYINT NOT NULL DEFAULT 0   -- email domain in sponsor_domains, or set by staff
  badge_export_id         INT NULL REFERENCES badge_exports(id)
  checked_in_at           DATETIME NULL
  checked_in_by, updated_by   INT NULL REFERENCES users(id)
  cancelled               TINYINT NOT NULL DEFAULT 0
  locked_fields           VARCHAR(255) NOT NULL DEFAULT ''   -- comma list
  created_at, updated_at  DATETIME NOT NULL
badge_exports (id, kind VARCHAR(10) NOT NULL, created_at, created_by → users.id, attendees INT)   -- kind: 'designer' | 'sheet'
sponsor_domains (domain VARCHAR(253) PRIMARY KEY)     -- lower-case, exact match
sync_runs (id, started_at, finished_at NULL, fetched, inserted, updated, cancelled INT DEFAULT 0, error TEXT NULL)
changes (id = 1 single row, version INT NOT NULL)   -- bumped on every attendee write, read by the page
```

`badge_preprinted` of the design is `badge_export_id IS NOT NULL`.

- [ ] **Step 1: Write the failing tests**

```php
public function testMigrationsRunTwiceWithoutError(): void
public function testFirstAttendeeIdIs1001(): void
public function testDeletedIdIsNotReused(): void        // insert, delete by hand, insert → 1002
public function testOnlyOneHolderPerEmail(): void       // two rows same email, both email_conflict 0 → second insert throws; with 1 → ok
public function testManyConflictRowsSameEmail(): void   // three rows email_conflict 1 with the same email → ok
```

- [ ] **Step 2: Run** `composer test` and `tests/mariadb.sh` — FAIL.
- [ ] **Step 3: Implement** the migration (portable `forge` for the plain tables, raw DDL per driver for `attendees`), the `tests` database group, the script and the workflow.
- [ ] **Step 4: Run** `composer test` and `tests/mariadb.sh` — PASS on both.
- [ ] **Step 5: Commit** `feat(db): add schema for MariaDB and SQLite`

---

### Task 3: Attendee rules

The heart of the application. Every write to `attendees` goes through `AttendeeRepo`.

**Files:**
- Create: `app/Libraries/Attendees/Normalize.php`, `Attendee.php`, `Incoming.php`, `Walkin.php`, `AttendeeRepo.php`, `Exceptions.php`; `tests/unit/NormalizeTest.php`, `tests/database/AttendeeRepoTest.php`

**Interfaces:**
- Produces:
  - `Normalize::email(string $s): string` (trim, lower-case); `Normalize::name(string $s): string` (trim, collapse spaces; a word all upper-case or all lower-case becomes capitalised, also after `-` and `'`; mixed-case words stay as typed — port of `normalize_name` in `legacy/import/eventbrite_hubspot_merge.py`; read that file for the exact rule)
  - `final class Attendee` (readonly properties matching the columns, `bool $badgePreprinted`, `array $lockedFields`); `toLookup(): array` returns exactly the 18 keys of `openapi.yaml` `Registration`; `toDesk(): array` returns every column in snake_case plus `badge_preprinted`
  - `final class Incoming` (readonly: `eventbriteAttendeeId, orderId, barcode, ticketType, firstName, lastName, email, ?company, ?companyRole, ?vatNumber, createdAt (DateTimeImmutable UTC), privacyConsent, sponsorConsent, photoConsent, marketingConsent, cancelled`)
  - `final class Walkin` (readonly: `firstName, lastName, ?company, email`)
  - `AttendeeRepo::__construct(BaseConnection $db, ?\Closure $now = null)`
  - `list(): Attendee[]`; `get(int $id): Attendee` throws `NotFound`
  - `upsertFromEventbrite(Incoming[] $in): array{inserted:int, updated:int, cancelled:int}` — one transaction; `$in` is the complete list of the event
  - `createWalkin(Walkin $w, int $by): Attendee` throws `EmailTaken` (with `->existing`)
  - `edit(int $id, array $fields, int $by): Attendee` — keys among `first_name, last_name, company, email, sponsor`; throws `EmailTaken`
  - `replaceSponsorDomains(string[] $domains): int` — one transaction: replaces `sponsor_domains` (trimmed, lower-case, blank lines and `#` comments dropped, duplicates removed) and recomputes `sponsor` on every row where it is not locked; returns the number of attendees whose `sponsor` changed
  - `Normalize::domain(string $email): string` — the part after the last `@`, lower-case
  - `checkIn(int $id, int $by, bool $confirmCancelled): Attendee` throws `Cancelled`; `undoCheckIn(int $id, int $by): Attendee`; `reinstate(int $id, int $by): Attendee`
  - `lookupByEmail(string $email): Attendee` — holder only, not cancelled, else `NotFound`; `listLookupable(): Attendee[]` ordered by id
  - `stats(): array{registered:int, checked_in:int, walkins:int, cancelled:int, email_conflicts:int, sponsors:int}` (`registered` and `sponsors` exclude cancelled)
  - `exportForDesigner(int $by): array{0:int, 1:Attendee[]}` — not cancelled, no export yet; marks them in the same transaction; throws `NothingToExport` when empty
  - `exportForSheets(int $by): array{0:int, 1:Attendee[]}` — badge sheets: not cancelled, not checked in, no export yet, ordered by last name, first name, id; marks them in the same transaction with an export of kind `sheet`; throws `DesignerExportMissing` when no export of kind `designer` exists, `NothingToExport` when empty
  - `exportedAttendees(int $exportId): Attendee[]` — the attendees of one export, same order, cancelled ones left out, marks nothing; throws `NotFound`
  - `version(): int` — the `changes.version` counter; every successful write bumps it in its own transaction

Rules (from the spec sections "Eventbrite sync", "Duplicate emails", "Cancelled attendees"):

- **Holder:** when a row gets email `E`: if `E` is empty, or another row holds `E` (`email_conflict = 0`, cancelled or not), the row gets `email_conflict = 1`; otherwise `0`.
- **Upsert order:** process `$in` sorted by `createdAt`, then `eventbriteAttendeeId`, so that on the first import the earliest sign-up holds the email.
- **Known row:** update every field not in `locked_fields`. A new incoming email (not locked) goes through the holder rule. Never promote another row to holder.
- **Cancelled:** `Incoming->cancelled`, or a stored Eventbrite row missing from `$in`, sets `cancelled = 1` unless `cancelled` is locked. A row present and active again goes back to `0`.
- **Edit:** each changed field is added to `locked_fields`. An email held by another row → `EmailTaken`, nothing changes.
- **Walk-in:** `source = 'walkin'`, `registered_at` now, checked in now by `$by`, `privacy_consent = 1` (the signed paper consent, for neth-checkin only), sponsor, photo and marketing consents `0`. Email held by any row → `EmailTaken`.
- **Check-in:** already checked in → row unchanged (first time and user kept). Cancelled and not confirmed → `Cancelled`; confirmed → reinstate (lock `cancelled`) and check in. One `UPDATE ... WHERE id = ? AND checked_in_at IS NULL`, so that two desks cannot both win.
- **Reinstate:** `cancelled = 0`, lock `cancelled`.
- **Sponsor:** every insert and every email change (sync, edit, walk-in) sets `sponsor` = domain of the email is in `sponsor_domains`, unless `sponsor` is locked. A staff edit of `sponsor` locks it.

- [ ] **Step 1: Write the failing tests** (`in(...)` builds an `Incoming`, `day(n)` a fixed time + n days)

```php
// NormalizeTest
email("  Mario.Rossi@Example.COM ") === "mario.rossi@example.com"; email("mario.rossi+x@example.com") unchanged
name("  MARIO   rossi ") === "Mario Rossi"; name("d'amico") === "D'Amico"; name("ANNA-MARIA") === "Anna-Maria"; name("McDonald") === "McDonald"; name("niccolò") === "Niccolò"
// AttendeeRepoTest
testFirstImportEarliestSignupHoldsEmail       // in("b","x@example.com",day(2)), in("a","x@example.com",day(1)) → a holder, b conflict
testIdStableAcrossSyncs
testSyncNeverDeletes                          // second upsert without "a" → still there, cancelled
testCancelledComesBack
testLockedFieldSurvivesSync
testHolderNotPromotedWhenHolderChangesEmail
testHolderNotPromotedWhenHolderCancelled      // and lookupByEmail(x) throws NotFound
testWalkinKeepsEmailAgainstLaterSignup
testTicketTransferKeepsId
testEmptyEmailIsConflictAndNotFound           // two incoming with "" → both imported, both conflict
testEditEmailClearsConflict                   // "email" in lockedFields
testEditEmailTaken
testWalkinEmailTaken                          // "X@Example.com" vs held x@example.com → EmailTaken, existing->id
testWalkinIsCheckedIn                         // and privacy_consent true, the other three false
testCheckInTwiceKeepsFirst
testCheckInCancelledNeedsConfirm
testReinstateSurvivesSync
testLookupByEmailIgnoresCase
testListLookupableMatchesLookupByEmail
testToLookupHasExactlyTheContractKeys         // keys == Registration.required of openapi.yaml (parse it with symfony/yaml as a dev dependency)
testExportForDesignerOnlyNew
testExportForSheetsOnlyNewAfterDesigner       // designer export, then 2 new → those 2, badgePreprinted true; again → NothingToExport
testExportForSheetsSkipsCancelledAndCheckedIn
testExportForSheetsNeedsDesignerExport        // DesignerExportMissing, nobody marked
testExportedAttendeesCanBeReadAgain
testStats                                     // 3 eventbrite (1 cancelled, 1 checked in, 1 conflict) + 1 walk-in → registered 3, checked_in 2, walkins 1, cancelled 1, email_conflicts 1
testVersionBumpsOnEveryWrite
testSponsorFromDomain                         // list has example.com → x@Example.COM sponsor; x@it.example.com and x@example.org not
testSponsorFollowsEmailChange                 // sync changes email to a sponsor domain → sponsor true; to another → false
testReplaceSponsorDomainsRecomputes           // new list without example.com → former sponsors false; count returned
testStaffSponsorSurvivesListAndSync           // edit sponsor true on a non-sponsor domain → stays true after replaceSponsorDomains and sync
```

- [ ] **Step 2: Run** `composer test` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `composer test` and `tests/mariadb.sh` — PASS.
- [ ] **Step 5: Commit** `feat(attendees): add attendee rules`

---

### Task 4: Eventbrite client and mapping

**Files:**
- Create: `app/Libraries/Eventbrite/Client.php`, `Mapper.php`, `tests/unit/EventbriteClientTest.php`, `tests/unit/EventbriteMapperTest.php`, `tests/_support/eventbrite/page1.json`, `page2.json`

**Interfaces:**
- Consumes: `Incoming`, `Normalize`, `config('Checkin')` question ids and yes-answers.
- Produces:
  - `Client::__construct(string $token, string $eventId, ?CURLRequest $http = null, string $baseUrl = 'https://www.eventbriteapi.com/v3')`
  - `Client::attendees(): array` — raw attendee arrays; follows `pagination.has_more_items` with `continuation`; any non-200 or bad JSON throws `EventbriteError` and returns no partial list; 30 s timeout per page
  - `Mapper::__construct(Checkin $config)`; `Mapper::map(array $raw): Incoming`

Mapping (as in `prototype/app/Controllers/Registrations.php` and the design): `id`, `order_id`, `created`, `ticket_class_name`, `barcodes[0].barcode` (missing → empty), `profile.first_name|last_name|email|company`; role and VAT from their question ids; a consent is true only when the trimmed answer equals its configured yes-answer; an unanswered question has no `answer` key. `cancelled = cancelled || refunded || status in ('Not Attending','Deleted')`. Names through `Normalize::name`, email through `Normalize::email`. The fixtures use the shape of `prototype/tests/attendees.fixture.json` (invented people).

- [ ] **Step 1: Write the failing tests** (CodeIgniter `MockCURLRequest` or a stub `CURLRequest`)

```php
testAttendeesFollowsPagination       // 2 pages → 3 attendees, second request has continuation=abc
testAttendeesSendsBearer
testAttendeesErrorOnSecondPage       // page 2 answers 429 → EventbriteError
testMapBasic                         // "MARIO"/"rossi"/" Mario.Rossi@Example.com " → "Mario","Rossi","mario.rossi@example.com"; barcode; createdAt UTC
testMapCompanyFromProfile
testMapRoleAndVatByQuestionId        // reworded question text, same id → still read
testMapConsentsExactAnswer           // "Sì" → true; "Non autorizzo" → false; no answer key → false
testMapCancelledStatuses             // refunded, "Not Attending", "Deleted" → cancelled
testMapMissingBarcodeAndEmail        // barcodes [] and email "" → empty strings, no error
```

- [ ] **Step 2: Run** `composer test` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `composer test` — PASS.
- [ ] **Step 5: Commit** `feat(eventbrite): add attendee fetch and mapping`

---

### Task 5: Sync command

**Files:**
- Create: `app/Libraries/Sync/Syncer.php`, `app/Commands/Sync.php`, `tests/database/SyncerTest.php`

**Interfaces:**
- Consumes: `Client::attendees`, `Mapper::map`, `AttendeeRepo::upsertFromEventbrite`.
- Produces:
  - `Syncer::__construct(\Closure $fetch, AttendeeRepo $repo, BaseConnection $db, string $lockFile, ?\Closure $now = null)` — `$fetch` returns `Incoming[]`
  - `Syncer::runOnce(): array` (the `sync_runs` row) — writes a row also on failure; takes an exclusive non-blocking `flock` on `$lockFile` (`WRITEPATH . 'sync.lock'`) and throws `SyncBusy` when it is held
  - `Syncer::recent(int $n): array` newest first
  - `php spark checkin:sync` — runs once; exit 0 on success or busy (busy prints one line), 1 on failure; does nothing and exits 0 when no Eventbrite token is configured

Cron line (documented in Task 15): `*/5 * * * * php84 /path/to/app/spark checkin:sync >> /path/to/app/writable/logs/sync.log 2>&1`. Name the PHP binary explicitly: on SiteGround plain `php` on the command line is an older version than the site's.

- [ ] **Step 1: Write the failing tests**

```php
testRunOnceRecordsCounts             // fetch returns 3 → fetched 3, inserted 3, finished_at set
testFetchErrorChangesNothing         // two imported; fetch throws "429" → row with error "429", both still not cancelled
testEmptyListDoesNotCancelEverybody  // two imported; fetch returns [] → error "empty attendee list", nobody cancelled
testSecondRunWhileLockedIsBusy       // hold the flock from the test → runOnce throws SyncBusy, no sync_runs row
testRecentNewestFirst
testCommandWithoutTokenDoesNothing
```

- [ ] **Step 2: Run** `composer test` — FAIL.
- [ ] **Step 3: Implement.** An empty list while attendees exist is a failed fetch (plan's choice: safer than cancelling the whole event).
- [ ] **Step 4: Run** `composer test` and `tests/mariadb.sh` — PASS.
- [ ] **Step 5: Commit** `feat(sync): add Eventbrite sync command`

---

### Task 6: Users, login, sessions (Shield)

**Files:**
- Create: `app/Controllers/Ui/Auth.php`, `app/Filters/AntiForgery.php`, `app/Commands/CreateAdmin.php`, `tests/feature/AuthTest.php`
- Modify: `app/Config/Auth.php`, `app/Config/AuthGroups.php`, `app/Config/Filters.php`, `app/Config/Routes.php`, `app/Config/Session.php` (database handler), `app/Config/Cookie.php`

**Interfaces:**
- Produces:
  - `POST /api/ui/login` `{username,password}` → 200 `{id,username,role}` and session; `POST /api/ui/logout` → 204; `GET /api/ui/me` → 200 user, 401 without session
  - Filters `session` (Shield) on `/api/ui/*` except login, `admin` (group `admin`, else 403 `forbidden`), `antiforgery` (every non-GET under `/api/ui` must carry `X-Requested-With: neth-checkin`, else 403)
  - `php spark checkin:create-admin <username>` — reads the password from stdin, refuses one shorter than 12 characters, works only when no admin exists
  - `php spark checkin:sponsor-domains <file>` — calls `replaceSponsorDomains` with the file's lines and prints how many domains were loaded and how many attendees changed
  - `role` is the user's Shield group: `admin` or `desk`

Fixed values: cookie `Secure`, `HttpOnly`, `SameSite=Strict`; session 12 hours. Five wrong passwords for one username within 15 minutes block that username for 15 minutes (CodeIgniter `Throttler`, key = hash of the lower-cased username); a correct login does not lift a block. Unknown username and wrong password give the same answer. A banned (disabled) user cannot log in and loses the session on the next request.

- [ ] **Step 1: Write the failing tests**

```php
testLoginOkSetsSecureCookie
testUnknownUserAndWrongPasswordSameAnswer
testLockAfterFiveFailures             // 6th try with the right password → 429 "locked"; after 15 min (Time::setTestNow) → 200
testBannedUserCannotLoginAndLosesSession
testMeWithoutSessionIs401             // {"code":"unauthorized"}
testPostWithoutHeaderIs403
testDeskCannotReachAdminRoute
testBearerTokenRejectedOnUi           // Authorization: Bearer x, no session → 401
testCreateAdminRefusesShortPassword
testCreateAdminOnlyWhenNoAdmin
testSponsorDomainsCommand                     // file with comments, blank lines, "Example.COM " twice → 1 domain loaded
```

- [ ] **Step 2: Run** `composer test` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `composer test` — PASS.
- [ ] **Step 5: Commit** `feat(auth): add login and roles with Shield`

---

### Task 7: Bearer tokens

**Files:**
- Create: `app/Controllers/Ui/Tokens.php`, `tests/feature/TokensTest.php`

**Interfaces:**
- Consumes: Shield access tokens (`$user->generateAccessToken($name)`, stored as hash), filters of Task 6.
- Produces: `GET /api/ui/tokens` (own; `?all=1` for admin) → `{"tokens":[{id,user_id,username,name,created_at,last_used_at}]}`; `POST /api/ui/tokens` `{name}` → 201 `{"token":"<raw>", ...}` (the only time the raw value is shown); `DELETE /api/ui/tokens/{id}` → 204 (own token, or any token for an admin, else 403)

- [ ] **Step 1: Write the failing tests**

```php
testCreateShowsRawOnceAndStoresHash   // no column of auth_identities equals the raw token
testUserCanHaveSeveralTokens
testRevokedTokenRejected
testTokenOfBannedUserRejected         // if Shield's token authenticator accepts it, add the check in the Task 8 filter
testRevokeOthersTokenNeedsAdmin
testListNeverContainsSecrets          // no "token", "secret", "secret2" keys
testDeskCannotListAllTokens
```

- [ ] **Step 2: Run** `composer test` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `composer test` — PASS.
- [ ] **Step 5: Commit** `feat(auth): add bearer tokens owned by users`

---

### Task 8: Lookup API

**Files:**
- Create: `app/Controllers/Api/V1/Registrations.php`, `app/Filters/LookupToken.php`, `app/Filters/AllowedIps.php`, `tests/feature/LookupTest.php`
- Modify: `app/Config/Filters.php`, `app/Config/Routes.php`, `public/.htaccess` (keep CodeIgniter's line that passes the `Authorization` header to PHP; route with `RewriteRule ^ index.php [L,QSA]`, because CodeIgniter's default `index.php/$1` gives "No input file specified" on SiteGround)

**Interfaces:**
- Consumes: Shield token authentication, `AttendeeRepo::lookupByEmail`, `listLookupable`, `Attendee::toLookup`, `config('Checkin')->eventId`, `lookupAllowedIps`.
- Produces: `GET /api/v1/registrations` and `GET /api/v1/registrations/all` exactly as in `openapi.yaml`.

Order of checks: source address (403 `forbidden`) → token (401 `unauthorized`, header `WWW-Authenticate: Bearer`) → rate limit (429 `rate_limited`, `Retry-After`; `Throttler` 60 per minute per token) → parameters (400 `bad_request`) → event id and lookup (404 `not_found`, same body for every case). Every answer carries `Cache-Control: no-store` (hosting caches must not keep it). One log line per call: token id, token name, status; never the token, never the email. Client address from `$request->getIPAddress()` with `app.proxyIPs`.

- [ ] **Step 1: Write the failing tests**

```php
testLookupFound          // Mario Rossi, mario.rossi@example.com, Example Srl; GET ?email=Mario.Rossi%40Example.COM&event_id=med2027 → 200, exactly the 18 contract keys with the expected values
testLookupCheckedInHasTime
testLookupAfterUndoIsNotCheckedIn
testListReturnsOnlyHolders
testListWrongEventIs404
testLookupPlusSign       // email=mario.rossi%2Bx%40example.com
testLookupNotFoundCases  // unknown, cancelled, email_conflict, wrong event_id → 404, identical bodies
testLookupBadRequest     // missing email, missing event_id, "abc"
testLookupNoToken        // 401 + WWW-Authenticate
testLookupRevokedToken
testLookupSessionNotAccepted
testLookupIpNotAllowed   // allow 203.0.113.0/24, call from 198.51.100.7 → 403
testLookupRateLimit      // 61st call in a minute → 429 with Retry-After >= 1
testNoStoreHeader
testResponsesMatchOpenApi // every status and error code the controller can produce is declared in openapi.yaml
```

- [ ] **Step 2: Run** `composer test` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `composer test` and `tests/mariadb.sh` — PASS.
- [ ] **Step 5: Commit** `feat(api): add registration lookup for the event app`

---

### Task 9: Desk API and change counter

**Files:**
- Create: `app/Controllers/Ui/Attendees.php`, `app/Controllers/Ui/Stats.php`, `tests/feature/DeskTest.php`, `tests/database/ConcurrencyTest.php`

**Interfaces:**
- Consumes: everything `AttendeeRepo` produces; filters of Task 6.
- Produces (session required, JSON, attendees as `Attendee::toDesk()`):
  - `GET /api/ui/attendees` → `{"version":int,"attendees":[...]}`
  - `GET /api/ui/version` → `{"version":int}` (cheap: one row read; the page polls it)
  - `GET /api/ui/attendees/{id}` → attendee, 404
  - `POST /api/ui/attendees` (walk-in: `first_name,last_name,company,email,paper_consent`) → 201; 409 `{"code":"email_taken","message":...,"existing":{...}}`; 400 when a name or the email is empty, the email is not valid, or `paper_consent` is not `true`
  - `PATCH /api/ui/attendees/{id}` (`first_name,last_name,company,email,sponsor`, all optional) → 200; 409 `email_taken`
  - `POST /api/ui/attendees/{id}/checkin` (`{"confirm_cancelled":bool}`) → 200; 409 `{"code":"cancelled"}`
  - `DELETE /api/ui/attendees/{id}/checkin` → 200; `POST /api/ui/attendees/{id}/reinstate` → 200
  - `GET /api/ui/stats` → the `stats()` array
  - `GET /api/ui/attendees.csv` → `text/csv`, UTF-8 with BOM, header `id,source,first_name,last_name,company,company_role,email,email_conflict,sponsor,privacy_consent,sponsor_consent,photo_consent,marketing_consent,badge_preprinted,checked_in_at,cancelled`; a cell starting with `=`, `+`, `-`, `@` gets a leading `'`

- [ ] **Step 1: Write the failing tests**

```php
testListNeedsSession
testWalkinCreatedAndCheckedIn          // checked_in_by == session user
testWalkinEmailTakenShowsExisting      // also when the holder is cancelled
testWalkinValidation                   // also paper_consent missing or false → 400
testEditLocksAndAnswers
testCheckinAndUndo
testCheckinCancelledAsksConfirm
testVersionGrowsAfterCheckin
testStats
testCsvHeaderAndFormulaGuard
// ConcurrencyTest — two database connections (on SQLite: two handles on one temporary file)
testTwoDesksCheckInTogether            // both call checkIn on the same id → same checked_in_at and checked_in_by
testEditAndCheckinKeepBoth
```

- [ ] **Step 2: Run** `composer test` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `composer test` and `tests/mariadb.sh` — PASS.
- [ ] **Step 5: Commit** `feat(desk): add desk API`

---

### Task 10: Admin API

**Files:**
- Create: `app/Controllers/Ui/Users.php`, `app/Controllers/Ui/SyncStatus.php`, `app/Controllers/Ui/BadgeExports.php`, `tests/feature/AdminTest.php`

**Interfaces:**
- Consumes: Shield users and groups, `Syncer`, `AttendeeRepo::exportForDesigner`, `exportForSheets`, `exportedAttendees`, filter `admin`.
- Produces (admin only):
  - `GET /api/ui/users`; `POST /api/ui/users` `{username,password,role}` → 201; `PATCH /api/ui/users/{id}` `{role?,disabled?,password?}` → 200 (`disabled` = Shield ban); 400 `weak_password`, 409 `username_taken`, 409 `last_admin`
  - `GET /api/ui/sync` → `{"enabled":bool,"runs":[last 20]}`; `POST /api/ui/sync` → runs `Syncer::runOnce()` in the request and returns the run (200), 409 `busy`, 409 `disabled`
  - `POST /api/ui/badge-exports` → CSV `id,first_name,last_name,company` (BOM, formula guard), `Content-Disposition: attachment; filename="badge-export-<n>.csv"`; 409 `nothing_to_export`
  - `GET /api/ui/badge-exports` → `{"exports":[{id,kind,created_at,created_by,attendees}]}`
  - `POST /api/ui/badge-sheets` → 201 `{"id":int,"attendees":[...]}` (the page builds the PDF); 409 `designer_export_missing`, 409 `nothing_to_export`
  - `GET /api/ui/badge-sheets/{id}` → same body, to print a batch again; marks nothing; 404 when unknown or not of kind `sheet`

- [ ] **Step 1: Write the failing tests**

```php
testAdminRoutesForbiddenToDesk
testCreateUserErrors
testCannotDisableOrDemoteLastAdmin
testUsersListHasNoSecrets
testSyncTriggerRecordsRun             // fetch stubbed through the service locator
testSyncBusyAndDisabled
testBadgeExportTwice                  // 2 rows; then 409; after a new attendee 1 row
testBadgeExportSkipsCancelled
testBadgeSheetsBeforeDesignerExport   // 409 designer_export_missing
testBadgeSheetsTwice                  // new attendees; then 409 nothing_to_export
testBadgeSheetsReadAgain              // same attendees; a designer export id → 404
```

- [ ] **Step 2: Run** `composer test` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `composer test` — PASS.
- [ ] **Step 5: Commit** `feat(admin): add users, sync and designer export`

---

### Task 11: Page skeleton and login

Before this task read the skill `frontend-skills:nebula-frontend`: components, colours, icons, wording.

**Files:**
- Create: `ui/package.json`, `ui/vite.config.js` (build `outDir: '../public'`, `emptyOutDir: false`, assets under `public/assets/`; dev proxy `/api` → `http://localhost:8080`), `ui/index.html`, Tailwind setup as the skill says, `ui/src/main.js`, `App.vue`, `router.js`, `lib/api.js`, `lib/api.test.js`, `lib/session.js`, `views/LoginView.vue`, `components/AppShell.vue`, `i18n/it.json`

**Interfaces:**
- Consumes: `/api/ui/login`, `/logout`, `/me`.
- Produces:
  - `api.get/post/patch/del(path, body?)` — `credentials: 'same-origin'`, header `X-Requested-With: neth-checkin`; throw `ApiError { status, code, message, body }` on non-2xx; on 401 clear the session and go to `/login`
  - `useSession()` → `{ user, isAdmin, login, logout, load }`
  - Routes `/login`, `/`, `/numeri`, `/account`, `/admin/utenti`, `/admin/sync`, `/admin/badge`; guard for anonymous users and non-admins
  - `AppShell.vue`: top bar with the links allowed to the role, user name, logout

All interface text through `it.json` (vue-i18n).

- [ ] **Step 1: Write the failing tests** (Vitest, `fetch` mocked)

```js
test('post sends the anti-forgery header')
test('error answer becomes ApiError with code')   // 409 email_taken keeps body.existing
test('401 clears the session')
test('guard sends anonymous user to /login')
test('guard keeps desk user out of /admin/utenti')
```

- [ ] **Step 2: Run** `npm --prefix ui test` — FAIL.
- [ ] **Step 3: Implement** (wrong password and locked account show two different messages).
- [ ] **Step 4: Run** `npm --prefix ui test` — PASS; `npm --prefix ui run build` writes `public/index.html`; `composer test` — PASS.
- [ ] **Step 5: Check by hand:** `php spark serve`, SQLite database, an admin made with `checkin:create-admin`; log in and out.
- [ ] **Step 6: Commit** `feat(ui): add page skeleton and login`

---

### Task 12: Desk page

**Files:**
- Create: `ui/src/views/DeskView.vue`, `components/AttendeeTable.vue`, `AttendeeDialog.vue`, `WalkinDialog.vue`, `lib/attendees.js` (+ test), `lib/search.js` (+ test), `lib/badge.js` (stub `printBadge` until Task 13)

**Interfaces:**
- Consumes: the desk API of Task 9.
- Produces:
  - `useAttendees()` → `{ list, loading, error, reload(), checkIn(id, confirmCancelled), undoCheckIn(id), edit(id, fields), reinstate(id), createWalkin(fields) }`; polls `GET /api/ui/version` every 3 s while the tab is visible and calls `reload()` when the version changed; after its own write it reloads at once
  - `filterAttendees(list, query)` — every word of the query found, ignoring case and accents, in first name, last name, company or email
  - `matchScannedId(list, query)` — the attendee whose `id` equals a digits-only query, else `null`

Behaviour: as in the spec "Desk": one search box focused on open and after every dialog (USB scanner types into it; Enter with digits opens that attendee or says the code is unknown); row marks checked in / badge printed / email to fix / cancelled / sponsor; "Check-in" prints when `badge_preprinted` is false and asks confirmation for a cancelled attendee; attendee dialog edits the four fields and the sponsor switch, prints again, undoes, reinstates; walk-in dialog with the four fields and a required checkbox "Consenso cartaceo firmato" (no other consent), `email_taken` shows the existing attendee, saving prints the label without QR code; a change from another desk updates the rows without losing the search text.

- [ ] **Step 1: Write the failing tests**

```js
test('filter ignores case and accents')     // "nicolo ROSSI" finds Nicolò Rossi
test('filter matches company and email')
test('scanned id matches exactly')          // "1042" → 1042, not 10421
test('scanned id ignores non digits')       // "10a2" → null
test('poll reloads only when version changes')
test('poll stops while the tab is hidden')
test('checkIn prints only when badge not preprinted')
test('walk-in email_taken exposes the existing attendee')
```

- [ ] **Step 2: Run** `npm --prefix ui test` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm --prefix ui test` — PASS.
- [ ] **Step 5: Check by hand** with two browser windows: a check-in in one shows in the other within about 3 s.
- [ ] **Step 6: Commit** `feat(ui): add desk page`

---

### Task 13: Label and badge sheets

Port `legacy/badge/`, and draw the same badge several times on A4 for the sheets (spec, "Badge sheets").

**Files:**
- Create: `ui/src/lib/badge.js` (replaces the stub) + test, `ui/src/lib/fonts/changa.js`, `cuprum.js`
- Delete at the end: `legacy/badge/` and its lines in `legacy/README.md`

**Interfaces:**
- Produces: `buildBadge({ id, source, first_name, last_name, company }) → jsPDF` (no QR code when `source` is `walkin`; the text keeps its position); `printBadge(attendee)`; `drawBadge(pdf, attendee, x, y)` (one copy with its top left corner at x, y; used by both builders); `buildSheets(attendees) → jsPDF`; `printSheets(attendees)`; `fitText(pdf, text, maxWidthMm) → string` (cut and ended with `..` when too wide)

Fixed values from the old code: page 62×50 mm landscape, two identical pages; `qrcode(0, 'H')` with data `String(id)` at x 2, y 0, 24 mm; first name (3, 29) and last name (3, 36) Changa 21 pt; company (3, 42) Cuprum 12 pt; maximum text width 56 mm; no type marks, no room; walk-ins get no QR code (they consented to neth-checkin only). Fonts become ES modules from `legacy/badge/fonts/Changa.js` and `Cuprum.js` (not `Roboto-Regular.js`).

Sheets: A4 landscape (297×210 mm), 4 columns × 4 rows of 62×50 mm cells, left margin 24.5 mm, top margin 5 mm. Each attendee takes one column of two rows (the two identical copies, both upright), so 8 attendees per page, filled left to right, then down. Cut lines 0.1 mm grey around every used cell. The fonts are added once per document, not once per badge.

- [ ] **Step 1: Write the failing tests**

```js
test('badge has two pages of 62x50 mm')
test('QR code encodes the id')
test('walk-in badge has no QR code')        // source 'walkin' → qrcode never called, names still printed
test('long company is cut inside 56 mm')
test('long name is cut inside 56 mm')       // 'Degli Esposti-Brambilla Della Rovere'
test('accented letters are in the fonts')   // 'Niccolò Müller'
test('empty company prints no text and does not throw')
test('sheets hold 8 attendees per A4 landscape page')   // 8 → 1 page, 9 → 2 pages
test('each attendee is drawn twice on the sheet')       // same column, 50 mm apart
test('sheet cells stay inside the page')                // last cell ends at x 272.5, y 205
```

- [ ] **Step 2: Run** `npm --prefix ui test` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm --prefix ui test` — PASS.
- [ ] **Step 5: Check by hand:** print `Mario Rossi / Example Srl` and the long names; a missing glyph stops the task and is reported (fonts must then be rebuilt). Print one full sheet on A4 at 100% scale: a cell measures 62×50 mm, nothing is cut at the edges, and the QR code is read by the scanner.
- [ ] **Step 6: Commit** `feat(ui): add label and badge sheets`

---

### Task 14: Numbers, account and admin pages

**Files:**
- Create: `ui/src/views/NumbersView.vue`, `AccountView.vue`, `admin/UsersView.vue`, `admin/SyncView.vue`, `admin/BadgeExportView.vue`, `ui/src/lib/download.js` (+ test)

**Interfaces:**
- Consumes: `/api/ui/stats`, `/api/ui/attendees.csv`, `/api/ui/tokens`, `/api/ui/users`, `/api/ui/sync`, `/api/ui/badge-exports`, `/api/ui/badge-sheets`; `printSheets` of Task 13.
- Produces: `downloadFromApi(method, path)` — fetches with the session and saves under the name in `Content-Disposition`.

Behaviour: **Numeri** six counters (with sponsors) refreshed with the version poll, CSV download. **Account** own tokens; a new token shown once with copy button and warning; revoke with confirmation; admins can switch to all tokens. **Utenti** list, create, role, disable, new password. **Sync** on/off, last 20 runs, "Sincronizza ora". **Badge** attendees waiting, download after a confirmation explaining they will be marked, past exports. The same page has "Stampa fogli A4": disabled until a designer export exists, confirmation explaining that the attendees will be marked and that the print scale must be 100%, then the PDF opens; each past sheet batch has "Ristampa".

- [ ] **Step 1: Write the failing tests** for `downloadFromApi` (file name from the header; `nothing_to_export` → `ApiError`) and for the token view (the raw token lives only in component state and is cleared when the dialog closes), and for the badge page (sheets button disabled without a designer export; "Ristampa" calls `GET`, never `POST`).
- [ ] **Step 2: Run** `npm --prefix ui test` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm --prefix ui test` — PASS.
- [ ] **Step 5: Check by hand** each page as admin and as desk user.
- [ ] **Step 6: Commit** `feat(ui): add numbers, account and admin pages`

---

### Task 15: Release package, hosting guide and documents

**Files:**
- Create: `deploy/build-release.sh`, `deploy/README.md`
- Modify: `README.md`, `AGENTS.md`, `.github/workflows/test.yml` (add the release build), `legacy/README.md` (or delete `legacy/` when empty)

**Interfaces:**
- Produces: `deploy/build-release.sh` → `dist/neth-checkin-<git describe>.zip` with `app/`, `public/` (with the built page), `writable/` (empty, with its `.htaccess`), `vendor/` (`composer install --no-dev --optimize-autoloader`), `spark`, `env`. No `.env`, no tests, no `ui/` sources, no `prototype/`.

`deploy/README.md`, for SiteGround and any similar host:
- PHP 8.3+ with `intl`, `mbstring`, `curl`, and `mysqli` or `sqlite3`; MariaDB/MySQL database if the plan includes one, otherwise SQLite with `database.default.database` pointing inside `writable/`.
- Upload and unpack the zip outside the web root. Where the document root can point to `public/`, do that. On SiteGround it cannot: the web root is the fixed `public_html/` of the site, so unpack the app next to it (`www/<site>/neth-checkin/`), copy the content of `public/` into `public_html/` and change the `require` in `public_html/index.php` to `../neth-checkin/app/Config/Paths.php`. Copy `env` to `.env` (mode 600) and fill it; `php84 spark migrate --all`; `php84 spark checkin:create-admin admin`.
- SiteGround: the PHP version of the site is set by an `AddHandler application/x-httpd-php84` line that Site Tools writes at the top of `public_html/.htaccess`. Keep it when replacing `.htaccess`. On the command line use `php84` (and `PHP_BIN=php84 composer ...`): plain `php` is older.
- SiteGround: nginx answers 403 to every `*.yaml` path before PHP sees it. If the contract is served from the app, use a path without the extension under `/api` (`/api/v1/openapi`, with `Content-Type: application/yaml`).
- Cron every 5 minutes: `php84 <path>/spark checkin:sync`. On SiteGround cron jobs are added in Site Tools > Devs > Cron Jobs (there is no `crontab` command).
- HTTPS certificate from the host; `app.baseURL` with `https://`.
- Checks before the vendor goes live, each with the command to run: `curl -i` with a token gets 200 JSON (not 202 with `sg-captcha: challenge`: then ask the host to exempt the vendor's IPs from the anti-bot system); the `Authorization` header reaches PHP (401 → fix `.htaccess`); the host's dynamic cache is off for the app (two lookups around a check-in show the change at once).
- Backup: the host's daily backup plus a manual dump before the designer export (`mysqldump`, or `sqlite3 <file> ".backup <copy>"`, never a plain copy of the SQLite file while it is written).
- Checklist "before sending the list to the designer": last sync green, emails to fix reviewed, backup taken.

`README.md`: development (`composer install`, `.env` with SQLite, `php spark migrate --all`, `php spark serve`, `npm --prefix ui run dev`), tests (`composer test`, `tests/mariadb.sh`, `npm --prefix ui test`), release (`deploy/build-release.sh`). `AGENTS.md`: the real build, run and test commands; remove "no application code yet".

- [ ] **Step 1: Build the release** `deploy/build-release.sh` — expected: zip created, `unzip -l` shows no `.env`, `tests/`, `ui/src/`, `prototype/`.
- [ ] **Step 2: Try it on SQLite:** unpack into a temporary directory, `.env` with SQLite, migrate, create the admin, `php -S 127.0.0.1:8090 -t public` (with the CodeIgniter router script), log in, add a walk-in, print its label, create a token, call the lookup with `curl` and get the walk-in back.
- [ ] **Step 3: Same on MariaDB** (podman container): migrate, walk-in, lookup.
- [ ] **Step 4: Update the documents.**
- [ ] **Step 5: Commit** `build: add release package and hosting guide`

---

## Not in this plan

- Choosing the host and putting the application online with real data: needs the hosting account. The deadline is the designer export (around 10 February 2027).
- Agreement with the vendor on `openapi.yaml`. If the contract changes, Task 8 changes with it.
- Eventbrite webhooks (a non-goal of the spec). If added later: they are not signed, so use a secret URL and re-fetch from the API.
- Text of the paper consent signed by walk-ins: with marketing; the form only confirms it was signed.
- An id that is hard to guess (kept as an idea in the spec).
- `sponsor` in the lookup API and on the badge: waiting for the vendor and the badge designer.
- An admin page to load the sponsor list: the `spark` command is enough for one list from marketing.
