# Lookup API prototype

A quick prototype of the API in [`../openapi.yaml`](../openapi.yaml), so that the
vendor can start to integrate. It is **not** the real application: CodeIgniter 4 on
FrankenPHP, one container, no database. It reads an Eventbrite CSV export on
every call.

## Run

To run it as a service on a NethServer 8 node, see [deploy/README.md](deploy/README.md).

From this directory. The image also serves the API contract, copied from its only
copy at the repository root through a named build context:

```bash
podman build --build-context spec=.. -t neth-checkin-prototype -f Containerfile .
```

Plain HTTP, for a test on your machine:

```bash
podman run -d --name neth-checkin-prototype -p 8080:80 \
  -e API_TOKENS="$(openssl rand -hex 32)" \
  -e EVENT_ID=med2027 \
  -v /path/to/export.csv:/attendees/attendees.csv:ro,Z \
  neth-checkin-prototype
```

HTTPS on a public server. The host name must already point to the server, and ports
80 and 443 must be reachable: the certificate is requested by itself at start.

```bash
podman run -d --name neth-checkin-prototype \
  -p 80:80 -p 443:443 -p 443:443/udp \
  -e SERVER_NAME=checkin.example.com \
  -e API_TOKENS="$(openssl rand -hex 32)" \
  -e EVENT_ID=med2027 \
  -v /path/to/export.csv:/attendees/attendees.csv:ro,Z \
  -v neth-checkin-caddy:/data \
  neth-checkin-prototype
```

The volume on `/data` keeps the certificate between restarts. As a normal user,
podman cannot publish ports below 1024: run it as root, or lower
`net.ipv4.ip_unprivileged_port_start`.

Read the token back with `podman exec neth-checkin-prototype printenv API_TOKENS`.

The CSV holds personal data: mount it, never copy it into the image or the repository.

| Variable | Default | Meaning |
| --- | --- | --- |
| `API_TOKENS` | none: every call is refused | accepted bearer tokens, separated by commas |
| `EVENT_ID` | `med2027` | value accepted as `event_id` |
| `ATTENDEES_CSV` | `/attendees/attendees.csv` | path of the Eventbrite export |
| `CHECKINS_CSV` | `/attendees/checkins.csv` | path of the optional check-in file |
| `SERVER_NAME` | `:80` (plain HTTP) | public host name, to turn HTTPS on |

## Try

```bash
curl -H "Authorization: Bearer <token>" \
  "http://localhost:8080/api/v1/registrations?email=mario.rossi%40example.com&event_id=med2027"
# all the registrations, ordered by id: {"registrations": [...]}
curl -H "Authorization: Bearer <token>" \
  "http://localhost:8080/api/v1/registrations/all?event_id=med2027"
```

`GET /healthz` answers `ok` without a token. `GET /openapi.yaml` returns the API
contract (`application/yaml`) without a token:

```bash
curl http://localhost:8080/openapi.yaml
```

## Limits

- **The `id` is not final.** It is 1001 plus the position of the row in the file. It
  changes if the export is replaced. Do not print it and do not keep it.
- `company` is always `null` and both consents are always `false`: this export does
  not carry them.
- There is no desk. Check-ins come from an optional second file, `CHECKINS_CSV`,
  with the header `barcode,checked_in_at` and one line per check-in: the "Numero
  codice a barre" of the attendee and a time in RFC 3339, e.g.
  `1000221315720000368856001,2027-02-26T08:41:07Z`. Without the file nobody is
  checked in. Append a line to simulate a check-in and remove it to undo it; no
  restart is needed. A line that cannot be read gives 500. The check-ins in
  `checkins.sample.csv` are invented and go with `attendees.sample.csv` only.
- Sample data: `attendees.sample.csv` and `checkins.sample.csv`, made by
  `python3 tools/make_sample.py attendees.sample.csv checkins.sample.csv`.
- No walk-ins, no cancelled attendees.
- An email used by several attendees answers with the earliest order only.
- No rate limit (`429`) and no list of allowed addresses (`403`).
- The container runs as root.
- To load new data, overwrite the mounted file in place (`cp`, `scp`). No restart
  is needed. A file replaced by rename is not seen through a single-file mount:
  mount its directory instead, as [deploy/](deploy/) does.
