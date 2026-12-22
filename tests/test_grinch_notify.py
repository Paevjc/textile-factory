"""Simulate the optional phone service without credentials or network access."""
import json
import os
import unittest
from unittest.mock import patch

import httpx

from textile.grinch.notify import configured, notify

TOPIC = "TEXTILE_GRINCH_NTFY_TOPIC"
TOKEN = "TEXTILE_GRINCH_NTFY_TOKEN"
SYNTHETIC = "synthetic-test-only-topic_123"


@patch.dict(os.environ, {TOPIC: SYNTHETIC, TOKEN: ""})
class PhoneAlerts(unittest.TestCase):
    def test_absent_or_invalid_settings_never_send(self):
        transport = httpx.MockTransport(lambda _: self.fail("Unexpected request"))
        for key, value in [(TOPIC, ""), (TOPIC, "short"), (TOPIC, "x"*65),
                           (TOPIC, SYNTHETIC+"/another"), (TOKEN, "bad\nheader")]:
            with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}):
                self.assertFalse(configured())
                self.assertFalse(notify(transport=transport))

    def test_fixed_destination_and_generic_payload(self):
        calls = []

        def accept(request):
            calls.append(request)
            return httpx.Response(200)

        for token in ("", "test-only"):
            with self.subTest(authenticated=bool(token)), patch.dict(os.environ, {TOKEN: token}):
                self.assertTrue(configured())
                self.assertTrue(notify(transport=httpx.MockTransport(accept)))
                request = calls[-1]
                self.assertEqual(request.method, "POST")
                self.assertEqual(str(request.url), "https://ntfy.sh/")
                self.assertEqual(request.headers.get("Authorization"), f"Bearer {token}" if token else None)
                self.assertEqual(json.loads(request.content), {
                    "topic": SYNTHETIC,
                    "message": "Grinch mode: An unfamiliar hand may have removed clothing. Check Scan.",
                })
        self.assertEqual(len(calls), 2)

    def test_failure_does_not_retry_or_redirect(self):
        for status in (307, 401, 429, 500, None):
            calls = []

            def fail(request):
                calls.append(request)
                if status is None:
                    raise httpx.ConnectTimeout("Synthetic timeout")
                return httpx.Response(status, headers={"Location": "https://redirect.invalid/"})

            with self.subTest(status=status):
                self.assertFalse(notify(transport=httpx.MockTransport(fail)))
                self.assertEqual(len(calls), 1)
