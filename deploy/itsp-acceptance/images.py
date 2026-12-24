#!/usr/bin/env python3
"""从两套单机 Compose 配置提取镜像需求，核对已批准的本机镜像和实际容器。"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# 与 WXC 内嵌 bootstrap.sh 的 flowable_image_id 一致，使用配置 ID 而非多架构清单摘要。
FLOWABLE = {
    "amd64": "sha256:245e5f3726a40677b12348004036e40c83ccaf6e09bf523e95b4596fdd68cee6",
    "arm64": "sha256:cdee86bd632a2587a5390a0bc5e880943273711317cf43775db0307cf46925ff",
}
OLD_APP = {"itsm-init", "itsm-web", "itsm-beat", "itsm-worker-default", "itsm-worker-engine", "itsm-worker-prefork"}
ONE_SHOT = {"platform/flowable-db", "platform/rum-init", "platform/rum-minio-init", "legacy/itsm-init"}
REF = re.compile(r"(?:[a-z0-9._-]+(?::[0-9]+)?/)?[a-z0-9][a-z0-9._/-]*(?::[\w.-]+)?(?:@sha256:[0-9a-f]{64})?", re.ASCII)
CONTAINER_FORMAT = (
    "[{{json .Id}},{{json .Image}},{{.RestartCount}},{{json .State.Status}},{{.State.ExitCode}},"
    '{{if .State.Health}}{{json .State.Health.Status}}{{else}}""{{end}},'
    '{{json (index .Config.Labels "com.docker.compose.project.config_files")}},'
    '{{json (index .Config.Labels "com.docker.compose.service")}}]'
)


def _docker(*args, cwd=None):
    env = {k: os.environ[k] for k in ("PATH", "HOME", "DOCKER_CONFIG") if k in os.environ}
    env["DOCKER_CONTEXT"] = "default"
    try:
        return subprocess.run(
            ["docker", *args],
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            check=True,
            timeout=30,
            encoding="utf-8",
        ).stdout.strip()
    except (OSError, UnicodeError, subprocess.SubprocessError):
        raise ValueError(f"Docker {args[0]} 命令失败或超时") from None


def _projects(platform_dir, legacy_dir):
    platform = Path(platform_dir).resolve()
    legacy = Path(legacy_dir).resolve()
    yield "platform", platform, platform / "docker-compose.yaml", ["--env-file", str(platform / ".env")]
    yield "legacy", legacy, legacy / "compose/itsm.yaml", [
        "-p",
        "bklite-itsm",
        "--env-file",
        str(legacy / ".env"),
        "--env-file",
        str(legacy / "itsm.env"),
    ]


def _validate(mode, platform, legacy):
    required = {"server", "web", "postgres", "minio", "nats", "redis", "traefik", "fusion-collector"}
    if not required.issubset(platform) or not (OLD_APP | {"itsm-es", "itsm-mysql"}).issubset(legacy):
        raise ValueError("平台或旧 ITSM 缺少必要服务")
    if len({legacy[name].get("image") for name in OLD_APP}) != 1:
        raise ValueError("旧版 ITSM 各进程镜像不一致")
    enabled = mode == "on"
    if mode not in ("legacy", "on", "off") or any((name in platform) != enabled for name in ("flowable", "flowable-db")):
        raise ValueError("Flowable 服务与目标开关不一致")
    for name in ("server", "web"):
        env = platform[name].get("environment", {})
        if env.get("ITSP_ENABLED", "false" if mode == "legacy" else None) != str(enabled).lower():
            raise ValueError(f"{name} 新版开关不匹配")
    apps = platform["server"].get("environment", {}).get("INSTALL_APPS", "")
    if [name.strip() for name in apps.split(",")].count("itsm") != int(enabled):
        raise ValueError("Server 模块清单与新版开关不匹配")
    if enabled:
        if platform["flowable-db"].get("image") != platform["postgres"].get("image"):
            raise ValueError("Flowable 建库与平台 PostgreSQL 镜像不一致")
        if platform["flowable"].get("ports") or platform["flowable-db"].get("ports"):
            raise ValueError("引擎服务不得映射宿主端口")


def image_refs(mode, platform_dir, legacy_dir):
    projects = {}
    try:
        for role, root, file, opts in _projects(platform_dir, legacy_dir):
            raw = _docker("compose", "-f", str(file), *opts, "config", "--format", "json", cwd=root)
            projects[role] = json.loads(raw)["services"]
        _validate(mode, **projects)
        refs = {f"{role}/{name}": service["image"] for role, services in projects.items() for name, service in services.items()}
        # bootstrap 在 Compose 外调用 nats-box 和 openssl，二者共用第三方镜像前缀。
        with (Path(platform_dir) / ".env").open(encoding="utf-8") as stream:
            matches = [line.rstrip().split("=", 1)[1] for line in stream if line.startswith("DOCKER_IMAGE_NATS_CLI=")]
        if len(matches) != 1 or not re.fullmatch(r"(?:.+/)?natsio/nats-box:[^/]+", matches[0]):
            raise ValueError("平台 .env 缺少唯一有效的 NATS CLI 镜像")
        cli = matches[0]
        refs["helper/nats-box"] = cli
        refs["helper/openssl"] = cli.partition("natsio/nats-box:")[0] + "alpine/openssl:3.5.4"
        if any(not re.fullmatch(r"[\w-]+/[\w.-]+", key, re.ASCII) or not REF.fullmatch(ref) or "//" in ref for key, ref in refs.items()):
            raise ValueError("镜像引用不合法")
        return refs
    except (AttributeError, TypeError, KeyError, OSError, UnicodeError, json.JSONDecodeError):
        raise ValueError("无法解析两套 Compose 配置或镜像引用") from None


def image_lock(mode, platform_dir, legacy_dir, arch, expected=None, *, running=False):
    refs = image_refs(mode, platform_dir, legacy_dir)
    host = _docker("info", "--format", "{{.OSType}}/{{.Architecture}}")
    if arch not in FLOWABLE or host.replace("/aarch64", "/arm64").replace("/x86_64", "/amd64") != f"linux/{arch}":
        raise ValueError("Docker 主机系统或架构不匹配")
    ids = {}
    for key, ref in refs.items():
        if ref not in ids:
            try:
                info = _docker("image", "inspect", "--format", "{{.Os}}/{{.Architecture}} {{.Id}}", ref)
            except ValueError:
                raise ValueError(f"本机缺少镜像或无法读取 {key}") from None
            if not re.fullmatch(rf"linux/{arch} sha256:[a-f0-9]{{64}}", info):
                raise ValueError(f"镜像架构或配置 ID 不匹配 {key}")
            ids[ref] = info.split()[1]
    if mode == "on" and ids[refs["platform/flowable"]] != FLOWABLE[arch]:
        raise ValueError("Flowable 7.1.0 配置 ID 与 WXC 固定值不一致")
    lock = {"mode": mode, "arch": arch, "images": {key: {"ref": ref, "id": ids[ref]} for key, ref in refs.items()}}
    if expected is not None and lock != expected:
        raise ValueError("实际镜像集合、引用、版本或架构与批准清单不一致")
    if running:
        verify_running(lock, platform_dir, legacy_dir)
    return lock


def verify_running(lock, platform_dir, legacy_dir):
    result = {}
    for role, root, file, opts in _projects(platform_dir, legacy_dir):
        ids = _docker("compose", "-f", str(file), *opts, "ps", "--all", "--quiet", cwd=root).split()
        if not ids or not all(re.fullmatch(r"[0-9a-f]{12,64}", cid) for cid in ids):
            raise ValueError(f"没有有效的 {role} 容器")
        lines = _docker("container", "inspect", "--format", CONTAINER_FORMAT, *ids).splitlines()
        if len(lines) != len(ids):
            raise ValueError(f"{role} 容器清单已变化")
        for line in lines:
            try:
                cid, image, restarts, status, exit_code, health, config, service = json.loads(line)
            except (TypeError, ValueError):
                raise ValueError("容器状态解析失败") from None
            key = f"{role}/{service}"
            if config != str(file) or key in result or key not in lock["images"]:
                raise ValueError(f"{role} 目录不符或存在额外容器")
            if image != lock["images"][key]["id"]:
                raise ValueError(f"容器仍在使用不同镜像 {key}")
            if key in ONE_SHOT:
                if status != "exited" or exit_code != 0:
                    raise ValueError(f"初始化未成功退出 {key}")
            elif status != "running" or health not in ("", "healthy"):
                raise ValueError(f"常驻服务未就绪 {key}")
            result[key] = {"id": cid, "restarts": restarts}
    if result.keys() != {k for k in lock["images"] if not k.startswith("helper/")}:
        raise ValueError("两套 Compose 运行容器不完整")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("legacy", "on", "off"))
    parser.add_argument("--platform-dir", type=Path, required=True)
    parser.add_argument("--legacy-dir", type=Path)
    parser.add_argument("--arch", choices=FLOWABLE, required=True)
    parser.add_argument("--expected", type=Path, help="对照已批准的镜像锁文件")
    parser.add_argument("--running", action="store_true", help="检查实际部署容器")
    parser.add_argument("--refs", action="store_true", help="仅列备货引用，不作为验收结果")
    args = parser.parse_args()
    paths = args.mode, args.platform_dir, args.legacy_dir or args.platform_dir
    if args.refs and (args.running or args.expected):
        parser.error("--refs 不可与 --running 或 --expected 一起使用")
    try:
        if args.refs:
            result = image_refs(*paths)
        else:
            expected = json.loads(args.expected.read_text(encoding="utf-8")) if args.expected else None
            if args.expected and not isinstance(expected, dict):
                raise ValueError("批准清单格式错误")
            result = image_lock(*paths, args.arch, expected, running=args.running)
        print(json.dumps(result, sort_keys=True, indent=2))
    except (OSError, UnicodeError, json.JSONDecodeError):
        sys.exit("无法读取镜像清单或 Docker 数据")
    except ValueError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
