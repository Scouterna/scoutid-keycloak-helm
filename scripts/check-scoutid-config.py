#!/usr/bin/env python3
"""Check that the bundled ScoutID realm config survives Helm templating intact.

Reads `helm template` output on stdin. Exits non-zero on any failure, and prints
GitHub Actions error annotations so failures surface on the workflow run.

The claim check is the important one: keycloak-config-cli manages client scopes in
FULL state, so a mapper that is not re-declared is deleted. A config missing the
standard Keycloak mappers imports successfully and silently strips
preferred_username / given_name / family_name / email from every token.
"""

import json
import pathlib
import sys

import yaml

REQUIRED_CLAIMS = {
    "preferred_username",
    "given_name",
    "family_name",
    "email",
    "phone_number",
    "scoutnet_member_no",
    "memberships",
    "primary_group_no",
    "primary_group_name",
    "group_emails_json",
    "project_roles",
    "scoutid_relation",
}

# the post login flow of identity providers
POST_BROKER_FLOW = "ScoutID post broker login"
EXPECTED_POST_BROKER = ["scoutid-freshness-check"]
# client policy executor of the provider JAR: keeps the data in refreshed tokens fresh
FRESHNESS_EXECUTOR = "scoutid-data-freshness"
# the security level scopes the provider reads, and the freshness window of the standard level
LEVEL_SCOPES = {"scoutid-level-low", "scoutid-level-high"}
STANDARD_FRESHNESS_MINUTES = 60
# client policy executor of the provider JAR: switches consent on when a client is created
CONSENT_EXECUTOR = "scoutid-consent-on-create"
# The one browser flow, in order: the provider JAR's authenticators around Keycloak's kc_idp_hint redirector.
FLOW = "ScoutID login"
EXPECTED_EXECUTIONS = ["scoutid-account-chooser", "identity-provider-redirector", "scoutid-password-account"]
GUARDIAN_SCOPE = "scoutid-guardian-login"

MASTER_ALLOWED = {"realm", "bruteForceProtected", "adminEventsEnabled", "adminEventsDetailsEnabled", "attributes"}
MASTER_ATTRIBUTES = {"adminEventsExpiration"}


def error(msg):
    print(f"::error::{msg}")


def check_schema_enum(realm):
    """The schema pins scoutid.realm to the realm the bundled config targets.

    Those are two separate files, so a realm rename could leave them disagreeing —
    the schema would then reject the very value the config actually uses.
    """

    path = pathlib.Path(__file__).resolve().parent.parent / "charts/scoutid-keycloak/values.schema.json"
    if not path.exists():
        error(f"values.schema.json not found at {path}")
        return False
    schema = json.loads(path.read_text())
    enum = schema["properties"]["scoutid"]["properties"]["realm"].get("enum")
    if enum is None:
        print("ok: scoutid.realm has no enum to check")
        return True
    if sorted(enum) != sorted(["", realm]):
        error(
            f"values.schema.json pins scoutid.realm to {enum}, but the bundled "
            f"config targets realm {realm!r}; update the schema enum"
        )
        return False
    print(f"ok: schema enum matches the bundled realm ({realm})")
    return True


def check_sessions(realm, clients):
    """Session limits: decisions S4-S6 of docs/sessions-and-freshness.md in scoutid-keycloak."""
    minutes = 60
    day = 24 * 60 * minutes
    want = {
        "ssoSessionIdleTimeout": STANDARD_FRESHNESS_MINUTES * 60,       # S4: no key, no longer
        "ssoSessionMaxLifespan": STANDARD_FRESHNESS_MINUTES * 60,
        "ssoSessionIdleTimeoutRememberMe": 30 * day,                    # S5
        "ssoSessionMaxLifespanRememberMe": 30 * day,
        "offlineSessionIdleTimeout": 30 * day,                          # S6
        "offlineSessionMaxLifespanEnabled": True,
    }
    off = {k: realm.get(k) for k, v in want.items() if realm.get(k) != v}
    ok = True
    if off:
        error(f"01-realm.yaml session limits differ from the decisions: {off}")
        ok = False
    if not 60 * day <= realm.get("offlineSessionMaxLifespan", 0) <= 90 * day:
        error("offlineSessionMaxLifespan must be 60 to 90 days")
        ok = False
    defaults = list(realm.get("defaultDefaultClientScopes", []))
    for client in clients:
        defaults += client.get("defaultClientScopes", [])
    if "offline_access" in defaults:
        error("offline_access must stay opt-in, never a default client scope")
        ok = False
    return ok


def check_freshness(data):
    """Data freshness: the class scopes and minutes exist, and every client gets the refresh check."""
    ok = True
    attributes = yaml.safe_load(data["01-realm.yaml"]).get("attributes", {})
    minutes = [int(attributes.get(f"scoutid.freshness.{c}.minutes", 0)) for c in ("high", "standard", "low")]
    if not (0 < minutes[0] <= minutes[1] == STANDARD_FRESHNESS_MINUTES <= minutes[2]):
        error(f"freshness minutes must be high <= standard ({STANDARD_FRESHNESS_MINUTES}) <= low, got {minutes}")
        ok = False
    scopes = {s["name"] for s in yaml.safe_load(data["03-scopes.yaml"])["clientScopes"]}
    if LEVEL_SCOPES - scopes:
        error(f"security level scopes missing: {sorted(LEVEL_SCOPES - scopes)}")
        ok = False
    policies = yaml.safe_load(data.get("06-client-policies.yaml", "{}")) or {}
    profiles = {p["name"]: p for p in policies.get("clientProfiles", {}).get("profiles", [])}
    applied = any(
        p.get("enabled")
        and [c["condition"] for c in p["conditions"]] == ["any-client"]
        and FRESHNESS_EXECUTOR in [e["executor"] for n in p["profiles"] for e in profiles.get(n, {}).get("executors", [])]
        for p in policies.get("clientPolicies", {}).get("policies", []))
    if not applied:
        error(f"06-client-policies.yaml must apply the executor {FRESHNESS_EXECUTOR} to any client")
        ok = False
    cap = [int(attributes.get(f"scoutid.freshness.{c}.cap.minutes", -1)) for c in ("high", "standard", "low")]
    if not (0 <= cap[0] <= cap[1] <= cap[2]):
        error(f"freshness caps must be set, high <= standard <= low, got {cap}")
        ok = False
    flows = yaml.safe_load(data["02-authentication.yaml"])["authenticationFlows"]
    post = [e["authenticator"] for f in flows if f["alias"] == POST_BROKER_FLOW
            for e in f["authenticationExecutions"]]
    if post != EXPECTED_POST_BROKER:
        error(f"post broker login flow must run {EXPECTED_POST_BROKER}, got {post}")
        ok = False
    return ok


def check_consent(data):
    """Consent by default: the policy switches it on for new clients only, every consent text is translated."""
    ok = True
    pol_file = yaml.safe_load(data["06-client-policies.yaml"])
    profiles = {p["name"]: p for p in pol_file["clientProfiles"]["profiles"]}
    policies = [p for p in pol_file["clientPolicies"]["policies"]
                if any(e["executor"] == CONSENT_EXECUTOR
                       for n in p["profiles"] for e in profiles.get(n, {}).get("executors", []))]
    if len(policies) != 1 or not policies[0].get("enabled"):
        error(f"06-client-policies.yaml must apply {CONSENT_EXECUTOR} through exactly one enabled client policy")
        return False
    policy = policies[0]
    executors = [e["executor"] for n in policy["profiles"] for e in profiles.get(n, {}).get("executors", [])]
    if executors != [CONSENT_EXECUTOR]:
        error(f"the client policy must apply exactly the executor {CONSENT_EXECUTOR} of the provider JAR, got {executors}")
        ok = False
    conds = {c["condition"]: c["configuration"] for c in policy["conditions"]}
    if set(conds) != {"client-updater-context"} or set(conds["client-updater-context"].get("update-client-source", [])) != {
            "ByAuthenticatedUser", "ByAnonymous", "ByInitialAccessToken", "ByRegistrationAccessToken"}:
        error("the policy must cover admin API and every dynamic registration source, with no other condition")
        ok = False

    texts = yaml.safe_load(data["01-realm.yaml"]).get("localizationTexts", {})
    shown = 0
    for scope in yaml.safe_load(data["03-scopes.yaml"])["clientScopes"]:
        attrs = scope.get("attributes") or {}
        if attrs.get("display.on.consent.screen") != "true":
            continue
        shown += 1
        text = attrs.get("consent.screen.text", "")
        key = text[2:-1] if text.startswith("${") and text.endswith("}") else None
        if not key:
            error(f"scope {scope['name']} is shown on the consent screen without a consent.screen.text message key")
            ok = False
        for lang in ("sv", "en"):
            if key and not (texts.get(lang) or {}).get(key):
                error(f"scope {scope['name']}: no {lang} text for {key} under localizationTexts")
                ok = False
    for scope in ("profile", "email", "phone", "scoutnet-memberships", "scoutnet-projects"):
        if scope not in {s["name"] for s in yaml.safe_load(data["03-scopes.yaml"])["clientScopes"]
                         if (s.get("attributes") or {}).get("display.on.consent.screen") == "true"}:
            error(f"scope {scope} must be shown on the consent screen")
            ok = False
    if any((s.get("attributes") or {}).get("display.on.consent.screen") == "true"
           for s in yaml.safe_load(data["03-scopes.yaml"])["clientScopes"] if s["name"] == "roles"):
        error("scope roles must not be shown on the consent screen (Keycloak roles are not Scoutnet roles)")
        ok = False

    if ok:
        print(f"ok: consent by default (new clients only, {shown} translated scope texts)")
    return ok


def main():
    docs = [d for d in yaml.safe_load_all(sys.stdin) if d]
    configmaps = [d for d in docs if d.get("kind") == "ConfigMap"]
    if not configmaps:
        error("no ConfigMap rendered — the ScoutID config is missing")
        return 1

    data = configmaps[0]["data"]
    failed = False
    claims = set()
    realms = set()
    sub_in_profile = False
    project_roles_in = set()

    for name, body in sorted(data.items()):
        inner = yaml.safe_load(body)  # must survive Helm's indentation
        if not inner:
            error(f"{name} parsed empty after templating")
            failed = True
            continue
        realms.add(inner["realm"])
        for scope in inner.get("clientScopes", []):
            if scope["name"] == "profile" and any(
                    m.get("protocolMapper") == "oidc-sub-mapper" for m in scope.get("protocolMappers", [])):
                sub_in_profile = True
            for mapper in scope.get("protocolMappers", []):
                claim = (mapper.get("config") or {}).get("claim.name")
                if claim:
                    claims.add(claim)
                if claim == "project_roles":
                    project_roles_in.add(scope["name"])
        print(f"ok: {name} parsed")

    if realms != {"scoutid", "master"}:
        error(f"expected realm scoutid, plus master for 05-master.yaml, got {sorted(realms)}")
        failed = True
    elif not check_schema_enum("scoutid"):
        failed = True

    # master is the administrators' realm: hardening only. A flow or theme change
    # there could lock every administrator out.
    master = yaml.safe_load(data.get("05-master.yaml", "{}")) or {}
    extra = set(master) - MASTER_ALLOWED
    if master.get("realm") != "master":
        error("05-master.yaml must target realm master")
        failed = True
    elif extra or set(master.get("attributes") or {}) - MASTER_ATTRIBUTES:
        error(f"05-master.yaml may only harden master; unexpected keys {sorted(extra)} "
              f"or attributes {sorted(set(master.get('attributes') or {}) - MASTER_ATTRIBUTES)}")
        failed = True
    elif master.get("bruteForceProtected") is not True or master.get("adminEventsEnabled") is not True:
        error("05-master.yaml lost brute-force protection or admin events")
        failed = True
    else:
        print("ok: master gets brute-force protection and admin events, nothing else")

    if check_freshness(data):
        print("ok: security levels and the refresh check are configured")
    else:
        failed = True
    if check_sessions(yaml.safe_load(data["01-realm.yaml"]),
                      yaml.safe_load(data["04-clients.yaml"])["clients"]):
        print("ok: session limits match the decisions")
    else:
        failed = True

    # The production defaults from the realm review. Environments override them,
    # the chart must not lose them.
    r = yaml.safe_load(data["01-realm.yaml"])
    want = {"adminEventsEnabled": True, "adminEventsDetailsEnabled": True,
            "offlineSessionMaxLifespanEnabled": True}
    lost = {k: r.get(k) for k, v in want.items() if r.get(k) is not v}
    if lost:
        error(f"01-realm.yaml lost production defaults: {lost}")
        failed = True
    else:
        print("ok: production defaults present in 01-realm.yaml")

    if not sub_in_profile:
        error("the profile scope lost its sub mapper: clients without the basic scope get access tokens without sub")
        failed = True

    # In any other scope, services would get the roles without the consent text that says so.
    if project_roles_in != {"scoutnet-projects"}:
        error(f"project_roles must come from the scope scoutnet-projects only, got {sorted(project_roles_in)}")
        failed = True

    missing = REQUIRED_CLAIMS - claims
    if missing:
        error(f"claims missing from the rendered scopes: {sorted(missing)}")
        failed = True
    else:
        print(f"ok: all {len(REQUIRED_CLAIMS)} required claims present")

    realm = yaml.safe_load(data["01-realm.yaml"])
    policy = realm["userProfile"].get("unmanagedAttributePolicy")
    if policy != "ADMIN_EDIT":
        error(
            f"unmanagedAttributePolicy is {policy!r}; must be ADMIN_EDIT or the "
            "dynamic group_email_<id> attributes are dropped"
        )
        failed = True
    else:
        print("ok: unmanagedAttributePolicy set")

    auth = yaml.safe_load(data["02-authentication.yaml"])
    flows = {f["alias"]: f for f in auth["authenticationFlows"]}
    executions = flows.get(FLOW, {}).get("authenticationExecutions", [])
    ids = [e["authenticator"] for e in sorted(executions, key=lambda e: e["priority"])]
    interval = {c["alias"]: c["config"] for c in auth.get("authenticatorConfig", [])}.get(
        (executions[0] if executions else {}).get("authenticatorConfig"), {}).get("scoutnet.fetch.interval.minutes")
    if list(flows) != [FLOW, POST_BROKER_FLOW] or ids != EXPECTED_EXECUTIONS or auth.get("browserFlow") != FLOW:
        error(f"expected the flows {FLOW!r} and {POST_BROKER_FLOW!r}, {FLOW!r} with {EXPECTED_EXECUTIONS} as the browser flow, got {list(flows)}, {ids}")
        failed = True
    elif any(e["requirement"] != "ALTERNATIVE" or e["authenticatorFlow"] for e in executions):
        error("the steps of the login flow must be top-level ALTERNATIVE executions")
        failed = True
    elif interval is None:
        error("the account chooser step has no scoutnet.fetch.interval.minutes config")
        failed = True
    else:
        print("ok: one browser flow, with the chooser, the kc_idp_hint redirector and the password form")

    scopes = {s["name"]: s for s in yaml.safe_load(data["03-scopes.yaml"])["clientScopes"]}
    if "scoutid_relation" not in {m["name"] for m in scopes["profile"]["protocolMappers"]}:
        error("scoutid_relation must be mapped on the profile scope, which every service has")
        failed = True
    if GUARDIAN_SCOPE not in scopes:
        error(f"the client scope {GUARDIAN_SCOPE} is missing")
        failed = True

    clients = [c["clientId"] for c in yaml.safe_load(data["04-clients.yaml"])["clients"]]
    leaked = [c for c in clients if c.startswith("j26-") or "test" in c]
    if leaked:
        error(f"non-core clients leaked into the chart: {leaked}")
        failed = True
    else:
        print(f"ok: only built-in clients ({clients})")

    if not check_consent(data):
        failed = True

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
