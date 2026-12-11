#!/usr/bin/env python3
"""End-to-end check of ADR-0026: a real pod gets SVIDs from the node agent through the CSI volume, and the JWT
SVID logs in to OpenBao (auth/spiffe) with the tenant role and reads the tenant secret path policy.
Needs OPENBAO_HOST (port-forward) from `make validate-spire-agent`. No credential is printed or stored."""
import json, os, subprocess, sys, time, urllib.request, urllib.error

K = os.environ.get("KUBECTL", "microk8s kubectl").split()
NS = "drr-tnt-swfabrik-latam-dev"
HOST = os.environ["OPENBAO_HOST"]
ROLE, POLICY = "tenant-swfabrik-latam-role", "tenant-swfabrik-latam"
EXPECT = f"spiffe://darueira.local/ns/{NS}/sa/default"


def kc(*a, check=True):
    r = subprocess.run(K + list(a), capture_output=True, text=True)
    if check and r.returncode:
        sys.exit(f"kubectl {' '.join(a)}: {r.stderr.strip()}")
    return r.stdout


kc("delete", "pod", "spire-selftest", "-n", NS, "--ignore-not-found")
kc("apply", "-n", NS, "-f", "platform/spire/selftest-pod.yaml")
for _ in range(40):
    phase = kc("get", "pod", "spire-selftest", "-n", NS, "-o", "jsonpath={.status.phase}", check=False)
    if phase in ("Succeeded", "Failed"):
        break
    time.sleep(3)
assert phase == "Succeeded", f"selftest pod ended in phase {phase!r}"
x509 = kc("logs", "spire-selftest", "-n", NS, "-c", "x509")
assert EXPECT in x509, "X.509 SVID with the expected SPIFFE ID not received"
print(f"[✓] pod received an X.509 SVID: {EXPECT}")
jwt_log = kc("logs", "spire-selftest", "-n", NS, "-c", "jwt").splitlines()
token = next(l.strip() for l in jwt_log if l.strip().startswith("ey"))
print("[✓] pod received a JWT SVID (audience openbao)")

req = urllib.request.Request(f"http://{HOST}/v1/auth/spiffe/login", method="POST",
                             data=json.dumps({"role": ROLE, "jwt": token}).encode(),
                             headers={"Content-Type": "application/json"})
try:
    auth = json.load(urllib.request.urlopen(req, timeout=15))["auth"]
except urllib.error.HTTPError as e:
    sys.exit(f"[✗] OpenBao rejected the JWT SVID: HTTP {e.code} {e.read().decode()[:200]}")
assert POLICY in auth["policies"], f"policy {POLICY} missing: {auth['policies']}"
print(f"[✓] OpenBao accepted the JWT SVID -> policies {auth['policies']}")
kc("delete", "pod", "spire-selftest", "-n", NS, "--ignore-not-found")
print("\n[✓✓✓] SPIRE agent + CSI + OpenBao SPIFFE login verified end to end")
