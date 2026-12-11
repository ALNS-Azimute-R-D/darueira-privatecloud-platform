# Architecture Decision Records (ADRs)

## Overview
This directory contains Architecture Decision Records (ADRs) following the MADR template for all major architectural choices in the `darueira-privatecloud-platform` project.

## Index
- [ADR-0001: Record Architecture Decisions](file:///home/andre.nascimento/DevEnvALNS/projects/03-PoCs-And-Researches/ALNS-Azimute-R-D/darueira-privatecloud-platform/specs/adr/0001-record-architecture-decisions.md)
- [ADR-0002: ReBAC Fine-Grained Authorization with OpenFGA](file:///home/andre.nascimento/DevEnvALNS/projects/03-PoCs-And-Researches/ALNS-Azimute-R-D/darueira-privatecloud-platform/specs/adr/0002-rebac-authorization-with-openfga.md)
- [ADR-0003: Envoy Proxy and OPA Sidecar Ext Authz Interception](file:///home/andre.nascimento/DevEnvALNS/projects/03-PoCs-And-Researches/ALNS-Azimute-R-D/darueira-privatecloud-platform/specs/adr/0003-envoy-opa-ext-authz-interception.md)
- [ADR-0004: MicroK8s Runtime with Cilium CNI and MetalLB](file:///home/andre.nascimento/DevEnvALNS/projects/03-PoCs-And-Researches/ALNS-Azimute-R-D/darueira-privatecloud-platform/specs/adr/0004-microk8s-runtime-cilium-metallb.md)
- [ADR-0005: Enterprise Observability, PKI, and Messaging Stack](file:///home/andre.nascimento/DevEnvALNS/projects/03-PoCs-And-Researches/ALNS-Azimute-R-D/darueira-privatecloud-platform/specs/adr/0005-enterprise-observability-pki-messaging-stack.md)
- [ADR-0006: Stalwart Corporate Mail Server Architecture, Storage Backend, and Ingress Integration](file:///home/andre.nascimento/DevEnvALNS/projects/03-PoCs-And-Researches/ALNS-Azimute-R-D/darueira-privatecloud-platform/specs/adr/0006-stalwart-mail-server-architecture-and-persistence.md)
- [ADR-0007: Tiered Identity Architecture: Authentik Directory, Central Keycloak Federation, and Tenant IAM Isolation](file:///home/andre.nascimento/DevEnvALNS/projects/03-PoCs-And-Researches/ALNS-Azimute-R-D/darueira-privatecloud-platform/specs/adr/0007-enterprise-identity-federation-and-directory-hierarchy.md)
- [ADR-0008: Enterprise Message Brokers: Kafka/Redpanda with Kafbat UI and RabbitMQ 4](file:///home/andre.nascimento/DevEnvALNS/projects/03-PoCs-And-Researches/ALNS-Azimute-R-D/darueira-privatecloud-platform/specs/adr/0008-enterprise-message-brokers-kafka-and-rabbitmq.md)
- [ADR-0009: Internal Git Repository Service: Forgejo for Private Cloud & Local CI/CD](file:///home/andre.nascimento/DevEnvALNS/projects/03-PoCs-And-Researches/ALNS-Azimute-R-D/darueira-privatecloud-platform/specs/adr/0009-internal-git-service-forgejo.md)
- [ADR-0010: Internal Developer Portal: Spotify Backstage Architecture and Integrations](file:///home/andre.nascimento/DevEnvALNS/projects/03-PoCs-And-Researches/ALNS-Azimute-R-D/darueira-privatecloud-platform/specs/adr/0010-developer-portal-backstage-and-software-templates.md)
- [ADR-0011: Host Storage Persistence Architecture and S3 MinIO Bucket Conventions](file:///home/andre.nascimento/DevEnvALNS/projects/03-PoCs-And-Researches/ALNS-Azimute-R-D/darueira-privatecloud-platform/specs/adr/0011-host-storage-persistence-and-s3-bucket-conventions.md)
- [ADR-0012: Zero Trust Workload Identity with SPIRE and Dynamic Secrets with OpenBao PKI](file:///home/andre.nascimento/DevEnvALNS/projects/03-PoCs-And-Researches/ALNS-Azimute-R-D/darueira-privatecloud-platform/specs/adr/0012-spire-workload-identity-and-openbao-dynamic-secrets.md)
- [ADR-0013: Multi-Tenant Infrastructure Topology, Shared Environment Hierarchy, and Isolated Storage Conventions](file:///home/andre.nascimento/DevEnvALNS/projects/03-PoCs-And-Researches/ALNS-Azimute-R-D/darueira-privatecloud-platform/specs/adr/0013-tenant-infrastructure-topology-and-storage-isolation.md)
- [ADR-0014: GeoLocation Artifact Generation as Per-Item Temporal Workflows](file:///home/andre.nascimento/DevEnvALNS/projects/03-PoCs-And-Researches/ALNS-Azimute-R-D/darueira-privatecloud-platform/specs/adr/0014-geolocation-artifact-workflows-on-temporal.md)
- [ADR-0015: GeoLocation Cleanup as a Temporal Workflow with a NiFi Flow for the Source Files](file:///home/andre.nascimento/DevEnvALNS/projects/03-PoCs-And-Researches/ALNS-Azimute-R-D/darueira-privatecloud-platform/specs/adr/0015-geolocation-cleanup-workflow-temporal-and-nifi.md)
- [ADR-0016: Architectural Boundary for Tenant Infrastructure Management — Platform Control Plane vs. Tenant GitOps](file:///home/andre.nascimento/DevEnvALNS/projects/03-PoCs-And-Researches/ALNS-Azimute-R-D/darueira-privatecloud-platform/specs/adr/0016-tenant-infra-management-boundary.md)
- [ADR-0018: Tenant Relational Data on PostgreSQL Only — Decommission `tenant-mysql`](0018-tenant-relational-data-on-postgresql-only.md)
- [ADR-0019: PostgreSQL as the Only Tenant Data Store — Decommission `tenant-mongodb`](0019-postgresql-as-the-only-tenant-data-store-decommission-tenant-mongodb.md)
- [ADR-0020: Observability Stack Upgrade, Metric Exporters and 3-Day Log Retention](0020-observability-stack-upgrade-exporters-and-log-retention.md)
- [ADR-0021: OpenFGA on a Persistent Datastore and Store/Model Provisioning from `authz/schema.fga`](0021-openfga-persistent-datastore-and-model-provisioning-from-schema.md)
- [ADR-0022: drr-iam-authz-svc Hardening — Keycloak JWKS Validation and an Internal-Only API](0022-iam-authz-service-hardening-jwks-validation-and-internal-only-api.md)
- [ADR-0023: APISIX Admin Plane Not Published, Admin Key from a Secret](0023-apisix-admin-plane-not-published-and-no-literal-admin-key.md)
- [ADR-0024: Device Simulator with Fault Injection for a Resilient Orchestration Demo](0024-cell-simulator-with-fault-injection-for-resilient-orchestration-demo.md)
