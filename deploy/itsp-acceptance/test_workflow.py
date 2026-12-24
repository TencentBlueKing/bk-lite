"""使用临时文件走完整 CLI 状态机。所有外部系统均有替身，不启动或停止宿主服务。"""

import argparse
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import accept
import host
import probes
import runtime
import scheduler
import workflow
from host import check_host
from runtime import Blocked

LIVE = {"platform/server": {"id": "s"}, "platform/web": {"id": "w"}, "platform/flowable": {"id": "e"}}
LEDGER = {"legacy": 3, "legacy_role": 9, "ticket": 1, "task": "审批", "state": "pending", "receipts": 1}
HTTP = {"legacy_sha256": "same", "legacy_ms": 40, "ticket_ms": 50}


class Journey(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name).resolve()
        cfg = json.loads((runtime.HERE / "config.example.json").read_text())
        self.run_id = "local-01"
        cfg.update(run_id=self.run_id, work=str(root), wxc_sha256="0" * 64)
        self.cfg = root / "config.json"
        self.cfg.write_text(json.dumps(cfg))
        self.root = root / self.run_id

        def mock(target, **kwargs):
            context = patch(target, **kwargs)
            self.addCleanup(context.stop)
            return context.start()

        env = patch.dict(os.environ, {"ITSP_WORKFLOW_KEY": "itsm_request"})
        self.addCleanup(env.stop)
        env.start()
        mock("host.check_host", return_value={})
        mock("host.render", return_value={})
        mock("host.preflight", side_effect=lambda *_: {"off": "x", "on": "y"})
        mock("host.lock", return_value={})
        self.wxc = mock("host.wxc")
        mock("images.verify_running", return_value=LIVE)
        self.inspect = mock("workflow.inspect_server")
        mock("workflow.command")
        mock("probes.available")
        mock("probes.probe", return_value=HTTP)
        mock("probes.readiness", return_value={})
        mock("probes.outage", return_value=HTTP)
        mock("probes.legacy", return_value=HTTP)
        mock("probes.continuity", return_value={"ok": True, "entry": True, "gateway": True})
        self.create = mock("probes.create_pending", return_value={"sn": "REQ01", "submit_ms": 4500, "request_ms": 5000})
        mock("probes.finish_pending", return_value={"finish_ms": 500, "duplicate_rejected": True})
        mock("workflow.runtime", side_effect=self.facts)
        mock("workflow.soak", return_value={"http": runtime.summarize([HTTP])})
        self.output = io.StringIO()

    @staticmethod
    def facts(live, mode, sn=None, **kwargs):
        ledger = dict(LEDGER) if sn else {"legacy": 3, "legacy_role": 9}
        if mode == "done":
            ledger.update(state="done", receipts=2)
        return {"ledger": ledger}

    def step(self, name, *, apply=True, snapshot=None):
        args = argparse.Namespace(step=name, config=self.cfg, apply=self.run_id if apply else None, snapshot=snapshot)
        with redirect_stdout(self.output):
            return accept.run(args)

    def through(self, target, extras=False):
        for step in workflow.STEPS:
            self.step(step, snapshot="old-backup" if step == "upgrade" else "on-backup")
            if step == "baseline":
                self.step("restore-legacy", snapshot="old-backup")
            if extras:
                for name, after in workflow.EXTRA.items():
                    if step == after:
                        self.step(name)
            if step == target:
                break

    def load(self):
        return json.loads((self.root / "state.json").read_text())

    def test_full_round_requires_clone_and_preserves_legacy(self):
        with patch("workflow.time.monotonic", return_value=10):
            self.through("outage", extras=True)
            self.step("restore", snapshot="on-backup")
            self.step("disable", snapshot="on-backup")
            for step in ("reopen", "soak", "finish"):
                self.step(step)
        self.assertEqual([call.args[3:] for call in self.wxc.call_args_list], [(), ("--itsp",), (), ("--no-itsp",), ("--itsp",)])
        self.assertEqual(self.create.call_count, 34)
        self.assertTrue(self.create.call_args_list[0].kwargs["attachment"])
        self.inspect.assert_any_call(LIVE, "schedules('pause')")
        state = self.load()
        for step in workflow.DEPLOY:
            self.assertTrue(state["records"][step]["continuity"])
        self.assertEqual(self.step("report"), 0)
        backup = self.root / "restore.json"
        doc = json.loads(backup.read_text())
        doc["snapshot"] = "wrong"
        backup.write_text(json.dumps(doc))
        self.assertEqual(self.step("report"), 2)
        self.assertNotIn("itsm_request", (self.root / "events.jsonl").read_text())

    def test_gate_and_missing_phases(self):
        self.assertEqual(self.step("report"), 2)
        with self.assertRaises(Blocked):
            self.step("disable", snapshot="none")
        self.through("preflight")
        for args in ({"apply": False, "snapshot": "snap"}, {}, {"snapshot": "bad/path"}):
            with self.assertRaises(Blocked):
                self.step("upgrade", **args)
        self.wxc.assert_not_called()

    def test_block_before_mutation_without_matching_proof(self):
        self.through("preflight")
        for snapshot in ("wrong-backup", "old-backup"):
            if snapshot == "old-backup":
                (self.root / "restore-legacy.json").rename(self.root / "unverified")
            with self.assertRaisesRegex(Blocked, "独立恢复"):
                self.step("upgrade", snapshot=snapshot)
        self.wxc.assert_not_called()
        self.assertNotIn("inflight", self.load())

    def test_do_not_retry_business_evidence(self):
        cfg = json.loads(self.cfg.read_text())
        records = {"baseline": {"http": HTTP, "ledger": LEDGER}}
        with patch("probes.probe", side_effect=[probes.ProbeError("越权"), HTTP]) as probe:
            with self.assertRaises(probes.ProbeError):
                workflow.read_state(cfg, records, "reopen", wait=True)
            probe.assert_called_once()
        with patch("workflow.runtime", side_effect=[{"ledger": dict(LEDGER, legacy=7)}, {"ledger": LEDGER}]) as read:
            with self.assertRaisesRegex(Blocked, "替换"):
                workflow.read_state(cfg, records, "reopen", wait=True)
            read.assert_called_once()

    def test_no_replay_after_unknown_result(self):
        self.through("enable")
        self.create.side_effect = probes.ProbeError("interrupted")
        with self.assertRaises(probes.ProbeError):
            self.step("create")
        with self.assertRaises(Blocked):
            self.step("create")
        self.assertEqual(self.load()["inflight"], "create")
        self.create.assert_called_once()
        self.assertEqual(self.step("report"), 2)

    def test_changed_config_and_wrong_ledger(self):
        self.step("baseline")
        self.cfg.write_text(self.cfg.read_text().replace("lab-a", "wrong"))
        with self.assertRaises(Blocked):
            self.step("render")
        records = {"checkpoint": {"ledger": LEDGER}}
        with self.assertRaises(Blocked):
            workflow.compare_ledger(dict(LEDGER, receipts=2), records)
        with self.assertRaises(Blocked):
            workflow.compare_ledger(dict(LEDGER, state="done", task="lost"), records)

    def test_lost_recovery_probe_still_starts_exact_container(self):
        with patch("workflow.command") as run, patch("probes.outage", side_effect=probes.ProbeError("broken")):
            with self.assertRaises(probes.ProbeError):
                workflow.outage("https://lab", "only-this-id", {})
            self.assertEqual(run.call_args_list[-1].args[0], ["docker", "start", "only-this-id"])

    def test_default_offline_path_and_lost_secrets(self):
        self.root.mkdir()
        common = self.root / "common.env"
        common.write_text("export OFFLINE_IMAGES_PATH=./images\n")
        (self.root / ".env").write_text("DB_HOST=postgres\nDB_ENGINE=postgresql\nHOST_IP=lab\n")
        self.assertEqual(host.installation(self.root, opened=False), {"HOST_IP": "lab"})
        with self.assertRaises(Blocked):
            host.installation(self.root, opened=True)
        common.write_text("export OFFLINE_IMAGES_PATH=/old-images\n")
        with self.assertRaises(Blocked):
            host.installation(self.root, opened=False)

    def test_same_name_cannot_point_to_original_host(self):
        with patch("host.command", return_value='[{"addr_info":[{"local":"192.0.2.4"}]}]'), patch(
            "host.socket.getaddrinfo", return_value=[(0, 0, 0, "", ("192.0.2.1", 443))]
        ):
            with self.assertRaises(Blocked):
                host.local_site("lab")

    def test_wrong_arch_and_unpinned_tags(self):
        with patch("platform.system", return_value="Darwin"), self.assertRaises(Blocked):
            check_host({})
        before = {"platform/server": {"id": "old"}, "platform/web": {"id": "old2"}, "legacy/itsm": {"id": "stable"}}
        after = {**before, "platform/server": {"id": "new"}, "platform/web": {"id": "new2"}}
        host.compare_locks(before, after, after)
        with self.assertRaises(Blocked):
            host.compare_locks(before, before, before)
        with self.assertRaises(Blocked):
            host.compare_locks(before, after, {**after, "legacy/itsm": {"id": "changed"}})

    def test_budget_and_deployment_gaps_are_blockers(self):
        baseline = {"http": runtime.summarize([HTTP])}
        upgrade = {"http": runtime.summarize([dict(HTTP, legacy_ms=49)]), "continuity": [{"ok": False}]}
        records = {"baseline": baseline, "upgrade": upgrade, "batch": {"submit_p95_ms": 5001}}
        missing, failed = accept.evaluate(records, {}, {})
        self.assertIn("restore", missing)
        self.assertEqual(len(failed), 3)


class Observation(unittest.TestCase):
    def simulate(self, *, depth=0, restart=False, stalled=False, duration=1800):
        self.elapsed = 0
        self.rows = []

        def advance(seconds):
            self.elapsed += seconds

        def status(*args):
            jobs = {str(i): 1 if stalled else self.elapsed // 300 for i in range(7)}
            return {"ledger": LEDGER, "jobs": jobs, "worker": {"ready": {"state": depth}}}

        with patch("runtime.time.monotonic", side_effect=lambda: self.elapsed), patch("runtime.time.sleep", side_effect=advance), patch(
            "runtime.runtime", side_effect=status
        ), patch("probes.probe", return_value=HTTP), patch("images.verify_running", return_value={} if restart else LIVE), patch(
            "runtime.resources", return_value={"cpu_percent": 55}
        ):
            return runtime.soak("url", "p", {}, LIVE, "sn", {"http": HTTP, "ledger": LEDGER}, self.rows.append, duration)

    def test_full_window_and_nearest_rank(self):
        summary = self.simulate()
        self.assertEqual(summary["duration"], 1800)
        self.assertEqual(summary["http"]["samples"], 31)
        self.assertEqual(runtime.p95(range(1, 31)), 29)
        self.assertEqual(summary["peak"], {"cpu_percent": 55})

    def test_backlog_restart_short_window_stuck_beat(self):
        for options in ({"depth": 1}, {"restart": True}, {"duration": 1799}, {"stalled": True}):
            with self.subTest(options=options), self.assertRaises(Blocked):
                self.simulate(**options)
            if "depth" in options:
                self.assertEqual(self.elapsed, 300)

    def test_docker_metrics_and_redacted_server_response(self):
        with patch("runtime.command", return_value="20% 2GiB / 3GiB\n30.5% 100MiB / 1GiB"):
            self.assertEqual(runtime.resources({"x": {"id": "a"}, "y": {"id": "b"}}), {"cpu_percent": 50.5, "memory_mib": 2148.0})
        with patch("runtime.command", return_value='private\nITSP_PROOF={"jobs": 7}\n'):
            self.assertEqual(runtime.inspect_server(LIVE, "schedules('read')"), {"jobs": 7})
        with patch("runtime.command", return_value="private raw data"):
            with self.assertRaisesRegex(Blocked, "runtime"):
                runtime.inspect_server(LIVE, "history()")

    def test_unowned_tasks_never_edited(self):
        rows = [argparse.Namespace(name=str(i), task="job") for i in range(7)]
        expected = {row.name: row.task for row in rows}
        scheduler.check_owned(rows, expected, lambda row: True)
        for bad in (rows[:6], rows + rows[:1]):
            with self.assertRaises(RuntimeError):
                scheduler.check_owned(bad, expected, lambda row: True)
        with self.assertRaises(RuntimeError):
            scheduler.check_owned(rows, expected, lambda row: row.name != "4")


if __name__ == "__main__":
    unittest.main()
