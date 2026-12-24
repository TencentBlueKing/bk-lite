import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import images


class ImageLocks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.platform = Path(temp.name).resolve()
        self.legacy = self.platform / "existing"
        self.legacy.mkdir()
        self.cli = "mirror:5000/weopsx/natsio/nats-box:latest"
        (self.platform / ".env").write_text(f"DOCKER_IMAGE_NATS_CLI={self.cli}\nPRIVATE=test-sentinel\n")
        names = "server web postgres redis nats traefik fusion-collector minio flowable flowable-db optional"
        self.services = {
            self.platform: {name: {"image": f"mirror:5000/{name}:latest"} for name in names.split()},
            self.legacy: {name: {"image": "private/itsm:4.11.160"} for name in images.OLD_APP},
        }
        self.base = self.services[self.platform]
        self.base["flowable-db"]["image"] = self.base["postgres"]["image"]
        self.base["server"]["environment"] = {"ITSP_ENABLED": "true", "INSTALL_APPS": "itsm,alerts", "PRIVATE": "test-sentinel"}
        self.base["web"]["environment"] = {"ITSP_ENABLED": "true"}
        self.services[self.legacy].update({"itsm-mysql": {"image": "private/mysql:8.0"}, "itsm-es": {"image": "private/es:7.17.21"}})
        self.arch = "amd64"
        self.overrides = {}
        self.actual = {}
        patcher = mock.patch("images._docker", side_effect=self.docker)
        self.calls = patcher.start()
        self.addCleanup(patcher.stop)

    def docker(self, cmd, *args, cwd=None):
        if cmd == "compose":
            if cwd == self.legacy:
                self.assertEqual(
                    args[:8],
                    ("-f", str(cwd / "compose/itsm.yaml"), "-p", "bklite-itsm", "--env-file", str(cwd / ".env"), "--env-file", str(cwd / "itsm.env")),
                )
            if "config" in args:
                return json.dumps({"services": self.services[cwd]})
            self.assertEqual(args[-3:], ("ps", "--all", "--quiet"))
            return "\n".join(row[0] for row in self.actual.get(cwd, []))
        if cmd == "info":
            return "linux/x86_64" if self.arch == "amd64" else "linux/aarch64"
        if cmd == "image":
            ref = args[-1]
            if ref in self.overrides:
                if self.overrides[ref] is None:
                    raise ValueError("test-sentinel")
                return self.overrides[ref]
            digest = images.FLOWABLE[self.arch] if "flowable" in ref else "sha256:" + "a" * 64
            return f"linux/{self.arch} {digest}"
        self.assertEqual(cmd, "container")
        return "\n".join(json.dumps(r) for rows in self.actual.values() for r in rows if r[0] in args)

    def lock(self, mode="on", **kwargs):
        return images.image_lock(mode, self.platform, self.legacy, self.arch, **kwargs)

    def use_containers(self):
        lock = self.lock()
        for role, root, file, _ in images._projects(self.platform, self.legacy):
            self.actual[root] = []
            for name in self.services[root]:
                key = f"{role}/{name}"
                ident = f"{sum(map(len, self.actual.values())):064x}"
                state = "exited" if key in images.ONE_SHOT else "running"
                self.actual[root].append([ident, lock["images"][key]["id"], 0, state, 0, "healthy", str(file), name])
        return lock

    def test_legacy_off_and_dual_have_distinct_approved_locks(self):
        dual = self.lock()
        del self.base["flowable"], self.base["flowable-db"]
        for name in ("server", "web"):
            self.base[name].pop("environment")
        old = self.lock("legacy")
        for name in ("server", "web"):
            self.base[name]["environment"] = {"ITSP_ENABLED": "false"}
        self.assertNotIn("platform/flowable", self.lock("off")["images"])
        for expected in (dual, old):
            with self.assertRaises(ValueError):
                self.lock("off", expected=expected)

    def test_match_all_rendered_images_including_helpers_and_arch(self):
        for self.arch in images.FLOWABLE:
            lock = self.lock()
            self.assertEqual(lock["images"]["helper/openssl"]["ref"], "mirror:5000/weopsx/alpine/openssl:3.5.4")
            self.assertNotIn("test-sentinel", json.dumps(lock))
            self.assertEqual(self.lock(expected=lock), lock)
            self.assertIn("platform/optional", lock["images"])
            self.assertIn("legacy/itsm-worker-prefork", lock["images"])
            with self.assertRaises(ValueError):
                images.image_lock("on", self.platform, self.legacy, "arm64" if self.arch == "amd64" else "amd64")

    def test_wrong_digest_unknown_arch_missing_image_and_latest_drift_fail(self):
        approved = self.lock()
        ref = self.base["server"]["image"]
        for override in (None, "linux/arm64 sha256:" + "a" * 64, "linux/amd64 sha256:" + "b" * 64):
            self.overrides = {ref: override}
            with self.assertRaises(ValueError) as err:
                self.lock(expected=approved)
            self.assertNotIn("test-sentinel", str(err.exception))
        self.overrides = {self.base["flowable"]["image"]: "linux/amd64 sha256:" + "b" * 64}
        with self.assertRaisesRegex(ValueError, "Flowable"):
            self.lock()

    def test_removing_a_dependency_or_mixing_legacy_tags_is_rejected(self):
        lock = self.lock()
        del self.base["optional"]
        with self.assertRaises(ValueError):
            self.lock(expected=lock)
        self.services[self.legacy]["itsm-init"]["image"] = "private/itsm:other"
        with self.assertRaises(ValueError):
            self.lock()

    def test_wrong_feature_flags_and_public_engine_fail(self):
        self.base["flowable"]["ports"] = [{}]
        with self.assertRaises(ValueError):
            self.lock()
        del self.base["flowable"]["ports"]
        for apps in ("", "alerts", "itsm,itsm"):
            self.base["server"]["environment"]["INSTALL_APPS"] = apps
            with self.assertRaises(ValueError):
                self.lock()
        self.base["server"]["environment"]["INSTALL_APPS"] = "alerts,itsm"
        self.base["web"]["environment"]["ITSP_ENABLED"] = "false"
        with self.assertRaises(ValueError):
            self.lock()

    def test_untrusted_ref_and_invalid_configuration_are_not_echoed(self):
        self.base["web"]["image"] = "user:test-sentinel@mirror/web"
        with self.assertRaises(ValueError) as err:
            self.lock()
        self.assertNotIn("test-sentinel", str(err.exception))
        self.calls.side_effect = None
        self.calls.return_value = "{test-sentinel"
        with self.assertRaises(ValueError) as err:
            self.lock()
        self.assertNotIn("test-sentinel", str(err.exception))

    def test_running_requires_matching_stack_and_successful_initializers(self):
        lock = self.use_containers()
        state = images.verify_running(lock, self.platform, self.legacy)
        self.assertEqual(state["legacy/itsm-web"]["restarts"], 0)
        self.assertEqual(self.lock(expected=lock, running=True), lock)
        for name, attr, value in (
            ("itsm-init", 4, 1),
            ("flowable-db", 3, "running"),
            ("server", 5, "unhealthy"),
            ("itsm-beat", 3, "exited"),
            ("postgres", 6, "/wrong/compose.yaml"),
            ("web", 1, "stale"),
        ):
            row = next(r for rows in self.actual.values() for r in rows if r[-1] == name)
            old, row[attr] = row[attr], value
            with self.assertRaises(ValueError):
                images.verify_running(lock, self.platform, self.legacy)
            row[attr] = old
        self.actual[self.legacy].pop()
        with self.assertRaises(ValueError):
            images.verify_running(lock, self.platform, self.legacy)

    def test_cli_refs_does_not_need_running_images_or_reveal_env(self):
        out = io.StringIO()
        argv = ["images.py", "on", "--platform-dir", str(self.platform), "--legacy-dir", str(self.legacy), "--arch", "amd64", "--refs"]
        with mock.patch("sys.argv", argv), redirect_stdout(out):
            images.main()
        self.assertEqual(self.calls.call_count, 2)
        self.assertIn("platform/server", json.loads(out.getvalue()))
        self.assertNotIn("test-sentinel", out.getvalue())


class DockerBoundary(unittest.TestCase):
    def test_command_drops_inherited_overrides_and_fails_closed(self):
        with mock.patch.dict(os.environ, DOCKER_HOST="tcp://unknown", ITSP_ENABLED="true"), mock.patch("subprocess.run") as run:
            run.side_effect = subprocess.TimeoutExpired("test-sentinel", 30)
            with self.assertRaises(ValueError) as err:
                images._docker("compose", "config")
            self.assertNotIn("test-sentinel", str(err.exception))
            args = run.call_args.kwargs
            self.assertNotIn("ITSP_ENABLED", args["env"])
            self.assertNotIn("DOCKER_HOST", args["env"])
            self.assertEqual(args["env"]["DOCKER_CONTEXT"], "default")
            self.assertIs(args["stderr"], subprocess.DEVNULL)
            self.assertGreater(args["timeout"], 0)


if __name__ == "__main__":
    unittest.main()
