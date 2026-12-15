# Rollout do sidecar `flag-vectorizer` (ADR-0027)

Estado em 2026-12-15: código, testes, Dockerfile, `PipelineRun` e chart prontos **no repo**; nada aplicado no cluster.
O backend já funciona sem o sidecar (estágio raster ligado por padrão; sem sidecar só o brasão/imagem em SVG é aproveitado e as
candidatas raster são puladas, com um circuit breaker de 60 s).

O que o sidecar faz: recebe uma imagem raster da bandeira, traça em SVG (VTracer), re-renderiza (resvg) e devolve o SVG com uma nota
(SSIM × (1 − MAE)). Escuta só em `127.0.0.1:8090` dentro do Pod do backend (sem Service, sem egress).

## O que foi validado fora do cluster
- `unittest` do sidecar: 11 testes. Servidor real subido localmente: `/healthz` 200; bandeira GIF real de Traunstein → 200, score 0,988, 3 cores,
  SVG de 56 KB com a proporção da bandeira; corpo inválido → 422; vazio → 400.
- As 4 dependências têm wheel binário `manylinux x86_64 cp312` (`python:3.12-slim` não precisa de compilador).
- `helm lint` e `helm template` do chart: desligado = nenhuma diferença; ligado sem tag = erro claro (`required`).
- Simulação do `awk` da task `task-gitops-helm-promote` contra o `values-dev-green.yaml`: com o marcador só a tag do sidecar muda.
- **Não validado:** o build da imagem no Kaniko/Nexus, o Pod com 2 containers, o desempenho do sidecar sob a fila de ~420 localidades.

## Ordem (importa)
> **Perigo.** Se o `PipelineRun` do sidecar rodar *antes* de o marcador `# promote: bookanything-flag-vectorizer` existir no
> `values-dev-green.yaml` do chart, a task de promoção cai no ramo genérico e reescreve **todas** as linhas `tag:` do arquivo
> (backend e maps-generator ficam com a tag do sidecar). Por isso o chart vem primeiro.

1. **Chart do Forgejo** (`swfabrik-europe/bookanything-platform-chart`, repo separado; a cópia em `apps/tenant-playground-repos/` está defasada):
   - `git apply docs/runbooks/flag-vectorizer-chart.patch` na raiz do chart (container `flag-vectorizer` atrás de `flagVectorizer.enabled`, default `false`; `templates/monolith.yaml` e `values.yaml`).
   - No fim do `values-dev-green.yaml`, **colar** (sem mexer nas tags existentes):
     ```yaml
     # ADR-0027: set `enabled: true` only after the pipeline has promoted a tag below (the template requires it).
     flagVectorizer:
       enabled: false
       image:
         # promote: bookanything-flag-vectorizer
         tag: ""
     ```
   - Commit + push em `master`. ArgoCD sincroniza sem mudar nada (desligado). *Ação do André (credenciais do Forgejo).*
2. **TriggerTemplate** (ação mutante no cluster, um agente por vez): `kubectl apply -f platform/gitops/tekton-pipelines/triggers-forgejo-integration.yaml`
   (já tem o 4º `PipelineRun`, `forgejo-ci-bookanything-flag-vectorizer-`).
3. **Primeira imagem**: o próximo push no `master` do `bookanything-platform` dispara os 4 pipelines; ou criar à mão um `PipelineRun` com os mesmos
   parâmetros do 4º recurso (runtime `python`, `source-subpath=1-backends/bookanything-flag-vectorizer`). O pipeline constrói, publica no Nexus
   (`.../swfabrik-europe/bookanything-flag-vectorizer:<tag>`), promove a tag no chart e sincroniza o ArgoCD (ainda desligado).
4. **Ligar**: no `values-dev-green.yaml` do chart, `flagVectorizer.enabled: true` (a tag já foi promovida). ArgoCD recria o Pod do backend (`Recreate`).
   O backend recebe `FLAGS_RASTER_ENABLED=true` e `FLAGS_VECTORIZER_URL=http://127.0.0.1:8090`.
5. **Conferir**: `kubectl get pod -n drr-tnt-swfabrik-europe-dev` mostra `2/2`; `kubectl logs <pod> -c flag-vectorizer`; no backend,
   `Flag raster stage: ... traced, score ...` durante uma ingestão. Memória extra do Pod: requests 100m/256Mi, limits 1000m/512Mi.

## Rollback
`flagVectorizer.enabled: false` no values (ArgoCD recria o Pod sem o sidecar; o backend segue com o estágio raster só para SVG) e, se preciso,
`FLAGS_RASTER_ENABLED=false` para desligar o estágio inteiro.

## Observação (fora do escopo, registrada no backlog)
`task-gitops-helm-promote.yaml` tem usuário/senha do Forgejo em texto no script (`AUTH_USER`/`AUTH_PASS`). Viola a regra "nunca embutir credenciais";
ficaria melhor num Secret montado na task.
