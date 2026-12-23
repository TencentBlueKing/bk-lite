"""公共部署配置：拒绝无界扩容，消费者及启动命令保持一致。"""

import configparser

import pytest

from apps.core.celery_runtime.config import BEAT_SCHEDULER, RuntimeConfig, render_concurrency

pytestmark = pytest.mark.unit


def runtime_env(**overrides):
    env = {"ENABLE_CELERY": "true", "INSTALL_APPS": "", "CELERY_TOTAL_CONCURRENCY_LIMIT": "15"}
    for pool, maximum in (("CRITICAL", 2), ("NOTIFICATION", 2), ("STATE", 2), ("BACKGROUND", 4)):
        env[f"CELERY_{pool}_MIN"] = "1"
        env[f"CELERY_{pool}_MAX"] = str(maximum)
    return env | overrides


def test_six_consumers_own_each_queue_once():
    config = RuntimeConfig.from_env(runtime_env())
    commands = [config.worker_args(pool.name) for pool in config.pools]
    assert [c[c.index("-Q") + 1] for c in commands] == [
        "critical", "notification", "state,patch_maintenance", "background,celery,dashboard_report_render", "job",
        "opspilot_channel,opspilot_wiki,opspilot_maintenance,opspilot_chat_parse",
    ]
    assert all("--autoscale=2,1" in c for c in commands[:3])
    assert "--autoscale=4,1" in commands[3]
    assert config.maximum_concurrency == 14


@pytest.mark.parametrize(
    "overrides",
    [
        {"CELERY_STATE_MIN": "0"},
        {"CELERY_STATE_MIN": "3"},
        {"CELERY_STATE_MAX": ""},
        {"CELERY_STATE_MAX": "1.5"},
        {"CELERY_TOTAL_CONCURRENCY_LIMIT": "6"},
        {"CELERY_WORKER_REPLICAS": "2"},
        {"AUTOSCALE_KEEPALIVE": "0"},
        {"DASHBOARD_REPORT_RENDER_CONCURRENCY": "0"},
        {"DASHBOARD_REPORT_RENDER_CONCURRENCY": ""},
        {"ENABLE_CELERY": "tru"},
    ],
)
def test_invalid_or_over_budget_configuration_fails_before_start(overrides):
    with pytest.raises(ValueError):
        RuntimeConfig.from_env(runtime_env(**overrides))


def test_budget_counts_all_replicas_at_maximum():
    config = RuntimeConfig.from_env(runtime_env(CELERY_WORKER_REPLICAS="2", CELERY_TOTAL_CONCURRENCY_LIMIT="30", CELERY_RUN_BEAT="false"))
    assert config.maximum_concurrency == 28
    assert "[program:beat]" not in config.supervisor_config()


def test_multiple_replicas_require_explicit_beat_owner():
    with pytest.raises(ValueError, match="CELERY_RUN_BEAT"):
        RuntimeConfig.from_env(runtime_env(CELERY_WORKER_REPLICAS="2", CELERY_TOTAL_CONCURRENCY_LIMIT="30"))


def test_missing_budget_uses_fixed_limit_and_still_rejects_excess_capacity():
    env = runtime_env()
    del env["CELERY_TOTAL_CONCURRENCY_LIMIT"]
    assert RuntimeConfig.from_env(env).total_limit == 15
    env["CELERY_BACKGROUND_MAX"] = "6"
    with pytest.raises(ValueError, match="CELERY_TOTAL_CONCURRENCY_LIMIT"):
        RuntimeConfig.from_env(env)


def test_enabled_celery_starts_with_bounded_defaults():
    config = RuntimeConfig.from_env({"ENABLE_CELERY": "true"})
    assert [(pool.name, pool.minimum, pool.maximum) for pool in config.pools] == [
        ("critical", 1, 2),
        ("notification", 1, 2),
        ("state", 1, 2),
        ("background", 1, 4),
        ("job", 1, 2),
        ("opspilot", 1, 2),
    ]
    assert config.maximum_concurrency == 14
    assert config.supervisor_config().count("[program:") == 7


def test_partial_overrides_preserve_defaults_and_budget():
    config = RuntimeConfig.from_env({"ENABLE_CELERY": "true", "CELERY_CRITICAL_MAX": "3", "CELERY_TOTAL_CONCURRENCY_LIMIT": "16"})
    assert "--autoscale=3,1" in config.worker_args("critical")
    assert "--autoscale=4,1" in config.worker_args("background")
    assert config.maximum_concurrency == 15


@pytest.mark.parametrize("legacy", ["2", "100"])
def test_legacy_concurrency_does_not_block_or_expand_new_workers(legacy, caplog):
    config = RuntimeConfig.from_env({"ENABLE_CELERY": "true", "CELERY_CONCURRENCY": legacy})
    assert config.maximum_concurrency == 14
    assert "CELERY_CONCURRENCY" in caplog.text
    assert "忽略" in caplog.text


def test_disabled_general_workers_preserve_specialized_consumers_without_beat():
    config = RuntimeConfig.from_env({"ENABLE_CELERY": "false"})
    assert [pool.name for pool in config.pools] == ["patch-maintenance", "dashboard-report-render", "job", "opspilot"]
    assert config.maximum_concurrency == 7
    assert "[program:beat]" not in config.supervisor_config()
    with pytest.raises(ValueError):
        config.worker_args("critical")


def test_supervisor_has_six_workers_and_one_beat():
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(RuntimeConfig.from_env(runtime_env()).supervisor_config())
    assert set(parser.sections()) == {
        "program:celery_critical",
        "program:celery_notification",
        "program:celery_state",
        "program:celery_background",
        "program:celery_job",
        "program:celery_opspilot",
        "program:beat",
    }
    for section in parser.sections():
        assert 'CELERY_SKIP_CHECKS="1"' in parser[section]["environment"]
        assert parser[section]["stopsignal"] == "TERM"
        assert parser[section]["stopasgroup"] == "false"
    assert "critical@%%h" in parser["program:celery_critical"]["command"]
    assert 'AUTOSCALE_KEEPALIVE="60"' in parser["program:celery_critical"]["environment"]


def test_beat_command_uses_future_last_run_scheduler():
    beat = RuntimeConfig.from_env(runtime_env()).supervisor_config().split("[program:beat]", 1)[1]
    assert f"--scheduler {BEAT_SCHEDULER}" in beat
    assert "django_celery_beat.schedulers.DatabaseScheduler" not in beat


def test_unknown_pool_is_rejected():
    with pytest.raises(ValueError):
        RuntimeConfig.from_env(runtime_env()).worker_args("typo")


def test_existing_specialized_workers_count_towards_total_budget():
    env = runtime_env(INSTALL_APPS="", CELERY_TOTAL_CONCURRENCY_LIMIT="13")
    with pytest.raises(ValueError, match="预算|总和"):
        RuntimeConfig.from_env(env)
    config = RuntimeConfig.from_env(env | {"CELERY_TOTAL_CONCURRENCY_LIMIT": "15"})
    assert config.maximum_concurrency == 14


@pytest.mark.parametrize("enabled", ["true", "false"])
def test_optional_workers_follow_installed_apps_and_preserve_existing_limits(enabled):
    env = runtime_env(ENABLE_CELERY=enabled, INSTALL_APPS=" monitor, job_mgmt ", JOB_CELERY_CONCURRENCY="3")
    config = RuntimeConfig.from_env(env)
    assert "--autoscale=3,1" in config.worker_args("job")
    assert "opspilot" not in config.supervisor_config()
    config = RuntimeConfig.from_env(env | {"INSTALL_APPS": "opspilot", "OPSPILOT_CELERY_CONCURRENCY": "3"})
    assert "--autoscale=3,1" in config.worker_args("opspilot")
    assert "-Q job " not in config.supervisor_config()


@pytest.mark.parametrize("configured,expected", [("1", 1), ("2", 2), ("3", 2)])
def test_render_capacity_never_adds_a_worker_or_changes_background_capacity(configured, expected):
    env = runtime_env(DASHBOARD_REPORT_RENDER_CONCURRENCY=configured)
    config = RuntimeConfig.from_env(env)
    assert render_concurrency(env) == expected
    assert len(config.pools) == 6
    assert "dashboard_report_render" in " ".join(config.worker_args("background"))
    assert "--autoscale=4,1" in config.worker_args("background")
    assert config.supervisor_config().count("dashboard_report_render") == 1
    assert config.maximum_concurrency == 14
    fallback = RuntimeConfig.from_env(env | {"ENABLE_CELERY": "false"})
    assert f"--autoscale={expected},1" in fallback.worker_args("dashboard-report-render")


def test_render_capacity_reads_worker_environment(monkeypatch):
    monkeypatch.delenv("DASHBOARD_REPORT_RENDER_CONCURRENCY", raising=False)
    assert render_concurrency() == 2
    monkeypatch.setenv("DASHBOARD_REPORT_RENDER_CONCURRENCY", "1")
    assert render_concurrency() == 1


def test_worker_recycling_applies_to_all_workers_and_not_beat():
    config = RuntimeConfig.from_env(runtime_env(CELERY_MAX_TASKS_PER_CHILD="42", CELERY_MAX_MEMORY_PER_CHILD="524288"))
    for pool in config.pools:
        args = config.worker_args(pool.name)
        assert "--max-tasks-per-child=42" in args
        assert "--max-memory-per-child=524288" in args
    assert "-per-child" not in config.supervisor_config().split("[program:beat]")[1]
