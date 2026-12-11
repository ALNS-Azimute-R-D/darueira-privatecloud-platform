import http.client
import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from cell_simulator.model import CellDevice, ValidationError  # noqa: E402
from cell_simulator.server import make_server  # noqa: E402


class FakeSleep:
    def __init__(self):
        self.calls = []

    def __call__(self, seconds):
        self.calls.append(seconds)


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.sleep = FakeSleep()
        self.device = CellDevice(sleep=self.sleep)

    def test_happy_path(self):
        out = self.device.submit("c1", "PICK", {"durationMs": 200})
        self.assertEqual(out.http_status, 200)
        self.assertEqual(out.body["status"], "DONE")
        self.assertEqual(out.body["result"], {"sequence": 1, "durationMs": 200})
        self.assertEqual(self.device.state()["state"], "IDLE")
        self.assertEqual(self.sleep.calls, [0.2])

    def test_replay_does_not_execute_twice(self):
        self.device.submit("c1", "PICK")
        again = self.device.submit("c1", "PICK")
        self.assertEqual(again.http_status, 200)
        self.assertTrue(again.body["replayed"])
        self.assertEqual(self.device.state()["executedCommands"], 1)
        self.assertIn("cell_simulator_duplicate_commands_total 1", self.device.metrics_text())

    def test_id_reuse_with_other_content_is_rejected(self):
        self.device.submit("c1", "PICK")
        self.assertEqual(self.device.submit("c1", "PLACE").http_status, 422)
        self.assertEqual(self.device.submit("c1", "PICK", {"durationMs": 1}).http_status, 422)

    def test_error_fault_is_consumed_and_does_not_execute(self):
        self.device.set_faults([{"kind": "error", "count": 2, "status": 503}])
        self.assertEqual(self.device.submit("c1", "HOME").http_status, 503)
        self.assertIsNone(self.device.get_command("c1"))
        self.assertEqual(self.device.submit("c1", "HOME").http_status, 503)
        self.assertEqual(self.device.submit("c1", "HOME").http_status, 200)
        self.assertEqual(self.device.get_faults(), [])

    def test_drop_response_executes_then_replay_is_safe(self):
        self.device.set_faults([{"kind": "drop_response"}])
        first = self.device.submit("c1", "PICK")
        self.assertTrue(first.drop)
        self.assertEqual(self.device.get_command("c1")["status"], "DONE")
        retry = self.device.submit("c1", "PICK")
        self.assertFalse(retry.drop)
        self.assertEqual(retry.body["result"]["sequence"], 1)
        self.assertEqual(self.device.state()["executedCommands"], 1)

    def test_hang_never_replies_and_does_not_execute(self):
        self.device.set_faults([{"kind": "hang", "ms": 90000}])
        out = self.device.submit("c1", "PICK")
        self.assertTrue(out.drop)
        self.assertEqual(self.sleep.calls, [90.0])
        self.assertIsNone(self.device.get_command("c1"))
        self.assertEqual(self.device.submit("c1", "PICK").body["status"], "DONE")

    def test_device_fault_then_reset(self):
        self.device.set_faults([{"kind": "device_fault", "afterCommands": 2}])
        self.assertEqual(self.device.submit("c1", "PICK").body["status"], "DONE")
        failed = self.device.submit("c2", "PLACE")
        self.assertEqual((failed.body["status"], failed.body["error"]), ("FAILED", "DEVICE_FAULT"))
        self.assertEqual(self.device.state()["state"], "FAULT")
        rejected = self.device.submit("c3", "HOME")
        self.assertEqual((rejected.http_status, rejected.body["error"]), (409, "DEVICE_FAULT"))
        self.assertIsNone(self.device.get_command("c3"))
        self.assertEqual(self.device.reset().http_status, 200)
        self.assertEqual(self.device.submit("c3", "HOME").body["status"], "DONE")

    def test_command_type_filter(self):
        self.device.set_faults([{"kind": "error", "commandType": "PLACE"}])
        self.assertEqual(self.device.submit("c1", "PICK").http_status, 200)
        self.assertEqual(self.device.submit("c2", "PLACE").http_status, 503)

    def test_unlimited_fault_with_null_count(self):
        self.device.set_faults([{"kind": "error", "count": None}])
        for i in range(5):
            self.assertEqual(self.device.submit(f"c{i}", "HOME").http_status, 503)
        self.assertEqual(len(self.device.get_faults()), 1)

    def test_validation(self):
        for bad in ([{"kind": "nope"}], [{"kind": "delay", "ms": -1}], [{"kind": "error", "status": 200}],
                    [{"kind": "error", "commandType": "FLY"}], {"kind": "error"}, ["x"], [{"kind": "error", "count": 0}]):
            with self.assertRaises(ValidationError, msg=str(bad)):
                self.device.set_faults(bad)
        for args in (("", "PICK"), (None, "PICK"), ("c", "FLY"), ("c", "PICK", []), ("c", "PICK", {"durationMs": 10**9})):
            with self.assertRaises(ValidationError, msg=str(args)):
                self.device.submit(*args)

    def test_metrics_text(self):
        self.device.set_faults([{"kind": "error"}])
        self.device.submit("c1", "PICK")
        self.device.submit("c1", "PICK")
        text = self.device.metrics_text()
        self.assertIn('cell_simulator_commands_total{type="PICK",status="DONE"} 1', text)
        self.assertIn('cell_simulator_faults_triggered_total{kind="error"} 1', text)
        self.assertIn('cell_simulator_device_state{state="IDLE"} 1', text)


class ServerTests(unittest.TestCase):
    token = None

    def setUp(self):
        self.device = CellDevice()
        self.server = make_server(self.device, "127.0.0.1", 0, self.token)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self._stop)

    def _stop(self):
        self.server.shutdown()
        self.server.server_close()

    def call(self, method, path, body=None, headers=None, timeout=5):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method,
                                     headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, json.loads(resp.read() or b"null")
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read() or b"null")

    def test_happy_path_and_state(self):
        status, body = self.call("POST", "/commands", {"commandId": "c1", "type": "PICK", "params": {"durationMs": 0}})
        self.assertEqual((status, body["status"]), (200, "DONE"))
        self.assertEqual(self.call("GET", "/state")[1]["state"], "IDLE")
        self.assertEqual(self.call("GET", "/healthz")[1], {"status": "ok"})
        self.assertEqual(self.call("GET", "/commands/c1")[1]["status"], "DONE")
        self.assertEqual(self.call("GET", "/commands/missing")[0], 404)

    def test_drop_response_then_recovery_by_query_and_replay(self):
        self.call("PUT", "/faults", [{"kind": "drop_response"}])
        with self.assertRaises((urllib.error.URLError, http.client.RemoteDisconnected, ConnectionError)):
            self.call("POST", "/commands", {"commandId": "c1", "type": "PICK", "params": {"durationMs": 0}})
        self.assertEqual(self.call("GET", "/commands/c1")[1]["status"], "DONE")
        status, body = self.call("POST", "/commands", {"commandId": "c1", "type": "PICK", "params": {"durationMs": 0}})
        self.assertEqual((status, body["replayed"]), (200, True))
        self.assertEqual(self.call("GET", "/state")[1]["executedCommands"], 1)

    def test_client_timeout_against_delay_is_recoverable(self):
        self.call("PUT", "/faults", [{"kind": "delay", "ms": 800}])
        with self.assertRaises((TimeoutError, urllib.error.URLError)):
            self.call("POST", "/commands", {"commandId": "c1", "type": "HOME", "params": {"durationMs": 0}}, timeout=0.2)
        status, body = self.call("POST", "/commands", {"commandId": "c1", "type": "HOME", "params": {"durationMs": 0}})
        self.assertIn(status, (200, 202))  # the delayed first request may still be in flight
        self.assertEqual(body["commandId"], "c1")

    def test_rejected_while_busy(self):
        results = {}

        def slow():
            results["slow"] = self.call("POST", "/commands", {"commandId": "a", "type": "PICK", "params": {"durationMs": 600}})

        thread = threading.Thread(target=slow)
        thread.start()
        for _ in range(100):  # wait until the device is BUSY
            if self.call("GET", "/state")[1]["state"] == "BUSY":
                break
            threading.Event().wait(0.01)
        status, body = self.call("POST", "/commands", {"commandId": "b", "type": "PLACE", "params": {"durationMs": 0}})
        thread.join()
        self.assertEqual((status, body["error"]), (409, "DEVICE_BUSY"))
        self.assertEqual(results["slow"][0], 200)

    def test_invalid_requests(self):
        self.assertEqual(self.call("POST", "/commands", {"type": "PICK"})[0], 400)
        self.assertEqual(self.call("POST", "/commands", [1])[0], 400)
        self.assertEqual(self.call("PUT", "/faults", {"kind": "error"})[0], 400)
        self.assertEqual(self.call("GET", "/nope")[0], 404)

    def test_faults_crud_and_reset(self):
        self.assertEqual(len(self.call("PUT", "/faults", [{"kind": "error"}])[1]), 1)
        self.assertEqual(len(self.call("POST", "/faults", [{"kind": "delay", "ms": 1}])[1]), 2)
        self.assertEqual(len(self.call("GET", "/faults")[1]), 2)
        self.assertEqual(self.call("DELETE", "/faults")[1], [])
        self.assertEqual(self.call("POST", "/reset")[0], 200)


class ServerWithTokenTests(ServerTests):
    token = "s3cr3t-for-tests"

    def test_admin_endpoints_require_the_token(self):
        self.assertEqual(self.call("GET", "/faults")[0], 401)
        self.assertEqual(self.call("PUT", "/faults", [])[0], 401)
        self.assertEqual(self.call("DELETE", "/faults")[0], 401)
        self.assertEqual(self.call("POST", "/reset")[0], 401)
        self.assertEqual(self.call("GET", "/faults", headers={"Authorization": "Bearer wrong"})[0], 401)
        self.assertEqual(self.call("GET", "/faults", headers={"Authorization": f"Bearer {self.token}"})[0], 200)
        # the command API stays open
        self.assertEqual(self.call("POST", "/commands", {"commandId": "c1", "type": "HOME", "params": {"durationMs": 0}})[0], 200)

    # the inherited tests call the admin endpoints without a token, so they only make sense in the open variant
    test_faults_crud_and_reset = None
    test_drop_response_then_recovery_by_query_and_replay = None
    test_client_timeout_against_delay_is_recoverable = None
    test_invalid_requests = None


if __name__ == "__main__":
    unittest.main()
