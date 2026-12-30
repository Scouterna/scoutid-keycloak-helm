{{/*
Name helpers.
*/}}
{{- define "scoutid-keycloak.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "scoutid-keycloak.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "scoutid-keycloak.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "scoutid-keycloak.labels" -}}
helm.sh/chart: {{ include "scoutid-keycloak.chart" . }}
{{ include "scoutid-keycloak.selectorLabels" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{- define "scoutid-keycloak.selectorLabels" -}}
app.kubernetes.io/name: {{ include "scoutid-keycloak.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "scoutid-keycloak.serviceAccountName" -}}
{{- if .Values.serviceAccount.create -}}
{{- default (include "scoutid-keycloak.fullname" .) .Values.serviceAccount.name -}}
{{- else -}}
{{- default "default" .Values.serviceAccount.name -}}
{{- end -}}
{{- end -}}

{{/*
Image reference. appVersion is NOT a usable fallback: it is the Keycloak version,
while the image's semver tags are ScoutID release numbers, so it would always 404.
*/}}
{{- define "scoutid-keycloak.image" -}}
{{- if not .Values.image.tag -}}
{{- fail "image.tag is required; pin a release (x.y.z), `sha-<short>` or `latest` tag (appVersion is the Keycloak version, not an image tag)" -}}
{{- end -}}
{{- printf "%s:%s" .Values.image.repository .Values.image.tag -}}
{{- end -}}

{{/*
Validation guards. Rendered once from the top of deployment.yaml so a bad values
file fails at `helm template` rather than at runtime.
*/}}
{{- define "scoutid-keycloak.validate" -}}
{{- if not .Values.hostname.public -}}
{{- fail "hostname.public is required (bare host, e.g. id.scouterna.se)" -}}
{{- end -}}
{{- if regexMatch "^https?://" .Values.hostname.public -}}
{{- fail "hostname.public must be a bare host without a scheme (the chart adds https://)" -}}
{{- end -}}
{{- if and .Values.hostname.admin (regexMatch "^https?://" .Values.hostname.admin) -}}
{{- fail "hostname.admin must be a bare host without a scheme (the chart adds https://)" -}}
{{- end -}}
{{- if and (gt (int .Values.replicaCount) 1) (not .Values.cache.enabled) -}}
{{- fail "replicaCount > 1 requires cache.enabled=true; without Infinispan/JGroups discovery, sessions break across replicas" -}}
{{- end -}}
{{- if not (has .Values.database.mode (list "cnpg" "external")) -}}
{{- fail "database.mode must be one of: cnpg, external" -}}
{{- end -}}
{{- if not (has .Values.ingress.type (list "ingress" "ingressroute" "none")) -}}
{{- fail "ingress.type must be one of: ingress, ingressroute, none" -}}
{{- end -}}
{{- if eq .Values.database.mode "cnpg" -}}
{{/* Host and credentials are separate concerns: secretName/existingSecret name a
     credential source and say nothing about where the server is. */}}
{{- if not (or .Values.database.cnpg.clusterName .Values.database.cnpg.host) -}}
{{- fail "database.mode=cnpg requires database.cnpg.clusterName (the CloudNativePG Cluster name, from which the -rw service and -app secret are derived) or an explicit database.cnpg.host. Setting only a secret name leaves the host undefined." -}}
{{- end -}}
{{- if not (or .Values.database.cnpg.clusterName .Values.database.cnpg.secretName .Values.database.credentials.existingSecret) -}}
{{- fail "database.mode=cnpg needs a credential source: set database.cnpg.clusterName (uses the generated <cluster>-app secret), database.cnpg.secretName, or database.credentials.existingSecret." -}}
{{- end -}}
{{- end -}}
{{- if eq .Values.database.mode "external" -}}
{{- if not .Values.database.credentials.existingSecret -}}
{{- fail "database.mode=external requires database.credentials.existingSecret (on azure-webservices: the platform's <project>-db secret)" -}}
{{- end -}}
{{- $ext := .Values.database.external -}}
{{- if $ext.fromSecret -}}
{{- $set := list -}}
{{- range $k := list "jdbcUrl" "host" "port" "name" -}}
{{- if index $ext $k -}}
{{- $set = append $set (printf "database.external.%s" $k) -}}
{{- end -}}
{{- end -}}
{{- if $set -}}
{{- fail (printf "%s would be ignored: database.external.fromSecret=true reads host, port and database name from the secret %q. Remove them, or set fromSecret: false to use literal values." (join ", " $set) .Values.database.credentials.existingSecret) -}}
{{- end -}}
{{- else if not (or $ext.jdbcUrl $ext.host) -}}
{{- fail "database.mode=external with fromSecret: false requires database.external.host or database.external.jdbcUrl" -}}
{{- end -}}
{{- end -}}
{{- if and .Values.ingress.admin.enabled (not .Values.hostname.admin) -}}
{{- fail "ingress.admin.enabled=true requires hostname.admin" -}}
{{- end -}}
{{- if .Values.ingress.public.rootRedirect.enabled -}}
{{- if eq .Values.ingress.type "none" -}}
{{- fail "ingress.public.rootRedirect needs the chart's ingress, but ingress.type=none renders none. Set up the redirect in your own ingress, or disable rootRedirect." -}}
{{- end -}}
{{- if not .Values.ingress.public.enabled -}}
{{- fail "ingress.public.rootRedirect requires ingress.public.enabled=true; there is no public route to redirect from" -}}
{{- end -}}
{{- if and (eq .Values.ingress.type "ingress") (ne .Values.ingress.className "traefik") -}}
{{- fail (printf "ingress.public.rootRedirect is a Traefik Middleware and would be silently ignored by ingress controller %q. Use Traefik, or disable rootRedirect and add a redirect annotation for your controller in ingress.annotations." .Values.ingress.className) -}}
{{- end -}}
{{- end -}}
{{- if and .Values.ingress.admin.ipAllowList (eq .Values.ingress.type "ingress") (ne .Values.ingress.className "traefik") -}}
{{- fail (printf "ingress.admin.ipAllowList is enforced by a Traefik Middleware and would be silently ignored by ingress controller %q, leaving the admin host ungated. Either use Traefik, or clear ipAllowList and set an equivalent annotation for your controller in ingress.annotations (nginx: nginx.ingress.kubernetes.io/whitelist-source-range)." .Values.ingress.className) -}}
{{- end -}}
{{- if and .Values.initContainers.waitForDb.enabled (not (include "scoutid-keycloak.dbFromSecret" .)) (not (include "scoutid-keycloak.dbHost" .)) -}}
{{- fail "initContainers.waitForDb.enabled=true needs a resolvable host, but none could be derived (database.external.jdbcUrl does not expose one). Set database.external.host as well, or disable the init container." -}}
{{- end -}}
{{- if and .Values.configCli.enabled (not (or .Values.configCli.configDir .Values.configCli.existingConfigMap .Values.configCli.extraConfig)) -}}
{{- fail "configCli.enabled=true requires configCli.extraConfig, configCli.configDir or configCli.existingConfigMap" -}}
{{- end -}}
{{- include "scoutid-keycloak.validateExtraConfig" . -}}
{{- if and .Values.configCli.configDir .Values.configCli.existingConfigMap -}}
{{- fail "configCli.configDir and configCli.existingConfigMap are mutually exclusive: existingConfigMap wins and configDir would be silently ignored, so your files would never be applied. Set one." -}}
{{- end -}}
{{- if and (or .Values.scoutid.enabled .Values.configCli.enabled) (not .Values.admin.bootstrap.existingSecret) -}}
{{- fail "applying realm config requires admin.bootstrap.existingSecret (config-cli authenticates as that admin). Set it, or disable both scoutid.enabled and configCli.enabled." -}}
{{- end -}}
{{- if and .Values.scoutid.enabled (not .Values.scoutid.deviceCookie.existingSecret) -}}
{{- fail "scoutid.enabled=true requires scoutid.deviceCookie.existingSecret: the ScoutID login flow signs its device cookie with that secret and refuses every login without it. See docs/configuration.md#device-cookie-secret." -}}
{{- end -}}
{{- if and .Values.scoutid.enabled (not .Values.scoutid.tokenKey.existingSecret) -}}
{{- fail "scoutid.enabled=true requires scoutid.tokenKey.existingSecret: the members' Scoutnet tokens are encrypted with that secret, and without it none are stored. See docs/configuration.md#token-encryption-key." -}}
{{- end -}}
{{- if .Values.scoutid.enabled -}}
{{- $actual := include "scoutid-keycloak.scoutidRealm" . -}}
{{- if and .Values.scoutid.realm (ne .Values.scoutid.realm $actual) -}}
{{- fail (printf "scoutid.realm=%q does not match the realm the bundled config targets (%q). The realm is fixed by the chart in this release; setting a different value would report one realm while importing another. Remove the override, or disable scoutid.enabled and supply your own config via configCli." .Values.scoutid.realm $actual) -}}
{{- end -}}
{{- end -}}
{{- if and .Values.scoutid.enabled .Values.configCli.existingConfigMap -}}
{{- fail "scoutid.enabled=true cannot be combined with configCli.existingConfigMap: the bundled ScoutID config would be silently replaced by yours. Disable scoutid.enabled if you are supplying a complete realm config." -}}
{{- end -}}
{{/* Both config sources land in one ConfigMap keyed by basename; a name clash would
     silently drop the bundled file. */}}
{{- if and .Values.scoutid.enabled .Values.configCli.enabled .Values.configCli.configDir -}}
{{- $bundledNames := list -}}
{{- range $p, $_ := .Files.Glob "scoutid-config/*.yaml" -}}
{{- $bundledNames = append $bundledNames (base $p) -}}
{{- end -}}
{{- $glob := include "scoutid-keycloak.configDirGlob" . -}}
{{- range $p, $_ := .Files.Glob $glob -}}
{{- if has (base $p) $bundledNames -}}
{{- fail (printf "configCli.configDir contains %q, which collides with a bundled ScoutID config file of the same name and would silently replace it. Rename it (e.g. 10-%s) or disable scoutid.enabled." (base $p) (base $p)) -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- if and .Values.admin.ensurePermanentAdmin.enabled (not .Values.admin.ensurePermanentAdmin.existingSecret) -}}
{{- fail "admin.ensurePermanentAdmin.enabled=true requires admin.ensurePermanentAdmin.existingSecret" -}}
{{- end -}}
{{- if and .Values.admin.ensurePermanentAdmin.enabled (not .Values.admin.bootstrap.existingSecret) -}}
{{- fail "admin.ensurePermanentAdmin.enabled=true requires admin.bootstrap.existingSecret (the Job authenticates as the bootstrap admin first)" -}}
{{- end -}}
{{/* A ServiceMonitor naming a port the Service does not expose is accepted by the
     API server and then scrapes nothing at all — no error, just missing metrics. */}}
{{- if and .Values.metrics.enabled .Values.metrics.serviceMonitor.enabled -}}
{{- $port := .Values.metrics.serviceMonitor.port | default "management" -}}
{{- if not (has $port (list "http" "management")) -}}
{{- fail (printf "metrics.serviceMonitor.port %q is not a port exposed by the Service (http, management); the ServiceMonitor would silently scrape nothing" $port) -}}
{{- end -}}
{{- end -}}
{{/* Clients are registered by operators and kår groups are synced by the Scoutnet
     provider; neither is declared in Git. keycloak-config-cli deletes whatever the
     config files do not declare, and it does so silently — a verified run with
     managedGroup=full removed every kår subgroup and logged nothing. Refuse to
     render rather than hand someone a Job that quietly destroys live data. */}}
{{- if or .Values.scoutid.enabled .Values.configCli.enabled -}}
{{- if eq .Values.configCli.managedClient "full" -}}
{{- fail "configCli.managedClient=full deletes every client not declared in the config files, including relying parties registered by operators. Use no-delete." -}}
{{- end -}}
{{- if eq .Values.configCli.managedGroup "full" -}}
{{- fail "configCli.managedGroup=full deletes every group not declared in the config files, including the kår groups the Scoutnet provider creates at login, and the user memberships attached to them. Use no-delete." -}}
{{- end -}}
{{- end -}}
{{/* The API server rejects a PodDisruptionBudget carrying both fields
     ("minAvailable and maxUnavailable cannot be both set"), and a PDB with neither
     defaults to minAvailable: 0 — a budget that permits every eviction. Both fail
     at apply time rather than here, so catch them while rendering. */}}
{{- if .Values.podDisruptionBudget.enabled -}}
{{- $min := .Values.podDisruptionBudget.minAvailable -}}
{{- $max := .Values.podDisruptionBudget.maxUnavailable -}}
{{- $hasMin := and (not (kindIs "invalid" $min)) (ne (toString $min) "") -}}
{{- $hasMax := and (not (kindIs "invalid" $max)) (ne (toString $max) "") -}}
{{- if and $hasMin $hasMax -}}
{{- fail "podDisruptionBudget: set either minAvailable or maxUnavailable, not both — the API server rejects a PDB with both fields" -}}
{{- end -}}
{{- if and (not $hasMin) (not $hasMax) -}}
{{- fail "podDisruptionBudget.enabled=true requires either minAvailable or maxUnavailable; a PDB with neither allows every voluntary eviction" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/*
The glob for a user-supplied configCli.configDir. Restricted to the extensions
keycloak-config-cli can actually parse, so a README or a stray editor backup in
that directory is not mounted as realm config. Defined once because the collision
guard and the ConfigMap must agree on exactly which files are in play.
*/}}
{{- define "scoutid-keycloak.configDirGlob" -}}
{{- printf "%s/*.{yaml,yml,json}" (.Values.configCli.configDir | trimSuffix "/") -}}
{{- end -}}

{{/*
Name of the config-cli Job. A Job's pod template is immutable, so a config change
under a fixed name fails the upgrade while the previous Job still exists. The
config checksum in the name makes a changed config a new Job instead; Helm removes
the old one. With an existingConfigMap there is no content to checksum.
*/}}
{{- define "scoutid-keycloak.configJobName" -}}
{{- $base := printf "%s-config" (include "scoutid-keycloak.fullname" .) -}}
{{- if .Values.configCli.existingConfigMap -}}
{{- $base | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $sum := include (print .Template.BasePath "/configmap-realm.yaml") . | sha256sum | trunc 8 -}}
{{- printf "%s-%s" ($base | trunc 54 | trimSuffix "-") $sum -}}
{{- end -}}
{{- end -}}

{{/*
The text of one configCli.extraConfig entry: a string is taken verbatim, a map is
rendered as YAML.
*/}}
{{- define "scoutid-keycloak.extraConfigBody" -}}
{{- if kindIs "string" . -}}
{{- . -}}
{{- else -}}
{{- toYaml . -}}
{{- end -}}
{{- end -}}

{{/*
Guards for configCli.extraConfig. Every failure here would otherwise be silent:
an entry that is never mounted, one that replaces a bundled file, one that is
applied before the bundled file it means to override, or one that creates a new
realm because of a typo in its name.
*/}}
{{- define "scoutid-keycloak.validateExtraConfig" -}}
{{- with .Values.configCli.extraConfig -}}
{{- if not $.Values.configCli.enabled -}}
{{- fail "configCli.extraConfig is set but configCli.enabled=false, so it would never be applied. Set configCli.enabled=true." -}}
{{- end -}}
{{- if $.Values.configCli.existingConfigMap -}}
{{- fail "configCli.extraConfig and configCli.existingConfigMap are mutually exclusive: existingConfigMap replaces the chart's ConfigMap, so extraConfig would never be applied. Put the content in your ConfigMap instead." -}}
{{- end -}}
{{- $bundled := list -}}
{{- $realm := "" -}}
{{- if $.Values.scoutid.enabled -}}
{{- range $p, $_ := $.Files.Glob "scoutid-config/*.yaml" -}}
{{- $bundled = append $bundled (base $p) -}}
{{- end -}}
{{- $realm = include "scoutid-keycloak.scoutidRealm" $ -}}
{{- end -}}
{{- $fromDir := list -}}
{{- if $.Values.configCli.configDir -}}
{{- range $p, $_ := $.Files.Glob (include "scoutid-keycloak.configDirGlob" $) -}}
{{- $fromDir = append $fromDir (base $p) -}}
{{- end -}}
{{- end -}}
{{- $last := $bundled | sortAlpha | last | default "" -}}
{{- range $name, $body := . -}}
{{- if not (regexMatch "^[-._a-zA-Z0-9]+\\.(yaml|yml|json)$" $name) -}}
{{- fail (printf "configCli.extraConfig key %q must be a file name ending in .yaml, .yml or .json, using only letters, digits, '-', '_' and '.'" $name) -}}
{{- end -}}
{{- if has $name $bundled -}}
{{- fail (printf "configCli.extraConfig %q has the same name as a bundled ScoutID config file and would replace it. Rename it so it sorts after %q, e.g. 10-%s" $name $last $name) -}}
{{- end -}}
{{- if has $name $fromDir -}}
{{- fail (printf "configCli.extraConfig %q has the same name as a file in configCli.configDir; one would silently replace the other" $name) -}}
{{- end -}}
{{- if and $last (le $name $last) -}}
{{- fail (printf "configCli.extraConfig %q sorts before the bundled %q. Files are applied in name order, so the bundled file would be applied after yours and undo it. Rename it, e.g. 10-%s" $name $last $name) -}}
{{- end -}}
{{- if not $body -}}
{{- fail (printf "configCli.extraConfig %q is empty" $name) -}}
{{- end -}}
{{- $doc := $body -}}
{{- if kindIs "string" $body -}}
{{- $doc = ternary ($body | fromJson) ($body | fromYaml) (hasSuffix ".json" $name) -}}
{{- end -}}
{{- if not (kindIs "map" $doc) -}}
{{- fail (printf "configCli.extraConfig %q must be a realm document (a map), not a %s" $name (kindOf $doc)) -}}
{{- end -}}
{{- if hasKey $doc "Error" -}}
{{- fail (printf "configCli.extraConfig %q does not parse: %s" $name (index $doc "Error")) -}}
{{- end -}}
{{- if not $doc.realm -}}
{{- fail (printf "configCli.extraConfig %q does not declare a realm; keycloak-config-cli needs one in every file" $name) -}}
{{- end -}}
{{- if and $realm (not (has (toString $doc.realm) (list $realm "master"))) -}}
{{- fail (printf "configCli.extraConfig %q targets realm %q, but the bundled ScoutID config uses %q. keycloak-config-cli would create a new realm rather than change the existing one. Use realm: %s (or master)" $name (toString $doc.realm) $realm $realm) -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/*
Renders a set of files as ConfigMap keys, keyed by basename. Takes a dict of
"files" (a .Files.Glob result) and "root" (the chart context). Shared by the
bundled ScoutID config and a user-supplied configDir so the two cannot drift.
Go's text/template sorts map keys when ranging, so key order is deterministic.
*/}}
{{- define "scoutid-keycloak.configMapData" -}}
{{- $root := .root -}}
{{- range $path, $_ := .files }}
  {{ base $path }}: |
    {{- $root.Files.Get $path | nindent 4 }}
{{- end -}}
{{- end -}}

{{/*
The realm the bundled ScoutID config actually targets, read from the files
themselves so displayed output can never diverge from what is imported. The
bundled master hardening (05-master.yaml) is not the ScoutID realm.
*/}}
{{- define "scoutid-keycloak.scoutidRealm" -}}
{{- $realms := list -}}
{{- range $path, $_ := .Files.Glob "scoutid-config/*.yaml" -}}
{{- $doc := $.Files.Get $path | fromYaml -}}
{{- if and $doc.realm (ne (toString $doc.realm) "master") -}}
{{- $realms = append $realms $doc.realm -}}
{{- end -}}
{{- end -}}
{{- $realms = uniq $realms -}}
{{- if ne (len $realms) 1 -}}
{{- fail (printf "the bundled ScoutID config must target exactly one realm besides master, found %v" $realms) -}}
{{- end -}}
{{- first $realms -}}
{{- end -}}

{{/*
Secret holding the DB username/password.
cnpg: CloudNativePG generates "<cluster>-app" with keys username/password.
*/}}
{{- define "scoutid-keycloak.dbSecretName" -}}
{{- if .Values.database.credentials.existingSecret -}}
{{- .Values.database.credentials.existingSecret -}}
{{- else if .Values.database.cnpg.secretName -}}
{{- .Values.database.cnpg.secretName -}}
{{- else -}}
{{- printf "%s-app" .Values.database.cnpg.clusterName -}}
{{- end -}}
{{- end -}}

{{/*
DB host. cnpg exposes the primary as the "<cluster>-rw" Service.
*/}}
{{- define "scoutid-keycloak.dbHost" -}}
{{- if eq .Values.database.mode "cnpg" -}}
{{- default (printf "%s-rw" .Values.database.cnpg.clusterName) .Values.database.cnpg.host -}}
{{- else -}}
{{- .Values.database.external.host -}}
{{- end -}}
{{- end -}}

{{- define "scoutid-keycloak.dbPort" -}}
{{- if eq .Values.database.mode "cnpg" -}}5432{{- else -}}{{- .Values.database.external.port | default 5432 -}}{{- end -}}
{{- end -}}

{{- define "scoutid-keycloak.dbName" -}}
{{- if eq .Values.database.mode "cnpg" -}}
{{- default "app" .Values.database.cnpg.database -}}
{{- else -}}
{{- default "keycloak" .Values.database.external.name -}}
{{- end -}}
{{- end -}}

{{/*
"true" when host, port and database name come from the credentials secret
(external mode with fromSecret), otherwise empty.
*/}}
{{- define "scoutid-keycloak.dbFromSecret" -}}
{{- if and (eq .Values.database.mode "external") .Values.database.external.fromSecret -}}true{{- end -}}
{{- end -}}

{{/*
JDBC query string without the leading "?": sslmode plus any extra params. Shared
by the full URL and by KC_DB_URL_PROPERTIES so the two forms cannot drift.
*/}}
{{- define "scoutid-keycloak.dbQuery" -}}
{{- $sslMode := ternary (default "disable" .Values.database.cnpg.sslMode) (default "require" .Values.database.external.sslMode) (eq .Values.database.mode "cnpg") -}}
{{- $params := ternary "" (default "" .Values.database.external.params) (eq .Values.database.mode "cnpg") -}}
{{- $query := printf "sslmode=%s" $sslMode -}}
{{- if $params -}}
{{- $query = printf "%s&%s" $query ($params | trimPrefix "&" | trimPrefix "?") -}}
{{- end -}}
{{- $query -}}
{{- end -}}

{{/*
Full JDBC URL. An explicit database.external.jdbcUrl always wins.
Not used with fromSecret, where Keycloak assembles the URL from its parts.
*/}}
{{- define "scoutid-keycloak.jdbcUrl" -}}
{{- if and (eq .Values.database.mode "external") .Values.database.external.jdbcUrl -}}
{{- .Values.database.external.jdbcUrl -}}
{{- else -}}
{{- $host := include "scoutid-keycloak.dbHost" . -}}
{{- $port := include "scoutid-keycloak.dbPort" . -}}
{{- $name := include "scoutid-keycloak.dbName" . -}}
{{- printf "jdbc:postgresql://%s:%s/%s?%s" $host $port $name (include "scoutid-keycloak.dbQuery" .) -}}
{{- end -}}
{{- end -}}

{{/*
KC_HOSTNAME / KC_HOSTNAME_ADMIN want a full URL in this deployment's convention.
Values take a bare host; the scheme is added here.
*/}}
{{- define "scoutid-keycloak.publicUrl" -}}
{{- printf "https://%s" .Values.hostname.public -}}
{{- end -}}

{{- define "scoutid-keycloak.adminUrl" -}}
{{- printf "https://%s" .Values.hostname.admin -}}
{{- end -}}

{{/*
TLS secret names default to <host>-tls with dots normalised to dashes. A wildcard
host must lose its leading "*." — an asterisk is neither a valid resource name nor
valid unquoted YAML.
*/}}
{{- define "scoutid-keycloak.hostToName" -}}
{{- . | trimPrefix "*." | replace "*" "wildcard" | replace "." "-" | trimAll "-" | lower | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "scoutid-keycloak.publicTlsSecret" -}}
{{- default (printf "%s-tls" (include "scoutid-keycloak.hostToName" .Values.hostname.public)) .Values.ingress.public.tlsSecretName -}}
{{- end -}}

{{- define "scoutid-keycloak.adminTlsSecret" -}}
{{- default (printf "%s-tls" (include "scoutid-keycloak.hostToName" .Values.hostname.admin)) .Values.ingress.admin.tlsSecretName -}}
{{- end -}}

{{/*
Internal URL used by the Jobs to reach Keycloak.
*/}}
{{- define "scoutid-keycloak.internalUrl" -}}
{{- printf "http://%s:%d" (include "scoutid-keycloak.fullname" .) (int .Values.service.httpPort) -}}
{{- end -}}
