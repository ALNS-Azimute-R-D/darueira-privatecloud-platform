# ADR 0024: Device Simulator with Fault Injection for a Resilient Orchestration Demo

## Status
Proposed (2026-12-02). Specified in `specs/02-resilient-orchestration-demo.md`; backlog item 55.

## Context
- The platform already runs Temporal workflows (ADR-0014, ADR-0015) and Tekton pipelines, but nothing in it exercises the failure modes that
  matter for orchestrating a physical device: a command that times out, a command that executed but whose reply was lost, a device that stops
  and needs a reset, a duplicate command.
- Hardware-in-the-loop CI cannot run here (no real device). A simulator with deterministic fault injection gives the same test shape.
- This is a demonstration and learning component. It must say so: a simulation is not hardware.

## Decision
1. A small stateless-by-design HTTP service, `cell-simulator` (`apps/examples/cell-simulator`), models one device with a single actuator and
   a state machine (`IDLE`, `BUSY`, `FAULT`).
2. Commands carry a client-supplied `commandId`. The simulator is idempotent per id: a repeated id returns the original result and never
   executes twice. Reusing an id with different content is rejected.
3. Faults are **deterministic counters, not random**: `delay`, `hang` (never answers, command not executed), `error` (HTTP status, command not
   executed), `drop_response` (command executed, reply never sent) and `device_fault` (device enters `FAULT` after N commands).
4. Python 3.12 with the standard library only (no new dependency); unit tests with `unittest`.
5. The fault and reset endpoints are administrative: they are never published through APISIX, the Service is `ClusterIP`, and when
   `ADMIN_TOKEN` is set (from a Secret, never in Git) they require it as a bearer token.
6. The orchestrator side (a Temporal workflow with timeouts, retries, query-before-retry and recovery) and the pipeline job are separate
   deliverables of the same spec.

## Consequences
- **Positive:** reproducible failure scenarios for workflow tests and for observability dashboards and alarms, at no cost.
- **Cost:** one more image to build and run on the MicroK8s node; the namespace, NetworkPolicy and ResourceQuota must exist before deployment.
- **Not done / limits:** no real hardware, no real-time guarantees, a single actuator; the simulator is not a model of any product.
