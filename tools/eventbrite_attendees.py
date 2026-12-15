#!/usr/bin/env python3
"""Download the attendees of an Eventbrite event with the Eventbrite API.

Writes the attendees exactly as the API returns them (profile, answers to the
custom questions, barcodes, status, cancelled/refunded flags), as one JSON
array. Nothing is changed or left out, so the output shows which fields the
real sync can rely on.

The output holds personal data. Write it under data/ (ignored by git), never
commit it and never send it to an outside service.

Usage (from the repository root):

    export EVENTBRITE_TOKEN=...        # private token of the Eventbrite account
    python3 tools/eventbrite_attendees.py --list-events
    python3 tools/eventbrite_attendees.py EVENT_ID data/attendees.json
    python3 tools/eventbrite_attendees.py EVENT_ID > data/attendees.json

The token is read from the environment only and is never printed. Progress and
errors go to stderr. Standard library only.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# EVENTBRITE_API_URL is only for tests against a local fake server.
API = os.environ.get("EVENTBRITE_API_URL", "https://www.eventbriteapi.com/v3")
MAX_RETRIES = 5


def get(path, token, params=None):
    """GET one API page and return the decoded JSON. Retries on 429 and 5xx."""
    url = API + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/json",
    })
    for attempt in range(MAX_RETRIES):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as err:
            if err.code == 429 or err.code >= 500:
                wait = int(err.headers.get("Retry-After") or 2 ** (attempt + 1))
                print(f"HTTP {err.code}, retrying in {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            body = err.read().decode("utf-8", "replace")
            try:
                detail = json.loads(body).get("error_description", body)
            except ValueError:
                detail = body
            sys.exit(f"HTTP {err.code} on {path}: {detail}")
        except urllib.error.URLError as err:
            sys.exit(f"cannot reach {API}: {err.reason}")
    sys.exit(f"giving up on {path} after {MAX_RETRIES} attempts")


def pages(path, key, token, params=None):
    """Yield every item of a paginated list, following the continuation token."""
    params = dict(params or {})
    while True:
        data = get(path, token, params)
        yield from data.get(key, [])
        pagination = data.get("pagination", {})
        if not pagination.get("has_more_items"):
            return
        params["continuation"] = pagination["continuation"]


def list_events(token):
    """Print id, start, status and name of the events of every organization."""
    for org in pages("/users/me/organizations/", "organizations", token):
        print(f"organization {org['id']} {org.get('name', '')}")
        events = pages(f"/organizations/{org['id']}/events/", "events", token,
                       {"order_by": "start_desc"})
        for event in events:
            start = (event.get("start") or {}).get("local", "")
            name = (event.get("name") or {}).get("text", "")
            print(f"  {event['id']}  {start}  {event.get('status', '')}  {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("event_id", nargs="?", help="Eventbrite event id")
    parser.add_argument("output", nargs="?",
                        help="JSON file to write (default: stdout)")
    parser.add_argument("--list-events", action="store_true",
                        help="list the events the token can see, then exit")
    args = parser.parse_args()

    token = os.environ.get("EVENTBRITE_TOKEN", "").strip()
    if not token:
        sys.exit("set EVENTBRITE_TOKEN to the Eventbrite private token")

    if args.list_events:
        list_events(token)
        return
    if not args.event_id:
        parser.error("event_id is required (find it with --list-events)")
    # Create the output folder before downloading, so a bad path fails at once.
    if args.output:
        os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)

    attendees = []
    for attendee in pages(f"/events/{args.event_id}/attendees/", "attendees",
                          token):
        attendees.append(attendee)
        if len(attendees) % 50 == 0:
            print(f"{len(attendees)} attendees...", file=sys.stderr)

    text = json.dumps(attendees, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        with open(args.output, "w", encoding="utf-8") as out:
            out.write(text)
    else:
        sys.stdout.write(text)

    cancelled = sum(1 for a in attendees if a.get("cancelled") or a.get("refunded"))
    questions = sorted({q.get("question", "") for a in attendees
                        for q in a.get("answers", [])})
    print(f"{len(attendees)} attendees ({cancelled} cancelled or refunded)",
          file=sys.stderr)
    print(f"custom questions: {questions or 'none'}", file=sys.stderr)


if __name__ == "__main__":
    main()
