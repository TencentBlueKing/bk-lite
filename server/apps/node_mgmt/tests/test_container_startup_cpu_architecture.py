import os
import stat
import subprocess
from pathlib import Path

from apps.node_mgmt.utils.architecture import normalize_cpu_architecture


FUSION_COLLECTOR_AGENT = Path(__file__).resolve().parents[4] / "agents" / "fusion-collector" / "agent"


def test_container_startup_writes_cpu_architecture_tag_matching_uname(tmp_path):
    sidecar_src = (FUSION_COLLECTOR_AGENT / "sidecar.yml").read_text(encoding="utf-8")
    startup_src = (FUSION_COLLECTOR_AGENT / "startup.sh").read_text(encoding="utf-8")
    install_root = tmp_path / "fusion-collectors"
    install_root.mkdir()
    (install_root / "sidecar.yml").write_text(sidecar_src, encoding="utf-8")

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    supervisord = fake_bin / "supervisord"
    supervisord.write_text("#!/bin/bash\nexit 0\n", encoding="utf-8")
    supervisord.chmod(supervisord.stat().st_mode | stat.S_IEXEC)

    startup = tmp_path / "startup.sh"
    rewritten = (
        startup_src.replace("/opt/fusion-collectors", str(install_root)).replace("sed -i ", "sed -i.bak ")
    )
    startup.write_text(rewritten, encoding="utf-8")
    startup.chmod(startup.stat().st_mode | stat.S_IEXEC)

    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{fake_bin}:{env.get('PATH', '')}",
            "SERVER_URL": "http://127.0.0.1",
            "SERVER_API_TOKEN": "token",
            "SIDECAR_ZONE": "1",
            "SIDECAR_GROUP": "1",
            "SIDECAR_NODE_NAME": "container-node",
            "SIDECAR_NODEID": "container-node",
        }
    )
    completed = subprocess.run(["bash", str(startup)], check=False, capture_output=True, text=True, env=env)
    sidecar_text = (install_root / "sidecar.yml").read_text(encoding="utf-8")
    expected_arch = normalize_cpu_architecture(os.uname().machine)

    assert completed.returncode == 0, completed.stderr
    assert expected_arch
    assert f"cpu_architecture:{expected_arch}" in sidecar_text
    assert "cpu_architecture:x86_64" not in sidecar_src
    assert "cpu_architecture:arm64" not in sidecar_src
