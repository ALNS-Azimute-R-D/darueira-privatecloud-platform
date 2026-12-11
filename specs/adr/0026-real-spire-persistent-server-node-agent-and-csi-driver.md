# ADR 0026: Real SPIRE — Persistent Server, Node Agent and SPIFFE CSI Driver

## Status
Accepted (amends ADR-0012: the SPIRE part moves from a placeholder to a working deployment)

## Context
ADR-0012 decided on SPIRE for workload identity, but the cluster ran a "placeholder": a `spire-server` Deployment with an `emptyDir` datastore and an in-memory `KeyManager`, no agent and no way for a pod to obtain an SVID. Every restart of the pod erased the registration entries and issued a new CA, silently invalidating the JWT public keys that OpenBao `auth/spiffe` trusts. This is the likely reason the SPIRE/OpenBao structure was "created twice and lost".

## Decision
1. **Server** (`drr-corpshared-secr-internal`, restricted PSS): `StatefulSet spire-server` 1.12.2 with the datastore (SQLite) and the `disk` KeyManager on a persistent volume (`/mnt/FileBuckets01/darueira-platform/data/corpshared-secr/spire-server`), `k8s_psat` node attestation for the cluster `darueira-lab`, the `k8sbundle` notifier publishing the trust bundle to the ConfigMap `spire-bundle`, health endpoints for probes, `ca_ttl` 720h.
2. **Agent and CSI driver** run in a dedicated namespace `drr-corpshared-secr-spire` labelled Pod Security `privileged`, because they need `hostPath`, `hostPID` and (CSI) privileged containers with bidirectional mount propagation. The restricted namespaces keep their profile. The agent is a DaemonSet (SPIRE 1.12.2); the SPIFFE CSI driver (0.2.8) with `csi-node-driver-registrar` exposes the Workload API socket to pods as an ephemeral `csi.spiffe.io` volume, so pods need no hostPath.
3. **Registration**: workload entries are children of a node alias `spiffe://darueira.local/k8s-cluster-nodes` (selector `k8s_psat:cluster:darueira-lab`) instead of a single hard-coded agent ID; `scripts/bootstrap_spire_openbao.py` creates the alias and the entries idempotently.
4. **OpenBao**: `auth/spiffe` keeps trusting the JWT keys of the SPIRE bundle. Keys rotate within `ca_ttl`; re-running `make bootstrap-spire` refreshes them. Replacing the static keys with the SPIRE OIDC discovery provider (`jwks_url`) is the follow-up.

## Consequences
- Entries, CA and keys survive restarts; the OpenBao trust no longer breaks on a pod restart.
- Pods can obtain X.509/JWT SVIDs through the CSI volume; the namespace `drr-corpshared-secr-spire` is the only new privileged surface and gets a Cilium network policy and resource limits.
- microk8s paths: kubelet root is `/var/snap/microk8s/common/var/lib/kubelet`.
- Single replica server on one node: no HA (accepted for the lab).
