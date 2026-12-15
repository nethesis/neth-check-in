#!/bin/bash
# Build the prototype image, serve the invented fixture and run the API tests.
# Usage (from anywhere): prototype/tests/run.sh
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
PROTO=$(dirname "$HERE")
NAME=neth-checkin-prototype-test
PORT=18081
TOKEN=test-token
DATA=$(mktemp -d)

cleanup() {
    podman rm -f "$NAME" >/dev/null 2>&1 || true
    rm -rf "$DATA"
}
trap cleanup EXIT

podman build -q --build-context spec="$PROTO/.." -t "$NAME" -f "$PROTO/Containerfile" "$PROTO" >/dev/null
cp "$HERE/attendees.fixture.json" "$DATA/attendees.json"
cp "$HERE/checkins.fixture.csv" "$DATA/checkins.csv"
chmod 0755 "$DATA"

podman rm -f "$NAME" >/dev/null 2>&1 || true
podman run -d --name "$NAME" -p "127.0.0.1:$PORT:80" \
    -e API_TOKENS="$TOKEN" -e EVENT_ID=med2027 \
    -v "$DATA:/attendees:ro,Z" "$NAME" >/dev/null

for _ in $(seq 60); do
    curl -fs "http://127.0.0.1:$PORT/healthz" >/dev/null && break
    sleep 1
done

BASE_URL="http://127.0.0.1:$PORT" TOKEN="$TOKEN" DATA_DIR="$DATA" \
    python3 -I "$HERE/test_api.py"
