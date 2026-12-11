# ADR 0025: Focused Usage Profiles for the Local Cluster

## Status
Accepted (2026-12-11). Backlog item 56.

## Context
- The platform runs on one laptop (62 GB RAM, no swap). On 2026-12-11 the pods alone used 13.1 GB and the node had ~10 GB available; the
  biggest pods are Nexus (2.0 GB), NiFi (1.5 GB), OpenSearch (0.9 GB), Authentik (0.8 GB) and the BookAnything backend (0.7 GB).
- Most tasks need a small slice: IAM work needs Keycloak/OpenFGA, tenant backend work needs one tenant's infra, observability is rarely needed.
- `cluster-stop` is all-or-nothing, and scaling by hand is error-prone (OpenBao comes back sealed; stopping the central PostgreSQL sent
  OpenFGA into CrashLoopBackOff on 2026-11-23). ArgoCD runs tenant apps with `selfHeal` and undoes a manual scale-down.

## Decision
1. A **profile** is a set of workloads (`namespace/workload` globs) that must run, declared in `platform/profiles/profiles.toml`. Profiles can
   `extends` others, have `exclude` patterns, take a `{tenant}` placeholder, and combine by union (`PROFILE=iam-lab,obs`).
2. `scripts/usage_profile.py` scales every other Deployment/StatefulSet in the `drr-*` namespaces to 0. The previous replica count is stored in the
   annotation `darueira.io/profile-saved-replicas`, so `apply full` restores it exactly. PVCs, Services and DaemonSets are never touched; no data is lost.
3. A `protected` list is never scaled down: OpenBao (central and per tenant) and the central PostgreSQL.
4. Workloads that are at 0 replicas for another reason (no saved annotation) are left alone.
5. While a tenant namespace has workloads paused by a profile, the automated sync of its ArgoCD Applications is paused (previous policy saved in
   `darueira.io/profile-saved-sync`) and restored when nothing is paused there anymore.
6. The default is a read-only plan. Mutation needs `make profile-up`/`profile-down`/`profile-restore`, which follow the single-writer rule for cluster
   changes. StatefulSets are scaled up first and awaited.
7. Pure logic (matching, inheritance, plan computation) has offline unit tests: `make test-profiles`.

## Consequences
- Frees ~9–10 GB for the IAM or tenant-backend profiles, without stopping MicroK8s.
- Dependencies between workloads are declared by whoever edits a profile; a profile that omits a dependency yields a pod that crash-loops until it is
  added. Estimated memory per profile in the file is from `kubectl top` and goes stale.
- With ArgoCD paused, images promoted by Tekton are not deployed until the namespace is restored (`make profile-restore`).
- Tekton's PipelineRuns and the Temporal/Kafka state live in PVCs and survive; in-flight pipeline runs do not.

## Not decided
- Whether `cluster-start` should apply a default profile; a profile for the Vulcan/IAM lab (to be added with its plan).
