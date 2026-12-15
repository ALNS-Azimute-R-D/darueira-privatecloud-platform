# Rollout do sidecar `flag-vectorizer` (ADR-0027)

**Estado em 2026-12-15 (12:56 CET): sidecar NO AR no cluster** (`drr-tnt-swfabrik-europe-dev`), Pod do backend `2/2`, ArgoCD `Synced`/`Healthy`.
Imagem `swfabrik-europe/bookanything-flag-vectorizer:2026.1215.124926` (9 camadas, ~82 MB), chart do Forgejo em `c84f1b5` (`enabled: true`).
Falta só o teste real com bandeiras de verdade (limpar a Alemanha e ingerir de novo; ver "Conferir").
O backend também funciona sem o sidecar (estágio raster ligado por padrão; sem sidecar só o brasão/imagem em SVG é aproveitado e as
candidatas raster são puladas, com um circuit breaker de 60 s).

O que o sidecar faz: recebe uma imagem raster da bandeira, traça em SVG (VTracer), re-renderiza (resvg) e devolve o SVG com uma nota
(SSIM × (1 − MAE)). Escuta só em `127.0.0.1:8090` dentro do Pod do backend (sem Service, sem egress).

## O que foi validado fora do cluster
- `unittest` do sidecar: 11 testes. Servidor real subido localmente: `/healthz` 200; bandeira GIF real de Traunstein → 200, score 0,988, 3 cores,
  SVG de 56 KB com a proporção da bandeira; corpo inválido → 422; vazio → 400.
- As 4 dependências têm wheel binário `manylinux x86_64 cp312` (`python:3.12-slim` não precisa de compilador).
- `helm lint` e `helm template` do chart: desligado = nenhuma diferença; ligado sem tag = erro claro (`required`).
- Simulação do `awk` da task `task-gitops-helm-promote` contra o `values-dev-green.yaml`: com o marcador só a tag do sidecar muda.

## O que foi validado no cluster (15/12)
- Build no Kaniko/Nexus: `PipelineRun` manual `forgejo-ci-bookanything-flag-vectorizer-pwndn` com os 6 passos `Succeeded` em ~1 min (build ~23 s, sem falha de PyPI); tag e manifest consultados no registry (`/v2/.../tags/list`).
- Promoção: o commit do Tekton (`0fe333c`) mudou **só** a tag do sidecar; as do backend e do maps-generator ficaram intactas (o marcador funcionou).
- Pod `2/2`, sem reinícios; `/healthz` 200; backend com `FLAGS_RASTER_ENABLED=true` e `FLAGS_VECTORIZER_URL=http://127.0.0.1:8090`.
  Chamada real de dentro do Pod (imagem sintética de tricolor): 200, score 0,9974. Consumo em repouso: sidecar 9m / 33 MiB.
- **Ainda não validado:** o caminho backend → sidecar com bandeiras reais numa ingestão (`flagOrigin=TRACED`, ex.: Fulda, que só tem PNG), a qualidade visual das bandeiras traçadas
  e o desempenho do sidecar sob a fila de ~420 localidades (`VECTORIZER_MAX_CONCURRENT=2`, limites 1 CPU / 512 MiB).

## Ordem (importa)
> **Perigo.** Se o `PipelineRun` do sidecar rodar *antes* de o marcador `# promote: bookanything-flag-vectorizer` existir no
> `values-dev-green.yaml` do chart, a task de promoção cai no ramo genérico e reescreve **todas** as linhas `tag:` do arquivo
> (backend e maps-generator ficam com a tag do sidecar). Por isso o chart vem primeiro.

1. **Chart do Forgejo** (`swfabrik-europe/bookanything-platform-chart`, repo separado; clone em `GitHub/scout23DF/bookanything-platform-chart`, com link em `workspace/platf-bizz-apps/swfabrik-europe/`. A cópia antiga que existia em `apps/tenant-playground-repos/bookanything-platform-chart` (sem `.git`, defasada) foi removida do repo da plataforma) — **feito**, commit `25a469b`:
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
2. **TriggerTemplate** — **feito** (`kubectl diff` mostrou só o 4º `PipelineRun` entrando; EventListener segue `Ready`). Ação mutante no cluster, um agente por vez): `kubectl apply -f platform/gitops/tekton-pipelines/triggers-forgejo-integration.yaml`
   (já tem o 4º `PipelineRun`, `forgejo-ci-bookanything-flag-vectorizer-`).
3. **Primeira imagem** — **feito** com `PipelineRun` manual (`git-revision` do `master` que já tinha o diretório do sidecar). O próximo push no `master` do `bookanything-platform` dispara os 4 pipelines; ou criar à mão um `PipelineRun` com os mesmos
   parâmetros do 4º recurso (runtime `python`, `source-subpath=1-backends/bookanything-flag-vectorizer`). O pipeline constrói, publica no Nexus
   (`.../swfabrik-europe/bookanything-flag-vectorizer:<tag>`), promove a tag no chart e sincroniza o ArgoCD (ainda desligado).
4. **Ligar** — **feito**, commit `c84f1b5`: no `values-dev-green.yaml` do chart, `flagVectorizer.enabled: true` (a tag já foi promovida). ArgoCD recria o Pod do backend (`Recreate`).
   O backend recebe `FLAGS_RASTER_ENABLED=true` e `FLAGS_VECTORIZER_URL=http://127.0.0.1:8090`.
5. **Conferir** — Pod/ArgoCD/logs **conferidos**; a ingestão real **pendente**: `kubectl get pod -n drr-tnt-swfabrik-europe-dev` mostra `2/2`; `kubectl logs <pod> -c flag-vectorizer`; no backend,
   `Flag raster stage: ... traced, score ...` durante uma ingestão. Memória extra do Pod: requests 100m/256Mi, limits 1000m/512Mi.

## Lições do rollout
- **Push no Forgejo:** a conta `andre.nascimento` não tem senha local (login federado): o log do Forgejo diz `user's password isn't set`. O `git push` por HTTPS exige um **token pessoal** (Settings → Applications, escopo `write:repository`) no lugar da senha; usuário `andre.nascimento`, não o e-mail.
  `git config --global credential.helper 'cache --timeout=28800'` evita repetir. Leitura funciona sem credencial.
- **TLS do Forgejo:** o git só confia na CA do laboratório com `http.https://git.darueira-corpshared.127.0.0.1.nip.io/.sslcainfo=~/.config/darueira/darueira-root-ca.pem` (já gravado nos clones).
- **ArgoCD demora até ~3 min** para perceber o push no chart (polling); o Pod do backend é recriado (`Recreate`), ~30 s de indisponibilidade.
- **Logs do backend são rotacionados** pelo kubelet: durante uma ingestão, capturar as linhas relevantes em arquivo (`kubectl logs -f ... | grep ... >> arquivo`).

## Rollback
`flagVectorizer.enabled: false` no values (ArgoCD recria o Pod sem o sidecar; o backend segue com o estágio raster só para SVG) e, se preciso,
`FLAGS_RASTER_ENABLED=false` para desligar o estágio inteiro.

## Observação (fora do escopo, registrada no backlog)
`task-gitops-helm-promote.yaml` tem usuário/senha do Forgejo em texto no script (`AUTH_USER`/`AUTH_PASS`). Viola a regra "nunca embutir credenciais";
ficaria melhor num Secret montado na task.
