"""Domain logic of the cell simulator: state machine, idempotency and fault rules.

No HTTP here. The only side effect is the injected ``sleep`` function, so tests run without real waiting.
See specs/02-resilient-orchestration-demo.md.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

COMMAND_TYPES = ("HOME", "PICK", "PLACE")
FAULT_KINDS = ("delay", "hang", "error", "drop_response", "device_fault")
REQUEST_FAULT_KINDS = ("delay", "hang", "error", "drop_response")
STATES = ("IDLE", "BUSY", "FAULT")
DEFAULT_DURATION_MS = 50
MAX_DURATION_MS = 60_000
MAX_FAULT_MS = 120_000


class ValidationError(ValueError):
    """Invalid input; the server maps it to HTTP 400."""


def _int(value: Any, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{name} must be an integer")
    if not low <= value <= high:
        raise ValidationError(f"{name} must be between {low} and {high}")
    return value


@dataclass
class Fault:
    kind: str
    count: Optional[int] = 1  # None means unlimited
    command_type: Optional[str] = None
    ms: int = 0
    status: int = 503
    after_commands: int = 1
    seen: int = 0  # executions seen, used by device_fault

    @staticmethod
    def from_json(data: Any) -> "Fault":
        if not isinstance(data, dict):
            raise ValidationError("a fault rule must be an object")
        kind = data.get("kind")
        if kind not in FAULT_KINDS:
            raise ValidationError(f"kind must be one of {', '.join(FAULT_KINDS)}")
        count: Optional[int] = 1
        if "count" in data:
            count = None if data["count"] is None else _int(data["count"], "count", 1, 1_000_000)
        command_type = data.get("commandType")
        if command_type is not None and command_type not in COMMAND_TYPES:
            raise ValidationError(f"commandType must be one of {', '.join(COMMAND_TYPES)}")
        fault = Fault(kind=kind, count=count, command_type=command_type)
        if kind in ("delay", "hang"):
            fault.ms = _int(data.get("ms", 0), "ms", 0, MAX_FAULT_MS)
        if kind == "error":
            fault.status = _int(data.get("status", 503), "status", 400, 599)
        if kind == "device_fault":
            fault.after_commands = _int(data.get("afterCommands", 1), "afterCommands", 1, 1_000_000)
        return fault

    def to_json(self) -> dict:
        out: dict = {"kind": self.kind, "count": self.count, "commandType": self.command_type}
        if self.kind in ("delay", "hang"):
            out["ms"] = self.ms
        if self.kind == "error":
            out["status"] = self.status
        if self.kind == "device_fault":
            out["afterCommands"] = self.after_commands
        return out

    def applies_to(self, command_type: str) -> bool:
        return self.command_type is None or self.command_type == command_type


@dataclass
class CommandRecord:
    command_id: str
    type: str
    params: dict
    status: str = "IN_PROGRESS"  # IN_PROGRESS | DONE | FAILED
    result: Optional[dict] = None
    error: Optional[str] = None

    def to_json(self) -> dict:
        return {
            "commandId": self.command_id,
            "type": self.type,
            "params": self.params,
            "status": self.status,
            "result": self.result,
            "error": self.error,
        }


@dataclass
class Submission:
    """Outcome of one request. ``drop`` means: close the connection without replying."""

    http_status: int
    body: dict = field(default_factory=dict)
    drop: bool = False


class CellDevice:
    def __init__(self, sleep: Callable[[float], None] = time.sleep) -> None:
        self._sleep = sleep
        self._lock = threading.Lock()
        self._state = "IDLE"
        self._commands: dict[str, CommandRecord] = {}
        self._faults: list[Fault] = []
        self._executed = 0
        self._counters: dict[tuple, int] = {}

    # ----- helpers (call with the lock held) -----

    def _inc(self, name: str, label: str = "", amount: int = 1) -> None:
        key = (name, label)
        self._counters[key] = self._counters.get(key, 0) + amount

    def _consume(self, fault: Fault) -> None:
        if fault.count is not None:
            fault.count -= 1
            if fault.count <= 0:
                self._faults.remove(fault)

    def _take_request_fault(self, command_type: str) -> Optional[Fault]:
        for fault in self._faults:
            if fault.kind in REQUEST_FAULT_KINDS and fault.applies_to(command_type):
                snapshot = Fault(**{**fault.__dict__})
                self._consume(fault)
                self._inc("faults_triggered_total", fault.kind)
                return snapshot
        return None

    # ----- commands -----

    def submit(self, command_id: Any, command_type: Any, params: Any = None) -> Submission:
        if not isinstance(command_id, str) or not command_id.strip() or len(command_id) > 128:
            raise ValidationError("commandId must be a non-empty string of at most 128 characters")
        if command_type not in COMMAND_TYPES:
            raise ValidationError(f"type must be one of {', '.join(COMMAND_TYPES)}")
        params = {} if params is None else params
        if not isinstance(params, dict):
            raise ValidationError("params must be an object")
        duration_ms = _int(params.get("durationMs", DEFAULT_DURATION_MS), "params.durationMs", 0, MAX_DURATION_MS)

        with self._lock:
            existing = self._commands.get(command_id)
            if existing is not None:
                if (existing.type, existing.params) != (command_type, params):
                    return Submission(422, {"error": "COMMAND_ID_REUSED", "commandId": command_id})
                self._inc("duplicate_commands_total")
            fault = self._take_request_fault(command_type)

        drop_after_execution = False
        if fault is not None:
            if fault.kind == "delay":
                self._sleep(fault.ms / 1000)
            elif fault.kind == "hang":
                self._sleep(fault.ms / 1000)
                return Submission(0, drop=True)
            elif fault.kind == "error":
                return Submission(fault.status, {"error": "INJECTED_ERROR"})
            elif fault.kind == "drop_response":
                drop_after_execution = True

        with self._lock:
            existing = self._commands.get(command_id)
            if existing is not None:  # a concurrent request with the same id got here first
                if (existing.type, existing.params) != (command_type, params):
                    return Submission(422, {"error": "COMMAND_ID_REUSED", "commandId": command_id})
                code = 202 if existing.status == "IN_PROGRESS" else 200
                body = existing.to_json()
                body["replayed"] = True
                return Submission(code, body, drop=drop_after_execution)
            if self._state == "FAULT":
                return Submission(409, {"error": "DEVICE_FAULT"})
            if self._state == "BUSY":
                return Submission(409, {"error": "DEVICE_BUSY"})
            record = CommandRecord(command_id, command_type, params)
            self._commands[command_id] = record
            self._state = "BUSY"

        self._sleep(duration_ms / 1000)

        with self._lock:
            self._executed += 1
            device_fault = self._device_fault_triggered(command_type)
            if device_fault:
                record.status, record.error = "FAILED", "DEVICE_FAULT"
                self._state = "FAULT"
            else:
                record.status = "DONE"
                record.result = {"sequence": self._executed, "durationMs": duration_ms}
                self._state = "IDLE"
            self._inc("commands_total", f"{command_type}|{record.status}")
            self._inc("executed_commands_total")
            return Submission(200, record.to_json(), drop=drop_after_execution)

    def _device_fault_triggered(self, command_type: str) -> bool:
        for fault in list(self._faults):
            if fault.kind == "device_fault" and fault.applies_to(command_type):
                fault.seen += 1
                if fault.seen >= fault.after_commands:
                    self._consume(fault)
                    self._inc("faults_triggered_total", "device_fault")
                    return True
        return False

    def get_command(self, command_id: str) -> Optional[dict]:
        with self._lock:
            record = self._commands.get(command_id)
            return record.to_json() if record else None

    # ----- device -----

    def reset(self) -> Submission:
        with self._lock:
            if self._state == "BUSY":
                return Submission(409, {"error": "DEVICE_BUSY"})
            self._state = "IDLE"
            self._inc("resets_total")
            return Submission(200, {"state": "IDLE"})

    def state(self) -> dict:
        with self._lock:
            return {
                "state": self._state,
                "executedCommands": self._executed,
                "knownCommands": len(self._commands),
                "faults": [f.to_json() for f in self._faults],
            }

    # ----- faults -----

    def set_faults(self, rules: Any, append: bool = False) -> list[dict]:
        if not isinstance(rules, list):
            raise ValidationError("the body must be a list of fault rules")
        parsed = [Fault.from_json(rule) for rule in rules]
        with self._lock:
            self._faults = (self._faults + parsed) if append else parsed
            return [f.to_json() for f in self._faults]

    def get_faults(self) -> list[dict]:
        with self._lock:
            return [f.to_json() for f in self._faults]

    def clear_faults(self) -> None:
        with self._lock:
            self._faults = []

    # ----- metrics -----

    def metrics_text(self) -> str:
        with self._lock:
            lines = []
            commands = sorted((k, v) for k, v in self._counters.items() if k[0] == "commands_total")
            lines += ["# TYPE cell_simulator_commands_total counter"]
            for (_, label), value in commands:
                ctype, status = label.split("|")
                lines.append(f'cell_simulator_commands_total{{type="{ctype}",status="{status}"}} {value}')
            faults = sorted((k, v) for k, v in self._counters.items() if k[0] == "faults_triggered_total")
            lines += ["# TYPE cell_simulator_faults_triggered_total counter"]
            for (_, kind), value in faults:
                lines.append(f'cell_simulator_faults_triggered_total{{kind="{kind}"}} {value}')
            for name in ("duplicate_commands_total", "resets_total", "executed_commands_total"):
                lines += [f"# TYPE cell_simulator_{name} counter",
                          f"cell_simulator_{name} {self._counters.get((name, ''), 0)}"]
            lines += ["# TYPE cell_simulator_device_state gauge"]
            for state in STATES:
                lines.append(f'cell_simulator_device_state{{state="{state}"}} {1 if self._state == state else 0}')
            return "\n".join(lines) + "\n"
