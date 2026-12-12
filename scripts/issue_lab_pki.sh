#!/usr/bin/env bash
# Lab PKI (backlog item 63): new Root CA + one wildcard server certificate that covers EVERY hostname of the platform
# (corpshared, acme, swfabrik-europe, swfabrik-latam; nip.io / sslip.io / .local; IPs), published to the cluster as the
# Secret `darueira-tenant-wildcard-tls` (tls.crt, tls.key, ca.crt). Idempotent: keeps the CA, reissues the leaf only when
# it is missing, close to expiry (<60 days) or when the SAN list below changed.
#
# KEYS NEVER GO TO GIT. Everything private stays in $PKI_DIR (default ~/.config/darueira/pki, 700/600). Only the PUBLIC root
# certificate is copied to platform/pki/ so it can be distributed (browser, OS, pods).
#
# Why a second Secret instead of replacing `darueira-wildcard-tls`: the old CA is trusted by many pods (temporal, jsreport,
# stalwart, forgejo mount its ca.crt). APISIX serves the new certificate only for the tenant SNIs (bootstrap_apisix_routes.py),
# so nothing that trusts the old CA breaks. Migrating the rest to the new CA is phase 2 (docs/runbooks/lab-pki.md).
set -euo pipefail
PKI_DIR=${PKI_DIR:-$HOME/.config/darueira/pki}
KUBECTL=${KUBECTL:-kubectl}
NS=drr-corpshared-plat
SECRET=darueira-tenant-wildcard-tls
CA_CN="Darueira Lab Root CA 2026-12"
REPO_PUB="$(cd "$(dirname "$0")/.." && pwd)/platform/pki"
umask 077; mkdir -p "$PKI_DIR"; chmod 700 "$PKI_DIR"

# --- SAN list ----------------------------------------------------------------------------------------------------
SUFFIXES=(127.0.0.1.nip.io 192.168.178.84.nip.io 127.0.0.1.sslip.io local)
GROUPS_=(darueira-corpshared darueira-tnt-acme darueira-tnt-swfabrik-europe darueira-tnt-swfabrik-latam swfabrik-europe swfabrik-latam)
SANS=()
for g in "${GROUPS_[@]}"; do for s in "${SUFFIXES[@]}"; do SANS+=("DNS:*.$g.$s"); done; done
SANS+=("DNS:*.127.0.0.1.nip.io" "DNS:*.local" "DNS:localhost"
       "DNS:keycloak.drr-corpshared-plat.svc.cluster.local" "DNS:stalwart-mail.drr-corpshared-plat.svc.cluster.local"
       "IP:127.0.0.1" "IP:192.168.178.84")
SAN_LINE=$(IFS=,; echo "${SANS[*]}")
SAN_HASH=$(printf '%s' "$SAN_LINE" | sha256sum | cut -c1-16)

# --- Root CA -----------------------------------------------------------------------------------------------------
if [ ! -s "$PKI_DIR/root-ca.key" ]; then
  echo "==> creating Root CA '$CA_CN' (RSA 4096, 10 years)"
  openssl req -x509 -newkey rsa:4096 -nodes -keyout "$PKI_DIR/root-ca.key" -out "$PKI_DIR/root-ca.crt" -days 3650 -sha256 \
    -subj "/CN=$CA_CN/O=Darueira Enterprise Private Cloud/OU=Security Platform" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -addext "subjectKeyIdentifier=hash" 2>/dev/null
fi

# --- leaf --------------------------------------------------------------------------------------------------------
need_leaf=1
if [ -s "$PKI_DIR/wildcard.crt" ] && [ -s "$PKI_DIR/wildcard.key" ] && [ "$(cat "$PKI_DIR/wildcard.sanhash" 2>/dev/null)" = "$SAN_HASH" ] \
   && openssl x509 -in "$PKI_DIR/wildcard.crt" -noout -checkend $((60*86400)) >/dev/null 2>&1; then need_leaf=0; fi
if [ "$need_leaf" = 1 ]; then
  echo "==> issuing the wildcard server certificate (RSA 2048, 825 days, ${#SANS[@]} SANs)"
  openssl req -new -newkey rsa:2048 -nodes -keyout "$PKI_DIR/wildcard.key" -out "$PKI_DIR/wildcard.csr" \
    -subj "/CN=*.darueira-corpshared.127.0.0.1.nip.io/O=Darueira Enterprise Private Cloud/OU=Security Platform" 2>/dev/null
  cat > "$PKI_DIR/wildcard.ext" <<EOF
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
subjectAltName=$SAN_LINE
EOF
  openssl x509 -req -in "$PKI_DIR/wildcard.csr" -CA "$PKI_DIR/root-ca.crt" -CAkey "$PKI_DIR/root-ca.key" -CAcreateserial \
    -out "$PKI_DIR/wildcard.crt" -days 825 -sha256 -extfile "$PKI_DIR/wildcard.ext" 2>/dev/null
  printf '%s' "$SAN_HASH" > "$PKI_DIR/wildcard.sanhash"
fi
openssl verify -CAfile "$PKI_DIR/root-ca.crt" "$PKI_DIR/wildcard.crt" >/dev/null

# --- publish -----------------------------------------------------------------------------------------------------
python3 - "$PKI_DIR" "$NS" "$SECRET" <<'PY' | $KUBECTL apply -f - >/dev/null
import base64, json, sys
d, ns, name = sys.argv[1:4]
b = lambda f: base64.b64encode(open(f"{d}/{f}", "rb").read()).decode()
print(json.dumps({"apiVersion": "v1", "kind": "Secret", "type": "kubernetes.io/tls",
                  "metadata": {"name": name, "namespace": ns, "labels": {"darueira.io/managed-by": "issue_lab_pki"}},
                  "data": {"tls.crt": b("wildcard.crt"), "tls.key": b("wildcard.key"), "ca.crt": b("root-ca.crt")}}))
PY
mkdir -p "$REPO_PUB"; cp "$PKI_DIR/root-ca.crt" "$REPO_PUB/darueira-lab-root-ca-2026-12.crt"; chmod 644 "$REPO_PUB/darueira-lab-root-ca-2026-12.crt"
cp "$PKI_DIR/root-ca.crt" "$HOME/.config/darueira/darueira-lab-root-ca-2026-12.pem"
echo "==> Secret $NS/$SECRET published"
openssl x509 -in "$PKI_DIR/root-ca.crt" -noout -subject -enddate -fingerprint -sha256 | sed 's/^/    CA  /'
openssl x509 -in "$PKI_DIR/wildcard.crt" -noout -enddate | sed 's/^/    leaf /'
echo "    public CA certificate: $REPO_PUB/darueira-lab-root-ca-2026-12.crt"
