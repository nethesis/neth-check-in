<?php

namespace App\Controllers;

use CodeIgniter\HTTP\ResponseInterface;

/**
 * Quick prototype of GET /api/v1/registrations and /api/v1/registrations/all
 * (see openapi.yaml).
 * It reads the attendee JSON of the Eventbrite API (as written by
 * tools/eventbrite_attendees.py) on every call. No database.
 */
class Registrations extends BaseController
{
    // Eventbrite custom questions, matched by id (the text can be reworded).
    private const Q_ROLE      = '324124247';
    private const Q_VAT       = '324124248';
    private const Q_PRIVACY   = '324896668';
    private const Q_PHOTO     = '324896716';
    private const Q_MARKETING = '324896743';
    private const Q_SPONSOR   = '324896768';

    // The only answer that means "yes" for each consent question.
    private const CONSENT_YES = [
        self::Q_PRIVACY   => 'Sì',
        self::Q_PHOTO     => 'Autorizzo',
        self::Q_MARKETING => 'Autorizzo',
        self::Q_SPONSOR   => 'Acconsento',
    ];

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
        $list = array_values(array_filter($holders, static fn ($r) => $r !== null));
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
     * Email => registration, for the attendee that holds each email, or null
     * when the holder is cancelled. The holder is the earliest attendee with
     * that email, by (created, id). A cancelled holder keeps the email and
     * nobody else is promoted: the API answers "not found", as the design says.
     *
     * PROTOTYPE LIMITS: the id is 1000 + the rank of the attendee among all the
     * attendees of the file by (created, id), so it stays the same while
     * attendees are only added. Check-ins come from the optional check-in file,
     * joined on the barcode.
     */
    private function loadHolders(): array
    {
        $checkins = $this->loadCheckins();
        $path     = (string) (getenv('ATTENDEES_JSON') ?: '/attendees/attendees.json');
        $text     = file_get_contents($path);
        if ($text === false) {
            throw new \RuntimeException('cannot open ' . $path);
        }
        $attendees = json_decode($text, true, 64, JSON_THROW_ON_ERROR);
        // "{}" also decodes to an empty PHP list: check the JSON itself.
        if (! str_starts_with(ltrim($text), '[') || ! is_array($attendees) || ! array_is_list($attendees)) {
            throw new \RuntimeException($path . ': not a JSON array');
        }
        foreach ($attendees as $a) {
            if (! is_array($a) || ! isset($a['id'], $a['created'])) {
                throw new \RuntimeException($path . ': an attendee has no id or created');
            }
        }
        usort($attendees, static fn ($a, $b) => [(string) $a['created'], (int) $a['id']] <=> [(string) $b['created'], (int) $b['id']]);

        $holders = [];

        foreach ($attendees as $rank => $a) {
            $profile = is_array($a['profile'] ?? null) ? $a['profile'] : [];
            $email   = strtolower(trim((string) ($profile['email'] ?? '')));
            if ($email === '' || array_key_exists($email, $holders)) {
                continue; // no email, or the email is held by an earlier attendee
            }
            if ($this->isCancelled($a)) {
                $holders[$email] = null;

                continue;
            }
            $answers = [];

            foreach (is_array($a['answers'] ?? null) ? $a['answers'] : [] as $q) {
                if (is_array($q) && isset($q['question_id']) && array_key_exists('answer', $q)) {
                    $answers[(string) $q['question_id']] = trim((string) $q['answer']);
                }
            }
            $consent = static fn (string $q) => ($answers[$q] ?? null) === self::CONSENT_YES[$q];
            $barcode = $this->textOrNull($a['barcodes'][0]['barcode'] ?? null);

            $holders[$email] = [
                'id'                     => 1001 + $rank,
                'first_name'             => trim((string) ($profile['first_name'] ?? '')),
                'last_name'              => trim((string) ($profile['last_name'] ?? '')),
                'email'                  => $email,
                'company'                => $this->textOrNull($profile['company'] ?? null),
                'company_role'           => $this->textOrNull($answers[self::Q_ROLE] ?? null),
                'vat_number'             => $this->textOrNull($answers[self::Q_VAT] ?? null),
                'ticket_type'            => $this->textOrNull($a['ticket_class_name'] ?? null),
                'source'                 => 'eventbrite',
                'privacy_consent'        => $consent(self::Q_PRIVACY),
                'sponsor_consent'        => $consent(self::Q_SPONSOR),
                'photo_consent'          => $consent(self::Q_PHOTO),
                'marketing_consent'      => $consent(self::Q_MARKETING),
                'registered_at'          => (string) $a['created'],
                'eventbrite_attendee_id' => (string) $a['id'],
                'eventbrite_order_id'    => $this->textOrNull($a['order_id'] ?? null),
                'eventbrite_barcode'     => $barcode,
                'checked_in'             => $barcode !== null && isset($checkins[$barcode]),
                'checked_in_at'          => $barcode === null ? null : ($checkins[$barcode] ?? null),
            ];
        }

        return $holders;
    }

    /** Cancelled, refunded, or no longer attending on Eventbrite. */
    private function isCancelled(array $a): bool
    {
        return ! empty($a['cancelled']) || ! empty($a['refunded'])
            || in_array($a['status'] ?? '', ['Not Attending', 'Deleted'], true);
    }

    /** Trimmed text, or null when missing or empty. */
    private function textOrNull(mixed $value): ?string
    {
        if (! is_scalar($value)) {
            return null;
        }
        $value = trim((string) $value);

        return $value === '' ? null : $value;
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
