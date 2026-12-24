import json
import os
import socket
import threading
import unittest
from email import policy
from email.parser import BytesParser
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import probes

ENV = {
    "ITSM_TOKEN": "1" * 64,
    "ITSM_TICKET_ID": "9001",
    "PLATFORM_TOKEN": "2" * 64,
    "ITSP_TOKEN": "3" * 64,
    "ITSP_OUTSIDE_TOKEN": "4" * 64,
    "ITSP_HANDLER_TOKEN": "5" * 64,
    "ITSP_WORKFLOW_KEY": "itsm_request",
}
GW = "/openapi/v1/itsp/tickets"
LIST = "/api/proxy/itsm/api/tickets"
OLD = "/openapi/v1/itsm/openapi/v1/ticket/detail/"
HEALTH = "/api/v1/itsm/api/health/"
SN = "REQ202612230001"
PRESIGN = "/api/proxy/itsm/api/attachments/presign"
ATTACH = LIST + "/100/attachments"


def success(data):
    return 200, {"result": True, "data": data}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        url = urlsplit(self.path)
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.headers.get_content_type() == "multipart/form-data":
            header = ("Content-Type: " + self.headers["Content-Type"] + "\r\n\r\n").encode()
            message = BytesParser(policy=policy.default).parsebytes(header + raw)
            body = {part.get_param("name", header="Content-Disposition"): part for part in message.iter_parts()}
        else:
            body = json.loads(raw or b"{}")
        token = self.headers.get("Api-Authorization")
        auth = self.headers.get("Authorization", "")
        if url.path.startswith("/openapi/"):
            token = auth[7:] if not token and auth.startswith("Bearer ") else "invalid"
        elif auth:
            token = "invalid"
        actor = next((k for k, t in ENV.items() if k.endswith("_TOKEN") and t == token), None if not token else "invalid")
        state = self.server
        state.calls.append((self.command, self.path, actor))
        if url.path in state.override:
            status, data = state.override[url.path]
        else:
            status, data = state.reply(url.path, parse_qs(url.query), actor, body)
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        if status == 302:
            self.send_header("Location", state.location)
        self.send_header("Content-Type", "text/html" if isinstance(data, bytes) else "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_POST = do_GET


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.calls, self.override, self.writes = [], {}, []
        self.location = "https://other.invalid/login?secret=private"
        self.row, self.step, self.enabled = None, 0, True
        self.outside_response = (403, {"result": False, "code": "TEAM_OUT_OF_SCOPE"})
        self.duplicate = (400, {"result": False, "code": "BUSINESS_REJECTED", "message": "工单操作无效"})
        self.url = "https://acceptance.invalid"
        state = self

        def serve(peer):
            with peer:
                Handler(peer, ("127.0.0.1", 0), state)

        # 只替换 TLS 传输，保留 HTTP 编解码。socketpair 不监听端口，离线沙箱内也能执行。
        class LocalConnection(HTTPConnection):
            def connect(self):
                self.sock, peer = socket.socketpair()
                self.sock.settimeout(2)
                threading.Thread(target=serve, args=(peer,), daemon=True).start()

        for p in (patch.dict(os.environ, ENV, clear=True), patch.object(probes, "HTTPSConnection", LocalConnection)):
            p.start()
            self.addCleanup(p.stop)

    def reply(self, path, query, actor, body):
        if path == "/itsm/" and query == {"third_login_code": ["bklite"]} and not actor:
            return 200, b"<html>ITSM</html>"
        if path == OLD and query == {"id": ["9001"]} and actor == "ITSM_TOKEN":
            return 200, {"code": "20000", "data": {"id": 9001, "sn": "OLD123", "title": "private", "status": "closed"}}
        if path == "/api/v1/core/api/get_user_menus/":
            if query == {"name": ["system-manager"]} and actor == "PLATFORM_TOKEN":
                return success([{"name": "system-manager"}])
            if query == {"name": ["itsp"]} and actor == ("ITSP_TOKEN" if self.enabled else "PLATFORM_TOKEN"):
                return success([{"name": "ticket"}] if self.enabled else [])
        if path == "/itsp/portal" and not actor:
            return 200, b"<html>/_next/itsp</html>" if self.enabled else b"NEXT_HTTP_ERROR_FALLBACK;404"
        if path == HEALTH:
            return success({"reachable": True, "status_code": 200}) if self.enabled else (404, b"absent")
        if not self.enabled and path == GW and actor == "PLATFORM_TOKEN":
            return 404, {"result": False, "code": "NOT_FOUND"}
        if actor not in ("ITSP_TOKEN", "ITSP_HANDLER_TOKEN", "ITSP_OUTSIDE_TOKEN"):
            return 401, {"result": False}
        outside = actor == "ITSP_OUTSIDE_TOKEN"
        if path == "/openapi/v1/_me":
            return success(
                {"user": actor, "domain": "test", "groups": [{"id": 2 if outside else 1}], "credential_type": "api_token", "roles": ["itsp--user"]}
            )
        if path == PRESIGN and actor == "ITSP_TOKEN" and self.step == 1:
            if set(body) != {"context", "file"} or json.loads(body["context"].get_payload()) != {"ticket_id": 100}:
                return 400, {"result": False}
            if body["file"].get_content_type() != "text/plain" or not body["file"].get_filename().endswith(".txt"):
                return 400, {"result": False}
            self.content = body["file"].get_payload(decode=True)
            return success({"receipt": "private-receipt", "object_name": "private-object"})
        if path == ATTACH and actor == "ITSP_TOKEN" and body == {"receipt": "private-receipt"}:
            return success({"id": 88, "size": len(self.content)})
        if path == ATTACH + "/88" and actor == "ITSP_TOKEN" and query == {"download": ["1"]}:
            return 200, self.content
        if body:
            self.writes.append((actor, body))
            if path == GW and actor == "ITSP_TOKEN" and body["workflow_key"] == "itsm_request":
                self.row = {"id": 100, "sn": SN, "title": body["title"]}
                return success({"id": 100, "sn": SN})
            if path == GW + "/operate" and body["ticket_id"] == 100:
                if outside:
                    return self.outside_response
                if self.step == 2 and body["task_id"] == 2 and body["action"] == "approve":
                    return self.duplicate
                if (
                    body["task_id"] == self.step + 1
                    and body["action"] == ("approve" if self.step == 1 else "submit")
                    and actor == ("ITSP_TOKEN" if self.step == 0 else "ITSP_HANDLER_TOKEN")
                ):
                    self.step += 1
                    return success({"id": 100, "status": "finished" if self.step == 3 else "running"})
            return 403, {"result": False}
        if path in (GW, LIST):
            rows = [{"id": 202, "sn": "OTHER", "title": "unrelated"}] if outside else ([self.row] if self.row else [])
            if query.get("tab") == ["mine"] and (actor != "ITSP_HANDLER_TOKEN" or self.step not in (1, 2)):
                rows = []
            term = query.get("q", [""])[0]
            rows = [row for row in rows if term in row["title"] or term in row["sn"]]
            return success({"items": rows, "count": len(rows)})
        if path == LIST + "/100" and not outside and self.row:
            task = (
                []
                if self.step == 3
                else [
                    {
                        "id": self.step + 1,
                        "node_id": ["submit", "approve", "handle"][self.step],
                        "status": "pending",
                        "can_operate": True,
                        "allowed_actions": ["approve" if self.step == 1 else "submit"],
                    }
                ]
            )
            return success({**self.row, "tasks": task, "engine_pending": False, "status": "running" if task else "finished"})
        return 404, {"result": False, "data": {}}

    def test_upgrade_off_on_off_preserves_legacy_and_accepts_empty_lists(self):
        hashes = set()
        for mode in ("legacy", "off", "on", "off"):
            self.enabled = mode == "on"
            data = probes.probe(self.url, mode)
            hashes.add(data["legacy_sha256"])
            self.assertNotIn("private", str(data))
            if self.enabled:
                self.assertIs(data["scope_checked"], False)
                self.assertIn("ticket_ms", data)
        self.assertEqual(len(hashes), 1)
        self.assertFalse(self.writes)

    def test_legacy_fails_closed_for_mismatched_or_malformed_responses(self):
        for status, data in (
            (200, {"code": "40000"}),
            (200, {"code": 20000, "data": {"id": 9002}}),
            (200, b"<html>private</html>"),
            (302, b"private"),
            (403, {"message": ENV["ITSM_TOKEN"]}),
        ):
            self.override[OLD] = status, data
            with self.assertRaises(probes.ProbeError) as raised:
                probes.probe(self.url, "on")
            self.assertNotIn("private", str(raised.exception))
            self.assertNotIn(ENV["ITSM_TOKEN"], str(raised.exception))
            self.assertTrue(self.calls[-1][1].startswith(OLD))

    def test_legacy_sso_must_target_the_same_site_and_is_not_followed(self):
        self.override["/itsm/"] = (302, b"")
        with self.assertRaises(probes.ProbeError):
            probes.probe(self.url, "on")
        self.assertEqual(len(self.calls), 1)
        self.location = self.url + "/auth/signin?redirect=/itsm/"
        probes.probe(self.url, "on")
        self.assertFalse(any("/auth/signin" in path for _, path, _ in self.calls))

    def test_no_cleartext_or_ambiguous_origins(self):
        for url in ("http://127.0.0.1", "https://a@b", "https://a/c", "https://a?b", "https://a\\@b"):
            with self.assertRaises(probes.ProbeError):
                probes.probe(url, "on")
        self.assertFalse(self.calls)

    def test_readiness_checks_engine_without_credentials(self):
        os.environ.clear()
        self.assertIn("health_ms", probes.readiness(self.url))
        self.assertEqual(self.calls, [("GET", HEALTH, None)])
        self.override[HEALTH] = success({"reachable": True, "status_code": 401})
        with self.assertRaises(probes.ProbeError):
            probes.readiness(self.url)

    def test_health_requires_confirmed_outage(self):
        for reply in (
            (404, b"absent"),
            success({"reachable": False, "detail": "missing_password"}),
            success({"reachable": True, "status_code": 200}),
        ):
            self.override[HEALTH] = reply
            with self.assertRaises(probes.ProbeError):
                probes.outage(self.url)
        self.override[HEALTH] = success({"reachable": False, "status_code": None, "detail": "ConnectionError"})
        self.assertIn("legacy_sha256", probes.outage(self.url))
        with self.assertRaises(probes.ProbeError):
            probes.probe(self.url, "on")

    def test_disabled_does_not_accept_unauthorized_or_false_404(self):
        self.enabled = False
        for reply in ((403, {"result": False}), (404, b"not found"), success({"count": 0, "items": []})):
            self.override[GW] = reply
            with self.assertRaises(probes.ProbeError):
                probes.probe(self.url, "off")

    def test_pending_readback_and_completion(self):
        created = probes.create_pending(self.url, "round-1")
        self.assertFalse(any("attachments" in path for _, path, _ in self.calls))
        self.assertEqual(created["sn"], SN)
        self.assertGreater(created["submit_ms"], 0)
        os.environ["ITSP_TICKET_SN"] = SN
        self.assertTrue(probes.probe(self.url, "on")["scope_checked"])
        for call in (lambda: probes.create_pending(self.url, "round-1"), lambda: probes.finish_pending(self.url, SN, "round-2")):
            with self.assertRaises(probes.ProbeError):
                call()
        self.assertEqual(len(self.writes), 2)
        self.assertTrue(probes.finish_pending(self.url, SN, "round-1")["duplicate_rejected"])
        self.assertEqual(self.step, 3)
        self.assertEqual(self.writes[2], self.writes[3])
        with self.assertRaises(probes.ProbeError):
            probes.finish_pending(self.url, SN, "round-1")
        self.assertEqual(len(self.writes), 5)

    def test_outside_operation_must_hit_team_boundary(self):
        self.outside_response = 403, {"result": False, "code": "PERMISSION_DENIED"}
        with self.assertRaisesRegex(probes.ProbeError, "组织边界"):
            probes.create_pending(self.url, "wrong-denial", attachment=True)
        self.assertEqual(self.step, 1)

    def test_opt_in_attachment_round_trip_and_isolation(self):
        created = probes.create_pending(self.url, "round-5", attachment=True)
        self.assertIn(b"round-5", self.content)
        self.assertEqual(set(created), {"sn", "submit_ms", "request_ms"})
        self.assertEqual(
            self.calls[-4:],
            [
                ("POST", PRESIGN, "ITSP_TOKEN"),
                ("POST", ATTACH, "ITSP_TOKEN"),
                ("GET", ATTACH + "/88?download=1", "ITSP_TOKEN"),
                ("GET", ATTACH + "/88?download=1", "ITSP_OUTSIDE_TOKEN"),
            ],
        )

    def test_failed_registration_is_not_retried_or_logged(self):
        self.override[ATTACH] = 502, {"message": "private-receipt"}
        with self.assertRaises(probes.ProbeError) as raised:
            probes.create_pending(self.url, "round-6", attachment=True)
        self.assertNotIn("private", str(raised.exception))
        self.assertEqual(sum(path == ATTACH for _, path, _ in self.calls), 1)
        self.assertEqual(self.step, 1)

    def test_corrupt_attachment_is_not_accepted(self):
        self.override[ATTACH + "/88"] = 200, b"wrong file"
        with self.assertRaisesRegex(probes.ProbeError, "附件内容"):
            probes.create_pending(self.url, "round-7", attachment=True)

    def test_leaked_attachment_is_not_accepted(self):
        self.override[ATTACH + "/88"] = 200, b"ITSP acceptance round-8"
        with self.assertRaisesRegex(probes.ProbeError, "外组织附件"):
            probes.create_pending(self.url, "round-8", attachment=True)

    def test_module_admin_is_not_a_pilot(self):
        original = self.reply

        def elevated(path, query, actor, body):
            status, response = original(path, query, actor, body)
            if path == "/openapi/v1/_me" and actor == "ITSP_HANDLER_TOKEN":
                response["data"]["roles"] = ["itsp--module_admin"]
            return status, response

        with patch.object(self, "reply", elevated), self.assertRaisesRegex(probes.ProbeError, "普通试点"):
            probes.create_pending(self.url, "elevated")
        self.assertFalse(self.writes)

    def test_gateway_leak_after_first_page(self):
        probes.create_pending(self.url, "round-3")
        os.environ["ITSP_TICKET_SN"] = SN
        original = self.reply

        def later_page(path, query, actor, body):
            if actor == "ITSP_OUTSIDE_TOKEN" and path == GW and query["page_size"] == ["500"]:
                rows = [{"id": i, "sn": str(i), "title": "other"} for i in range(1, 31)] + [self.row]
                return success({"items": rows, "count": len(rows)})
            return original(path, query, actor, body)

        with patch.object(self, "reply", later_page), self.assertRaisesRegex(probes.ProbeError, "外组织"):
            probes.probe(self.url, "on")

    def test_entry_and_gateway_are_observed_separately(self):
        expected = probes.legacy(self.url)["legacy_sha256"]
        self.override[OLD] = (503, b"not available")
        self.assertEqual(probes.continuity(self.url, expected), {"entry": True, "gateway": False, "ok": False})

    def test_same_identity_blocks_writes(self):
        os.environ["ITSP_OUTSIDE_TOKEN"] = ENV["ITSP_TOKEN"]
        with self.assertRaises(probes.ProbeError):
            probes.create_pending(self.url, "round-3")
        self.assertFalse(self.writes)

    def test_ambiguous_submission_is_not_retried(self):
        self.override[GW + "/operate"] = (502, b"private")
        with self.assertRaises(probes.ProbeError):
            probes.create_pending(self.url, "round-3")
        self.assertEqual(sum(path == GW + "/operate" for _, path, _ in self.calls), 1)

    def test_ambiguous_duplicate_refusal_does_not_finish(self):
        probes.create_pending(self.url, "round-3")
        self.duplicate = (400, {"result": False, "code": "BUSINESS_REJECTED", "message": "办理结果待核对，请先检查工单"})
        with self.assertRaises(probes.ProbeError):
            probes.finish_pending(self.url, SN, "round-3")
        self.assertEqual(self.step, 2)

    def test_outside_access_or_expired_credential_is_not_proof_of_isolation(self):
        probes.create_pending(self.url, "round-3")
        os.environ["ITSP_TICKET_SN"] = SN
        for reply in (success(self.row), (401, {"result": False}), (404, b"missing")):
            original = self.reply

            def alternate(path, query, actor, body):
                if actor == "ITSP_OUTSIDE_TOKEN" and path == LIST + "/100":
                    return reply
                return original(path, query, actor, body)

            with patch.object(self, "reply", alternate), self.assertRaisesRegex(probes.ProbeError, "外组织"):
                probes.probe(self.url, "on")


if __name__ == "__main__":
    unittest.main()
