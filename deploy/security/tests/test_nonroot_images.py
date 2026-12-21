"""验证 web、telegraf、stargazer 容器镜像的非 root 运行配置与目录权限边界。"""

import configparser
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[3]


def split_docker_stages(text: str) -> list[str]:
    """按 FROM 指令拆分为各构建阶段文本。"""
    lines = text.splitlines()
    stages: list[list[str]] = []
    for line in lines:
        if re.match(r"^\s*FROM\s+", line):
            stages.append([line])
        elif stages:
            stages[-1].append(line)
    return ["\n".join(stage) for stage in stages]


def user_directives(stage_text: str) -> list[str]:
    """提取构建阶段内按顺序出现的所有 USER 指令值。"""
    return re.findall(r"^\s*USER\s+([^\s#]+)", stage_text, flags=re.MULTILINE)


class NonRootImagesTests(unittest.TestCase):
    def test_web_dockerfile_runs_as_node_with_scoped_writable_dirs(self):
        content = (ROOT / "web/Dockerfile").read_text(encoding="utf-8")
        stages = split_docker_stages(content)
        self.assertEqual(len(stages), 2)
        runtime = stages[1]

        self.assertIn('ENV COREPACK_HOME="/usr/local/share/corepack"', runtime)
        self.assertIn('ENV HOME="/home/node"', runtime)
        self.assertLess(
            runtime.index('ENV COREPACK_HOME="/usr/local/share/corepack"'),
            runtime.index("corepack prepare"),
        )
        self.assertIn('chmod -R a+rX "$COREPACK_HOME"', runtime)
        self.assertIn("mkdir -p /app/.next/cache /home/node", runtime)
        self.assertIn("chown -R node:node /app/.next/cache /home/node", runtime)
        self.assertNotIn("chown -R root:root /app", runtime)
        self.assertNotIn("node_modules", "\n".join(
            line for line in runtime.splitlines() if "chown" in line
        ))
        self.assertEqual(user_directives(runtime), ["node"])

    def test_telegraf_container_uses_nonroot_uid_10001_and_isolated_state_dir(self):
        base = ROOT / "agents/fusion-collector/telegraf"
        dockerfile = (base / "Dockerfile").read_text(encoding="utf-8")
        service_conf = (base / "service.conf").read_text(encoding="utf-8")
        startup_sh = (base / "startup.sh").read_text(encoding="utf-8")
        supervisord_conf = (base / "supervisord.conf").read_text(encoding="utf-8")

        self.assertNotIn("777", dockerfile)
        self.assertIn("groupadd --system --gid 10001 telegraf", dockerfile)
        self.assertIn("useradd --system --uid 10001 --gid 10001 --home-dir /var/lib/telegraf", dockerfile)
        self.assertIn("install -d -o telegraf -g telegraf -m 0750 /var/lib/telegraf", dockerfile)
        self.assertIn("ADD ./supervisord.conf ./supervisord.conf", dockerfile)
        self.assertEqual(user_directives(dockerfile), ["telegraf"])

        self.assertNotRegex(service_conf, r"(?m)^\s*user\s*=")
        self.assertEqual(
            startup_sh.strip().splitlines(),
            ["#!/bin/bash", "exec supervisord -n -c /apps/supervisord.conf"],
        )

        parser = configparser.ConfigParser()
        parser.read_string(supervisord_conf)
        self.assertTrue(parser["unix_http_server"]["file"].startswith("/var/lib/telegraf/"))
        for key in ("logfile", "pidfile", "childlogdir"):
            self.assertTrue(parser["supervisord"][key].startswith("/var/lib/telegraf"))

    def test_stargazer_both_stages_end_nonroot_with_isolated_state_dir(self):
        dockerfile_path = ROOT / "agents/stargazer/support-files/docker/Dockerfile"
        sup_dir = ROOT / "agents/stargazer/support-files/supervisor"
        content = dockerfile_path.read_text(encoding="utf-8")
        service_conf = (sup_dir / "service.conf").read_text(encoding="utf-8")
        supervisord_conf = (sup_dir / "supervisord.conf").read_text(encoding="utf-8")

        stages = split_docker_stages(content)
        self.assertEqual(len(stages), 2)
        community, enterprise = stages

        self.assertIn("groupadd --system --gid 10001 stargazer", community)
        self.assertIn("useradd --system --uid 10001 --gid 10001 --home-dir /var/lib/stargazer", community)
        self.assertIn("install -d -o stargazer -g stargazer -m 0750 /var/lib/stargazer", community)
        self.assertIn("HOME=/var/lib/stargazer", community)
        self.assertIn("PYTHONDONTWRITEBYTECODE=1", community)
        self.assertIn(
            'CMD ["supervisord", "-n", "-c", "/etc/supervisor/stargazer-supervisord.conf"]',
            community,
        )
        self.assertEqual(user_directives(community), ["stargazer"])

        self.assertEqual(user_directives(enterprise), ["root", "stargazer"])
        self.assertLess(enterprise.index("USER root"), enterprise.index(".source-git-sha"))
        self.assertLess(enterprise.index(".source-git-sha"), enterprise.index("USER stargazer"))
        self.assertLess(enterprise.index("USER stargazer"), enterprise.index("import enterprise.plugins"))

        self.assertNotRegex(service_conf, r"(?m)^\s*user\s*=")

        parser = configparser.ConfigParser()
        parser.read_string(supervisord_conf)
        self.assertTrue(parser["unix_http_server"]["file"].startswith("/var/lib/stargazer/"))
        for key in ("logfile", "pidfile", "childlogdir"):
            self.assertTrue(parser["supervisord"][key].startswith("/var/lib/stargazer"))


if __name__ == "__main__":
    unittest.main()
