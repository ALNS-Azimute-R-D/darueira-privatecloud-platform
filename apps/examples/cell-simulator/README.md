# cell-simulator

A **simulated** single-actuator device with deterministic fault injection. It exists to exercise an orchestrator (timeouts,
idempotent commands, query-before-retry, recovery from a device fault). It is not hardware and not a model of any product.

Contract and fault rules: `specs/02-resilient-orchestration-demo.md`. Decision: `specs/adr/0024-...`. Backlog item 55.

## Run locally
```bash
PYTHONPATH=src python3 -m cell_simulator          # PORT (default 8080), BIND, ADMIN_TOKEN (optional)
make test-cell-simulator                          # from the repository root
```

## Try the classic failure: the reply is lost after the command ran
```bash
curl -s -X PUT localhost:8080/faults -d '[{"kind":"drop_response"}]'
curl -s -X POST localhost:8080/commands -d '{"commandId":"c1","type":"PICK"}'   # connection closed, no reply
curl -s localhost:8080/commands/c1                                              # status DONE: it did run
curl -s -X POST localhost:8080/commands -d '{"commandId":"c1","type":"PICK"}'   # replayed, not executed again
```
With `ADMIN_TOKEN` set, `/faults` and `/reset` need `-H "Authorization: Bearer $ADMIN_TOKEN"`.

## Status
Implemented and unit-tested (20 tests). **Not built as an image and not deployed**: the namespace, ResourceQuota/LimitRange,
Cilium NetworkPolicy and Deployment (with requests/limits) must exist first. The Service must stay `ClusterIP` with no APISIX route.
