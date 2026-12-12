# Ordem de subida do cluster (dependências entre serviços)

Origem: item 63 do backlog. Medido no boot de 2026-12-12 13:22 (`kubectl get pods -A` com `lastState.terminated`):
12 containers reiniciaram só porque subiram antes da dependência. Todos se curam sozinhos pelo backoff do kubelet, mas geram
ruído, atrasam a plataforma e, no caso do MinIO (lê o OpenID config **uma vez** no boot), podem ficar quebrados.

## Camadas (cada uma depende da anterior)

| # | Camada | Componentes | Como a ordem é garantida |
|---|---|---|---|
| 0 | Nó e rede | MicroK8s, Cilium (IPAM), CoreDNS | `make cluster-start`; conferir IPAM (runbook cilium, achado #7). **CoreDNS é a causa de ~metade das quedas do boot** |
| 1 | Dados | `central-postgres`, `tenant-postgres`, `central-minio`, `apisix-etcd`, `opensearch`, Kafka/RabbitMQ | PVs `hostPath`; sem dependência entre si |
| 2 | Segredos e identidade de workload | `openbao-master`/`tenant-openbao` (auto-unseal no entrypoint), `spire-server` → `spire-agent` | `wait-for-spire-server` no agent |
| 3 | Identidade de usuário | Keycloak central, Authentik, Clavex, Keycloaks dos tenants | dependem de (1); sem guarda própria, usam `central-postgres` |
| 4 | Gateway | `apisix-gateway` | `wait-for-etcd` |
| 5 | Serviços que leem o IdP no boot | `central-minio`, `apache-nifi`, `temporal-ui`, `drr-iam-authz-svc`, `tenant-minio` | `wait-for-keycloak` (3 e 5 são o mesmo padrão) |
| 6 | Plataforma | `temporal` (schema por initContainer), `jsreport`, `stalwart-mail`, `opensearch-dashboards` | `wait-for-minio`, `wait-for-postgres`, `wait-for-temporal-frontend`, `wait-for-opensearch` |
| 7 | Aplicações dos tenants | food-market, caseforce, bookanything… | **sem guarda** (ver abaixo) |

## Padrão usado (guardas)

Patches kustomize em `platform/kustomize/base/<tier>/patches/wait-for-*.yaml`: um initContainer `alpine/k8s` que roda
`nc -z` (resolve DNS e conecta) a cada 5 s, no máximo ~10 min, e **segue mesmo assim** (fail-open) para nunca travar o
boot por uma dependência opcional. O de Keycloak usa `curl` no discovery. O `tenant-minio` usa o mesmo URL que o MinIO lê.

## O que ainda NÃO tem guarda (decisão consciente ou pendência)

- **Apps dos tenants** (`food-market-0X`, `caseforce-*`, `fake-legal-partners-*`, `bookanything-*`): reiniciaram 2–4 vezes no
  boot (Postgres/DNS/Temporal). São GitOps (charts nos repos Forgejo): o certo é um initContainer no chart de cada app ou um
  `startupProbe` com `failureThreshold` alto. Não editar o cluster à mão.
- **`argocd-server`**: reiniciou 3× por DNS. Instalado fora deste repo.
- **`temporal-ui`**: o `503 Bootstrap in progress` vem do Keycloak (já tem `wait-for-keycloak`); o novo `wait-for-temporal-frontend`
  cobre o outro lado.
- **`central-postgres`/`tenant-postgres` → apps**: a camada 3 depende só de "Postgres aceita conexão".
- **Ordem entre namespaces não é imposta pelo Kubernetes**: as guardas só fazem retry bem-educado. Se uma dependência cair
  *depois* do boot, nada reordena.

## Verificação rápida pós-start (somente leitura)

```bash
cilium-dbg status | grep IPAM                  # ~ número de pods (runbook cilium #7)
kubectl get pods -A --no-headers | awk '$4!="Running" && $4!="Completed"'
kubectl get pods -A -o json | python3 -c "import json,sys;[print(p['metadata']['namespace'],p['metadata']['name'],c['restartCount']) for p in json.load(sys.stdin)['items'] for c in p['status'].get('containerStatuses',[]) if c['restartCount']>2]"
make validate-tenant-federation               # IdPs dos tenants e MinIO
```
