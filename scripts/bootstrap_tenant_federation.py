#!/usr/bin/env python3
"""Tenant federation bootstrap (backlog item 63), idempotent. Runs on the host, talks to the cluster with kubectl.

For one tenant (europe | latam) it makes sure that
  1. the tenant Keycloak has the OIDC client `tenant-minio` (client roles consoleAdmin/readwrite/readonly, a `policy`
     claim built from those roles) so the tenant MinIO console can log in with the tenant Keycloak;
  2. the tenant Keycloak has BOTH identity providers: `darueira-central-keycloak` (created by
     bootstrap_tenant_keycloak_iam.py) and `darueira-central-clavex` (Clavex Central, org of the same name);
  3. Clavex has the confidential OIDC client `tenant-keycloak-<tenant>` that the Keycloak broker uses.

No secret is stored in the repository: client secrets are generated here and kept in two Kubernetes Secrets of the tenant
namespace (`tenant-minio-oidc`, `tenant-keycloak-clavex-idp`; key `clientSecret`). Admin credentials are read from the
cluster at run time and never printed.

Usage: scripts/bootstrap_tenant_federation.py --tenant europe|latam [--validate] [--minio-admin USER]
"""
import argparse, base64, json, os, secrets, socket, subprocess, sys, time
import urllib.error, urllib.parse, urllib.request

KUBECTL = os.environ.get("KUBECTL", "kubectl")
PLAT = "drr-corpshared-plat"
CLAVEX_EXTERNAL = "https://clavex.darueira-corpshared.127.0.0.1.nip.io"
CLAVEX_INTERNAL = f"http://clavex.{PLAT}.svc.cluster.local:8080"
CENTRAL_IDP, CLAVEX_IDP = "darueira-central-keycloak", "darueira-central-clavex"
MINIO_CLIENT = "tenant-minio"
MINIO_ROLES = ("consoleAdmin", "readwrite", "readonly")
TENANTS = {
    "europe": {"ns": "drr-tnt-swfabrik-europe-dev", "realm": "swfabrik-europe", "clavex_org": "swfabrik-europe", "port": 18081},
    "latam": {"ns": "drr-tnt-swfabrik-latam-dev", "realm": "swfabrik-latam", "clavex_org": "swfabrik-latam", "port": 18082},
}


def kc_hosts(t):
    return [f"keycloak.darueira-tnt-swfabrik-{t}.127.0.0.1.nip.io", f"keycloak.swfabrik-{t}.127.0.0.1.nip.io"]


def minio_hosts(t):
    return [f"minio.darueira-tnt-swfabrik-{t}.127.0.0.1.nip.io", f"minio.swfabrik-{t}.127.0.0.1.nip.io"]


def kubectl(*args, input=None):
    r = subprocess.run([KUBECTL, *args], input=input, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args[:4])}... failed: {r.stderr.strip()[:300]}")
    return r.stdout


def secret_get(ns, name, key):
    r = subprocess.run([KUBECTL, "get", "secret", name, "-n", ns, "-o", f"jsonpath={{.data.{key}}}"], capture_output=True, text=True)
    return base64.b64decode(r.stdout).decode() if r.returncode == 0 and r.stdout else None


def secret_put(ns, name, key, value):
    doc = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": name, "namespace": ns,
           "labels": {"darueira.io/managed-by": "bootstrap_tenant_federation"}},
           "type": "Opaque", "data": {key: base64.b64encode(value.encode()).decode()}}
    kubectl("apply", "-f", "-", input=json.dumps(doc))


def deploy_env(ns, deploy, name):
    d = json.loads(kubectl("get", "deploy", deploy, "-n", ns, "-o", "json"))
    for c in d["spec"]["template"]["spec"]["containers"]:
        for e in c.get("env", []):
            if e["name"] == name:
                if "value" in e:
                    return e["value"]
                ref = e["valueFrom"]["secretKeyRef"]
                return secret_get(ns, ref["name"], ref["key"])
    raise RuntimeError(f"env {name} not found in {deploy}")


def bcrypt_hash(plain):
    """bcrypt (cost 12, $2a$) through pgcrypto in a throwaway local Postgres: nothing is installed in the cluster."""
    cn = f"pgtmp-fed-{os.getpid()}"
    subprocess.run(["docker", "run", "-d", "--rm", "--name", cn, "-e", "POSTGRES_PASSWORD=x", "postgres:17-alpine"],
                   check=True, capture_output=True)
    try:
        for _ in range(30):
            if subprocess.run(["docker", "exec", cn, "pg_isready", "-U", "postgres"], capture_output=True).returncode == 0:
                break
            time.sleep(1)
        time.sleep(2)
        sql = f"create extension pgcrypto; select crypt('{plain}', gen_salt('bf', 12));"
        out = subprocess.run(["docker", "exec", "-i", cn, "psql", "-U", "postgres", "-Atq"], input=sql, capture_output=True,
                             text=True, check=True).stdout.strip().splitlines()[-1]
        assert out.startswith("$2a$12$"), "unexpected hash"
        return out
    finally:
        subprocess.run(["docker", "stop", cn], capture_output=True)


class Keycloak:
    def __init__(self, ns, port):
        self.ns, self.port = ns, port
        self.pf = subprocess.Popen([KUBECTL, "port-forward", "-n", ns, "svc/tenant-keycloak", f"{port}:8080"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(30):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                time.sleep(1)
        self.base = f"http://127.0.0.1:{port}"
        user, pw = deploy_env(ns, "tenant-keycloak", "KEYCLOAK_ADMIN"), deploy_env(ns, "tenant-keycloak", "KEYCLOAK_ADMIN_PASSWORD")
        body = urllib.parse.urlencode({"grant_type": "password", "client_id": "admin-cli", "username": user, "password": pw}).encode()
        self.token = json.load(urllib.request.urlopen(f"{self.base}/realms/master/protocol/openid-connect/token", body, timeout=20))["access_token"]

    def close(self):
        self.pf.terminate()

    def req(self, method, path, data=None, ok404=False):
        r = urllib.request.Request(f"{self.base}/admin/realms/{path}", method=method,
                                   data=json.dumps(data).encode() if data is not None else None,
                                   headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            if e.code == 404 and ok404:
                return None
            raise RuntimeError(f"Keycloak {method} {path} -> {e.code}: {e.read().decode()[:300]}")


def ensure_minio_client(kc, t, cfg, minio_admin):
    realm, ns = cfg["realm"], cfg["ns"]
    print(f"--> [{t}] tenant MinIO client '{MINIO_CLIENT}' in realm {realm}")
    sec = secret_get(ns, "tenant-minio-oidc", "clientSecret")
    new_secret = sec is None
    sec = sec or secrets.token_urlsafe(32)
    uris = [f"{s}://{h}/oauth_callback" for h in minio_hosts(t) for s in ("http", "https")]
    rep = {"clientId": MINIO_CLIENT, "name": f"MinIO console ({t})", "enabled": True, "protocol": "openid-connect",
           "publicClient": False, "standardFlowEnabled": True, "directAccessGrantsEnabled": False, "serviceAccountsEnabled": False,
           "redirectUris": uris, "webOrigins": ["+"], "secret": sec, "attributes": {"pkce.code.challenge.method": "S256"}}
    found = kc.req("GET", f"{realm}/clients?clientId={MINIO_CLIENT}")
    if found:
        cid = found[0]["id"]
        kc.req("PUT", f"{realm}/clients/{cid}", {**found[0], **rep})
        print("    [=] client updated")
    else:
        kc.req("POST", f"{realm}/clients", rep)
        cid = kc.req("GET", f"{realm}/clients?clientId={MINIO_CLIENT}")[0]["id"]
        print("    [+] client created")
    if new_secret:
        secret_put(ns, "tenant-minio-oidc", "clientSecret", sec)
        print(f"    [+] Secret {ns}/tenant-minio-oidc created")
    roles = {}
    for r in MINIO_ROLES:
        got = kc.req("GET", f"{realm}/clients/{cid}/roles/{r}", ok404=True)
        if got is None:
            kc.req("POST", f"{realm}/clients/{cid}/roles", {"name": r})
            got = kc.req("GET", f"{realm}/clients/{cid}/roles/{r}")
            print(f"    [+] client role {r}")
        roles[r] = got
    # every user of the realm is read-only by default (composite of default-roles-<realm>)
    default = kc.req("GET", f"{realm}/roles/default-roles-{realm}")
    comp = kc.req("GET", f"{realm}/roles-by-id/{default['id']}/composites")
    if not any(c.get("id") == roles["readonly"]["id"] for c in comp):
        kc.req("POST", f"{realm}/roles-by-id/{default['id']}/composites", [roles["readonly"]])
        print("    [+] readonly added to the realm default roles")
    # the `policy` claim = the user's roles of this client only (MinIO matches them to its canned policies)
    mappers = kc.req("GET", f"{realm}/clients/{cid}/protocol-mappers/models")
    if not any(m["name"] == "policy-from-client-roles" for m in mappers):
        kc.req("POST", f"{realm}/clients/{cid}/protocol-mappers/models", {
            "name": "policy-from-client-roles", "protocol": "openid-connect", "protocolMapper": "oidc-usermodel-client-role-mapper",
            "config": {"usermodel.clientRoleMapping.clientId": MINIO_CLIENT, "claim.name": "policy", "multivalued": "true",
                       "jsonType.label": "String", "id.token.claim": "true", "access.token.claim": "true", "userinfo.token.claim": "true"}})
        print("    [+] protocol mapper policy-from-client-roles")
    if minio_admin:
        name = f"minio-admin-{minio_admin}"
        imaps = kc.req("GET", f"{realm}/identity-provider/instances/{CENTRAL_IDP}/mappers", ok404=True) or []
        if CENTRAL_IDP and not any(m["name"] == name for m in imaps):
            kc.req("POST", f"{realm}/identity-provider/instances/{CENTRAL_IDP}/mappers", {
                "name": name, "identityProviderAlias": CENTRAL_IDP, "identityProviderMapper": "oidc-advanced-role-idp-mapper",
                "config": {"claims": json.dumps([{"key": "preferred_username", "value": minio_admin}]),
                           "role": f"{MINIO_CLIENT}.consoleAdmin", "syncMode": "FORCE"}})
            print(f"    [+] IdP mapper {name}: central user {minio_admin} -> consoleAdmin")
        users = kc.req("GET", f"{realm}/users?username={minio_admin}&exact=true")
        if users:
            kc.req("POST", f"{realm}/users/{users[0]['id']}/role-mappings/clients/{cid}", [roles["consoleAdmin"]])
            print(f"    [+] existing user {minio_admin}: consoleAdmin")


def central_hardcoded_mappers(kc, realm):
    return [m for m in (kc.req("GET", f"{realm}/identity-provider/instances/{CENTRAL_IDP}/mappers", ok404=True) or [])
            if m.get("identityProviderMapper") == "oidc-hardcoded-role-idp-mapper"]


def ensure_clavex_client(t, cfg):
    ns, realm, org = cfg["ns"], cfg["realm"], cfg["clavex_org"]
    cid = f"tenant-keycloak-{t}"
    sec = secret_get(ns, "tenant-keycloak-clavex-idp", "clientSecret")
    new_secret = sec is None
    sec = sec or secrets.token_urlsafe(32)
    uris = [f"{s}://{h}/realms/{realm}/broker/{CLAVEX_IDP}/endpoint" for h in kc_hosts(t) for s in ("http", "https")]
    arr = "{" + ",".join(f'"{u}"' for u in uris) + "}"
    h = bcrypt_hash(sec) if new_secret else None
    sql = f"""
\\set ON_ERROR_STOP on
insert into identity.oidc_clients (client_id, org_id, name, client_secret_hash, redirect_uris, post_logout_redirect_uris,
    grant_types, response_types, scopes, token_endpoint_auth_method, require_pkce)
select :'cid', o.id, :'cname', :'h', :'uris'::text[], :'uris'::text[],
    '{{authorization_code}}', '{{code}}', '{{openid,profile,email}}', 'client_secret_post', true
from identity.organizations o where o.slug = :'org'
  and not exists (select 1 from identity.oidc_clients c where c.client_id = :'cid' and c.org_id = o.id);
update identity.oidc_clients c set redirect_uris = :'uris'::text[], is_active = true, updated_at = now()
  {", client_secret_hash = :'h'" if new_secret else ""}
  from identity.organizations o where o.id = c.org_id and o.slug = :'org' and c.client_id = :'cid';
select count(*) from identity.oidc_clients c join identity.organizations o on o.id = c.org_id where o.slug = :'org' and c.client_id = :'cid';
"""
    out = kubectl("exec", "-i", "-n", PLAT, "central-postgres-0", "--", "psql", "-U", "drr_admin", "-d", "drr_clavex_db", "-Atq",
                  "-v", f"cid={cid}", "-v", f"cname=Keycloak broker ({realm})", "-v", f"h={h or 'unchanged'}",
                  "-v", f"uris={arr}", "-v", f"org={org}", input=sql).strip().splitlines()[-1]
    assert out == "1", f"Clavex client row count {out}"
    if new_secret:
        secret_put(ns, "tenant-keycloak-clavex-idp", "clientSecret", sec)
        print(f"    [+] Secret {ns}/tenant-keycloak-clavex-idp created")
    print(f"    [✓] Clavex client {cid} in org {org} (redirect URIs: {len(uris)})")
    return cid, sec


def ensure_clavex_idp(kc, t, cfg):
    realm, org = cfg["realm"], cfg["clavex_org"]
    print(f"--> [{t}] Clavex Central IdP in realm {realm}")
    cid, sec = ensure_clavex_client(t, cfg)
    base_ext, base_int = f"{CLAVEX_EXTERNAL}/{org}", f"{CLAVEX_INTERNAL}/{org}"
    rep = {"alias": CLAVEX_IDP, "displayName": "Clavex Central", "providerId": "oidc", "enabled": True, "trustEmail": False,
           "storeToken": False, "addReadTokenRoleOnCreate": False, "firstBrokerLoginFlowAlias": "first broker login",
           "config": {"clientId": cid, "clientSecret": sec, "clientAuthMethod": "client_secret_post",
                      "authorizationUrl": f"{base_ext}/authorize", "tokenUrl": f"{base_int}/token",
                      "userInfoUrl": f"{base_int}/userinfo", "jwksUrl": f"{base_int}/.well-known/jwks.json",
                      "logoutUrl": f"{base_ext}/logout", "issuer": base_ext, "validateSignature": "true", "useJwksUrl": "true",
                      "defaultScope": "openid profile email", "pkceEnabled": "true", "pkceMethod": "S256", "syncMode": "IMPORT"}}
    if kc.req("GET", f"{realm}/identity-provider/instances/{CLAVEX_IDP}", ok404=True):
        kc.req("PUT", f"{realm}/identity-provider/instances/{CLAVEX_IDP}", rep)
        print("    [=] IdP updated")
    else:
        kc.req("POST", f"{realm}/identity-provider/instances", rep)
        print("    [+] IdP created")
    have = {m["name"] for m in kc.req("GET", f"{realm}/identity-provider/instances/{CLAVEX_IDP}/mappers")}
    wanted = [{"name": "username-from-email", "identityProviderAlias": CLAVEX_IDP, "identityProviderMapper": "oidc-username-idp-mapper",
               "config": {"template": "${CLAIM.email}", "target": "LOCAL", "syncMode": "FORCE"}}]
    for m in central_hardcoded_mappers(kc, realm):  # same tenant roles as the users brokered from the central Keycloak
        wanted.append({"name": m["name"], "identityProviderAlias": CLAVEX_IDP, "identityProviderMapper": m["identityProviderMapper"],
                       "config": m["config"]})
    for m in wanted:
        if m["name"] not in have:
            kc.req("POST", f"{realm}/identity-provider/instances/{CLAVEX_IDP}/mappers", m)
            print(f"    [+] mapper {m['name']}")


def validate(kc, t, cfg):
    realm, ns = cfg["realm"], cfg["ns"]
    ok = True

    def check(cond, msg):
        nonlocal ok
        ok &= bool(cond)
        print(f"    [{'✓' if cond else '✗'}] {msg}")
    print(f"--> [{t}] validation")
    idps = {i["alias"]: i for i in kc.req("GET", f"{realm}/identity-provider/instances")}
    check(CENTRAL_IDP in idps and idps[CENTRAL_IDP]["enabled"], f"IdP {CENTRAL_IDP} enabled")
    check(CLAVEX_IDP in idps and idps[CLAVEX_IDP]["enabled"], f"IdP {CLAVEX_IDP} enabled")
    cl = kc.req("GET", f"{realm}/clients?clientId={MINIO_CLIENT}")
    check(cl, f"client {MINIO_CLIENT} exists")
    check(secret_get(ns, "tenant-minio-oidc", "clientSecret"), "Secret tenant-minio-oidc present")
    check(secret_get(ns, "tenant-keycloak-clavex-idp", "clientSecret"), "Secret tenant-keycloak-clavex-idp present")
    # Clavex answers the discovery document the IdP depends on
    r = subprocess.run([KUBECTL, "exec", "-n", ns, "deploy/tenant-keycloak", "--", "sh", "-c",
                        f"exec 3<>/dev/tcp/clavex.{PLAT}.svc.cluster.local/8080 && printf 'GET /{cfg['clavex_org']}/.well-known/openid-configuration HTTP/1.0\\r\\n\\r\\n' >&3 && head -n1 <&3"],
                       capture_output=True, text=True)
    check("200" in r.stdout, f"Keycloak pod reaches Clavex discovery ({r.stdout.strip() or r.stderr.strip()[:80]})")
    d = json.loads(kubectl("get", "deploy", "tenant-minio", "-n", ns, "-o", "json"))
    envs = {e["name"] for c in d["spec"]["template"]["spec"]["containers"] for e in c.get("env", [])}
    check("MINIO_IDENTITY_OPENID_CONFIG_URL" in envs, "tenant-minio has MINIO_IDENTITY_OPENID_* configured")
    check(d["status"].get("readyReplicas") == 1, "tenant-minio Ready")
    if cl:
        user = kc.req("GET", f"{realm}/users?max=1")
        if user:  # token the MinIO client would get, evaluated by Keycloak
            tok = kc.req("GET", f"{realm}/clients/{cl[0]['id']}/evaluate-scopes/generate-example-access-token?userId={user[0]['id']}&scope=openid")
            check("policy" in tok, f"claim `policy` in the MinIO token of user {user[0]['username']}: {tok.get('policy')}")
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", required=True, choices=sorted(TENANTS))
    ap.add_argument("--validate", action="store_true", help="read-only checks")
    ap.add_argument("--minio-admin", default="andre.nascimento", help="central user that gets consoleAdmin on the tenant MinIO ('' = nobody)")
    a = ap.parse_args()
    t, cfg = a.tenant, TENANTS[a.tenant]
    kc = Keycloak(cfg["ns"], cfg["port"])
    try:
        if a.validate:
            sys.exit(0 if validate(kc, t, cfg) else 1)
        ensure_minio_client(kc, t, cfg, a.minio_admin)
        ensure_clavex_idp(kc, t, cfg)
        print(f"[✓] federation bootstrap done for {t}")
    finally:
        kc.close()


if __name__ == "__main__":
    main()
