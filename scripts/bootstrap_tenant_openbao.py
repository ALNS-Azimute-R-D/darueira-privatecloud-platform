#!/usr/bin/env python3
"""Idempotent baseline structure for the PaaS tenant OpenBao (ADR-0016, ADR-0012).

For each tenant namespace it ensures: KV-v2 at secret/, a Transit engine with the tenant key, AppRole auth,
a least-privilege policy and an AppRole role for the tenant apps. Existing objects are left as they are.
No credential is read or written here: the tenant root token already lives in the pod (PREDEFINED_ROOT_TOKEN)
and the commands run inside it through kubectl exec.

Usage: bootstrap_tenant_openbao.py [tenant ...]   (default: every tenant listed in TENANTS)
"""
import os
import subprocess
import sys

KUBECTL = os.environ.get("KUBECTL", "microk8s kubectl").split()

# tenant -> (namespace, apps that get a read policy + approle)
TENANTS = {
    "swfabrik-europe": ("drr-tnt-swfabrik-europe-dev", ["bookanything"]),
    "swfabrik-latam": ("drr-tnt-swfabrik-latam-dev", ["app-identity-studio", "checkout-service"]),
}


def vault(ns, script):
    """Run a shell snippet inside the tenant-openbao pod with VAULT_ADDR/VAULT_TOKEN set."""
    pre = "export VAULT_ADDR=http://127.0.0.1:8200 VAULT_TOKEN=$PREDEFINED_ROOT_TOKEN; "
    cmd = KUBECTL + ["exec", "-n", ns, "deploy/tenant-openbao", "--", "sh", "-c", pre + script]
    return subprocess.run(cmd, capture_output=True, text=True)


def ensure(ns, check, create, label):
    if vault(ns, check).returncode == 0:
        print(f"    [✓] {label} already present")
        return
    res = vault(ns, create)
    if res.returncode != 0:
        print(f"    [✗] {label}: {res.stderr.strip() or res.stdout.strip()}")
        sys.exit(1)
    print(f"    [✓] {label} created")


def bootstrap(tenant):
    ns, apps = TENANTS[tenant]
    print(f"--> Tenant OpenBao {tenant} ({ns})")
    ensure(ns, "vault secrets list | grep -q '^secret/'", "vault secrets enable -path=secret kv-v2", "KV engine secret/")
    ensure(ns, "vault secrets list | grep -q '^transit/'", "vault secrets enable transit", "Transit engine")
    key = f"tenant-{tenant}-key"
    ensure(ns, f"vault read transit/keys/{key}", f"vault write -f transit/keys/{key} type=aes256-gcm96", f"Transit key {key}")
    ensure(ns, "vault auth list | grep -q '^approle/'", "vault auth enable approle", "AppRole auth")
    for app in apps:
        policy = f"{app}-read"
        rules = (f'path "secret/data/{app}/*" {{ capabilities = ["read"] }}\n'
                 f'path "transit/encrypt/{key}" {{ capabilities = ["update"] }}\n'
                 f'path "transit/decrypt/{key}" {{ capabilities = ["update"] }}\n')
        # policies are declarative: always write, so the file below is the source of truth
        res = vault(ns, f"printf '%s' '{rules}' | vault policy write {policy} -")
        if res.returncode != 0:
            print(f"    [✗] policy {policy}: {res.stderr.strip()}")
            sys.exit(1)
        print(f"    [✓] Policy {policy} applied")
        ensure(ns, f"vault read auth/approle/role/{app}",
               f"vault write auth/approle/role/{app} token_policies={policy} token_ttl=1h token_max_ttl=4h",
               f"AppRole role {app}")


if __name__ == "__main__":
    wanted = sys.argv[1:] or list(TENANTS)
    for t in wanted:
        if t not in TENANTS:
            sys.exit(f"unknown tenant {t}; known: {', '.join(TENANTS)}")
        bootstrap(t)
    print("\n[✓] Tenant OpenBao baseline applied")
