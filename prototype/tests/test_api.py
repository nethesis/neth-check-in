#!/usr/bin/env python3
"""Black-box tests of the lookup API prototype, on the invented fixture.

Run them with run.sh, which starts the container. Environment:
BASE_URL (e.g. http://127.0.0.1:18081), TOKEN (accepted bearer token) and
DATA_DIR (host directory mounted on /attendees, writable by the tests).
"""

import json
import os
import shutil
import unittest
import urllib.error
import urllib.parse
import urllib.request

BASE_URL = os.environ["BASE_URL"]
TOKEN = os.environ["TOKEN"]
DATA_DIR = os.environ["DATA_DIR"]
EVENT_ID = "med2027"


def call(path, **params):
    """GET path with the token; return (status, decoded JSON body)."""
    params["event_id"] = EVENT_ID
    url = BASE_URL + path + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + TOKEN})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as err:
        with err:
            return err.code, json.load(err)


def lookup(email):
    return call("/api/v1/registrations", email=email)


class RegistrationsTest(unittest.TestCase):

    def found(self, email):
        status, body = lookup(email)
        self.assertEqual(status, 200, body)
        return body

    def test_list_ids(self):
        status, body = call("/api/v1/registrations/all")
        self.assertEqual(status, 200, body)
        self.assertEqual([r["id"] for r in body["registrations"]], [1001, 1002, 1008, 1009])

    def test_full_record(self):
        self.assertEqual(self.found("anna.verdi@example.com"), {
            "id": 1002,
            "first_name": "Anna",
            "last_name": "Verdi",
            "email": "anna.verdi@example.com",
            "company": "Example Srl",
            "company_role": "Tecnico",
            "vat_number": "01234567890",
            "ticket_type": "Meeting Eroi Digitali",
            "source": "eventbrite",
            "privacy_consent": True,
            "sponsor_consent": True,
            "photo_consent": True,
            "marketing_consent": True,
            "registered_at": "2026-11-01T09:00:00Z",
            "eventbrite_attendee_id": "30000000001",
            "eventbrite_order_id": "O1",
            "eventbrite_barcode": "B1",
            "checked_in": False,
            "checked_in_at": None,
        })

    def test_no_answers(self):
        body = self.found("MARCO.NERI@example.org")
        self.assertEqual(body["id"], 1001)
        self.assertEqual(body["email"], "marco.neri@example.org")
        self.assertIsNone(body["company"])
        self.assertIsNone(body["company_role"])
        self.assertIsNone(body["vat_number"])
        for consent in ("privacy_consent", "sponsor_consent", "photo_consent", "marketing_consent"):
            self.assertIs(body[consent], False, consent)

    def test_negative_consents(self):
        body = self.found("luca.rosa@example.com")
        self.assertEqual(body["company"], "Sample Spa")
        self.assertIsNone(body["vat_number"])
        self.assertIs(body["privacy_consent"], True)
        self.assertIs(body["photo_consent"], False)
        self.assertIs(body["marketing_consent"], False)
        self.assertIs(body["sponsor_consent"], False)
        self.assertIs(body["checked_in"], True)
        self.assertEqual(body["checked_in_at"], "2027-02-26T08:41:07Z")

    def test_later_same_email_hidden(self):
        body = self.found("anna.verdi@example.com")
        self.assertEqual(body["id"], 1002)
        self.assertIs(body["checked_in"], False)  # B3 belongs to the later attendee

    def test_cancelled_404(self):
        for email in ("paolo.gialli@example.net", "sara.blu@example.com"):
            status, body = lookup(email)
            self.assertEqual(status, 404, email)
            self.assertEqual(body["code"], "not_found")

    def test_no_barcode(self):
        body = self.found("nadia.viola@example.com")
        self.assertIsNone(body["eventbrite_barcode"])
        self.assertIs(body["checked_in"], False)

    def test_object_file_gives_500(self):
        self.replace_file_and_expect_500("{}")

    def test_malformed_file_gives_500(self):
        self.replace_file_and_expect_500("[{")

    def replace_file_and_expect_500(self, text):
        path = os.path.join(DATA_DIR, "attendees.json")
        backup = path + ".bak"
        shutil.copy(path, backup)
        try:
            with open(path, "w") as f:
                f.write(text)
            self.assertEqual(call("/api/v1/registrations/all")[0], 500)
            self.assertEqual(lookup("anna.verdi@example.com")[0], 500)
        finally:
            os.replace(backup, path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
