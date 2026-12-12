import os
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


class IsolationTest(unittest.TestCase):
    def test_missing_secret_stops_before_account_setup(self):
        # 使用空 PATH，避免测试调用宿主机账户管理命令。
        result = subprocess.run(["/bin/bash", "entrypoint.sh"], check=False, cwd=HERE, env={"PATH": ""}, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("缺少", result.stderr)

    def test_default_network_and_credentials(self):
        import json
        import shutil

        compose = ["docker-compose"] if shutil.which("docker-compose") else ["docker", "compose"]
        if not shutil.which(compose[0]):
            self.skipTest("需要 Docker Compose")
        config = json.loads(
            subprocess.check_output(compose + ["config", "--format", "json"], cwd=HERE, env=dict(os.environ, QA_SECRET_FILE="/tmp/example"))
        )
        service = config["services"]["physcial-server-ssh-target"]
        self.assertFalse(service.get("ports"))
        self.assertFalse(service.get("privileged"))
        self.assertTrue(config["networks"]["default"]["internal"])
        self.assertTrue(service["secrets"])
        host = json.loads(
            subprocess.check_output(
                compose + ["-f", "docker-compose.yaml", "-f", "host.yaml", "config", "--format", "json"],
                cwd=HERE,
                env=dict(os.environ, QA_SECRET_FILE="/tmp/example"),
            )
        )
        self.assertEqual(host["services"]["physcial-server-ssh-target"]["ports"][0]["host_ip"], "127.0.0.1")

    def test_failure_cleans_project_and_rotates_secret(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("docker", "docker-compose"):
                cmd = root / name
                cmd.write_text("""#!/bin/sh
case "$1" in
  build) exit 0 ;;
  up)
    test -s "$QA_SECRET_FILE" || exit 8
    echo "$QA_SECRET_FILE" >> "$HOME/paths"
    openssl dgst -sha256 < "$QA_SECRET_FILE" >> "$HOME/hashes"
    exit 9 ;;
  down) echo "$COMPOSE_PROJECT_NAME" >> "$HOME/cleaned" ;;
esac
""")
                cmd.chmod(0o700)
            for _ in range(2):
                result = subprocess.run(["bash", "run.sh"], check=False, cwd=HERE, env=dict(os.environ, HOME=tmp, PATH=tmp + ":" + os.environ["PATH"]))
                self.assertEqual(result.returncode, 9)
            for file in ("hashes", "cleaned"):
                self.assertEqual(len(set((root / file).read_text().splitlines())), 2)
            for path in (root / "paths").read_text().splitlines():
                self.assertFalse(Path(path).parent.exists())
