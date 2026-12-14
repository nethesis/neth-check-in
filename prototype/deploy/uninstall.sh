#!/bin/bash
# Remove the lookup API prototype: Traefik route, unit, container and image.
# The configuration (token, attendee file) and the PHP logs are kept,
# unless --purge is given.
#
#   ./prototype/deploy/uninstall.sh <route name> [--purge]
#
# The route name is the one install.sh used: the first label of the host name.
set -euo pipefail

ROUTE=${1:?usage: $0 <route name> [--purge]}
PURGE=${2:-}
NAME=neth-checkin-prototype

. /var/lib/nethserver/node/state/environment
traefik=$(redis-cli get "node/$NODE_ID/default_instance/traefik" </dev/null)
echo "Deleting route $ROUTE on $traefik"
jq -n --arg i "$ROUTE" '{instance: $i, lets_encrypt_cleanup: true}' |
    api-cli run delete-route --agent "module/$traefik" --data - >/dev/null

systemctl stop "$NAME.service" || true
rm -f "/etc/containers/systemd/$NAME.container"
systemctl daemon-reload
podman rm -f --ignore "$NAME" >/dev/null
podman rmi -f "localhost/$NAME:latest" >/dev/null 2>&1 || true

if [ "$PURGE" = --purge ]; then
    echo "Removing /etc/$NAME and /var/log/$NAME"
    rm -rf /etc/neth-checkin-prototype /var/log/neth-checkin-prototype
else
    echo "Kept /etc/$NAME (token, attendee file) and /var/log/$NAME"
fi
