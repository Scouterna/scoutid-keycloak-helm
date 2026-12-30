#!/usr/bin/env python3
"""Tests for consent-audit.py. Run from the repo root:  python3 scripts/test-consent-audit.py"""

import contextlib
import importlib.util
import io
import os
import unittest
import urllib.error
from unittest import mock

spec = importlib.util.spec_from_file_location("consent_audit", "scripts/consent-audit.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def client(client_id, **fields):
    return {"clientId": client_id, "standardFlowEnabled": True, "consentRequired": False, **fields}


class FakeKeycloak:
    """Answers the calls the script makes and records them."""

    def __init__(self, clients, fail=None):
        self.clients, self.fail, self.calls = clients, fail, []

    def __call__(self, method, url, token=None, form=None):
        self.calls.append((method, url))
        if form:
            return {"access_token": "t"}
        if self.fail:
            raise urllib.error.HTTPError(url, self.fail, "Forbidden", {}, None)
        q = dict(p.split("=") for p in url.partition("?")[2].split("&"))
        first, mx = int(q["first"]), int(q["max"])
        return self.clients[first:first + mx]


def run(fake):
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(audit, "call", fake), mock.patch.dict(os.environ, {"KC_ADMIN_PASSWORD": "x"}), \
            mock.patch("sys.argv", ["consent-audit.py", "--url", "http://kc"]), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = audit.main()
    return rc, out.getvalue(), err.getvalue()


class Audit(unittest.TestCase):
    def test_lists_device_flow_and_ciba_only_clients(self):
        fake = FakeKeycloak([
            client("tv", standardFlowEnabled=False, attributes={"oauth2.device.authorization.grant.enabled": "true"}),
            client("phone", standardFlowEnabled=False, attributes={"oidc.ciba.grant.enabled": "true"}),
            client("off", standardFlowEnabled=False, attributes={"oidc.ciba.grant.enabled": "false"})])
        self.assertEqual(run(fake)[1], "clients with consent off: 2\n  phone\n  tv\n")

    def test_lists_the_browser_clients_that_do_not_ask(self):
        fake = FakeKeycloak([
            client("zeta"), client("alpha", standardFlowEnabled=False, implicitFlowEnabled=True),
            client("asks", consentRequired=True), client("api", bearerOnly=True),
            client("machine", standardFlowEnabled=False), client("account-console")])
        rc, out, _ = run(fake)
        self.assertEqual(rc, 0)
        self.assertEqual(out, "clients with consent off: 2\n  alpha\n  zeta\n")
        self.assertEqual([m for m, _ in fake.calls], ["POST", "GET"], "nothing may be written")

    def test_pages_until_a_short_page(self):
        for total, requests in ((audit.PAGE, 2), (audit.PAGE * 2 + 5, 3)):
            with self.subTest(total=total):
                fake = FakeKeycloak([client(f"c{i}") for i in range(total)])
                self.assertIn(f"consent off: {total}\n", run(fake)[1])
                self.assertEqual(len([u for _, u in fake.calls if "?first=" in u]), requests)

    def test_an_http_error_is_reported(self):
        rc, out, err = run(FakeKeycloak([], fail=403))
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("HTTP 403 for the client list", err)


if __name__ == "__main__":
    unittest.main()
