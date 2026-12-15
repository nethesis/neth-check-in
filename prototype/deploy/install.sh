#!/bin/bash
# Install the lookup API prototype on a NethServer 8 node, as a rootful Podman
# Quadlet service published by Traefik with HTTPS. Run as root from a copy of
# openapi.yaml and the prototype directory, laid out as in the repository.
# It can be run again: it keeps the token, the attendee file and the route,
# and restarts the service only when the image or the unit changed.
#
#   ./prototype/deploy/install.sh checkin.example.com [port]
#
# Variables: ROUTE (Traefik route name, default: first label of the host name),
# DATA (sample attendee JSON, used only when no attendee file exists yet; the
# sample check-ins are added only when the attendee file is the sample),
# SPEC_DIR (directory of openapi.yaml, default: the parent of the prototype
# directory, as in the repository).
set -euo pipefail

HOST=${1:?usage: $0 <host name> [localhost port]}
PORT=${2:-18080}
ROUTE=${ROUTE:-${HOST%%.*}}
NAME=neth-checkin-prototype
IMAGE=localhost/$NAME:latest
CONF=/etc/$NAME
LOGS=/var/log/$NAME
UNIT=/etc/containers/systemd/$NAME.container
DEPLOY=$(cd "$(dirname "$0")" && pwd)
SRC=$(dirname "$DEPLOY")
DATA=${DATA:-$SRC/attendees.sample.json}
SPEC_DIR=${SPEC_DIR:-$(dirname "$SRC")}

if [ ! -f "$SPEC_DIR/openapi.yaml" ]; then
    echo "ERROR: $SPEC_DIR/openapi.yaml not found: set SPEC_DIR to its directory" >&2
    exit 1
fi
echo "Building $IMAGE"
podman build -q --build-context spec="$SPEC_DIR" -t "$IMAGE" -f "$SRC/Containerfile" "$SRC" >/dev/null

install -d -m 0700 "$CONF"
install -d -m 0755 "$CONF/attendees" "$LOGS"
if [ ! -e "$CONF/env" ]; then
    echo "Creating $CONF/env with a new token"
    (umask 077; sed "s/^API_TOKENS=.*/API_TOKENS=$(openssl rand -hex 32)/" "$DEPLOY/env.example" > "$CONF/env")
fi
chmod 0600 "$CONF/env"
if [ ! -e "$CONF/attendees/attendees.json" ]; then
    echo "Installing $DATA as the attendee file"
    install -m 0644 "$DATA" "$CONF/attendees/attendees.json"
    # Check-ins left from the old CSV export do not match the new barcodes.
    if [ -e "$CONF/attendees/checkins.csv" ]; then
        echo "Moving the old check-ins to $CONF/attendees/checkins.csv.old"
        mv "$CONF/attendees/checkins.csv" "$CONF/attendees/checkins.csv.old"
    fi
fi
if [ -e "$CONF/attendees/attendees.csv" ]; then
    echo "NOTE: $CONF/attendees/attendees.csv is no longer read and can be removed"
fi
# The sample check-ins go only with the sample attendees, never with real data.
if [ ! -e "$CONF/attendees/checkins.csv" ] &&
    cmp -s "$CONF/attendees/attendees.json" "$SRC/attendees.sample.json"; then
    echo "Installing the sample check-ins"
    install -m 0644 "$SRC/checkins.sample.csv" "$CONF/attendees/checkins.csv"
fi

restart=no
unit=$(sed "s/127\.0\.0\.1:18080:/127.0.0.1:$PORT:/" "$DEPLOY/$NAME.container")
if [ "$unit" != "$(cat "$UNIT" 2>/dev/null)" ]; then
    echo "Installing $UNIT"
    printf '%s\n' "$unit" > "$UNIT"
    restart=yes
fi
systemctl daemon-reload
if [ "$(podman image inspect -f '{{.Id}}' "$IMAGE")" != "$(podman container inspect -f '{{.Image}}' "$NAME" 2>/dev/null)" ]; then
    restart=yes
fi
if [ "$restart" = yes ]; then
    echo "Restarting $NAME.service"
    systemctl restart "$NAME.service"
else
    systemctl start "$NAME.service"
fi
for _ in $(seq 30); do
    curl -fs -o /dev/null "http://127.0.0.1:$PORT/healthz" && break
    sleep 1
done
curl -fs -o /dev/null "http://127.0.0.1:$PORT/healthz" || { echo "ERROR: no answer on 127.0.0.1:$PORT" >&2; exit 1; }

# Traefik route. A Let's Encrypt certificate is requested only if the name resolves.
. /var/lib/nethserver/node/state/environment
traefik=$(redis-cli get "node/$NODE_ID/default_instance/traefik" </dev/null)
lets_encrypt=true
if ! getent hosts "$HOST" >/dev/null; then
    echo "WARNING: $HOST does not resolve: route created without Let's Encrypt" >&2
    lets_encrypt=false
fi
echo "Setting route $ROUTE on $traefik: https://$HOST -> http://127.0.0.1:$PORT"
jq -n --arg i "$ROUTE" --arg h "$HOST" --arg u "http://127.0.0.1:$PORT" --argjson le "$lets_encrypt" \
    '{instance: $i, url: $u, host: $h, path: null, lets_encrypt: $le, http2https: true, user_created: true}' |
    api-cli run set-route --agent "module/$traefik" --data - >/dev/null

echo "Done. Token: $CONF/env. Check: curl https://$HOST/healthz"
