<?php

namespace App\Controllers;

use CodeIgniter\HTTP\ResponseInterface;

/**
 * Quick prototype of GET /api/v1/registrations and /api/v1/registrations/all
 * (see openapi.yaml).
 * It reads the Eventbrite CSV export on every call. No database.
 */
class Registrations extends BaseController
{
    // Columns of the Eventbrite export (Italian account).
    private const COL_FIRST   = 'Nome del partecipante';
    private const COL_LAST    = 'Cognome del partecipante';
    private const COL_EMAIL   = 'E-mail del partecipante';
    private const COL_TICKET  = 'Tipo di biglietto';
    private const COL_ORDERED = "Data dell'ordine";
    private const COL_BARCODE = 'Numero codice a barre';

    public function health(): ResponseInterface
    {
        return $this->response->setContentType('text/plain')->setBody('ok');
    }

    public function notFound(): ResponseInterface
    {
        return $this->error(404, 'not_found', 'Not found');
    }

    /** GET /api/v1/registrations?email=...&event_id=... */
    public function index(): ResponseInterface
    {
        if (! $this->tokenIsValid()) {
            return $this->unauthorized();
        }

        $email   = strtolower(trim((string) $this->request->getGet('email')));
        $eventId = trim((string) $this->request->getGet('event_id'));

        if ($email === '') {
            return $this->error(400, 'bad_request', 'Missing required parameter: email');
        }
        if ($eventId === '') {
            return $this->error(400, 'bad_request', 'Missing required parameter: event_id');
        }
        if (strlen($email) > 254 || filter_var($email, FILTER_VALIDATE_EMAIL) === false) {
            return $this->error(400, 'bad_request', 'Parameter email is not a valid email address');
        }
        if (! $this->isConfiguredEvent($eventId)) {
            return $this->error(404, 'not_found', 'Registration not found');
        }

        $holders = $this->holdersOrNull();
        if ($holders === null) {
            return $this->error(500, 'internal_error', 'Internal server error');
        }
        if (! isset($holders[$email])) {
            return $this->error(404, 'not_found', 'Registration not found');
        }

        return $this->response->setJSON($holders[$email]);
    }

    /**
     * GET /api/v1/registrations/all?event_id=...
     * Every registration the lookup answers 200 for, ordered by id.
     */
    public function all(): ResponseInterface
    {
        if (! $this->tokenIsValid()) {
            return $this->unauthorized();
        }

        $eventId = trim((string) $this->request->getGet('event_id'));
        if ($eventId === '') {
            return $this->error(400, 'bad_request', 'Missing required parameter: event_id');
        }
        if (! $this->isConfiguredEvent($eventId)) {
            return $this->error(404, 'not_found', 'Event not found');
        }

        $holders = $this->holdersOrNull();
        if ($holders === null) {
            return $this->error(500, 'internal_error', 'Internal server error');
        }
        $list = array_values($holders);
        usort($list, static fn ($a, $b) => $a['id'] <=> $b['id']);

        return $this->response->setJSON(['registrations' => $list]);
    }

    private function unauthorized(): ResponseInterface
    {
        return $this->error(401, 'unauthorized', 'Missing or invalid bearer token')
            ->setHeader('WWW-Authenticate', 'Bearer');
    }

    private function isConfiguredEvent(string $eventId): bool
    {
        return hash_equals((string) getenv('EVENT_ID'), $eventId);
    }

    /** The holders by email, or null (logged) if the file cannot be read. */
    private function holdersOrNull(): ?array
    {
        try {
            return $this->loadHolders();
        } catch (\Throwable $e) {
            log_message('error', 'cannot read the attendee or check-in file: ' . $e->getMessage());

            return null;
        }
    }

    private function tokenIsValid(): bool
    {
        $header = $this->request->getHeaderLine('Authorization');
        if (! preg_match('/^Bearer\s+(\S+)$/i', $header, $m)) {
            return false;
        }
        $ok = false;
        // API_TOKENS: comma separated list, so that a token can be replaced without downtime.
        foreach (explode(',', (string) getenv('API_TOKENS')) as $token) {
            $token = trim($token);
            if ($token !== '' && hash_equals($token, $m[1])) {
                $ok = true;
            }
        }

        return $ok;
    }

    /**
     * Email => registration, for the attendee that holds each email.
     * The holder is the earliest order with that email. The others are left out:
     * for them the API answers "not found", as the design says.
     *
     * PROTOTYPE LIMITS: the id is 1001 + the position of the row in the file, so it
     * changes if the export is replaced by one with different rows. Company and
     * consents are not in this export. Check-ins come from the optional check-in
     * file, joined on the barcode.
     */
    private function loadHolders(): array
    {
        $checkins = $this->loadCheckins();
        $path = (string) getenv('ATTENDEES_CSV');
        $file = fopen($path, 'rb');
        if ($file === false) {
            throw new \RuntimeException('cannot open ' . $path);
        }

        $header = fgetcsv($file, null, ',', '"', '');
        if ($header === false || $header === [null]) {
            fclose($file);

            throw new \RuntimeException('empty file');
        }
        $header[0] = preg_replace('/^\xEF\xBB\xBF/', '', (string) $header[0]);
        $col       = array_flip($header);

        foreach ([self::COL_FIRST, self::COL_LAST, self::COL_EMAIL, self::COL_TICKET, self::COL_ORDERED, self::COL_BARCODE] as $name) {
            if (! isset($col[$name])) {
                fclose($file);

                throw new \RuntimeException('missing column: ' . $name);
            }
        }

        $rows     = [];
        $position = 0;

        while (($line = fgetcsv($file, null, ',', '"', '')) !== false) {
            $position++;
            $email = strtolower(trim((string) ($line[$col[self::COL_EMAIL]] ?? '')));
            // The last line of the export is a total, without attendee: skip it.
            $barcode = trim((string) ($line[$col[self::COL_BARCODE]] ?? ''));
            if ($email === '' || $barcode === '') {
                continue;
            }
            $ticket = trim((string) ($line[$col[self::COL_TICKET]] ?? ''));
            $rows[] = [
                'ordered' => (string) ($line[$col[self::COL_ORDERED]] ?? ''),
                'data'    => [
                    'id'              => 1000 + $position,
                    'first_name'      => trim((string) $line[$col[self::COL_FIRST]]),
                    'last_name'       => trim((string) $line[$col[self::COL_LAST]]),
                    'email'           => $email,
                    'company'         => null,
                    'ticket_type'     => $ticket === '' ? null : $ticket,
                    'source'          => 'eventbrite',
                    'privacy_consent' => false,
                    'sponsor_consent' => false,
                    'checked_in'      => isset($checkins[$barcode]),
                    'checked_in_at'   => $checkins[$barcode] ?? null,
                ],
            ];
        }
        fclose($file);

        usort($rows, static fn ($a, $b) => [$a['ordered'], $a['data']['id']] <=> [$b['ordered'], $b['data']['id']]);

        $holders = [];

        foreach ($rows as $row) {
            $holders[$row['data']['email']] ??= $row['data'];
        }

        return $holders;
    }

    /**
     * Barcode => check-in time (RFC 3339 UTC, with "Z"), from the optional file
     * CHECKINS_CSV: header "barcode,checked_in_at", one line per check-in. No file
     * means nobody is checked in. A line that cannot be read makes the whole file
     * an error. If a barcode appears twice, the earliest time is kept.
     */
    private function loadCheckins(): array
    {
        $path = (string) (getenv('CHECKINS_CSV') ?: '/attendees/checkins.csv');
        if (! file_exists($path)) {
            return [];
        }
        $file = fopen($path, 'rb');
        if ($file === false) {
            throw new \RuntimeException('cannot open ' . $path);
        }

        try {
            $header = fgetcsv($file, null, ',', '"', '');
            if ($header === false) {
                return []; // empty file: nobody checked in
            }
            $header[0] = preg_replace('/^\xEF\xBB\xBF/', '', (string) $header[0]);
            if (array_map('trim', $header) !== ['barcode', 'checked_in_at']) {
                throw new \RuntimeException($path . ': the header must be "barcode,checked_in_at"');
            }

            $utc      = new \DateTimeZone('UTC');
            $checkins = [];
            $number   = 1;

            while (($line = fgetcsv($file, null, ',', '"', '')) !== false) {
                $number++;
                if ($line === [null]) {
                    continue; // empty line
                }
                $barcode = trim((string) ($line[0] ?? ''));
                $time    = trim((string) ($line[1] ?? ''));
                if (count($line) !== 2 || $barcode === '') {
                    throw new \RuntimeException($path . ' line ' . $number . ': expected "barcode,checked_in_at"');
                }
                if (! preg_match('/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)$/i', $time)) {
                    throw new \RuntimeException($path . ' line ' . $number . ': checked_in_at is not an RFC 3339 time');
                }
                $at     = new \DateTimeImmutable($time);
                $errors = \DateTimeImmutable::getLastErrors();
                if ($errors !== false && ($errors['warning_count'] > 0 || $errors['error_count'] > 0)) {
                    throw new \RuntimeException($path . ' line ' . $number . ': checked_in_at is not a valid date');
                }
                $at = $at->setTimezone($utc)->format('Y-m-d\TH:i:s\Z');
                if (! isset($checkins[$barcode]) || $at < $checkins[$barcode]) {
                    $checkins[$barcode] = $at;
                }
            }

            return $checkins;
        } finally {
            fclose($file);
        }
    }

    private function error(int $status, string $code, string $message): ResponseInterface
    {
        return $this->response->setStatusCode($status)->setJSON(['code' => $code, 'message' => $message]);
    }
}
