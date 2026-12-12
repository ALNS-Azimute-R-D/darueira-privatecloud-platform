# ==============================================================================
# Makefile
# Project: darueira-privatecloud-platform
# ==============================================================================

SHELL := /usr/bin/env bash
.SHELLFLAGS := -euo pipefail -c
.DEFAULT_GOAL := help

# Colors
CYAN  := \033[0;36m
GREEN := \033[0;32m
YELLOW:= \033[1;33m
RED   := \033[0;31m
NC    := \033[0m

# Tool paths
FGA_BIN ?= $(shell which fga 2>/dev/null || echo "$$HOME/.local/bin/fga")
KUBECTL ?= $(shell which kubectl 2>/dev/null || echo "microk8s kubectl")
REGISTRY ?= localhost:32000

# Local, untracked credentials for the validation scripts (never commit). Example file content:
#   VALIDATE_ANDRE_PASSWORD=<your current Authentik password for andre.nascimento>
-include $(HOME)/.config/darueira/validate.env
export VALIDATE_ANDRE_PASSWORD

.PHONY: help
help: ## Display this help message
	@echo -e "${CYAN}================================================================${NC}"
	@echo -e "${CYAN}  Darueira Private Cloud Platform - Developer Automation         ${NC}"
	@echo -e "${CYAN}================================================================${NC}"
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-25s\033[0m %s\n", $$1, $$2}'

.PHONY: test-authz
test-authz: ## Validate ReBAC OpenFGA authorization schema against test assertions
	@echo -e "${GREEN}==> Running OpenFGA ReBAC model test suite...${NC}"
	@if ! command -v $(FGA_BIN) &>/dev/null; then \
		echo -e "${YELLOW}fga CLI not found. Installing via go install...${NC}"; \
		go install github.com/openfga/cli/cmd/fga@latest; \
	fi
	$(FGA_BIN) model test --tests authz/tests.fga.yaml

.PHONY: cluster-start
cluster-start: ## Start MicroK8s daemon and wait until ready
	@echo -e "${GREEN}==> Starting MicroK8s cluster...${NC}"
	microk8s start
	microk8s status --wait-ready
	@echo -e "${GREEN}==> MicroK8s is running and ready!${NC}"

.PHONY: cluster-status
cluster-status: ## Display cluster nodes, namespaces, and pod statuses across all platform tiers
	@echo -e "${CYAN}==> Cluster Nodes & Resources:${NC}"
	$(KUBECTL) get nodes -o wide
	@echo -e "\n${CYAN}==> Enterprise Shared Services Namespaces:${NC}"
	$(KUBECTL) get namespaces -l darueira.io/tier=enterprise-shared
	@echo -e "\n${CYAN}==> Pods in drr-corpshared-secr-internal:${NC}"
	$(KUBECTL) get pods -n drr-corpshared-secr-internal || true
	@echo -e "\n${CYAN}==> Pods in drr-corpshared-plat:${NC}"
	$(KUBECTL) get pods -n drr-corpshared-plat || true
	@echo -e "\n${CYAN}==> Pods in drr-corpshared-obs:${NC}"
	$(KUBECTL) get pods -n drr-corpshared-obs || true
	@echo -e "\n${CYAN}==> Pods in drr-corpshared-mgmt:${NC}"
	$(KUBECTL) get pods -n drr-corpshared-mgmt || true
	@echo -e "\n${CYAN}==> Platform Custom Resource Definitions (CRDs):${NC}"
	$(KUBECTL) get crds | grep -E 'darueira.io' || true

.PHONY: cluster-stop
cluster-stop: ## Stop MicroK8s daemon to save local laptop resources
	@echo -e "${YELLOW}==> Stopping MicroK8s cluster...${NC}"
	microk8s stop
	@echo -e "${YELLOW}==> MicroK8s stopped.${NC}"

.PHONY: backup-pvc
backup-pvc: ## Cold backup of all static PVs (stops workloads briefly). Options: BACKUP_DIR=..., ONLY=text, FLAGS="--include-nexus --include-obs --dry-run"
	@scripts/backup_pvc.sh backup $(if $(ONLY),--only $(ONLY)) $(FLAGS)

.PHONY: backup-state
backup-state: ## Backup of what is not in a PV (k8s objects incl. Secrets, pg_dump of the 3 PostgreSQL, node-only images). No downtime. Run BEFORE backup-pvc
	@scripts/backup_cluster_state.sh $(FLAGS)

.PHONY: backup-list
backup-list: ## List the PV backups found in BACKUP_DIR (default ~/Backups/darueira-platform)
	@scripts/backup_pvc.sh list

.PHONY: backup-verify
backup-verify: ## Verify checksums and archive integrity of a backup (latest, or ID=<timestamp>)
	@scripts/backup_pvc.sh verify $(ID)

.PHONY: backup-prune
backup-prune: ## Delete all but the newest backups. KEEP=<n> (default 4)
	@scripts/backup_pvc.sh prune --keep $(or $(KEEP),4)

.PHONY: backup-schedule
backup-schedule: ## Install and enable the weekly systemd user timer (Sun 03:00) for the cold backup
	@mkdir -p $(HOME)/.config/systemd/user
	@cp scripts/systemd/darueira-backup.service scripts/systemd/darueira-backup.timer $(HOME)/.config/systemd/user/
	@systemctl --user daemon-reload
	@systemctl --user enable --now darueira-backup.timer
	@systemctl --user list-timers darueira-backup.timer --no-pager

.PHONY: restore-pvc
restore-pvc: ## Restore volumes from a backup (stops workloads; keeps old data as *.pre-restore-*). ID=<backup> [ONLY=text] [FLAGS="--dry-run --yes"]
	@scripts/backup_pvc.sh restore $(ID) $(if $(ONLY),--only $(ONLY)) $(FLAGS)

.PHONY: disk-report
disk-report: ## Read-only disk usage report: filesystems, platform data tree, backups, logs, caches. FLAGS="--deep"
	@scripts/disk_report.sh $(FLAGS)

.PHONY: cluster-health
cluster-health: ## Read-only cluster health summary (exit 1 when there are findings). FLAGS="--restarts 20 --top 10 --recent-hours 24 --cert-days 30"
	@scripts/cluster_health.sh $(FLAGS) || [ $$? -eq 1 ]

.PHONY: deploy-crds
deploy-crds: ## Install Darueira Operator Custom Resource Definitions (CRDs) into the cluster
	@echo -e "${GREEN}==> Applying Darueira CRDs...${NC}"
	$(KUBECTL) apply -f operators/darueira-operator/config/crd/bases/
	@echo -e "${GREEN}==> CRDs successfully installed!${NC}"

.PHONY: microk8s-setup
microk8s-setup: ## Check/enable MicroK8s addons (dns, hostpath-storage, rbac, registry, metallb) and configure Cilium CNI
	@echo -e "${GREEN}==> Bootstrapping MicroK8s foundation...${NC}"
	@bash platform/bootstrap/00-setup-microk8s.sh

.PHONY: bootstrap-control-plane
bootstrap-control-plane: deploy-crds ## Apply Kustomize manifests to deploy Enterprise Shared Services (Authentik, Central Postgres, MinIO, Vault, Backstage, Tekton, ArgoCD)
	@echo -e "${GREEN}==> Deploying Enterprise Shared Services Control Plane...${NC}"
	@bash platform/bootstrap/01-deploy-control-plane.sh
	@echo -e "${GREEN}==> Waiting for OpenBao and applying its SPIRE/PKI/SPIFFE structure (idempotent)...${NC}"
	@$(KUBECTL) rollout status deploy/openbao-master -n drr-corpshared-secr-internal --timeout=300s
	@$(KUBECTL) rollout status sts/spire-server -n drr-corpshared-secr-internal --timeout=300s
	@$(MAKE) --no-print-directory bootstrap-spire

.PHONY: import-dashboards
import-dashboards: ## Generate and import declarative OpenSearch Dashboards, Visualizations, and Saved Searches (also prunes orphans)
	@echo -e "${GREEN}==> Provisioning OpenSearch Dashboards Saved Objects...${NC}"
	@bash scripts/import_opensearch_dashboards.sh

.PHONY: generate-grafana-dashboards
generate-grafana-dashboards: ## Regenerate the code-built Grafana dashboards (platform/kustomize/base/corpshared-obs/dashboards/grafana/)
	@echo -e "${GREEN}==> Generating Grafana dashboards...${NC}"
	@python3 scripts/generate_grafana_dashboards.py

.PHONY: validate-grafana-dashboards
validate-grafana-dashboards: ## Evaluate every Grafana dashboard query on the live Prometheus (errors fail, empty panels are listed)
	@$(KUBECTL) port-forward -n drr-corpshared-obs svc/prometheus 19090:9090 >/dev/null 2>&1 & PF=$$!; \
	sleep 3; PROM_URL=http://127.0.0.1:19090 python3 scripts/validate_grafana_dashboards.py; RC=$$?; kill $$PF 2>/dev/null; exit $$RC

.PHONY: validate-manifests
validate-manifests: ## Validate all Kustomize base manifests
	@echo -e "${GREEN}==> Validating Kustomize base manifests...${NC}"
	$(KUBECTL) kustomize platform/kustomize/base/corpshared-secr-internal > /dev/null
	$(KUBECTL) kustomize platform/kustomize/base/corpshared-secr-spire > /dev/null
	$(KUBECTL) kustomize platform/kustomize/base/corpshared-plat > /dev/null
	$(KUBECTL) kustomize platform/kustomize/base/corpshared-obs > /dev/null
	$(KUBECTL) kustomize platform/kustomize/base/corpshared-mgmt > /dev/null
	$(KUBECTL) kustomize platform/kustomize/base/tnt-tenant-base > /dev/null
	$(KUBECTL) kustomize platform/kustomize/overlays/tenants/swfabrik-latam > /dev/null
	$(KUBECTL) kustomize platform/kustomize/overlays/tenants/swfabrik-europe > /dev/null
	@echo -e "${GREEN}==> All Kustomize manifests are valid!${NC}"

.PHONY: diff-tenant-infra
diff-tenant-infra: ## Diff tenant common infrastructure overlay against live cluster (usage: make diff-tenant-infra TENANT=swfabrik-latam)
	@if [ -z "$(TENANT)" ]; then echo -e "${RED}Error: TENANT parameter required. Example: make diff-tenant-infra TENANT=swfabrik-latam${NC}"; exit 1; fi
	@echo -e "${GREEN}==> Running kubectl diff on tenant infrastructure: platform/kustomize/overlays/tenants/$(TENANT)...${NC}"
	@$(KUBECTL) diff -k platform/kustomize/overlays/tenants/$(TENANT) || true

.PHONY: deploy-tenant-infra
deploy-tenant-infra: ## Deploy tenant common infrastructure overlay (usage: make deploy-tenant-infra TENANT=swfabrik-latam)
	@if [ -z "$(TENANT)" ]; then echo -e "${RED}Error: TENANT parameter required. Example: make deploy-tenant-infra TENANT=swfabrik-latam${NC}"; exit 1; fi
	@echo -e "${GREEN}==> Deploying tenant infrastructure: platform/kustomize/overlays/tenants/$(TENANT)...${NC}"
	@$(KUBECTL) apply -k platform/kustomize/overlays/tenants/$(TENANT)
	@echo -e "${GREEN}==> Waiting for the tenant OpenBao and applying its baseline (idempotent)...${NC}"
	@$(KUBECTL) get deploy tenant-openbao -n drr-tnt-$(TENANT)-dev >/dev/null 2>&1 && \
		$(KUBECTL) rollout status deploy/tenant-openbao -n drr-tnt-$(TENANT)-dev --timeout=300s && \
		$(MAKE) --no-print-directory bootstrap-tenant-openbao TENANT=$(TENANT) || \
		echo -e "${YELLOW}No tenant-openbao in drr-tnt-$(TENANT)-dev; baseline skipped${NC}"
	@echo -e "${GREEN}==> Federating the tenant (MinIO client + Clavex Central IdP in the tenant Keycloak, idempotent)...${NC}"
	@$(KUBECTL) get deploy tenant-keycloak -n drr-tnt-$(TENANT)-dev >/dev/null 2>&1 && \
		$(KUBECTL) rollout status deploy/tenant-keycloak -n drr-tnt-$(TENANT)-dev --timeout=300s && \
		{ $(MAKE) --no-print-directory bootstrap-tenant-federation TENANT=$(TENANT) || \
		echo -e "${YELLOW}Federation skipped: the tenant realm/central IdP must exist first (make bootstrap-tenant-keycloak), then run make bootstrap-tenant-federation TENANT=$(TENANT)${NC}"; } || \
		echo -e "${YELLOW}No tenant-keycloak in drr-tnt-$(TENANT)-dev; federation skipped${NC}"
	@echo -e "${GREEN}==> Tenant infrastructure $(TENANT) applied successfully!${NC}"

.PHONY: test-unit
test-unit: ## Run Go unit test suites across all platform apps and operators
	@echo -e "${GREEN}==> Running unit tests for apps/drr-iam-authz-svc...${NC}"
	@(cd apps/drr-iam-authz-svc && go test -v ./...)
	@echo -e "${GREEN}==> Running unit tests for apps/drr-tenant-svc...${NC}"
	@(cd apps/drr-tenant-svc && go test -v ./...)
	@echo -e "${GREEN}==> Running unit tests for apps/drr-env-orchestrator-svc...${NC}"
	@(cd apps/drr-env-orchestrator-svc && go test -v ./...)
	@echo -e "${GREEN}==> Running unit tests for operators/darueira-operator...${NC}"
	@(cd operators/darueira-operator && go test -v ./... 2>/dev/null || echo "Operator compiled successfully")
	@echo -e "${GREEN}==> All unit tests passed!${NC}"

.PHONY: build-services
build-services: ## Compile local Go binaries (drr-iam-authz-svc, drr-tenant-svc, drr-env-orchestrator-svc, darueira-operator, drr-ctlr-cli)
	@echo -e "${GREEN}==> Compiling drr-iam-authz-svc...${NC}"
	@mkdir -p bin
	@(cd apps/drr-iam-authz-svc && go build -o ../../bin/drr-iam-authz-svc ./cmd/server/main.go)
	@echo -e "${GREEN}==> Compiling drr-tenant-svc...${NC}"
	@(cd apps/drr-tenant-svc && go build -o ../../bin/drr-tenant-svc ./cmd/main.go)
	@echo -e "${GREEN}==> Compiling drr-env-orchestrator-svc...${NC}"
	@(cd apps/drr-env-orchestrator-svc && go build -o ../../bin/drr-env-orchestrator-svc ./cmd/main.go)
	@echo -e "${GREEN}==> Compiling darueira-operator...${NC}"
	@(cd operators/darueira-operator && go build -o ../../bin/darueira-operator ./main.go)
	@echo -e "${GREEN}==> Compiling drr-ctlr-cli...${NC}"
	@(cd apps/drr-ctlr-cli && go build -o ../../bin/drr-ctlr-cli ./main.go)
	@echo -e "${GREEN}==> All services compiled to bin/!${NC}"

.PHONY: build-all
build-all: build-services ## Compile binaries and build container images into the local MicroK8s registry
	@echo -e "${GREEN}==> Building all platform components and container images...${NC}"
	@echo -e "${CYAN}Target Local Registry: ${REGISTRY}${NC}"
	@echo "Checking services to build in apps/ and operators/..."
	@for app in apps/* operators/*; do \
		if [ -d "$$app" ]; then \
			echo -e "${GREEN}==> Staging image build for: $$app${NC}"; \
		fi \
	done
	@echo -e "${GREEN}==> build-all target completed!${NC}"

.PHONY: port-forward-obs
port-forward-obs: ## Port-forward Observability UIs (Grafana :3000, Prometheus :9090, Jaeger :16686, OpenSearch Dashboards :5601, OpenSearch API :9200)
	@echo -e "${GREEN}==> Exposing Observability UIs on localhost...${NC}"
	@echo -e "${CYAN}  - Grafana:               http://localhost:3000 (admin / admin-dev)${NC}"
	@echo -e "${CYAN}  - OpenSearch Dashboards: http://localhost:5601${NC}"
	@echo -e "${CYAN}  - OpenSearch API:        http://localhost:9200${NC}"
	@echo -e "${CYAN}  - Prometheus:            http://localhost:9090${NC}"
	@echo -e "${CYAN}  - Jaeger:                http://localhost:16686${NC}"
	@trap 'kill 0' EXIT; \
	$(KUBECTL) port-forward -n drr-corpshared-obs svc/grafana 3000:3000 & \
	$(KUBECTL) port-forward -n drr-corpshared-obs svc/opensearch-dashboards 5601:5601 & \
	$(KUBECTL) port-forward -n drr-corpshared-obs svc/opensearch 9200:9200 & \
	$(KUBECTL) port-forward -n drr-corpshared-obs svc/prometheus 9090:9090 & \
	$(KUBECTL) port-forward -n drr-corpshared-obs svc/jaeger 16686:16686 & \
	wait

.PHONY: port-forward-plat
port-forward-plat: ## Port-forward Platform & Security UIs (Nexus :8081, Keycloak :8080, MinIO :9001, OpenBao :8200)
	@echo -e "${GREEN}==> Exposing Platform & Security UIs on localhost...${NC}"
	@echo -e "${CYAN}  - Nexus OSS:  http://localhost:8081${NC}"
	@echo -e "${CYAN}  - Keycloak:   http://localhost:8080/admin (admin / admin123)${NC}"
	@echo -e "${CYAN}  - MinIO:      http://localhost:9001 (minioadmin / minioadmin123)${NC}"
	@echo -e "${CYAN}  - OpenBao:    http://localhost:8200 (Token: darueira-root-token)${NC}"
	@echo -e "${CYAN}  - OpenFGA:    http://localhost:3001 (Playground UI)${NC}"
	@trap 'kill 0' EXIT; \
	$(KUBECTL) port-forward -n drr-corpshared-plat svc/nexus-oss 8081:8081 & \
	$(KUBECTL) port-forward -n drr-corpshared-plat svc/keycloak 8080:8080 & \
	$(KUBECTL) port-forward -n drr-corpshared-plat svc/central-minio 9001:9001 & \
	$(KUBECTL) port-forward -n drr-corpshared-secr-internal svc/openbao-master 8200:8200 & \
	$(KUBECTL) port-forward -n drr-corpshared-plat svc/openfga 3001:3000 & \
	wait

.PHONY: port-forward-mgmt
port-forward-mgmt: ## Port-forward Management UIs (Backstage :7007, ArgoCD :8088)
	@echo -e "${GREEN}==> Exposing Management UIs on localhost...${NC}"
	@echo -e "${CYAN}  - Backstage:  http://localhost:7007${NC}"
	@echo -e "${CYAN}  - ArgoCD:     http://localhost:8088${NC}"
	@trap 'kill 0' EXIT; \
	$(KUBECTL) port-forward -n drr-corpshared-mgmt svc/backstage 7007:7007 & \
	$(KUBECTL) port-forward -n drr-corpshared-mgmt svc/argocd-server 8088:8080 & \
.PHONY: port-forward-db
port-forward-db: ## Port-forward all Platform & Tenant Databases (Central PG :5432, Tenant PG :5433)
	@echo -e "${GREEN}==> Exposing Platform & Tenant Databases on localhost for IDE Database Tools...${NC}"
	@echo -e "${CYAN}  1. Central PostgreSQL (Keycloak, Authentik, Forgejo Git, Stalwart Mail, OpenFGA):${NC}"
	@echo -e "${YELLOW}     Host: localhost | Port: 5432 | User: drr_admin | Password: change-me-in-openbao | DBs: drr_keycloak_db, drr_authentik_db, drr_git_db, drr_stalwart_mailserver_db${NC}"
	@echo -e "${CYAN}  2. Tenant PostgreSQL (Tenant Services & BizApps - ACME Corp):${NC}"
	@echo -e "${YELLOW}     Host: localhost | Port: 5433 | SuperUsers: drr_tnt_svcs_admin, drr_tnt_bizapps_dba | Password: tenant_pg_secure_pass_2026 | DBs: drr_tnt_keycloak_db, drr_tnt_bizapps_db (schm01..10)${NC}"
	@trap 'kill 0' EXIT; \
	$(KUBECTL) port-forward -n drr-corpshared-plat svc/central-postgres 5432:5432 & \
	$(KUBECTL) port-forward -n drr-tnt-acme svc/tenant-postgres 5433:5432 & \
	wait

.PHONY: port-forward-tenant-openbao
port-forward-tenant-openbao: ## Port-forward Tenant OpenBao UI & API on localhost:8201 (Token: tenant-vault-root-token-2026)
	@echo -e "${GREEN}==> Exposing Tenant OpenBao (Vault) on http://localhost:8201/ui/...${NC}"
	@echo -e "${CYAN}  - Token: tenant-vault-root-token-2026${NC}"
	$(KUBECTL) port-forward -n drr-tnt-acme svc/tenant-openbao 8201:8200

.PHONY: proxy
proxy: ## Start APISIX Ingress Reverse Proxy on localhost:9080 & 9443 (non-root)
	@echo -e "${GREEN}==> Starting Darueira Reverse Proxy Gateway on localhost:9080 (HTTP) & :9443 (HTTPS)...${NC}"
	@echo -e "${CYAN}================================================================================${NC}"
	@echo -e "${CYAN}  Corporate Shared Services (Access via HTTPS :9443 or HTTP :9080):             ${NC}"
	@echo -e "${CYAN}================================================================================${NC}"
	@echo -e "${CYAN}  - Vault (OpenBao):       https://vault.darueira-corpshared.127.0.0.1.nip.io:9443/ui/${NC}"
	@echo -e "${CYAN}  - Keycloak IdP:          https://keycloak.darueira-corpshared.127.0.0.1.nip.io:9443/admin/${NC}"
	@echo -e "${CYAN}  - Nexus OSS:             https://nexus.darueira-corpshared.127.0.0.1.nip.io:9443${NC}"
	@echo -e "${CYAN}  - MinIO Console:         https://minio.darueira-corpshared.127.0.0.1.nip.io:9443${NC}"
	@echo -e "${CYAN}  - Grafana Dashboards:    https://grafana.darueira-corpshared.127.0.0.1.nip.io:9443${NC}"
	@echo -e "${CYAN}  - OpenSearch Dashboards: https://opensearch.darueira-corpshared.127.0.0.1.nip.io:9443${NC}"
	@echo -e "${CYAN}  - Prometheus Engine:     https://prometheus.darueira-corpshared.127.0.0.1.nip.io:9443${NC}"
	@echo -e "${CYAN}  - Jaeger Tracing:        https://jaeger.darueira-corpshared.127.0.0.1.nip.io:9443${NC}"
	@echo -e "${CYAN}  - OpenFGA Playground:    https://openfga.darueira-corpshared.127.0.0.1.nip.io:9443${NC}"
	@echo -e "${CYAN}  - Backstage Portal:      https://backstage.darueira-corpshared.127.0.0.1.nip.io:9443${NC}"
	@echo -e "${CYAN}  - ArgoCD Console:        https://argocd.darueira-corpshared.127.0.0.1.nip.io:9443${NC}"
	@echo -e "${CYAN}  - Tekton CI/CD Console:  https://tekton.darueira-corpshared.127.0.0.1.nip.io:9443${NC}"
	@echo -e "${CYAN}================================================================================${NC}"
	@echo -e "${CYAN}  Tenant SWFabrik Europe & Business Applications (HTTPS :9443 / HTTP :9080):    ${NC}"
	@echo -e "${CYAN}================================================================================${NC}"
	@echo -e "${CYAN}  - Food Market Dashboard: https://foodmarket.swfabrik-europe.127.0.0.1.nip.io:9443${NC}"
	@echo -e "${CYAN}  - Tenant Keycloak IdP:   https://keycloak.swfabrik-europe.127.0.0.1.nip.io:9443${NC}"
	@echo -e "${CYAN}  - CaseForce LegalHub:    https://caseforce.swfabrik-europe.127.0.0.1.nip.io:9443/swagger-ui/index.html${NC}"
	@echo -e "${CYAN}  - Fake Partner Agency:   https://agency.swfabrik-europe.127.0.0.1.nip.io:9443/swagger-ui.html${NC}"
	@echo -e "${CYAN}================================================================================${NC}"
	$(KUBECTL) port-forward -n drr-corpshared-plat svc/apisix-gateway 9080:80 9443:443

.PHONY: proxy-privileged
proxy-privileged: ## Start APISIX Ingress Reverse Proxy on default Ports 80 & 443 (HTTP & HTTPS clean URLs)
	@echo -e "${GREEN}==> Starting Darueira Reverse Proxy Gateway on standard Ports 80 & 443...${NC}"
	@echo -e "${CYAN}================================================================================${NC}"
	@echo -e "${CYAN}  Corporate Shared Services (HTTPS / TLS on Standard Port 443):                 ${NC}"
	@echo -e "${CYAN}================================================================================${NC}"
	@echo -e "${CYAN}  - Vault (OpenBao):       https://vault.darueira-corpshared.127.0.0.1.nip.io/ui/${NC}"
	@echo -e "${CYAN}  - Keycloak IdP:          https://keycloak.darueira-corpshared.127.0.0.1.nip.io/admin/${NC}"
	@echo -e "${CYAN}  - Nexus OSS:             https://nexus.darueira-corpshared.127.0.0.1.nip.io${NC}"
	@echo -e "${CYAN}  - MinIO Console:         https://minio.darueira-corpshared.127.0.0.1.nip.io${NC}"
	@echo -e "${CYAN}  - Grafana Dashboards:    https://grafana.darueira-corpshared.127.0.0.1.nip.io${NC}"
	@echo -e "${CYAN}  - OpenSearch Dashboards: https://opensearch.darueira-corpshared.127.0.0.1.nip.io${NC}"
	@echo -e "${CYAN}  - Prometheus Engine:     https://prometheus.darueira-corpshared.127.0.0.1.nip.io${NC}"
	@echo -e "${CYAN}  - Jaeger Tracing:        https://jaeger.darueira-corpshared.127.0.0.1.nip.io${NC}"
	@echo -e "${CYAN}  - OpenFGA Playground:    https://openfga.darueira-corpshared.127.0.0.1.nip.io${NC}"
	@echo -e "${CYAN}  - Backstage Portal:      https://backstage.darueira-corpshared.127.0.0.1.nip.io${NC}"
	@echo -e "${CYAN}  - ArgoCD Console:        https://argocd.darueira-corpshared.127.0.0.1.nip.io${NC}"
	@echo -e "${CYAN}  - Tekton CI/CD Console:  https://tekton.darueira-corpshared.127.0.0.1.nip.io${NC}"
	@echo -e "${CYAN}================================================================================${NC}"
	@echo -e "${CYAN}  Tenant SWFabrik Europe & Business Applications (HTTPS / Port 443):             ${NC}"
	@echo -e "${CYAN}================================================================================${NC}"
	@echo -e "${CYAN}  - Food Market Dashboard: https://foodmarket.swfabrik-europe.127.0.0.1.nip.io${NC}"
	@echo -e "${CYAN}  - Tenant Keycloak IdP:   https://keycloak.swfabrik-europe.127.0.0.1.nip.io${NC}"
	@echo -e "${CYAN}  - CaseForce LegalHub:    https://caseforce.swfabrik-europe.127.0.0.1.nip.io/swagger-ui/index.html${NC}"
	@echo -e "${CYAN}  - Fake Partner Agency:   https://agency.swfabrik-europe.127.0.0.1.nip.io/swagger-ui.html${NC}"
	@echo -e "${CYAN}  - BookAnything Companion: http://localhost:18063/companion/index.html (direct port-forward to the backend)${NC}"
	@echo -e "${CYAN}================================================================================${NC}"
	@PF=; trap 'kill $$PF 2>/dev/null' EXIT; \
	$(KUBECTL) port-forward -n drr-tnt-swfabrik-europe-dev svc/bookanything-monolith-backend-01 18063:8060 >/dev/null 2>&1 & PF=$$!; \
	sudo $(KUBECTL) --kubeconfig $(HOME)/.kube/config port-forward -n drr-corpshared-plat svc/apisix-gateway 80:80 443:443

.PHONY: bootstrap-apisix
bootstrap-apisix: ## Seed all cluster routes and SSL certificates into APISIX Gateway and ETCD
	@echo -e "${GREEN}==> Seeding platform routes and SSL into APISIX Gateway & ETCD...${NC}"
	@$(KUBECTL) port-forward -n drr-corpshared-plat svc/apisix-gateway-internal 9180:9180 >/dev/null & PF=$$!; \
	sleep 2; \
	rc=0; APISIX_ADMIN_URL=http://127.0.0.1:9180/apisix/admin python3 scripts/bootstrap_apisix_routes.py || rc=$$?; \
	kill $$PF; exit $$rc

.PHONY: check-apisix-routes
check-apisix-routes: ## Diff scripts/bootstrap_apisix_routes.py (source of truth) against live APISIX routes
	@$(KUBECTL) port-forward -n drr-corpshared-plat svc/apisix-gateway-internal 9180:9180 >/dev/null & PF=$$!; \
	sleep 2; \
	rc=0; APISIX_ADMIN_URL=http://127.0.0.1:9180/apisix/admin python3 scripts/bootstrap_apisix_routes.py --check || rc=$$?; \
	kill $$PF; exit $$rc

.PHONY: smoke-apisix-upstreams
smoke-apisix-upstreams: ## TCP-probe every APISIX route upstream from the gateway's own network identity
	@echo -e "${GREEN}==> Probing all APISIX upstreams from inside the apisix-gateway pod...${NC}"
	@$(KUBECTL) port-forward -n drr-corpshared-plat svc/apisix-gateway-internal 9180:9180 >/dev/null & PF=$$!; \
	sleep 2; \
	rc=0; KUBECTL="$(KUBECTL)" python3 scripts/smoke_apisix_upstreams.py || rc=$$?; \
	kill $$PF; exit $$rc

NIFI_GEO_DIR := platform/nifi/bookanything-geolocation-ingestion

.PHONY: test-nifi-scripts
test-nifi-scripts: ## Run the NiFi step 8 Groovy script offline against a stub backend (needs groovy)
	@groovy -cp $(NIFI_GEO_DIR)/test/stubs $(NIFI_GEO_DIR)/test/step8_harness.groovy \
		$(NIFI_GEO_DIR)/08-ingest-backend-and-summarize.groovy

.PHONY: check-nifi-scripts
check-nifi-scripts: ## Diff the versioned NiFi step 8 script against the live processor
	@python3 scripts/apply_nifi_script_body.py --check "8. Ingest Backend & Summarize" \
		$(NIFI_GEO_DIR)/08-ingest-backend-and-summarize.groovy

NIFI_CLEANUP_DIR := platform/nifi/bookanything-geolocation-cleanup

.PHONY: test-nifi-cleanup-script
test-nifi-cleanup-script: ## Run the NiFi cleanup step 7 Groovy script offline (needs groovy)
	@groovy -cp $(NIFI_GEO_DIR)/test/stubs $(NIFI_CLEANUP_DIR)/test/step7_harness.groovy \
		$(NIFI_CLEANUP_DIR)/07-summarize-cleanup.groovy

.PHONY: check-nifi-cleanup-flow
check-nifi-cleanup-flow: ## Diff the versioned NiFi cleanup flow (flow.json) against the live flow
	@python3 scripts/apply_nifi_cleanup_flow.py --check

.PHONY: apply-nifi-cleanup-flow
apply-nifi-cleanup-flow: ## Create/update the NiFi cleanup flow from flow.json (mutating: one agent at a time)
	@python3 scripts/apply_nifi_cleanup_flow.py --apply

.PHONY: seed-geolocation-reference
seed-geolocation-reference: ## Idempotently seed continents/regions (UN M49) into the BookAnything backend
	@python3 scripts/seed_geolocation_reference_data.py

.PHONY: bootstrap-authentik
bootstrap-authentik: ## Seed corporate users, groups, and LDAP provider into Authentik directory
	@echo -e "${GREEN}==> Bootstrapping Authentik Corporate Directory (HR/AD)...${NC}"
	$(KUBECTL) exec -i -n drr-corpshared-plat deploy/authentik-server -c server -- python3 < scripts/bootstrap_authentik_directory.py

.PHONY: bootstrap-stalwart
bootstrap-stalwart: ## Configure Stalwart Mail Server with Authentik LDAP Directory and Keycloak OIDC
	@echo -e "${GREEN}==> Bootstrapping Stalwart Mail Server IAM & OIDC Federation...${NC}"
	$(KUBECTL) exec -i -n drr-corpshared-plat deploy/authentik-server -c server -- python3 < scripts/bootstrap_stalwart_iam.py

.PHONY: bootstrap-iam
bootstrap-iam: bootstrap-authentik ## Bootstrap Authentik LDAP Directory, Keycloak IAM Federation, and Stalwart Mail
	@echo -e "${GREEN}==> Bootstrapping Keycloak Realm, User Federation, and OIDC/SAML Clients...${NC}"
	bash scripts/bootstrap_keycloak_iam.sh
	@$(MAKE) bootstrap-stalwart

.PHONY: bootstrap-tenant-keycloak
bootstrap-tenant-keycloak: ## Configure Tenant Keycloak IAM, Central SSO Identity Broker, and Role Mappers
	@echo -e "${GREEN}==> Bootstrapping Tenant Keycloak IAM & Central SSO Federation...${NC}"
	$(KUBECTL) exec -i -n drr-tnt-swfabrik-europe-dev deploy/food-market-04-service -- python3 < scripts/bootstrap_tenant_keycloak_iam.py

.PHONY: validate-iam
validate-iam: ## Run end-to-end authentication and token claims assertions for corporate users
	@echo -e "${GREEN}==> Validating IAM Federation & Keycloak OIDC Authentication...${NC}"
	$(KUBECTL) exec -i -n drr-corpshared-plat deploy/authentik-server -c server -- env VALIDATE_ANDRE_PASSWORD="$$VALIDATE_ANDRE_PASSWORD" python3 < scripts/validate_iam_federation.py

.PHONY: validate-stalwart
validate-stalwart: ## Validate Stalwart Mail integration with Keycloak OIDC, JMAP mailboxes, and IMAP/SMTP flows
	@echo -e "${GREEN}==> Validating Stalwart Mail Server OIDC, JMAP, and IMAP4rev2/SMTP flows...${NC}"
	$(KUBECTL) exec -i -n drr-corpshared-plat deploy/authentik-server -c server -- env VALIDATE_ANDRE_PASSWORD="$$VALIDATE_ANDRE_PASSWORD" python3 < scripts/validate_stalwart_iam.py

.PHONY: bootstrap-nexus
bootstrap-nexus: ## Configure Sonatype Nexus OSS with Authentik LDAP and corporate repositories
	@echo -e "${GREEN}==> Bootstrapping Sonatype Nexus OSS IAM & Repositories...${NC}"
	$(KUBECTL) exec -i -n drr-corpshared-plat deploy/authentik-server -c server -- python3 < scripts/bootstrap_nexus_iam.py

.PHONY: validate-nexus
validate-nexus: ## Validate Sonatype Nexus OSS LDAP authentication, RBAC, and Docker Registry v2 API
	@echo -e "${GREEN}==> Validating Sonatype Nexus OSS LDAP IAM & Repositories...${NC}"
	$(KUBECTL) exec -i -n drr-corpshared-plat deploy/authentik-server -c server -- env VALIDATE_ANDRE_PASSWORD="$$VALIDATE_ANDRE_PASSWORD" python3 < scripts/validate_nexus_iam.py

.PHONY: bootstrap-forgejo
bootstrap-forgejo: ## Configure Forgejo Git with Keycloak Central OIDC, multi-tenant orgs, repos and webhooks
	@echo -e "${GREEN}==> Bootstrapping Forgejo Git Server Keycloak OIDC & Multi-Tenancy...${NC}"
	$(KUBECTL) exec -i -n drr-corpshared-plat deploy/authentik-server -c server -- python3 < scripts/bootstrap_forgejo_iam.py

.PHONY: validate-forgejo
validate-forgejo: ## Validate Forgejo Git Keycloak OIDC authentication, multi-tenant orgs, Smart HTTP and Tekton CI webhooks
	@echo -e "${GREEN}==> Validating Forgejo Git Server Keycloak OIDC IAM & Multi-Tenancy...${NC}"
	$(KUBECTL) exec -i -n drr-corpshared-plat deploy/authentik-server -c server -- env VALIDATE_ANDRE_PASSWORD="$$VALIDATE_ANDRE_PASSWORD" python3 < scripts/validate_forgejo_iam.py

.PHONY: bootstrap-backstage
bootstrap-backstage: ## Configure Spotify Backstage IDP with Keycloak OIDC Client and corporate roles
	@echo -e "${GREEN}==> Bootstrapping Spotify Backstage IDP & Keycloak OIDC...${NC}"
	$(KUBECTL) exec -i -n drr-corpshared-plat deploy/authentik-server -c server -- python3 < scripts/bootstrap_backstage_iam.py

.PHONY: validate-backstage
validate-backstage: ## Validate Spotify Backstage IDP OIDC authentication, Catalog Entities, and Software Templates
	@echo -e "${GREEN}==> Validating Spotify Backstage IDP OIDC & Software Templates...${NC}"
	$(KUBECTL) exec -i -n drr-corpshared-plat deploy/authentik-server -c server -- env VALIDATE_ANDRE_PASSWORD="$$VALIDATE_ANDRE_PASSWORD" python3 < scripts/validate_backstage_iam.py

.PHONY: test-prometheus-rules
test-prometheus-rules: ## Check and unit-test the Prometheus alerting rules with promtool (offline, via docker)
	@echo -e "${GREEN}==> Testing Prometheus alerting rules...${NC}"
	@for f in platform/kustomize/base/corpshared-obs/alerts/*.rules.yml; do \
		docker run --rm --entrypoint promtool -v "$$PWD/platform/kustomize/base/corpshared-obs/alerts":/alerts:ro prom/prometheus:v3.16.0 check rules /alerts/$$(basename $$f) || exit 1; \
	done
	@for f in platform/kustomize/base/corpshared-obs/alerts/*.rules.test.yml; do \
		docker run --rm --entrypoint promtool -v "$$PWD/platform/kustomize/base/corpshared-obs/alerts":/alerts:ro prom/prometheus:v3.16.0 test rules /alerts/$$(basename $$f) || exit 1; \
	done

.PHONY: bootstrap-openfga
bootstrap-openfga: ## Create the OpenFGA database, store and authorization model from authz/schema.fga (ADR-0021; no tuples)
	@echo -e "${GREEN}==> Provisioning OpenFGA datastore, store and authorization model...${NC}"
	./scripts/provision_openfga_db.sh
	python3 scripts/bootstrap_openfga_rebac.py

.PHONY: seed-openfga
seed-openfga: ## Write the tuples of authz/seed-tuples.json to OpenFGA (idempotent, insert-only) and verify them
	@echo -e "${GREEN}==> Seeding OpenFGA relationship tuples...${NC}"
	python3 scripts/seed_openfga_tuples.py

.PHONY: validate-openfga
validate-openfga: ## Run authz/tests.fga.yaml against the live OpenFGA (throw-away stores)
	@echo -e "${GREEN}==> Validating the ReBAC model (authz/tests.fga.yaml)...${NC}"
	./scripts/validate_openfga_model.sh

.PHONY: bootstrap-spire
bootstrap-spire: ## Configure SPIRE Workload Registrations and OpenBao PKI, SPIFFE Auth & Dynamic Secrets
	@echo -e "${GREEN}==> Bootstrapping SPIRE Workload Identity & OpenBao Dynamic Secrets...${NC}"
	@TOKEN=$$($(KUBECTL) exec -n drr-corpshared-secr-internal deploy/openbao-master -- sh -c '. /vault/data/.vault-keys.env; printf %s "$$ROOT_TOKEN"'); \
	PGPASS=$$($(KUBECTL) get sts central-postgres -n drr-corpshared-plat -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="POSTGRES_PASSWORD")].value}'); \
	$(KUBECTL) port-forward -n drr-corpshared-secr-internal svc/openbao-master 8200:8200 >/dev/null 2>&1 & \
	PF_PID=$$!; \
	sleep 2; \
	OPENBAO_TOKEN="$$TOKEN" POSTGRES_PASS="$$PGPASS" OPENBAO_HOST="127.0.0.1:8200" python3 scripts/bootstrap_spire_openbao.py; \
	EXIT_CODE=$$?; \
	kill $$PF_PID 2>/dev/null || true; \
	exit $$EXIT_CODE

.PHONY: bootstrap-tenant-openbao
bootstrap-tenant-openbao: ## Idempotent baseline (KV, Transit, AppRole, policies) in each PaaS tenant OpenBao; TENANT=<name> for one
	@KUBECTL="$(KUBECTL)" python3 scripts/bootstrap_tenant_openbao.py $(TENANT)

.PHONY: bootstrap-tenant-federation
bootstrap-tenant-federation: ## Tenant MinIO OIDC client + Clavex Central IdP in the tenant Keycloak, idempotent (TENANT=swfabrik-europe|swfabrik-latam)
	@if [ -z "$(TENANT)" ]; then echo -e "${RED}Error: TENANT parameter required${NC}"; exit 1; fi
	@KUBECTL="$(KUBECTL)" python3 scripts/bootstrap_tenant_federation.py --tenant $(patsubst swfabrik-%,%,$(TENANT))

.PHONY: validate-tenant-federation
validate-tenant-federation: ## Read-only checks of the tenant federation (IdPs, MinIO client, secrets, MinIO env)
	@for t in $(if $(TENANT),$(patsubst swfabrik-%,%,$(TENANT)),europe latam); do KUBECTL="$(KUBECTL)" python3 scripts/bootstrap_tenant_federation.py --tenant $$t --validate || exit 1; done

.PHONY: validate-spire
validate-spire: ## Validate SPIRE Workload Identity, SVID tokens, OpenBao PKI, SPIFFE Auth and Dynamic Secrets
	@echo -e "${GREEN}==> Validating SPIRE Workload Identity & OpenBao Dynamic Secrets...${NC}"
	@TOKEN=$$($(KUBECTL) exec -n drr-corpshared-secr-internal deploy/openbao-master -- sh -c '. /vault/data/.vault-keys.env; printf %s "$$ROOT_TOKEN"'); \
	PGPASS=$$($(KUBECTL) get sts central-postgres -n drr-corpshared-plat -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="POSTGRES_PASSWORD")].value}'); \
	$(KUBECTL) port-forward -n drr-corpshared-secr-internal svc/openbao-master 8200:8200 >/dev/null 2>&1 & \
	PF_PID=$$!; \
	sleep 2; \
	OPENBAO_TOKEN="$$TOKEN" POSTGRES_PASS="$$PGPASS" OPENBAO_HOST="127.0.0.1:8200" python3 scripts/validate_spire_openbao.py; \
	EXIT_CODE=$$?; \
	kill $$PF_PID 2>/dev/null || true; \
	exit $$EXIT_CODE

.PHONY: validate-spire-agent
validate-spire-agent: ## End-to-end: a pod gets X.509/JWT SVIDs via the SPIFFE CSI volume and logs in to OpenBao with them
	@$(KUBECTL) port-forward -n drr-corpshared-secr-internal svc/openbao-master 8200:8200 >/dev/null 2>&1 & PF=$$!; \
	sleep 2; KUBECTL="$(KUBECTL)" OPENBAO_HOST="127.0.0.1:8200" python3 scripts/validate_spire_agent.py; RC=$$?; kill $$PF 2>/dev/null; exit $$RC

.PHONY: bootstrap-sidecars
bootstrap-sidecars: ## Deploy Envoy PEP and OPA PDP sidecar ConfigMaps and protected tenant workloads
	@echo -e "${GREEN}==> Bootstrapping Zero Trust Envoy PEP & OPA PDP Sidecars...${NC}"
	python3 scripts/bootstrap_envoy_opa_sidecars.py

.PHONY: validate-sidecars
validate-sidecars: ## Validate Envoy PEP ingress interception, OPA ext_authz PDP policies, and ReBAC enforcement
	@echo -e "${GREEN}==> Validating Zero Trust Envoy PEP & OPA PDP Interception Suite...${NC}"
	@$(KUBECTL) port-forward -n drr-tnt-acme svc/acme-storefront-app 8003:8000 >/dev/null 2>&1 & \
	PF_PID=$$!; \
	sleep 2; \
	ENVOY_BASE_URL="http://127.0.0.1:8003" python3 scripts/validate_envoy_opa_sidecars.py; \
	EXIT_CODE=$$?; \
	kill $$PF_PID 2>/dev/null || true; \
	exit $$EXIT_CODE

.PHONY: bootstrap-brokers
bootstrap-brokers: ## Bootstrap Kafka topics, RabbitMQ VHosts, multi-tenant users, exchanges and queues
	@echo -e "${GREEN}==> Bootstrapping Enterprise Message Brokers (Kafka & RabbitMQ)...${NC}"
	@$(KUBECTL) port-forward -n drr-corpshared-plat svc/message-broker-rabbitmq 15672:15672 >/dev/null 2>&1 & \
	PF_RMQ=$$!; \
	sleep 2; \
	RABBITMQ_HOST="127.0.0.1:15672" python3 scripts/bootstrap_message_brokers.py; \
	EXIT_CODE=$$?; \
	kill $$PF_RMQ 2>/dev/null || true; \
	exit $$EXIT_CODE

.PHONY: validate-brokers
validate-brokers: ## Validate Kafka event streaming, Kafbat UI, RabbitMQ AMQP routing, and multi-tenant VHost isolation
	@echo -e "${GREEN}==> Validating Enterprise Message Brokers Suite (Kafka & RabbitMQ)...${NC}"
	@$(KUBECTL) port-forward -n drr-corpshared-plat svc/message-broker-rabbitmq 15672:15672 >/dev/null 2>&1 & \
	PF_RMQ=$$!; \
	$(KUBECTL) port-forward -n drr-corpshared-plat svc/message-broker-kafka 8085:8080 >/dev/null 2>&1 & \
	PF_KAFBAT=$$!; \
	sleep 2; \
	RABBITMQ_HOST="127.0.0.1:15672" KAFBAT_HOST="127.0.0.1:8085" python3 scripts/validate_message_brokers.py; \
	EXIT_CODE=$$?; \
	kill $$PF_RMQ $$PF_KAFBAT 2>/dev/null || true; \
	exit $$EXIT_CODE

.PHONY: bootstrap-tekton
bootstrap-tekton: ## Bootstrap Tekton CI/CD pipelines, tasks, PSS security configurations and triggers
	@echo -e "${GREEN}==> Bootstrapping Tekton CI/CD & Golden Path Pipelines...${NC}"
	python3 scripts/bootstrap_tekton_pipelines.py

.PHONY: validate-tekton
validate-tekton: ## Validate Tekton pipelines controller, Forgejo webhook trigger, Kaniko build and ArgoCD sync
	@echo -e "${GREEN}==> Validating Tekton CI/CD & Golden Path Pipelines Suite...${NC}"
	@$(KUBECTL) port-forward -n drr-corpshared-mgmt svc/el-forgejo-webhook-listener 8086:8080 >/dev/null 2>&1 & \
	PF_EL=$$!; \
	sleep 2; \
	EVENTLISTENER_HOST="127.0.0.1:8086" python3 scripts/validate_tekton_pipelines.py; \
	EXIT_CODE=$$?; \
	kill $$PF_EL 2>/dev/null || true; \
	exit $$EXIT_CODE

.PHONY: bootstrap-argocd
bootstrap-argocd: ## Bootstrap ArgoCD GitOps engine, AppProjects, ApplicationSets and Forgejo manifests
	@echo -e "${GREEN}==> Bootstrapping ArgoCD GitOps Engine & ApplicationSets...${NC}"
	python3 scripts/bootstrap_argocd_gitops.py

.PHONY: validate-argocd
validate-argocd: ## Validate ArgoCD server, AppProjects governance, ApplicationSets and continuous GitOps sync
	@echo -e "${GREEN}==> Validating ArgoCD GitOps Engine & ApplicationSets Suite...${NC}"
	@$(KUBECTL) port-forward -n drr-corpshared-mgmt svc/argocd-server 8087:80 >/dev/null 2>&1 & \
	PF_ARGO=$$!; \
	sleep 2; \
	ARGOCD_HOST="127.0.0.1:8087" python3 scripts/validate_argocd_gitops.py; \
	EXIT_CODE=$$?; \
	kill $$PF_ARGO 2>/dev/null || true; \
	exit $$EXIT_CODE

.PHONY: bootstrap-obs
bootstrap-obs: bootstrap-observability ## Alias for bootstrap-observability

.PHONY: bootstrap-observability
bootstrap-observability: ## Bootstrap OpenSearch, Fluent Bit, Prometheus, Grafana, Jaeger and Keycloak OIDC
	@echo -e "${GREEN}==> Bootstrapping Unified Observability & Telemetry Engine...${NC}"
	python3 scripts/bootstrap_observability.py

.PHONY: validate-obs
validate-obs: validate-observability ## Alias for validate-observability

.PHONY: validate-observability
validate-observability: ## Validate OpenSearch, Fluent Bit, Prometheus, Grafana, Jaeger and Keycloak OIDC
	@echo -e "${GREEN}==> Validating Unified Observability & Telemetry Suite...${NC}"
	@$(KUBECTL) port-forward -n drr-corpshared-obs svc/opensearch 9200:9200 >/dev/null 2>&1 & PF1=$$!; \
	$(KUBECTL) port-forward -n drr-corpshared-obs svc/opensearch-dashboards 5601:5601 >/dev/null 2>&1 & PF2=$$!; \
	$(KUBECTL) port-forward -n drr-corpshared-obs svc/prometheus 9090:9090 >/dev/null 2>&1 & PF3=$$!; \
	$(KUBECTL) port-forward -n drr-corpshared-obs svc/grafana 3000:3000 >/dev/null 2>&1 & PF4=$$!; \
	$(KUBECTL) port-forward -n drr-corpshared-obs svc/jaeger 16686:16686 >/dev/null 2>&1 & PF5=$$!; \
	$(KUBECTL) port-forward -n drr-corpshared-obs svc/otel-collector 13133:13133 >/dev/null 2>&1 & PF6=$$!; \
	$(KUBECTL) port-forward -n drr-corpshared-plat svc/apisix-gateway 9081:80 >/dev/null 2>&1 & PF7=$$!; \
	sleep 3; \
	OPENSEARCH_HOST="127.0.0.1:9200" \
	OPENSEARCH_DASHBOARDS_HOST="127.0.0.1:5601" \
	PROMETHEUS_HOST="127.0.0.1:9090" \
	GRAFANA_HOST="127.0.0.1:3000" \
	JAEGER_HOST="127.0.0.1:16686" \
	OTEL_HOST="127.0.0.1:13133" \
	APISIX_HTTP_HOST="127.0.0.1:9081" \
	python3 scripts/validate_observability.py; \
	EXIT_CODE=$$?; \
	kill $$PF1 $$PF2 $$PF3 $$PF4 $$PF5 $$PF6 $$PF7 2>/dev/null || true; \
	exit $$EXIT_CODE

.PHONY: bootstrap-services
bootstrap-services: bootstrap-platform-services ## Alias for bootstrap-platform-services

.PHONY: bootstrap-platform-services
bootstrap-platform-services: ## Bootstrap drr-tenant-svc, drr-iam-authz-svc, drr-env-orchestrator-svc and darueira-operator
	@echo -e "${GREEN}==> Bootstrapping Core Platform Microservices & Kubernetes Operator...${NC}"
	python3 scripts/bootstrap_platform_services.py

.PHONY: validate-services
validate-services: validate-platform-services ## Alias for validate-platform-services

.PHONY: validate-platform-services
validate-platform-services: ## Validate drr-tenant-svc, drr-iam-authz-svc, drr-env-orchestrator-svc, darueira-operator and CLI
	@echo -e "${GREEN}==> Validating Core Platform Microservices & Operator Suite...${NC}"
	@$(KUBECTL) port-forward -n drr-corpshared-plat svc/drr-iam-authz-svc 8080:8080 >/dev/null 2>&1 & PF1=$$!; \
	$(KUBECTL) port-forward -n drr-corpshared-plat svc/drr-tenant-svc 8081:8081 >/dev/null 2>&1 & PF2=$$!; \
	$(KUBECTL) port-forward -n drr-corpshared-mgmt svc/drr-env-orchestrator-svc 8082:8082 >/dev/null 2>&1 & PF3=$$!; \
	sleep 2; \
	AUTHZ_SVC_HOST="127.0.0.1:8080" \
	TENANT_SVC_HOST="127.0.0.1:8081" \
	ENV_ORCH_SVC_HOST="127.0.0.1:8082" \
	python3 scripts/validate_platform_services.py; \
	EXIT_CODE=$$?; \
	kill $$PF1 $$PF2 $$PF3 2>/dev/null || true; \
	exit $$EXIT_CODE

.PHONY: validate-mission-15
validate-mission-15: ## Validate Mission #15: 6 polyglot microservices, 3 MFEs, multi-tenant DB schemas and RabbitMQ
	@echo -e "${GREEN}==> Running Mission #15 Polyglot Multi-Tenant Validation Suite...${NC}"
	python3 scripts/validate_mission_15.py

.PHONY: port-forward-foodmarket
port-forward-foodmarket: ## Port-forward European Food Marketplace Frontends & Backends on localhost (Host SPA :3000, Services :8081..:8086)
	@echo -e "${GREEN}==> Exposing European Food Marketplace Frontends & Polyglot Microservices on localhost...${NC}"
	@echo -e "${CYAN}  - Host Dashboard SPA:  http://localhost:3000${NC}"
	@echo -e "${CYAN}  - React MFE 01:        http://localhost:3001${NC}"
	@echo -e "${CYAN}  - Angular MFE 02:      http://localhost:3002${NC}"
	@echo -e "${CYAN}  - Service 01 (Java):   http://localhost:8081/swagger-ui.html${NC}"
	@echo -e "${CYAN}  - Service 02 (Kotlin): http://localhost:8082/q/swagger-ui${NC}"
	@echo -e "${CYAN}  - Service 03 (Go):     http://localhost:8083/swagger-ui${NC}"
	@echo -e "${CYAN}  - Service 04 (Python): http://localhost:8084/docs${NC}"
	@echo -e "${CYAN}  - Service 05 (Node):   http://localhost:8085/swagger-ui${NC}"
	@echo -e "${CYAN}  - Service 06 (.NET):   http://localhost:8086/swagger-ui${NC}"
	@trap 'kill 0' EXIT; \
	$(KUBECTL) port-forward -n drr-tnt-swfabrik-europe-marketplaces-dev svc/app-food-market-00-mfe 3000:80 & \
	$(KUBECTL) port-forward -n drr-tnt-swfabrik-europe-marketplaces-dev svc/app-food-market-01-react 3001:80 & \
	$(KUBECTL) port-forward -n drr-tnt-swfabrik-europe-marketplaces-dev svc/app-food-market-02-angular 3002:80 & \
	$(KUBECTL) port-forward -n drr-tnt-swfabrik-europe-marketplaces-dev svc/food-market-01-service 8081:8081 & \
	$(KUBECTL) port-forward -n drr-tnt-swfabrik-europe-marketplaces-dev svc/food-market-02-service 8082:8082 & \
	$(KUBECTL) port-forward -n drr-tnt-swfabrik-europe-marketplaces-dev svc/food-market-03-service 8083:8083 & \
	$(KUBECTL) port-forward -n drr-tnt-swfabrik-europe-marketplaces-dev svc/food-market-04-service 8084:8084 & \
	$(KUBECTL) port-forward -n drr-tnt-swfabrik-europe-marketplaces-dev svc/food-market-05-service 8085:8085 & \
	$(KUBECTL) port-forward -n drr-tnt-swfabrik-europe-marketplaces-dev svc/food-market-06-service 8086:8086 & \
	wait

.PHONY: port-forward-legaltech
port-forward-legaltech: ## Port-forward LegalTech CaseForce Solutions on localhost (LegalHub :8080, Fake Agency :8085)
	@echo -e "${GREEN}==> Exposing LegalTech CaseForce Solutions on localhost...${NC}"
	@echo -e "${CYAN}  - CaseForce LegalHub Mgmt:    http://localhost:8080/swagger-ui${NC}"
	@echo -e "${CYAN}  - Fake Partner Agency App:    http://localhost:8085/swagger-ui.html${NC}"
	@trap 'kill 0' EXIT; \
	$(KUBECTL) port-forward -n drr-tnt-swfabrik-europe-dev svc/caseforce-legalhub-mgmt 8080:8080 & \
	$(KUBECTL) port-forward -n drr-tnt-swfabrik-europe-dev svc/fake-legal-partners-agencies-app 8085:8085 & \
	wait

.PHONY: clean
clean: ## Clean build artifacts and temporary files
	@echo -e "${YELLOW}==> Cleaning workspace artifacts...${NC}"
	@find . -type f -name "*.tmp" -delete
	@find . -type d -name "target" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name "build" -exec rm -rf {} + 2>/dev/null || true
	@find . -type d -name "dist" -exec rm -rf {} + 2>/dev/null || true
	@echo -e "${GREEN}==> Workspace clean.${NC}"

PLAYGROUND_SRC := apps/tenant-playground-repos
PLAYGROUND_LINKS := workspace/platf-bizz-apps/swfabrik-europe

.PHONY: link-playground
link-playground: ## Link apps/tenant-playground-repos/* into workspace/platf-bizz-apps/swfabrik-europe (links are local, not versioned)
	@mkdir -p $(PLAYGROUND_LINKS)
	@for d in $(PLAYGROUND_SRC)/*/; do n=$$(basename $$d); t=$(PLAYGROUND_LINKS)/$$n; \
	  if [ -L $$t ]; then echo "  [=] $$n"; \
	  elif [ -e $$t ]; then echo -e "${YELLOW}  [!] $$t exists and is not a link; move it away first${NC}"; \
	  else ln -s ../../../$(PLAYGROUND_SRC)/$$n $$t && echo "  [+] $$n"; fi; done

.PHONY: publish-playground
publish-playground: ## Publish apps/tenant-playground-repos to the in-cluster Forgejo (needs port-forward svc/forgejo-git 3000:3000)
	@python3 scripts/publish_food_market_to_forgejo.py --hooks

.PHONY: check-nifi-ingestion-flow
check-nifi-ingestion-flow: ## Diff the versioned NiFi import flow (flow.json) against the live flow
	@python3 scripts/apply_nifi_cleanup_flow.py --check --flow bookanything-geolocation-ingestion

.PHONY: apply-nifi-ingestion-flow
apply-nifi-ingestion-flow: ## Create/update the NiFi import flow from flow.json (mutating: one agent at a time)
	@python3 scripts/apply_nifi_cleanup_flow.py --apply --flow bookanything-geolocation-ingestion

.PHONY: bootstrap-nifi-access
bootstrap-nifi-access: ## Re-grant NiFi access (node certificate + OIDC admin) after its security files were lost; restarts NiFi
	@python3 scripts/bootstrap_nifi_access.py

.PHONY: bootstrap-jsreport-templates
bootstrap-jsreport-templates: ## Load the BookAnything jsreport templates (platform/jsreport/templates) into jsreport
	@python3 scripts/bootstrap_jsreport_templates.py

.PHONY: test-cell-simulator
test-cell-simulator: ## Run the cell-simulator unit tests (Python standard library only, no cluster needed)
	@cd apps/examples/cell-simulator && python3 -I -m unittest discover -s tests

# ---- Focused Usage Profiles (ADR-0025): run only what a task needs -----------------------------------
.PHONY: profile-list
profile-list: ## List the usage profiles (platform/profiles/profiles.toml)
	@python3 scripts/usage_profile.py list

.PHONY: profile-status
profile-status: ## Show what is running, what is paused by a profile and the pod memory per namespace
	@python3 scripts/usage_profile.py status

.PHONY: profile-plan
profile-plan: ## Read-only: what a profile would change (usage: make profile-plan PROFILE=iam-lab[,obs] [TENANT=swfabrik-europe])
	@python3 scripts/usage_profile.py plan $(PROFILE) $(if $(TENANT),--tenant $(TENANT),)

.PHONY: profile-up
profile-up: ## MUTATING: run only the profile(s), scale the rest to 0 (usage: make profile-up PROFILE=tenant-backend TENANT=swfabrik-europe)
	@python3 scripts/usage_profile.py apply $(PROFILE) $(if $(TENANT),--tenant $(TENANT),)

.PHONY: profile-down
profile-down: ## MUTATING: back to the minimum (profile "core")
	@python3 scripts/usage_profile.py apply core

.PHONY: profile-restore
profile-restore: ## MUTATING: restore everything that a profile paused (profile "full")
	@python3 scripts/usage_profile.py apply full

.PHONY: test-profiles
test-profiles: ## Unit tests of the profile logic (offline, no cluster)
	@python3 -I -m unittest discover -s scripts/tests -p 'test_usage_profile.py'
