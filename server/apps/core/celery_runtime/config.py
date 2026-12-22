"""用同一份配置约束 worker 命令、部署预算与 supervisor。"""

import os
from dataclasses import dataclass

from apps.core.logger import celery_logger as logger

POOL_IMPLEMENTATION = "celery.concurrency.prefork:TaskPool"
DEFAULT_TOTAL_CONCURRENCY_LIMIT = 15
OPSPILOT_QUEUES = ("opspilot_channel", "opspilot_wiki", "opspilot_maintenance", "opspilot_chat_parse")
QUEUE_NAMES = ("critical", "notification", "state", "background", "celery", "job", "dashboard_report_render", "patch_maintenance", *OPSPILOT_QUEUES)
BEAT_SCHEDULER = "apps.core.celery_runtime.beat_scheduler.FutureLastRunDatabaseScheduler"


def positive_integer(env, name, default=None):
    raw = env.get(name, default)
    if raw is None or not str(raw).isascii() or not str(raw).isdigit() or int(raw) < 1:
        raise ValueError(f"{name} 必须为正整数")
    return int(raw)


def render_concurrency(env=None) -> int:
    env = os.environ if env is None else env
    return min(positive_integer(env, "DASHBOARD_REPORT_RENDER_CONCURRENCY", 2), 2)


@dataclass(frozen=True)
class PoolConfig:
    name: str
    queues: tuple[str, ...]
    minimum: int
    maximum: int


@dataclass(frozen=True)
class RuntimeConfig:
    pools: tuple[PoolConfig, ...]
    total_limit: int = 0
    replicas: int = 1
    keepalive: int = 60
    run_beat: bool = True
    max_tasks_per_child: int = 200
    max_memory_per_child: int = 512000

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        enabled = env.get("ENABLE_CELERY", "false").lower()
        if enabled not in ("true", "false"):
            raise ValueError("ENABLE_CELERY 必须为 true 或 false")
        if env.get("CELERY_CONCURRENCY"):
            logger.warning("CELERY_CONCURRENCY 已废弃并忽略；请使用各池 MIN/MAX 覆盖默认并发")
        installed = {item.strip() for item in env.get("INSTALL_APPS", "").split(",") if item.strip()}
        pools = []
        render_max = render_concurrency(env)
        if enabled == "true":
            for name, queues, default_max in (
                ("critical", ("critical",), 2),
                ("notification", ("notification",), 2),
                ("state", ("state", "patch_maintenance"), 2),
                ("background", ("background", "celery", "dashboard_report_render"), 4),
            ):
                minimum = positive_integer(env, f"CELERY_{name.upper()}_MIN", 1)
                maximum = positive_integer(env, f"CELERY_{name.upper()}_MAX", default_max)
                if minimum > maximum:
                    raise ValueError(f"{name} 的 MIN 不能大于 MAX")
                pools.append(PoolConfig(name, queues, minimum, maximum))
        else:
            # ENABLE_CELERY 仅控制通用执行池和 Beat，旧部署仍运行独立消费者。
            pools.append(PoolConfig("patch-maintenance", ("patch_maintenance",), 1, 1))
            pools.append(PoolConfig("dashboard-report-render", ("dashboard_report_render",), 1, render_max))
        if not installed or "job_mgmt" in installed:
            pools.append(PoolConfig("job", ("job",), 1, positive_integer(env, "JOB_CELERY_CONCURRENCY", 2)))
        if not installed or "opspilot" in installed:
            pools.append(PoolConfig("opspilot", OPSPILOT_QUEUES, 1, positive_integer(env, "OPSPILOT_CELERY_CONCURRENCY", 2)))

        replicas = positive_integer(env, "CELERY_WORKER_REPLICAS", 1)
        beat = env.get("CELERY_RUN_BEAT", "true" if replicas == 1 else "").lower() if enabled == "true" else "false"
        if beat not in ("true", "false"):
            raise ValueError("多副本部署必须用 CELERY_RUN_BEAT 显式指定唯一 Beat 所属实例")
        config = cls(
            pools=tuple(pools),
            total_limit=positive_integer(env, "CELERY_TOTAL_CONCURRENCY_LIMIT", DEFAULT_TOTAL_CONCURRENCY_LIMIT),
            replicas=replicas,
            keepalive=positive_integer(env, "AUTOSCALE_KEEPALIVE", 60),
            run_beat=beat == "true",
            max_tasks_per_child=positive_integer(env, "CELERY_MAX_TASKS_PER_CHILD", 200),
            max_memory_per_child=positive_integer(env, "CELERY_MAX_MEMORY_PER_CHILD", 512000),
        )
        if config.maximum_concurrency > config.total_limit:
            raise ValueError("所有副本的 MAX 总和超过 CELERY_TOTAL_CONCURRENCY_LIMIT")
        return config

    @property
    def maximum_concurrency(self):
        return sum(pool.maximum for pool in self.pools) * self.replicas

    def worker_args(self, name):
        pool = next((pool for pool in self.pools if pool.name == name), None)
        if pool is None:
            raise ValueError(f"未启用的执行池：{name}")
        return [
            "-A",
            "apps.core.celery",
            "worker",
            "--loglevel=info",
            "--pool=prefork",
            f"--autoscale={pool.maximum},{pool.minimum}",
            "-Q",
            ",".join(pool.queues),
            "-n",
            f"{name}@%h",
            "--prefetch-multiplier=1",
            f"--max-tasks-per-child={self.max_tasks_per_child}",
            f"--max-memory-per-child={self.max_memory_per_child}",
        ]

    def supervisor_config(self):
        sections = ["; 此文件由 celery_runtime.launcher 生成，不要同时启动旧 celery/beat 配置。\n"]
        for pool in self.pools:
            command = "celery " + " ".join(self.worker_args(pool.name)).replace("%", "%%")
            sections.append(self._program(f"celery_{pool.name}", command))
        if self.pools and self.run_beat:
            sections.append(
                self._program(
                    "beat",
                    f"celery -A apps.core.celery beat --loglevel=info --scheduler {BEAT_SCHEDULER}",
                )
            )
        return "\n".join(sections)

    def _program(self, name, command):
        # TERM 只发给主进程，让 Celery 等待任务完成；不使用 supervisor 默认的短等待后强杀。
        return f"""[program:{name}]
command={command}
directory=/apps
environment=AUTOSCALE_KEEPALIVE="{self.keepalive}",CELERY_SKIP_CHECKS="1"
autostart=true
priority=10
autorestart=true
stopsignal=TERM
stopasgroup=false
killasgroup=false
stopwaitsecs=2147483647
redirect_stderr=true
stdout_logfile=/dev/stdout
stdout_logfile_maxbytes=0
"""
