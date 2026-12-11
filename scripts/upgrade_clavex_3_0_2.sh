#!/usr/bin/env bash
# Clavex 1.8.2-lab1 -> 3.0.2-lab1 on the live cluster (item 61). Validated first on a disposable Postgres 17
# restored from a dump of drr_clavex_db: schema 195 -> 217 clean, server healthy with the DML-only login.
#
# 3.0.2 (migration 203, delegation) refuses application logins that OWN the schema objects, so:
#   1. objects move to the maintenance owner (drr_admin) and migrations run as drr_admin;
#   2. the app login `clavex` only gets DML (+ default privileges for future tables) and the runtime role.
# Prerequisite: images clavex:3.0.2-lab1 and clavex-ui:3.0.2-lab1 are on the node (Nexus or `ctr images import`).
# Rollback: scale clavex-server to 0, restore the dump taken here into drr_clavex_db, helm rollback clavex.
set -euo pipefail
KUBECTL=${KUBECTL:-kubectl}
NS=drr-corpshared-plat
IMG=127.0.0.1:32082/darueira-corpshared/clavex:3.0.2-lab1
BK=${BK:-$HOME/Backups/darueira-platform-state}
CHART=${CHART:-$HOME/DevEnvALNS/projects/04-PoC-And-Researches/01-IAM/clavex-darueira-chart}

PGPASS=$($KUBECTL get sts central-postgres -n $NS -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="POSTGRES_PASSWORD")].value}')
psql_adm() { $KUBECTL exec -i -n $NS central-postgres-0 -- psql -U drr_admin -v ON_ERROR_STOP=1 "$@"; }

echo "==> 1/6 fresh dump"; $KUBECTL exec -n $NS central-postgres-0 -- pg_dump -U drr_admin -Fc drr_clavex_db > "$BK/clavex-before-3.0.2-$(date +%Y%m%d-%H%M).dump"
echo "==> 2/6 stop clavex-server and ui"; $KUBECTL scale deploy/clavex-server deploy/clavex-ui -n $NS --replicas=0; sleep 5
echo "==> 3/6 move ownership to the maintenance owner"; psql_adm -d drr_clavex_db -qc "REASSIGN OWNED BY clavex TO drr_admin"
echo "==> 4/6 migrate as drr_admin"
$KUBECTL port-forward -n $NS svc/central-postgres 15432:5432 >/dev/null 2>&1 & PF=$!; trap 'kill $PF 2>/dev/null || true' EXIT; sleep 3
docker run --rm --network host -e CLAVEX_DATABASE_MODE=external \
  -e CLAVEX_DATABASE_DSN="postgres://drr_admin:${PGPASS}@127.0.0.1:15432/drr_clavex_db?sslmode=disable" \
  -e CLAVEX_AUTH_ISSUER_BASE=https://clavex.darueira-corpshared.127.0.0.1.nip.io -e CLAVEX_HTTP_BASE_DOMAIN=clavex.darueira-corpshared.127.0.0.1.nip.io \
  -e CLAVEX_AUTH_ADMIN_SECRET="$($KUBECTL get secret clavex-secrets -n $NS -o jsonpath='{.data.CLAVEX_AUTH_ADMIN_SECRET}' | base64 -d)" \
  -e CLAVEX_AUTH_KEY_BACKEND=db --entrypoint /migrate "$IMG" up
echo "==> 5/6 grants for the application login"
psql_adm -d drr_clavex_db -q <<'SQL'
GRANT USAGE ON SCHEMA identity, sessions, audit, public TO clavex;
GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA identity, sessions, audit, public TO clavex;
GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA identity, sessions, audit, public TO clavex;
GRANT clavex_delegation_runtime TO clavex;
ALTER DEFAULT PRIVILEGES FOR ROLE drr_admin IN SCHEMA identity, sessions, audit, public GRANT SELECT,INSERT,UPDATE,DELETE ON TABLES TO clavex;
ALTER DEFAULT PRIVILEGES FOR ROLE drr_admin IN SCHEMA identity, sessions, audit, public GRANT USAGE,SELECT ON SEQUENCES TO clavex;
SQL
echo "==> 6/6 helm upgrade to 3.0.2-lab1"
helm upgrade clavex "$CHART" -n $NS --reuse-values --set image.tag=3.0.2-lab1 --set ui.image=127.0.0.1:32082/darueira-corpshared/clavex-ui:3.0.2-lab1
$KUBECTL scale deploy/clavex-server deploy/clavex-ui -n $NS --replicas=1
$KUBECTL rollout status deploy/clavex-server -n $NS --timeout=180s
