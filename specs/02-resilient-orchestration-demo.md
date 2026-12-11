# Resilient Orchestration Demo (02-resilient-orchestration-demo.md)
# Project: darueira-privatecloud-platform — backlog item 55, ADR-0024

## 1. Goal
Demonstrate, on the platform, how to orchestrate an unreliable device safely: bounded waits, idempotent commands, query-before-retry and
recovery from a device fault, with metrics that can be turned into alarms. The device is simulated and must be presented as simulated.

## 2. Components
| Component | Where | Status |
|---|---|---|
| `cell-simulator` (this spec, section 3) | `apps/examples/cell-simulator` | implemented, unit-tested, not deployed |
| Orchestrator workflow (Temporal) | to be defined | pending |
| Integration-test job (Tekton) | to be defined | pending |
| AWS observability stack (CDK) | to be defined | pending |

## 3. `cell-simulator` contract

### 3.1 State machine
`IDLE` -> `BUSY` (command accepted) -> `IDLE` (command done) | `FAULT` (device fault). `FAULT` -> `IDLE` only through `POST /reset`.
A command arriving while `BUSY` or `FAULT` is rejected with `409` (`DEVICE_BUSY`, `DEVICE_FAULT`); the rejected command is not recorded.

### 3.2 API (JSON, port `PORT`, default 8080)
| Method and path | Purpose |
|---|---|
| `GET /healthz` | liveness, `{"status":"ok"}` |
| `GET /state` | `{state, executedCommands, knownCommands, faults}` |
| `POST /commands` | body `{commandId, type, params}`; `type` is `HOME`, `PICK` or `PLACE`; `params.durationMs` (0 to 60000, default 50) |
| `GET /commands/{commandId}` | the recorded command, or `404` if it was never executed |
| `POST /reset` | `FAULT` -> `IDLE` (admin) |
| `GET /faults`, `PUT /faults`, `POST /faults`, `DELETE /faults` | read, replace, append, clear the fault rules (admin) |
| `GET /metrics` | Prometheus text format |

Command results: `200` with `status` `DONE` or `FAILED` (error `DEVICE_FAULT`); `202` with `IN_PROGRESS` for a repeated id that is still
running; `200` with `"replayed": true` for a repeated id that already finished; `422` (`COMMAND_ID_REUSED`) for the same id with other
content; `400` for invalid input.

### 3.3 Idempotency
The id is the idempotency key. A repeated id never executes a second time and never advances the sequence number. This is what makes a
retry safe after `drop_response`.

### 3.4 Fault rules
A rule is `{kind, count, commandType, ms, status, afterCommands}`. `count` defaults to 1; JSON `null` means unlimited. `commandType` is
optional and restricts the rule to one command type. Each request consumes **at most one** matching request-level rule, the first in list order.

| kind | effect | command executed? |
|---|---|---|
| `delay` | wait `ms`, then process normally | yes |
| `hang` | wait `ms`, then close the connection without a reply | no |
| `error` | reply `status` (default 503) with `INJECTED_ERROR` | no |
| `drop_response` | execute, then close the connection without a reply | yes |
| `device_fault` | after `afterCommands` executions of the matching type the command is `FAILED` and the device enters `FAULT` | yes, then fails |

### 3.5 Metrics
`cell_simulator_commands_total{type,status}`, `cell_simulator_duplicate_commands_total`, `cell_simulator_faults_triggered_total{kind}`,
`cell_simulator_resets_total`, `cell_simulator_executed_commands_total`, `cell_simulator_device_state{state}` (1 for the current state).

### 3.6 Security
The Service is `ClusterIP` only and has no APISIX route. When `ADMIN_TOKEN` is set, `POST /reset` and all `/faults` methods need
`Authorization: Bearer <token>`; the token comes from a Secret, never from Git. The container runs as `USER 10001`.

## 4. Test matrix (`make test-cell-simulator`)
Happy path; idempotent replay; id reuse; `error` then success; `drop_response` then recovery by query and replay; `hang` then recovery by query;
`device_fault`, rejection while in `FAULT`, then reset; rejection while `BUSY`; client timeout against `delay`; invalid fault rules; admin token.

## 5. Next deliverables
1. Temporal workflow `cell-job`: per-command timeout, bounded retries with backoff, query-before-retry, reset-and-resume after `FAULT`.
2. Tekton job that starts the simulator, injects each fault and asserts the workflow outcome.
3. Namespace, ResourceQuota/LimitRange, Cilium NetworkPolicy and Deployment manifests (requests/limits required) before the first deploy.
