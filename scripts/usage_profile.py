#!/usr/bin/env python3
"""Focused Usage Profiles (ADR-0025): run only the workloads a task needs.

A profile (platform/profiles/profiles.toml) lists the Deployments/StatefulSets that must be running.
Everything else in the drr-* namespaces is scaled to 0; the previous replica count is kept in an
annotation on the workload, so `up` restores it exactly. No data is touched (PVCs stay).

ArgoCD runs the tenant business apps with selfHeal and would scale them back up. So when a tenant
namespace has workloads scaled down by a profile, the automated sync of that namespace's Applications is
paused (the previous policy is saved in an annotation) and restored when nothing is scaled down there.

Default is a PLAN (read-only). Nothing changes without --apply.

Usage:
  scripts/usage_profile.py list
  scripts/usage_profile.py status
  scripts/usage_profile.py plan  <profile[,profile...]> [--tenant T]
  scripts/usage_profile.py apply <profile[,profile...]> [--tenant T]      (mutating: one agent at a time)
  scripts/usage_profile.py apply core                                     (back to the minimum)
  scripts/usage_profile.py apply full                                     (restore everything)
Environment: KUBECTL (default "microk8s kubectl").
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROFILES_FILE = ROOT / "platform" / "profiles" / "profiles.toml"
ANN_REPLICAS = "darueira.io/profile-saved-replicas"
ANN_SYNC = "darueira.io/profile-saved-sync"
KUBECTL = shlex.split(os.environ.get("KUBECTL", "microk8s kubectl"))
MANAGED_PREFIX = "drr-"
ARGO_NS = "drr-corpshared-mgmt"


# ---------------------------------------------------------------- pure logic (unit-tested)

def matches(key: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(key, p) for p in patterns)


def subst(patterns: list[str], tenant: str | None) -> list[str]:
    return [p.replace("{tenant}", tenant or "") for p in patterns]


def needs_tenant(cfg: dict, name: str, seen: set[str] | None = None) -> bool:
    seen = seen or set()
    if name in seen:
        return False
    seen.add(name)
    prof = cfg["profile"][name]
    own = any("{tenant}" in p for p in prof.get("include", []) + prof.get("exclude", []))
    return own or any(needs_tenant(cfg, p, seen) for p in prof.get("extends", []))


def is_active(cfg: dict, name: str, key: str, tenant: str | None, _stack: tuple = ()) -> bool:
    """A workload is active in a profile if it (or a parent profile) includes it and this profile
    does not exclude it."""
    if name in _stack:
        raise ValueError(f"profile cycle: {' -> '.join(_stack + (name,))}")
    prof = cfg["profile"][name]
    if matches(key, subst(prof.get("exclude", []), tenant)):
        return False
    if matches(key, subst(prof.get("include", []), tenant)):
        return True
    return any(is_active(cfg, p, key, tenant, _stack + (name,)) for p in prof.get("extends", []))


def wanted(cfg: dict, names: list[str], key: str, tenant: str | None) -> bool:
    if matches(key, cfg.get("defaults", {}).get("protected", [])):
        return True
    return any(is_active(cfg, n, key, tenant) for n in names)


def compute_plan(cfg: dict, names: list[str], tenant: str | None, workloads: list[dict]) -> dict:
    """workloads: [{ns, name, kind, replicas, saved}] -> {down: [...], up: [...], keep: n}"""
    down, up, keep = [], [], 0
    for w in workloads:
        if not w["ns"].startswith(MANAGED_PREFIX):
            continue
        key = f'{w["ns"]}/{w["name"]}'
        on = wanted(cfg, names, key, tenant)
        if on and w["replicas"] == 0 and w["saved"] is not None:
            up.append({**w, "target": w["saved"]})
        elif not on and w["replicas"] > 0:
            down.append({**w, "target": 0})
        else:
            keep += 1
    return {"down": down, "up": up, "keep": keep}


def still_scaled(workloads: list[dict], plan: dict) -> set[str]:
    """Namespaces that still hold workloads scaled down by a profile after the plan is applied."""
    restored = {(w["ns"], w["name"]) for w in plan["up"]}
    ns = {w["ns"] for w in plan["down"]}
    ns |= {w["ns"] for w in workloads if w["saved"] is not None and (w["ns"], w["name"]) not in restored}
    return ns


# ---------------------------------------------------------------- cluster access

def kc(*args: str, check: bool = True) -> str:
    r = subprocess.run([*KUBECTL, *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        sys.exit(f"kubectl {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


def load_cfg() -> dict:
    with PROFILES_FILE.open("rb") as fh:
        return tomllib.load(fh)


def list_workloads() -> list[dict]:
    out = []
    for kind in ("deployment", "statefulset"):
        data = json.loads(kc("get", kind, "-A", "-o", "json"))
        for it in data["items"]:
            md = it["metadata"]
            saved = (md.get("annotations") or {}).get(ANN_REPLICAS)
            out.append({"ns": md["namespace"], "name": md["name"], "kind": kind,
                        "replicas": it["spec"].get("replicas", 1),
                        "saved": int(saved) if saved is not None else None})
    return sorted(out, key=lambda w: (w["ns"], w["name"]))


def pod_memory_mb() -> dict[str, float]:
    mem: dict[str, float] = {}
    for line in kc("top", "pods", "-A", "--no-headers", check=False).splitlines():
        p = line.split()
        if len(p) >= 4 and p[3].endswith("Mi"):
            mem[f"{p[0]}/{p[1]}"] = float(p[3][:-2])
    return mem


def workload_mb(w: dict, mem: dict[str, float]) -> float:
    base = f'{w["ns"]}/{w["name"]}'
    return sum(v for k, v in mem.items() if k == f"{base}-0" or k.startswith(f"{base}-"))


def argo_apps() -> list[dict]:
    data = json.loads(kc("get", "applications.argoproj.io", "-n", ARGO_NS, "-o", "json", check=False) or "{}")
    return [{"name": a["metadata"]["name"], "dest": a["spec"]["destination"].get("namespace"),
             "auto": a["spec"].get("syncPolicy", {}).get("automated"),
             "saved": (a["metadata"].get("annotations") or {}).get(ANN_SYNC)}
            for a in data.get("items", [])]


# ---------------------------------------------------------------- commands

def resolve(args) -> tuple[dict, list[str], str | None]:
    cfg = load_cfg()
    names = [n for n in args.profiles.split(",") if n]
    for n in names:
        if n not in cfg["profile"]:
            sys.exit(f'unknown profile "{n}". Available: {", ".join(cfg["profile"])}')
    if any(needs_tenant(cfg, n) for n in names) and not args.tenant:
        sys.exit("this profile needs --tenant <name> (e.g. swfabrik-europe)")
    if args.tenant:
        ns = f"drr-tnt-{args.tenant}-dev"
        if not kc("get", "namespace", ns, "-o", "name", check=False).strip():
            sys.exit(f"namespace {ns} not found for tenant {args.tenant}")
    return cfg, names, args.tenant


def cmd_list(_args) -> None:
    for name, prof in load_cfg()["profile"].items():
        extra = "  [needs --tenant]" if needs_tenant(load_cfg(), name) else ""
        print(f"{name:16} {prof.get('description', '')}{extra}")


def cmd_status(_args) -> None:
    ws = [w for w in list_workloads() if w["ns"].startswith(MANAGED_PREFIX)]
    mem = pod_memory_mb()
    running = [w for w in ws if w["replicas"] > 0]
    paused = [w for w in ws if w["replicas"] == 0 and w["saved"] is not None]
    other0 = [w for w in ws if w["replicas"] == 0 and w["saved"] is None]
    total = sum(workload_mb(w, mem) for w in running)
    print(f"Running: {len(running)} workloads, ~{total / 1024:.1f} GB of pods")
    print(f"Scaled down by a profile: {len(paused)} (restorable with `apply full`)")
    print(f"At 0 replicas for other reasons (untouched): {len(other0)}")
    for ns in sorted({w["ns"] for w in ws}):
        r = [w for w in running if w["ns"] == ns]
        p = [w for w in paused if w["ns"] == ns]
        print(f"  {ns:34} running {len(r):2} (~{sum(workload_mb(w, mem) for w in r):5.0f} MB)  paused {len(p):2}")
    for w in paused:
        print(f"    paused: {w['ns']}/{w['name']} (was {w['saved']})")


def show_plan(plan: dict, mem: dict[str, float]) -> None:
    freed = sum(workload_mb(w, mem) for w in plan["down"])
    print(f"Scale DOWN ({len(plan['down'])}), frees ~{freed / 1024:.1f} GB:")
    for w in plan["down"]:
        print(f"  - {w['ns']}/{w['name']}  {w['replicas']} -> 0  (~{workload_mb(w, mem):.0f} MB)")
    print(f"Scale UP ({len(plan['up'])}):")
    for w in plan["up"]:
        print(f"  + {w['ns']}/{w['name']}  0 -> {w['target']}")
    print(f"Unchanged: {plan['keep']}")


def cmd_plan(args) -> dict:
    cfg, names, tenant = resolve(args)
    ws = list_workloads()
    plan = compute_plan(cfg, names, tenant, ws)
    print(f"Profile(s): {', '.join(names)}" + (f"   tenant: {tenant}" if tenant else ""))
    show_plan(plan, pod_memory_mb())
    paused_ns = still_scaled(ws, plan)
    apps = [a for a in argo_apps() if a["dest"] in paused_ns and a["auto"]]
    if apps:
        print(f"ArgoCD: automated sync would be paused on {len(apps)} application(s) in "
              f"{', '.join(sorted(paused_ns & {a['dest'] for a in apps}))}")
    return {"plan": plan, "ws": ws}


def set_argo(app: dict, pause: bool) -> None:
    if pause and app["auto"]:
        kc("annotate", "applications.argoproj.io", app["name"], "-n", ARGO_NS,
           f"{ANN_SYNC}={json.dumps(app['auto'])}", "--overwrite")
        kc("patch", "applications.argoproj.io", app["name"], "-n", ARGO_NS, "--type", "merge",
           "-p", '{"spec":{"syncPolicy":{"automated":null}}}')
        print(f"  argocd: paused automated sync of {app['name']}")
    elif not pause and app["saved"]:
        kc("patch", "applications.argoproj.io", app["name"], "-n", ARGO_NS, "--type", "merge",
           "-p", json.dumps({"spec": {"syncPolicy": {"automated": json.loads(app["saved"])}}}))
        kc("annotate", "applications.argoproj.io", app["name"], "-n", ARGO_NS, f"{ANN_SYNC}-")
        print(f"  argocd: restored automated sync of {app['name']}")


def cmd_apply(args) -> None:
    res = cmd_plan(args)
    plan, ws = res["plan"], res["ws"]
    if not plan["down"] and not plan["up"]:
        print("Nothing to do.")
        return
    paused_ns = still_scaled(ws, plan)
    apps = argo_apps()
    print("\nApplying...")
    for app in apps:                       # pause ArgoCD first so it cannot undo the scale-down
        if app["dest"] in paused_ns:
            set_argo(app, pause=True)
    for w in plan["down"]:
        kc("annotate", w["kind"], w["name"], "-n", w["ns"], f"{ANN_REPLICAS}={w['replicas']}", "--overwrite")
        kc("scale", w["kind"], w["name"], "-n", w["ns"], "--replicas=0")
        print(f"  down: {w['ns']}/{w['name']}")
    ups = sorted(plan["up"], key=lambda w: w["kind"] != "statefulset")   # databases first
    for w in ups:
        kc("scale", w["kind"], w["name"], "-n", w["ns"], f"--replicas={w['target']}")
        kc("annotate", w["kind"], w["name"], "-n", w["ns"], f"{ANN_REPLICAS}-")
        print(f"  up:   {w['ns']}/{w['name']} -> {w['target']}")
        if w["kind"] == "statefulset":
            kc("rollout", "status", f"statefulset/{w['name']}", "-n", w["ns"], "--timeout=180s", check=False)
    for app in apps:                       # resume ArgoCD where nothing is scaled down anymore
        if app["dest"] not in paused_ns and app["saved"]:
            set_argo(app, pause=False)
    print("Done. `make profile-status` shows the result; pods take a few minutes to become Ready.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    for name, fn in (("plan", cmd_plan), ("apply", cmd_apply)):
        p = sub.add_parser(name)
        p.add_argument("profiles", help="comma-separated profile names")
        p.add_argument("--tenant", help="tenant for tenant-* profiles, e.g. swfabrik-europe")
        p.set_defaults(fn=fn)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
