#!/usr/bin/env python3
"""List the clients that do not ask users for consent.

The chart's client policy (scoutid-config/06-client-policies.yaml) switches "Consent required"
on when a client is created. After that the client's own switch is the only setting. This is
the overview of where it is off, to compare with what the ScoutID admins decided: switched off
by someone, or a client that existed before the policy or was imported past it. It changes
nothing.

  KC_ADMIN_PASSWORD=... scripts/consent-audit.py --url https://id.example.se

Listed are clients with any login a user takes part in: the browser flows, the device
authorization grant and CIBA. Not listed: Keycloak's built-in clients, bearer-only clients, and
clients with none of those (only client_credentials/direct grant; consent is not part of them).

Exit status: 0 listed, 2 error. Python 3 standard library only. Never prints secrets.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


def call(method, url, token=None, form=None):
    data = urllib.parse.urlencode(form).encode() if form else None
    req = urllib.request.Request(url, data=data, method=method)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


PAGE = 100
# client attributes that switch on the other grants in which a user takes part
USER_GRANT_ATTRIBUTES = ("oauth2.device.authorization.grant.enabled", "oidc.ciba.grant.enabled")
BUILTIN_CLIENTS = {"account", "account-console", "admin-cli", "broker", "realm-management", "security-admin-console"}


def all_clients(admin, token):
    """Every client, page by page, until a page comes back short."""
    clients = []
    while True:
        page = call("GET", f"{admin}?first={len(clients)}&max={PAGE}", token)
        clients += page
        if len(page) < PAGE:
            return clients


def asks_nobody(c):
    """A client that users log in to, without being asked."""
    attributes = c.get("attributes") or {}
    return (c["clientId"] not in BUILTIN_CLIENTS
            and not c.get("bearerOnly")
            and bool(c.get("standardFlowEnabled") or c.get("implicitFlowEnabled")
                     or any(attributes.get(a) == "true" for a in USER_GRANT_ATTRIBUTES))
            and not c.get("consentRequired"))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--url", required=True, help="Keycloak base URL, e.g. https://id.example.se")
    ap.add_argument("--realm", default="scoutid")
    ap.add_argument("--admin-user", default="admin", help="master-realm admin (default admin)")
    ap.add_argument("--admin-password-env", default="KC_ADMIN_PASSWORD",
                    help="environment variable holding the admin password (default KC_ADMIN_PASSWORD)")
    args = ap.parse_args()

    password = os.environ.get(args.admin_password_env)
    if not password:
        print(f"set {args.admin_password_env}", file=sys.stderr)
        return 2
    base = args.url.rstrip("/")
    what = "the admin token"
    try:
        token = call("POST", f"{base}/realms/master/protocol/openid-connect/token", form={
            "grant_type": "password", "client_id": "admin-cli",
            "username": args.admin_user, "password": password})["access_token"]
        what = "the client list"
        clients = all_clients(f"{base}/admin/realms/{urllib.parse.quote(args.realm)}/clients", token)
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code} for {what}", file=sys.stderr)
        return 2
    except urllib.error.URLError as e:
        print(f"cannot reach Keycloak: {e.reason}", file=sys.stderr)
        return 2
    off = sorted(c["clientId"] for c in clients if asks_nobody(c))
    print(f"clients with consent off: {len(off)}")
    for client_id in off:
        print(f"  {client_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
