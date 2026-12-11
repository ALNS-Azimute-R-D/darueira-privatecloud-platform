"""Unit tests for the pure logic of scripts/usage_profile.py (no cluster needed)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import usage_profile as P  # noqa: E402

CFG = P.load_cfg()


def wl(ns, name, replicas=1, saved=None, kind="deployment"):
    return {"ns": ns, "name": name, "kind": kind, "replicas": replicas, "saved": saved}


class ProfileLogic(unittest.TestCase):
    def test_protected_workloads_are_always_wanted(self):
        for key in ("drr-corpshared-secr-internal/openbao-master", "drr-corpshared-plat/central-postgres"):
            self.assertTrue(P.wanted(CFG, ["obs"], key, None))

    def test_obs_profile_only_runs_observability_plus_protected(self):
        self.assertTrue(P.wanted(CFG, ["obs"], "drr-corpshared-obs/grafana", None))
        self.assertFalse(P.wanted(CFG, ["obs"], "drr-corpshared-plat/nexus-oss", None))

    def test_extends_brings_core(self):
        self.assertTrue(P.wanted(CFG, ["iam-lab"], "drr-corpshared-plat/apisix-gateway", None))
        self.assertTrue(P.wanted(CFG, ["iam-lab"], "drr-corpshared-plat/openfga", None))
        self.assertFalse(P.wanted(CFG, ["iam-lab"], "drr-corpshared-obs/grafana", None))

    def test_profiles_combine_by_union(self):
        both = ["iam-lab", "obs"]
        self.assertTrue(P.wanted(CFG, both, "drr-corpshared-obs/grafana", None))
        self.assertTrue(P.wanted(CFG, both, "drr-corpshared-plat/openfga", None))

    def test_tenant_backend_excludes_frontends_and_other_tenants(self):
        t = "swfabrik-europe"
        self.assertTrue(P.wanted(CFG, ["tenant-backend"], "drr-tnt-swfabrik-europe-dev/food-market-01-service", t))
        self.assertFalse(P.wanted(CFG, ["tenant-backend"], "drr-tnt-swfabrik-europe-dev/app-food-market-01-react", t))
        self.assertFalse(P.wanted(CFG, ["tenant-backend"], "drr-tnt-swfabrik-latam-dev/tenant-keycloak", t))

    def test_tenant_full_includes_frontends(self):
        self.assertTrue(P.wanted(CFG, ["tenant-full"], "drr-tnt-swfabrik-europe-dev/app-food-market-01-react",
                                 "swfabrik-europe"))

    def test_needs_tenant(self):
        self.assertTrue(P.needs_tenant(CFG, "tenant-backend"))
        self.assertTrue(P.needs_tenant(CFG, "tenant-full"))
        self.assertFalse(P.needs_tenant(CFG, "iam-lab"))

    def test_full_wants_everything_managed(self):
        self.assertTrue(P.wanted(CFG, ["full"], "drr-corpshared-plat/nexus-oss", None))

    def test_plan_scales_down_unwanted_and_restores_saved(self):
        ws = [wl("drr-corpshared-plat/x".split("/")[0], "nexus-oss", 1),
              wl("drr-corpshared-obs", "grafana", 0, saved=1),
              wl("drr-corpshared-plat", "openfga", 1),
              wl("drr-corpshared-plat", "jsreport", 0),            # scaled to 0 on purpose: untouched
              wl("kube-system", "coredns", 1)]                     # not managed: untouched
        plan = P.compute_plan(CFG, ["obs", "iam-lab"], None, ws)
        self.assertEqual([w["name"] for w in plan["down"]], ["nexus-oss"])
        self.assertEqual([(w["name"], w["target"]) for w in plan["up"]], [("grafana", 1)])

    def test_full_restores_everything_that_was_paused(self):
        ws = [wl("drr-corpshared-plat", "nexus-oss", 0, saved=1), wl("drr-corpshared-obs", "grafana", 0, saved=2)]
        plan = P.compute_plan(CFG, ["full"], None, ws)
        self.assertEqual(sorted((w["name"], w["target"]) for w in plan["up"]), [("grafana", 2), ("nexus-oss", 1)])
        self.assertEqual(plan["down"], [])
        self.assertEqual(P.still_scaled(ws, plan), set())

    def test_still_scaled_tracks_namespaces_for_argocd(self):
        ws = [wl("drr-tnt-a-dev", "svc", 1), wl("drr-tnt-b-dev", "svc", 0, saved=1)]
        plan = P.compute_plan(CFG, ["core"], None, ws)
        self.assertEqual(P.still_scaled(ws, plan), {"drr-tnt-a-dev", "drr-tnt-b-dev"})


if __name__ == "__main__":
    unittest.main()
