# Deployment on a NethServer 8 node

The prototype runs as a rootful Podman container under systemd (Quadlet). It
listens only on `127.0.0.1:18080`; the NS8 Traefik publishes it with HTTPS and a
Let's Encrypt certificate. The examples use `checkin.example.com`.

## What is installed, and where

| Path | What |
| --- | --- |
| `/root/neth-check-in/` | source, with the repository layout: `openapi.yaml` and `prototype/` (with this `deploy/`) |
| `/etc/containers/systemd/neth-checkin-prototype.container` | the unit ([`neth-checkin-prototype.container`](neth-checkin-prototype.container)); systemd generates `neth-checkin-prototype.service` from it |
| `/etc/neth-checkin-prototype/env` | `EVENT_ID` and `API_TOKENS` (root only, mode 0600), see [`env.example`](env.example) |
| `/etc/neth-checkin-prototype/attendees/attendees.json` | the attendees from the Eventbrite API, read on every call |
| `/etc/neth-checkin-prototype/attendees/checkins.csv` | optional check-ins (`barcode,checked_in_at`), read on every call |
| `/var/log/neth-checkin-prototype/` | PHP (CodeIgniter) error log |
| image `localhost/neth-checkin-prototype:latest` | built on the node |
| Traefik route `checkin` | `https://checkin.example.com` → `http://127.0.0.1:18080`, HTTP redirected to HTTPS |

The service starts at boot (`WantedBy=multi-user.target`) and restarts if it
stops. `systemctl is-enabled` says `generated`: that is normal for Quadlet.

## Install

As root on the node, from a copy of `openapi.yaml` and of the `prototype/`
directory with the repository layout. Copy only these: the repository root also
holds files with personal data.

```bash
# from the repository root, on your machine
ssh root@node.example.com mkdir -p /root/neth-check-in
scp -r openapi.yaml prototype root@node.example.com:/root/neth-check-in/
ssh root@node.example.com
cd /root/neth-check-in
./prototype/deploy/install.sh checkin.example.com   # optional 2nd argument: localhost port, default 18080
```

The host name must already resolve to the node, otherwise the route is created
without Let's Encrypt. The script builds the image with

```bash
podman build --build-context spec=/root/neth-check-in -t localhost/neth-checkin-prototype:latest \
  -f prototype/Containerfile prototype
```

so that `openapi.yaml` is copied into the image from its only copy; set
`SPEC_DIR=...` if it is elsewhere. Then it creates
`/etc/neth-checkin-prototype/env` with a new token if it does not exist,
installs `../attendees.sample.json` if there is no attendee file yet, installs and
starts the unit, and adds the route with:

```bash
api-cli run set-route --agent module/traefik1 --data '{"instance": "checkin",
  "url": "http://127.0.0.1:18080", "host": "checkin.example.com", "path": null,
  "lets_encrypt": true, "http2https": true, "user_created": true}'
```

Run it again after a change to the code or to `openapi.yaml`: it rebuilds the
image and restarts the service only if the image or the unit changed. It keeps the token, the attendee file and
the route. The route name is the first label of the host name; set `ROUTE=...`
to change it. Pick a port outside 20000-45000, the range NS8 gives to modules.

## Start, stop, status

```bash
systemctl start neth-checkin-prototype
systemctl stop neth-checkin-prototype
systemctl restart neth-checkin-prototype
systemctl status neth-checkin-prototype
```

## Logs

```bash
journalctl -u neth-checkin-prototype -f        # web server (FrankenPHP/Caddy)
tail -f /var/log/neth-checkin-prototype/*.log   # PHP errors, e.g. the attendee file cannot be read
```

## Replace the attendee file

By default the node serves `prototype/attendees.sample.json`: about 200 invented
attendees in the shape of the Eventbrite API, with the invented check-ins of
`prototype/checkins.sample.csv`. To regenerate both, from the repository root:
`python3 prototype/tools/make_sample.py prototype/attendees.sample.json prototype/checkins.sample.csv`.

The files are read on every call: no restart is needed. To serve real data,
download it with the Eventbrite private token, copy it straight to its place, and
remove the sample check-ins: they belong to the sample only.

```bash
# on your machine, from the repository root
export EVENTBRITE_TOKEN=...
python3 tools/eventbrite_attendees.py <EVENT_ID> data/attendees.json
scp data/attendees.json root@node.example.com:/etc/neth-checkin-prototype/attendees/attendees.json
ssh root@node.example.com rm -f /etc/neth-checkin-prototype/attendees/checkins.csv
```

### Upgrade from the CSV version

Earlier versions read `attendees.csv`. On such a node, `install.sh` installs the
sample JSON next to it, moves the old `checkins.csv` to `checkins.csv.old` (its
barcodes belong to the old file), installs the sample check-ins, and says that
`attendees.csv` can be removed. It deletes nothing.

Without `checkins.csv` nobody is checked in. To simulate a check-in by hand, add a
line with the barcode of the attendee (`barcodes[0].barcode`) and a time in
RFC 3339; remove the line to undo it:

```bash
echo '1000380834420000634716001,2027-02-26T08:41:07Z' >> /etc/neth-checkin-prototype/attendees/checkins.csv
```

A line that cannot be read makes the API answer 500 until it is fixed; the PHP
log says which line.

`scp` and `rsync` to that path both work. Do not `mv` a file there from another
directory of the node: it keeps its SELinux label and the API answers 500
(`Permission denied` in the PHP log). To fix it, run
`systemctl restart neth-checkin-prototype` (it relabels the directory) or
`chcon -t container_file_t /etc/neth-checkin-prototype/attendees/attendees.json`.
Do not use `restorecon`: it sets the default `/etc` label, which the container
cannot read either.

## Token

```bash
grep API_TOKENS /etc/neth-checkin-prototype/env     # read it
```

To change it, edit `API_TOKENS` (several tokens separated by commas are all
accepted, so a new token can be added before the old one is removed), then
`systemctl restart neth-checkin-prototype`.

## Check that it answers

```bash
curl https://checkin.example.com/healthz                      # 200 ok
curl https://checkin.example.com/openapi.yaml                 # the API contract, no token
TOKEN=$(sed -n 's/^API_TOKENS=//p' /etc/neth-checkin-prototype/env | cut -d, -f1)
curl -H "Authorization: Bearer $TOKEN" \
  "https://checkin.example.com/api/v1/registrations?email=mario.rossi%40example.com&event_id=med2027"
curl -H "Authorization: Bearer $TOKEN" \
  "https://checkin.example.com/api/v1/registrations/all?event_id=med2027"   # all, ordered by id
curl -I http://checkin.example.com/healthz                    # 301 to https
curl http://127.0.0.1:18080/healthz                           # on the node, without Traefik
```

## Remove

```bash
cd /root/neth-check-in
./prototype/deploy/uninstall.sh checkin            # route, unit, container, image; keeps the config and logs
./prototype/deploy/uninstall.sh checkin --purge    # also removes /etc/neth-checkin-prototype and /var/log/neth-checkin-prototype
cd / && rm -rf /root/neth-check-in
```
