# Configuration

Full values reference, plus the reasoning behind the defaults. Values comments are
kept terse on purpose; the explanations live here.

## Image

| Value | Default | Notes |
|---|---|---|
| `image.repository` | `ghcr.io/scouterna/scoutid-keycloak` | |
| `image.tag` | `latest` | Required; there is no semver tag upstream |
| `image.pullPolicy` | `IfNotPresent` | |
| `image.pullSecrets` | `[]` | Needed if the GHCR package is private |

Pin an explicit tag in production. The upstream CI publishes `sha-<short>` on every
push and `latest` only from the default branch — it never publishes a semver tag, so
`appVersion` (the Keycloak version *inside* the image) is not a usable tag and the
chart does not fall back to it. An empty `image.tag` is rejected at render time.

### What is fixed at build time

The image is an *optimized* Keycloak build (`kc.sh build` at image build time), which
bakes in:

```
KC_DB=postgres
KC_HEALTH_ENABLED=true
KC_METRICS_ENABLED=true
KC_FEATURES=user-event-metrics
```

These cannot be changed by environment variables at runtime. Enabling a feature the
image was not built with makes Keycloak **exit 2** under `start --optimized` — a
crash loop, not a warning. `keycloak.features.userEventMetrics` therefore only ever
*disables* the feature; it cannot introduce one. Changing the DB vendor requires
rebuilding the image.

The image's entrypoint execs `kc.sh "$@"` with no default subcommand, so the chart
always passes `args: ["start", "--optimized"]`. Do not override it.

## Hostnames

| Value | Default | Notes |
|---|---|---|
| `hostname.public` | — | **Required.** Bare host, no scheme |
| `hostname.admin` | `""` | Optional separate admin host |
| `hostname.strict` | `true` | |

Values take bare hosts; the chart builds the `https://…` URLs that `KC_HOSTNAME` and
`KC_HOSTNAME_ADMIN` expect. Passing a scheme is rejected at render time.

Setting `hostname.admin` is what makes Keycloak withhold the admin console from the
public host. This is defence in depth with `ingress.public.paths` — Keycloak refuses
to serve the console there, *and* the ingress does not route to it.

## Database

| Value | Default | Notes |
|---|---|---|
| `database.mode` | `external` | `external` or `cnpg` |
| `database.external.fromSecret` | `true` | Read host, port and database name from `credentials.existingSecret` |
| `database.external.jdbcUrl` | `""` | `fromSecret: false` only; wins over host/port/name |
| `database.external.host` | `""` | `fromSecret: false` only |
| `database.external.port` | unset (`5432`) | `fromSecret: false` only |
| `database.external.name` | unset (`keycloak`) | `fromSecret: false` only |
| `database.external.sslMode` | `require` | |
| `database.external.params` | `""` | Extra JDBC query parameters |
| `database.cnpg.clusterName` | `""` | Reads `<name>-app` and `<name>-rw` |
| `database.cnpg.secretName` | `""` | Override the generated secret (credentials only) |
| `database.cnpg.host` | `""` | Override the `-rw` service (host only) |
| `database.cnpg.database` | `app` | CloudNativePG's bootstrap database |
| `database.cnpg.sslMode` | `disable` | In-cluster hop; `verify-*` needs client certs |
| `database.credentials.existingSecret` | `""` | Required in `external` mode; defaults to the CNPG app secret in `cnpg` mode |
| `database.credentials.usernameKey` | `username` | |
| `database.credentials.passwordKey` | `password` | |
| `database.credentials.hostKey` | `host` | `fromSecret` only |
| `database.credentials.portKey` | `port` | `fromSecret` only |
| `database.credentials.databaseKey` | `dbname` | `fromSecret` only |

**The chart does not create a database.** It connects to one that the platform or
you provide. Templating one here would couple a generic chart to CNPG's CRDs and,
on `azure-webservices`, break the rule that databases are infra-owned.

### The default: a shared server, connection details from one secret

On `azure-webservices`, projects share one PostgreSQL server. Dedicated clusters
turned out too costly, so they are the exception. The platform's
`scripts/new-project-db.sh` creates a database and a role per environment, and
puts a Secret named `<project>-db` into each namespace with the keys `host`,
`port`, `dbname`, `username`, `password` and `uri`.

The defaults read exactly that Secret: `mode: external` with `fromSecret: true`
takes host, port and database name from it, alongside the credentials. So the whole
database configuration is one line:

```yaml
database:
  credentials:
    existingSecret: proj-scoutid-db
```

Nothing in this is environment-specific, and nothing is copied out of the Secret.
A database moved or renamed by the platform reaches Keycloak on the next pod
restart, without a values change. The chart passes the parts to Keycloak as
`KC_DB_URL_HOST`, `KC_DB_URL_PORT` and `KC_DB_URL_DATABASE`, and sslMode and
`params` as `KC_DB_URL_PROPERTIES`. It never also sets `KC_DB_URL`, which would
override the parts. With `fromSecret`, a literal `host`, `port`, `name` or
`jdbcUrl` would be silently ignored, so setting one is rejected at render time.
If your secret uses other key names, set `credentials.hostKey`, `portKey` and
`databaseKey`.

The default `sslMode: require` encrypts the in-cluster hop without client
certificates, and works against the shared server (verified 2026-09-29).
`disable` works too. `verify-ca`/`verify-full` do not: CloudNativePG requires
client certificates for those.

For a database whose address is not in a Secret, set `fromSecret: false` and give
`host` (with optional `port` and `name`) or a full `jdbcUrl`.

### A dedicated CloudNativePG cluster (`cnpg` mode)

For a project that needs its own Postgres instance (heavy load, a different major
version, an extension the shared server lacks), the platform lets a project create
a CloudNativePG `Cluster` in its own namespace. The chart does not create it.

```yaml
database:
  mode: cnpg
  cnpg:
    clusterName: scoutid-keycloak-db
```

`clusterName` is normally the only value needed: the host is its `-rw`
service and the credentials are its generated `<cluster>-app` secret. The host and the
credentials are nevertheless independent settings, and the chart requires each to be
resolvable on its own — naming only a secret leaves the host undefined, which would
otherwise render `jdbc:postgresql://-rw:5432/…` and never connect. Overriding just one
is fine (`cnpg.host` with `cnpg.secretName`, say); overriding neither, or only the
credential half, is rejected at render time.

`jdbcUrl` (with `fromSecret: false`) is the escape hatch for connection strings the
chart cannot assemble — the
Azure managed-identity plugin, for example, needs
`?authenticationPluginClassName=com.azure.identity.extensions.jdbc.postgresql.AzurePostgresqlAuthenticationPlugin`.

> Keycloak's documentation describes a `KCRAW_DB_PASSWORD` variant for passwords with
> literal `$` characters. It is **not honoured** by this image (verified with
> `kc.sh show-config`: `kc.db-password` never appears). The chart uses plain
> `KC_DB_PASSWORD`. If a password ever needs `$`-escaping, do not assume `KCRAW_` works.

On Azure PostgreSQL 15+, `CREATE` on the `public` schema is revoked by default and
Liquibase fails on first boot until you `GRANT ALL ON SCHEMA public TO <user>`. This
does not apply to CloudNativePG.

## Admin access

| Value | Default | Notes |
|---|---|---|
| `admin.bootstrap.existingSecret` | `""` | Omit for an already-provisioned database |
| `admin.bootstrap.usernameKey` | `KC_BOOTSTRAP_ADMIN_USERNAME` | |
| `admin.bootstrap.passwordKey` | `KC_BOOTSTRAP_ADMIN_PASSWORD` | |
| `admin.ensurePermanentAdmin.enabled` | `false` | Runs a `kcadm` Job |
| `admin.ensurePermanentAdmin.hook` | `PostSync` | ArgoCD hook; `""` for a plain Job |
| `admin.ensurePermanentAdmin.shell` | `["/bin/sh", "-c"]` | Override for images with a different shell path |
| `admin.ensurePermanentAdmin.resources` | 50m/128Mi, limit 512Mi | |

The bootstrap admin is a *bootstrap* credential: Keycloak honours it only while the
master realm has no admin. `ensurePermanentAdmin` runs an idempotent Job that creates
a permanent master-realm admin, so you are not dependent on bootstrap credentials
after the first install.

## Ingress

| Value | Default | Notes |
|---|---|---|
| `ingress.type` | `ingress` | `ingress`, `ingressroute`, or `none` |
| `ingress.className` | `traefik` | |
| `ingress.clusterIssuer` | `letsencrypt-prod` | |
| `ingress.entryPoint` | `websecure` | `ingressroute` only |
| `ingress.public.paths` | `["/realms","/resources"]` | `["/"]` exposes everything |
| `ingress.public.rootRedirect.enabled` | `false` | Traefik only, in either mode |
| `ingress.public.rootRedirect.url` | the ScoutID page on scouterna.se | Target of the 301 |
| `ingress.admin.enabled` | `false` | |
| `ingress.admin.ipAllowList` | `[]` | Empty means no gate |

`ingress` emits standard `networking.k8s.io/v1` objects and works with any
controller. `ingressroute` emits Traefik CRDs plus explicit cert-manager
`Certificate` resources. On `azure-webservices`, use `ingress`: the `apps-*`
AppProjects do not allow `Certificate` resources.

The default `public.paths` restricts the public host to `/realms` and `/resources`.
Anything else 404s at the ingress. Combined with a separate `hostname.admin`, the
admin console is unreachable on the public host at two independent layers.

`ipAllowList` renders a Traefik `Middleware` in both modes, and is therefore
**Traefik-specific**. Setting it with a non-Traefik `ingress.className` is rejected at
render time rather than accepted-and-ignored: silently dropping an access control on
the admin console is worse than refusing to render. On nginx, clear `ipAllowList` and
set `nginx.ingress.kubernetes.io/whitelist-source-range` via `ingress.annotations`.

An empty list means no gate at all — prefer that over a `0.0.0.0/0` entry, which
looks like a restriction while allowing everything.

### Redirecting the root URL

`rootRedirect` answers `https://<public host>/` with a permanent redirect to
`rootRedirect.url`, as the earlier ScoutID deployments do. Traefik sends the 301
itself, so the request never reaches Keycloak. Only the bare root redirects, with or
without a query string. `/realms/…` and every other path are untouched.

```yaml
ingress:
  public:
    rootRedirect:
      enabled: true
```

It is a Traefik `redirectRegex` Middleware in both modes. In `ingressroute` mode
the public IngressRoute gets an extra route for `/`. In `ingress` mode the chart
adds a second Ingress, `<release>-root-redirect`, for the public host. It
serves only `/` (`pathType: Exact`) and carries the Middleware. Three details
of that Ingress matter, and CI checks all three:

- It reuses the public TLS secret and has **no cert-manager annotation**. The
  public Ingress already owns that certificate, and a second owner would make
  cert-manager manage one secret twice. Your other `ingress.annotations` are
  copied.
- It sets `traefik.ingress.kubernetes.io/router.priority: "1000"`. Traefik
  otherwise ranks Ingress routers by rule length, and a catch-all
  `paths: ["/"]` (`PathPrefix(/)`) would outrank `Path(/)`. The redirect
  would then never fire.
- The regex allows a query string. Traefik matches it against the full URL,
  and a strict `^https://host/?$` would let `/?x=1` fall through to
  Keycloak.

It is rejected at render time with a non-Traefik `ingress.className`, with
`ingress.type: none`, and with the public ingress disabled. In each of those cases
it would otherwise do nothing.

## Metrics

| Value | Default | Notes |
|---|---|---|
| `metrics.enabled` | `true` | |
| `metrics.serviceMonitor.enabled` | `true` | Needs the Prometheus operator CRDs |
| `metrics.serviceMonitor.labels` | `{release: kps}` | Must match the Prometheus selector |
| `metrics.serviceMonitor.port` | `management` | Must be a port name the Service exposes |
| `metrics.serviceMonitor.path` | `/metrics` | |
| `metrics.serviceMonitor.interval` | `30s` | Omitted when empty |
| `metrics.serviceMonitor.scrapeTimeout` | `10s` | Omitted when empty |

Metrics are served on the management port (9000), not the HTTP port.

A `port` the Service does not expose is rejected at render time — the API server
would accept such a ServiceMonitor and it would simply scrape nothing. Setting
`interval` or `scrapeTimeout` to null omits the key rather than emitting a blank
one, so Prometheus applies its own global default instead of an empty value.

The `release: kps` label is load-bearing on the Scouterna clusters: Prometheus selects
ServiceMonitors with `serviceMonitorSelector.matchLabels.release=kps`, and a monitor
without it is **ignored silently** — no error anywhere, just no metrics. On a cluster
whose selector differs, change this label. Where there is no Prometheus operator, set
`metrics.serviceMonitor.enabled: false`.

## Upgrading from 0.7.x

The configuration depends on parts of the image, and keycloak-config-cli fails on an image that
lacks them. **Roll out the image first**, check that it runs, then upgrade the chart. The exception is 0.11.0:
**upgrade the chart first**. An older image ignores the token key, but a newer image without it stores and uses
no Scoutnet tokens, so members with "remember me" are asked for their password.

**Straight from 0.7.x to 0.12.0** with an image that has all of the below: move the image and the chart **in the
same deployment change**. The chart needs the new image, and the new image needs the token key the chart passes in.

| Chart | The image needs |
|---|---|
| 0.8.0 | a provider release with data freshness: `scoutid-data-freshness` and `scoutid-freshness-check` |
| 0.9.0 | also `scoutid-consent-on-create` |
| 0.10.0 | also the multi-account login (provider and theme): it answers `GET /realms/scoutid/scoutid/version` |
| 0.11.0 | nothing more. Stored tokens are encrypted once the image has a provider release with token encryption; upgrade the chart before that image (see above) |
| 0.12.0 | nothing more. `scoutid.deploymentName` takes effect with a provider release that reads it |
| 0.13.0 | nothing more. `project_roles` is left out of the tokens until the image has a provider release that fills it |

Before upgrading:

1. Create the [device cookie secret](#device-cookie-secret); rendering fails without it (0.10.0).
2. Remove browser flow overrides on clients that point at `ScoutID browser login`, or
   keycloak-config-cli cannot delete the flow (0.10.0).
3. Create the [token encryption key](#token-encryption-key) in every environment; rendering fails without it
   (0.11.0).
4. Note client policies and profiles made by hand in the console: the chart's own replace the
   realm's whole set. Move what you need into the chart (0.8.0).

What users and services notice:

- Sessions without "remember me" now last 60 minutes, and those older than that **end at the
  upgrade**. Younger ones end at their next refresh if ScoutID neither holds a key for the user nor
  knows when the data was fetched (provider releases up to 1.0.2 did not record that for password
  logins). Expect users without "remember me" to log in again (0.8.0).
- A refresh is refused with `invalid_grant` when the data cannot be kept
  [fresh](#data-freshness), and token exchange is refused (0.8.0).
- Nothing from token encryption: Scoutnet tokens stored in clear text are encrypted the next time they are used
  (0.11.0).
- While the image with token encryption rolls out, a pod of the old image sends an encrypted token to Scoutnet and
  is refused: that member types the password once, or a refresh fails with `invalid_grant`. Nothing is deleted, and
  rolling the image back is safe in the same way (0.11.0).
- Keycloak now refuses to start when the device cookie secret or the token key is shorter than 32 characters (with
  the image of 0.11.0 or later).

After upgrading:

1. In dev, staging and every other non-production deployment, set [`scoutid.deploymentName`](#deployment-name); its
   members then log in with their password once more (0.12.0).
2. Set **Post login flow** on each identity provider ([data freshness](#data-freshness)) (0.8.0).
3. Run `scripts/consent-audit.py`: existing clients keep their consent setting
   ([consent](#consent-by-default)) (0.9.0).

## The ScoutID realm

| Value | Default | Notes |
|---|---|---|
| `scoutid.enabled` | `true` | Applies the bundled ScoutID realm configuration |
| `scoutid.realm` | `""` | Empty reads the realm from the bundled config; a value that disagrees is rejected |

This is what makes the deployment *ScoutID* rather than a stock Keycloak that happens
to contain the provider JARs. With it disabled you get a plain Keycloak: no ScoutID
login flow, no user-profile schema, no ScoutID claims.

The configuration lives in the chart at `scoutid-config/` and is applied by the
keycloak-config-cli Job. It is **chart-owned**: a chart upgrade is how the bundled
configuration changes. A deployment that needs different values for some settings
overrides them in its values file with `configCli.extraConfig` — see
[Overriding the bundled realm settings](#overriding-the-bundled-realm-settings).

It configures the **`scoutid`** realm, so Keycloak administrators (in `master`)
stay separate from ScoutID members. `master` is only hardened: brute-force
protection and admin events. Everything else there stays Keycloak's default.

**The defaults are production values.** Development and staging override what
they need with `configCli.extraConfig`, rather than production overriding
convenient defaults. See [Production defaults](#production-defaults).

The realm name is fixed by the bundled files, not by a value. `scoutid.realm` exists
only so tooling can read it: left empty the chart derives it from the config itself,
and a value that disagrees is rejected at render time rather than producing output
that names one realm while importing another. To run ScoutID in a different realm,
disable `scoutid.enabled` and supply your own config through `configCli`.

What it contains:

- **`01-realm.yaml`** — theme `scoutid`, Swedish/English with `sv` default, token and
  session lifetimes, admin events, and the full user-profile schema. Scoutnet is the credential
  authority, so self-registration, password reset and email login are all off.
- **`02-authentication.yaml`** — the `ScoutID login` flow, bound as the realm's browser
  flow and used by every service (see [ScoutID login](#scoutid-login)), and the
  `ScoutID post broker login` flow for identity providers (see [data freshness](#data-freshness)).
- **`03-scopes.yaml`** — the claims contract: `profile`, `email` and `phone` extended
  with the ScoutID attributes, plus the custom scopes `scoutnet-memberships` and
  `scoutnet-projects` (`project_roles`, the roles on events and courses), the two
  [data freshness](#data-freshness) class scopes and `scoutid-guardian-login` (see
  [Guardian login](#guardian-login)). `profile` also carries `scoutid_relation` (always
  `self` for now), so every service gets it. Every scope shown on the consent screen has a
  Swedish and English consent text (see [Consent](#consent-by-default)).
- **`04-clients.yaml`** — `account` (needs the scopes to render attributes) and
  `security-admin-console` (pinned to the built-in browser flow).
- **`05-master.yaml`** — realm `master`: brute-force protection, admin events and their
  expiration.
  CI rejects any other key there, because a flow or theme change in `master` could
  lock every administrator out.
- **`06-client-policies.yaml`** — the client policies that keep the data in refreshed
  tokens [fresh](#data-freshness) and make consent the default (see
  [Consent](#consent-by-default)). Their executors come from the provider JAR: the image must
  contain a provider release that has `scoutid-data-freshness` and `scoutid-consent-on-create`,
  or the config job fails.

Relying-party clients are **not** included. They carry per-environment secrets and
redirect URIs, so they are registered separately.
A new one asks its users for consent; see [Consent](#consent-by-default).

`admin.bootstrap.existingSecret` is required while this is enabled — config-cli
authenticates as that admin.

### Consent by default

A user who logs in to a service for the first time is asked whether to share their data
with it; the answer is remembered per user and client. Keycloak's switch for this is per
client (`consentRequired`, **Consent required** in the console), and relying parties are
created by hand, so the chart does not rely on anyone remembering it.
`06-client-policies.yaml` declares a client policy whose `scoutid-consent-on-create`
executor switches it on when a client is **created** through the admin API or dynamic
client registration. It does nothing afterwards: the client's switch is the only setting.

- **Switching it off.** Only for a first-party service that already receives the same data
  from Scoutnet's back-end, so that asking the user protects nothing, as decided per service
  by the ScoutID admins. In the admin console, realm `scoutid`: **Clients** → the service →
  **Settings** → **Consent required** off → **Save**. It stays off until someone switches it
  on again. A client cannot be created with it off. This is a default against forgetting,
  not a security boundary: anyone with `manage-clients` can change the switch.
- **Clients in code** (`configCli`). Creating one counts like any other creation, so
  `consentRequired: false` in the file is overridden when the client is first created. It
  applies the next time config-cli imports that file, and config-cli skips a file that has not
  changed: change it, or switch consent off in the console.
- **Built-in clients** exist before the policy and are only ever updated, so they keep
  Keycloak's setting (off).
- **Dynamic client registration** is not turned on or off by this chart: Keycloak's defaults
  apply. Anonymous registration is rejected by the default Trusted Hosts policy, and a
  client registered with an initial access token (created by an admin) gets consent too.
- **Machine clients** (`client_credentials`, service accounts) are not affected: consent is
  a browser step and is not part of those grants.
- **Audit and existing clients.** The policy only acts on creation, so clients that exist at
  the upgrade, or arrive through a realm or partial import, keep their setting.
  `scripts/consent-audit.py` lists the clients (browser, device flow and CIBA) that do not ask; run it after the upgrade and
  whenever you want the overview, and switch **Consent required** on for those that should
  ask. It changes nothing.
- **Scopes.** The consent screen lists scopes with `display.on.consent.screen`. Their texts
  are message keys (`consent.screen.text: ${scoutidConsentProfile}`) translated under
  `localizationTexts` in `01-realm.yaml` (`sv`, `en`). A new scope that releases data
  needs both.
- **Policy ownership.** keycloak-config-cli replaces the realm's whole client policy and
  profile set, so a client policy made by hand in the console is removed on the next sync,
  and one added through `extraConfig` would replace this one. Add further policies to
  `06-client-policies.yaml`.

### ScoutID login

Every service uses the same login; no client needs a flow override. Several Scoutnet accounts can be
logged in in one browser:

- an interactive login shows the account chooser once the browser has an account, also with only one: one
  click instead of the password. A signed-out or expired account is shown greyed, so the member number need not be
  typed again. "Use another account" adds one;
- silent requests (`prompt=none`, SAML `IsPassive`) use the account the service used last, or the only one, without
  a page. A `login_hint` (SAML: the `Subject` `NameID`) naming the account the service used last is also silent;
  any other hint shows the chooser with that account first;
- `prompt=login`, `max_age` and SAML `ForceAuthn` go to the password form;
- logging out keeps the account in the list; "Log out from all accounts" is on the logout confirmation page;
- `kc_idp_hint` still sends a user who is not logged in to the named identity provider.

The behaviour in detail: `docs/multi-account.md` in scoutid-keycloak-provider. This flow needs an image
with the multi-account login (see [upgrading](#upgrading-from-07x)).

A client with a browser flow override of its own does not get this login. Remove overrides that pointed
at the previous flow before upgrading, or keycloak-config-cli cannot delete it.

#### Device cookie secret

The list of a browser's accounts is a cookie signed with a secret that is **never in values**. It is
required while `scoutid.enabled` (rendering fails without it). Keycloak does not start if it is shorter than 32
characters:

| Value | Default | Notes |
|---|---|---|
| `scoutid.deviceCookie.existingSecret` | `""` | Name of an existing Secret. **Required** |
| `scoutid.deviceCookie.secretKey` | `secret` | Key holding the secret: random, at least 32 characters (`openssl rand -base64 48`) |
| `scoutid.deviceCookie.previousSecretKey` | `""` | Optional key holding the previous secret while rotating |

It reaches Keycloak as `SCOUTID_DEVICE_COOKIE_SECRET` (and `..._PREVIOUS`). To rotate: put the new
secret in `secretKey`, the old one in `previousSecretKey`, and remove the old one 90 days later: the cookie
lives that long, and one signed with the old secret is rewritten at its next use. Changing the secret without keeping the previous one
only makes the chooser forget the accounts of each browser (nobody is logged out of Keycloak).

#### Token encryption key

With "remember me" ScoutID keeps the member's Scoutnet token, which does not expire. It is encrypted in the
database with a key derived from a secret that is **never in values**. It is required while `scoutid.enabled`
(rendering fails without it). Do not reuse the device cookie secret. Keycloak does not start if it is shorter
than 32 characters. A stored token is deleted only when Scoutnet says it is dead (401 with its JSON error body,
except the one saying that no token arrived, which points at a proxy); other errors keep it.

| Value | Default | Notes |
|---|---|---|
| `scoutid.tokenKey.existingSecret` | `""` | Name of an existing Secret. **Required** |
| `scoutid.tokenKey.secretKey` | `secret` | Key holding the secret: random, at least 32 characters (`openssl rand -base64 48`) |
| `scoutid.tokenKey.previousSecretKey` | `""` | Optional key holding the previous secret while rotating |

It reaches Keycloak as `SCOUTID_TOKEN_KEY` (and `..._PREVIOUS`).

It protects copies of the database, its backups and `kc.sh export` files. It does not protect against somebody
who has both the database and the key, so keep database backups and Secret or etcd backups apart.

**Rotation.** Restart Keycloak after each change of the Secret.

1. Put the new secret in `secretKey` and the old one in `previousSecretKey`. A token moves to the new key the
   next time it is used. (During a rolling restart, pods that do not know the new key yet treat tokens written
   with it as missing; to avoid that, first roll out the new secret as the previous one.)
2. Keep the previous secret for as long as a stored token may still be used: the longest "remember me" or offline
   session (60 days with the chart's defaults).
3. Remove `previousSecretKey` and destroy the old secret. Members whose token had not moved type their password
   once. Database backups made with the old secret can no longer be decrypted.

**A lost key** locks nobody out: each member types the password once.

Tokens that a release before 0.11.0 stored in clear text are encrypted on next use. To remove those of members
who do not come back, see "Stored Scoutnet tokens" in the README of scoutid-keycloak-provider.

#### Deployment name

Scoutnet keeps one stored token per member and app id. Deployments that use the same app id replace each other's:
a "remember me" login on dev would end the member's token in production.

| Value | Default | Notes |
|---|---|---|
| `scoutid.deploymentName` | `""` | Leave empty in production. Set `dev`, `staging` and so on in every other deployment: up to 20 lowercase letters, digits or dashes |

It reaches Keycloak as `SCOUTID_DEPLOYMENT_NAME`. Empty keeps the app id `scoutid-keycloak-scoutid` and the app name
`ScoutID`; with a name they are `scoutid-keycloak-<name>-scoutid` and `ScoutID (<name>)`, which the member sees in
Scoutnet.

Tokens stored before the name was set were issued under production's app id and keep working until a "remember me"
login in production, or in another deployment without a name, replaces them. Members of dev and staging therefore log
in once more after it is set: only a new password login with "remember me" gives a token of the deployment's own.

#### Guardian login

One setting per service: give the client the scope `scoutid-guardian-login` as a **default** client scope
to allow guardian logins. Without it the service is "self only". Guardian login is not available yet, so the
scope has no effect today.

### Production defaults

Settled in a review against production defaults before go-live (2026-10-01):

| Setting | Value | Why |
|---|---|---|
| `ssoSessionIdleTimeout` / `ssoSessionMaxLifespan` | 60 minutes | Without "remember me" no Scoutnet key is stored, so the session lasts as long as the data is fresh |
| `ssoSessionIdleTimeoutRememberMe` / `ssoSessionMaxLifespanRememberMe` | 30 days | Ticking "remember me" keeps the convenience |
| `offlineSessionIdleTimeout` | 30 days | An offline token that is not used expires |
| `offlineSessionMaxLifespanEnabled` / `offlineSessionMaxLifespan` | on, 60 days | `offline_access` is a default role, so any client can ask for offline tokens (an optional scope, never a default one); without a maximum they live as long as they are used |
| `adminEventsEnabled` / `adminEventsDetailsEnabled` | on, in `scoutid` and `master` | Several admins (Dex, the admin GUI) can change clients; this records who changed what |
| `adminEventsExpiration` (realm attribute) | 1 year, in both realms | Bounds the table; every config-cli sync adds a few events too |
| `bruteForceProtected` | on, in `master` only | See below |

Session lengths affect relying parties. An app that expects a month-long session
logs its users in again after an hour unless they ticked "remember me". Override
them per environment if an app needs time to adapt:

```yaml
configCli:
  enabled: true
  extraConfig:
    10-session.yaml:
      realm: scoutid
      ssoSessionIdleTimeout: 28800    # 8 hours
      ssoSessionMaxLifespan: 28800
```

A session without "remember me" that outlives the freshness window cannot refresh its
tokens past it: there is no key to fetch with.

### Data freshness

Each service has a **security level**, a **default client scope** of the client set in the admin
console. Today it decides how old the Scoutnet data in a token may be (and, for `high`, the session
limits below are recommended). Planned, not built: two-factor authentication and step-up per login
for `high`.

| Level | Scope | Realm attribute | Default |
|---|---|---|---|
| low | `scoutid-level-low` | `scoutid.freshness.low.minutes` | 1440 |
| standard | none | `scoutid.freshness.standard.minutes` | 60 |
| high | `scoutid-level-high` | `scoutid.freshness.high.minutes` | 15 |

The provider enforces it at login and silent authentication (the browser flow, whose fetch
interval can only tighten it) and on every token refresh, online and offline (the client
policy in `06-client-policies.yaml`). Older data is fetched with the stored Scoutnet key.
If Scoutnet refuses (the key, or any request with a 4xx other than 429), or no key is stored, a
refresh fails with `invalid_grant` and a login asks for the password.

If Scoutnet does not answer (timeout, 5xx, 429), the stored data is used, up to a hard cap on its
age. Past the cap a refresh fails with `invalid_grant` too. The caps can be changed with
`configCli.extraConfig`:

| Level | Realm attribute | Default |
|---|---|---|
| low | `scoutid.freshness.low.cap.minutes` | 10080 (7 days) |
| standard | `scoutid.freshness.standard.cap.minutes` | 1440 (24 hours) |
| high | `scoutid.freshness.high.cap.minutes` | 0: nothing older than the level's 15 minutes |

So that a slow Scoutnet does not tie up Keycloak, each node waits at most 3 seconds for a whole
answer, runs at most 8 such fetches at once, and does not ask about a user again for 2 minutes
after an unanswered request. The stored data and the cap apply in the meantime.

Token exchange is refused by the same client policy: it would issue tokens without any of this.

**Identity providers** (for example Microsoft login, also through `kc_idp_hint`): open each one in
the admin console and set **Post login flow** to `ScoutID post broker login`. That step refreshes a
member's data by the same rules and refuses the login otherwise, so a member who has not ticked
"remember me" at a ScoutID password login in the meantime is asked to use that instead. Without the
flow, such a login issues the stored data however old it is. Users who are not Scoutnet members pass.

Session limits of a high level service are Keycloak's own per-client settings, not part of the
scope: **Advanced** → *Client session idle/max* (for example 8 hours), and the tool sends
`max_age` in its authorization request to require a recent login: ScoutID then asks for the
password again when the last one is older (the same for `prompt=login` and SAML `ForceAuthn`).

**Brute-force protection is on in `master` and deliberately off in `scoutid`.**
Keycloak counts failures against the user the login flow identified. In
`scoutid`, the Scoutnet authenticator checks the password with Scoutnet and only
identifies the Keycloak user after a *successful* login. So a failed guess has
no user to count against, and turning the setting on would protect nothing while
looking as if it did. Guessing protection for members is Scoutnet's job. In
`master`, administrators log in with Keycloak's own password form, so lockout
works there. Lockout is temporary. With Keycloak's defaults, failures under a second
apart lock the account for a minute at once, and 30 failures lock it for up to 15
minutes. GitHub logins through Dex do not count.

Login events are not stored. They would put every member's login history in the
database, and failed logins already appear in the logs.

The admin host has no IP allowlist by default (`ingress.admin.ipAllowList: []`),
because many administrators lack a static address. `master`'s brute-force
protection is what guards it.

### Two things in here that fail silently

**Standard OIDC claims and full-state scopes.** keycloak-config-cli replaces *all*
protocol mappers on a scope it manages. The mappers listed become the complete set,
and anything unlisted is deleted. So `03-scopes.yaml` re-declares every standard
Keycloak mapper alongside the ScoutID ones. Omit them and `preferred_username`,
`given_name` and `family_name` disappear from every token while the import still
reports success. Both the upstream provider repo and the J26 deployment hit this
independently. If you fork this config, keep the built-in mappers.

**Unmanaged attributes.** The provider writes one `group_email_<groupId>` attribute
per group. Those names are dynamic and cannot be declared, so the realm sets
`unmanagedAttributePolicy: ADMIN_EDIT`; without a policy Keycloak 26 discards them.
`scoutnet_profile_hash` and `scoutnet_last_fetch` are declared explicitly — the hash
is the sync change-detection key, and losing it makes every login re-fetch the whole
profile.

### Known deviation: the `phone` scope on `account`

`04-clients.yaml` lists `phone` among the `account` client's default scopes, but
Keycloak ships `phone` as a realm-level *optional* scope and keycloak-config-cli does
not move it, so it ends up optional on that client. The claims contract is unaffected
— `phone` stays in `scopes_supported` and any client requesting `scope=phone` still
receives `phone_number`. Only the account console's default set differs from what the
file states. Add it as a default scope by hand if the account console needs to show
the phone number without an explicit request.

## Bringing your own realm configuration (keycloak-config-cli)

| Value | Default | Notes |
|---|---|---|
| `configCli.enabled` | `false` | |
| `configCli.image` | `adorsys/keycloak-config-cli:6.5.1-26` | Pin to the Keycloak major |
| `configCli.varSubstitution` | `true` | Chart default; the tool's own default is off |
| `configCli.extraConfig` | `{}` | File name → realm document, written in the values file. See [Overriding the bundled realm settings](#overriding-the-bundled-realm-settings) |
| `configCli.configDir` | `""` | Path inside the chart; `*.yaml`/`*.yml`/`*.json` globbed into a ConfigMap |
| `configCli.existingConfigMap` | `""` | Use a ConfigMap you manage |
| `configCli.managedClient` | `no-delete` | Operator-owned; `full` is rejected |
| `configCli.managedGroup` | `no-delete` | Provider-owned; `full` is rejected |
| `configCli.hook` | `""` | `Sync` re-applies on every ArgoCD sync |
| `configCli.resources` | 50m/256Mi, limit 512Mi | |
| `configCli.podSecurityContext` | `runAsNonRoot`, `RuntimeDefault` | Set to `null` to omit |
| `configCli.securityContext` | no privilege escalation, read-only rootfs, all caps dropped | Set to `null` to omit |

`configDir` is globbed with `.Files.Glob` into a ConfigMap, which removes the manual
`kubectl create configmap --from-file` regeneration step the kustomize setup needed.
Only `.yaml`, `.yml` and `.json` files are picked up, so a README or an editor backup
living in that directory is not mounted as realm config.
A checksum annotation re-runs the Job when the config changes — with
`existingConfigMap` the chart cannot see the content, so no checksum is written and
the Job does not restart on its own.

The security defaults suit the upstream image, which already runs as `nobody`
(65534) and starts on a read-only root filesystem. A custom `configCli.image` that
needs to write outside `/tmp` may need `readOnlyRootFilesystem: false`.

To drop either block entirely, set it to `null` — Helm removes null-valued keys, so
the field is omitted. An empty map (`{}`) does **not** work: Helm merges it with the
defaults and the hardened settings survive.

> **Variable substitution.** keycloak-config-cli ships with substitution *off*.
> Without it, `secret: $(env:CLIENT_SECRET)` is stored as that literal string. The
> failure is deeply misleading: ScoutID login succeeds and only the code-to-token
> exchange fails with `unauthorized_client`, so the application's secret looks
> correct — because it is. Keycloak is holding the placeholder. The chart defaults
> this to `true`.

### Overriding the bundled realm settings

To change a bundled setting for one deployment — session lifetimes, brute-force
protection, events — put a partial realm document in `configCli.extraConfig`. No
copy of the chart and no ConfigMap of your own is needed, so this works for an
install from the OCI registry and from an ArgoCD values file:

```yaml
configCli:
  enabled: true
  extraConfig:
    10-session.yaml:
      realm: scoutid
      ssoSessionIdleTimeout: 28800      # 8 hours
      ssoSessionMaxLifespan: 86400      # 1 day
```

Each key is a file name and each value the file's content, either as a map (as
above) or as a string holding YAML or JSON. The files join the bundled ones in the
same ConfigMap. keycloak-config-cli applies files in name order, and a partial
realm document changes only the keys it names, so `10-session.yaml` overrides those
two settings from `01-realm.yaml` and leaves the rest alone. A change to the content
re-runs the config Job.

Rules, each enforced at render time because the runtime failure is silent:

| Rule | What would happen otherwise |
|---|---|
| `configCli.enabled: true` is required | The entry is never mounted |
| The name must sort after the bundled `06-client-policies.yaml` (use `07-` to `99-`) | The bundled file runs after yours and undoes it on every sync |
| The name must not match a bundled file or a `configDir` file | One file silently replaces the other |
| `realm:` must be `scoutid` (or `master`) | keycloak-config-cli creates a second, empty realm under the misspelt name |
| Cannot be combined with `existingConfigMap` | Your ConfigMap replaces the chart's, so the entry is never mounted |

Within the realm, each sync applies the bundled value first and yours a few seconds
later. Nothing reads the setting in between, so the flip is harmless.

Scopes, mappers and flows follow the same override rules as everything else in the
bundled config (see [Who owns what](#who-owns-what)). A client scope listed here
has its mapper list *replaced*, not extended, so re-declare every mapper it should
keep. `$(env:VAR)` placeholders work as in any other config file; supply the
variables through `configCli.extraEnv` or `configCli.extraEnvFrom`.

With `scoutid.enabled: false`, `extraConfig` is your whole realm configuration, and
the naming and realm rules above do not apply.

`scripts/check-extra-config.py` pins all of this and runs in CI.

### Who owns what

keycloak-config-cli manages each resource type in **full** state by default:
anything the config files do not declare is deleted. That is deliberate for most of
the realm — Git is the source of truth and a hand-edit in the admin console is meant
to be overwritten on the next sync. Two resource types are not owned by Git:

| Resource | Owner | On sync |
|---|---|---|
| Realm settings, authentication flows, client scopes, protocol mappers, user profile | **Git** | Overwritten — manual edits are reverted |
| Clients (relying parties) | **Maintainers**, by hand or through a separate GUI | Left alone; new ones get `consentRequired` (see [Consent](#consent-by-default)) |
| Groups (one per kår) and user memberships | **The Scoutnet provider**, at login | Left alone |

The chart therefore pins `IMPORT_MANAGED_CLIENT` and `IMPORT_MANAGED_GROUP` to
`no-delete`, and **rejects `full` for either at render time**. Both are set
explicitly rather than left to the partial-document layout that happens to spare
them today: relying on that would make a config-cli upgrade, or a merge of the four
files into one full-realm document, silently start deleting.

> **Declaring the parent group does not make `full` safe** — it makes things worse.
> `no-delete` only protects *undeclared top-level* groups. Declaring `scoutnet`
> promotes it to a managed parent, and `full` then prunes every child not listed in
> Git. Verified on a live deployment: declaring `groups: [{name: scoutnet}]` and
> running with `IMPORT_MANAGED_GROUP=full` deleted all four kår subgroups and the
> memberships attached to them. The Job logged **nothing** about the deletion and
> exited successfully. Making `full` safe would mean declaring every kår in Git and
> keeping it in sync with Scoutnet, which defeats the provider.

> **Group renames are destructive.** Renaming children of a managed parent group has
> deleted hundreds of subgroups and tens of thousands of user-to-group memberships.
> `IMPORT_MANAGED_GROUP=no-delete` does **not** protect against this — it only guards
> undeclared *top-level* groups. Safe procedures: suspend the sync, rename, then
> re-sync; or rename in place with `kcadm` (which preserves the group UUID) and update
> the config afterwards. This is why `configCli.enabled` defaults to `false` — the
> bundled ScoutID config declares no groups, so it is unaffected.

`configCli.enabled` adds *your* configuration (`extraConfig` and/or `configDir`) on
top of the bundled ScoutID files; all land in one ConfigMap, applied in filename
order. Name your files so they sort
after the bundled `01-`–`06-` ones (e.g. `10-clients.yaml`); a filename that collides
with a bundled file is rejected at render time rather than silently replacing it.
`configCli.existingConfigMap` replaces the config entirely, so it cannot be combined
with `scoutid.enabled`, nor with `configCli.configDir` — the ConfigMap would win and
the directory would be ignored, leaving your files unapplied. Both combinations are
rejected at render time.

`scripts/check-config-matrix.py` pins the behaviour of all sixteen combinations of
these flags — which ConfigMap is built, whether the Job runs, and what it mounts — and
runs in CI.

### ArgoCD and Jobs

A Job with `ttlSecondsAfterFinished` and no hook annotation is garbage-collected
after completion and then reported `OutOfSync/Missing` forever. Either set a hook
(`Sync` or `PostSync`, so ArgoCD excludes it from sync status) or clear
`ttlSecondsAfterFinished`.

## Clustering

| Value | Default | Notes |
|---|---|---|
| `replicaCount` | `1` | `0` stops Keycloak and skips both Jobs |
| `cache.enabled` | `false` | `KC_CACHE=ispn` + JGroups discovery |
| `cache.stack` | `kubernetes` | |
| `cache.jgroupsPort` | `7800` | Container port and headless Service port |

`replicaCount: 0` keeps an environment installed but stopped, declared in Git
rather than by `kubectl scale`, so ArgoCD reports it Synced. The config-cli and
ensure-admin Jobs are not rendered then: they need a running Keycloak, and as
hooks they would hold the sync open until `backoffLimit` gave up. Setting it back
to `1` starts Keycloak and runs them again.

`replicaCount > 1` without `cache.enabled` is rejected at render time. Without
Infinispan replication each replica keeps its own session cache, so users are logged
out at random depending on which pod serves them. With `cache.enabled`, the chart adds
a headless service for JGroups discovery and switches the strategy to `RollingUpdate`.

Single-replica is the proven configuration. Multi-replica has not been exercised on
these clusters.

`cache.jgroupsPort` drives both the container port and the headless Service, so the
two cannot drift. JGroups additionally opens its failure-detection socket at that
port + 50000 (57800 by default); that one is peer-to-peer and needs no Service entry.
The chart passes `-Djgroups.tcp.port` from this value, so changing `jgroupsPort`
is enough — container port, headless Service and JGroups itself all follow.
(`jgroups.bind_port` is the JGroups-level name and is *not* honoured by Keycloak;
verified against the image.)

### Disruption budget

| Value | Default | Notes |
|---|---|---|
| `podDisruptionBudget.enabled` | `false` | |
| `podDisruptionBudget.minAvailable` | `1` | Integer or percentage |
| `podDisruptionBudget.maxUnavailable` | `""` | Integer or percentage |

Set exactly one of the two. The API server rejects a PDB carrying both
(`minAvailable and maxUnavailable cannot be both set`), and one carrying neither
silently defaults to `minAvailable: 0` — a budget that permits every eviction. Both
cases are rejected at render time instead.

`0` is a meaningful value and is preserved: `maxUnavailable: 0` blocks every
voluntary eviction. Note that a PDB at `minAvailable: 1` with `replicaCount: 1`
blocks node drains entirely, which is usually not what you want.

## Security context

Defaults are `runAsNonRoot`, `seccompProfile: RuntimeDefault`, no privilege
escalation, and all capabilities dropped. `readOnlyRootFilesystem` is **false**
because Keycloak writes to `/opt/keycloak/data` at runtime.

## Waiting for the database

| Value | Default | Notes |
|---|---|---|
| `initContainers.waitForDb.enabled` | `false` | |
| `initContainers.waitForDb.image` | `busybox:1.36` | Default command needs `sh` and `nc` |
| `initContainers.waitForDb.runAsUser` | `65534` | busybox runs as UID 0 |
| `initContainers.waitForDb.timeoutSeconds` | `300` | Fails the pod instead of waiting forever |
| `initContainers.waitForDb.intervalSeconds` | `3` | |
| `initContainers.waitForDb.command` | `[]` | Replaces the default probe when non-empty; `[]` keeps the default |
| `initContainers.waitForDb.resources` | 10m / 16Mi | |

Off by default. It only makes the wait visible in the logs: Keycloak retries the
database connection itself, and `startupProbe.failureThreshold: 60` already allows
about ten minutes for a slow first boot.

Three things to know if you enable it. The busybox image runs as UID 0, which
`runAsNonRoot: true` rejects with `CreateContainerConfigError` — the pod never
starts, and the message points at the init container rather than at the security
context. `runAsUser: 65534` is applied by default to prevent that. Because it
resolves a host itself, it cannot be used with a bare `database.external.jdbcUrl`
(no host is exposed to derive); that combination is rejected at render time rather
than rendering a loop that waits forever on port 5432 of nothing. And the wait is
bounded by `timeoutSeconds`: on expiry the container exits non-zero with the host and
port in the message, so a DNS, NetworkPolicy or wrong-host problem surfaces as a
failing pod rather than one stuck in `Init:` indefinitely.

The default command assumes `sh` and `nc` are present. Set
`initContainers.waitForDb.command` to replace it wholesale for an image that has
neither — the chart then makes no assumption about the image's contents.

## Resources

Defaults request 250m CPU / 768Mi memory with a 1280Mi memory limit and no CPU
limit — house style, and appropriate for the single-node cluster where a CPU limit
throttles startup badly. Keycloak is memory-hungry during Liquibase migrations; do
not lower the memory limit below ~1Gi.

## Escape hatches

`keycloak.extraEnv`, `keycloak.extraEnvFrom`, `extraVolumes`, `extraVolumeMounts`,
`podAnnotations`, `podLabels`, `nodeSelector`, `tolerations`, `affinity`,
`topologySpreadConstraints`.

`extraVolumes` is how CSI-driver secret mounts are attached — mounting the volume is
what makes the Secrets Store CSI driver materialize its Secrets. See
`examples/values-external-db-traefik.yaml`.

> The AKS CSI driver runs without `--enable-secret-rotation` on these clusters: it
> writes a materialized Secret only at *creation*. Rotating a Key Vault value requires
> `kubectl delete secret <name>` followed by a rollout restart. A restart alone is not
> enough.
