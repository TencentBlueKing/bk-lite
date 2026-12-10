"""公共部署配置：拒绝无界扩容，消费者及启动命令保持一致。"""

import configparser

import pytest

from apps.core.celery_runtime.config import BEAT_SCHEDULER, RuntimeConfig

pytestmark = pytest.mark.unit


def runtime_env(**overrides):
    env = {"ENABLE_CELERY": "true", "INSTALL_APPS": "", "CELERY_TOTAL_CONCURRENCY_LIMIT": "17"}
    for pool, maximum in (("CRITICAL", 2), ("NOTIFICATION", 2), ("STATE", 2), ("BACKGROUND", 4)):
        env[f"CELERY_{pool}_MIN"] = "1"
        env[f"CELERY_{pool}_MAX"] = str(maximum)
    return env | overrides


def test_four_consumers_have_independent_bounded_capacity():
    config = RuntimeConfig.from_env(runtime_env())
    commands = [config.worker_args(pool.name) for pool in config.pools]
    assert [c[c.index("-Q") + 1] for c in commands] == ["critical", "notification", "state", "background,celery,job"]
    assert all("--autoscale=2,1" in c for c in commands[:3])
    assert "--autoscale=4,1" in commands[3]
    assert config.maximum_concurrency == 17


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
        {"ENABLE_CELERY": "tru"},
    ],
)
def test_invalid_or_over_budget_configuration_fails_before_start(overrides):
    with pytest.raises(ValueError):
        RuntimeConfig.from_env(runtime_env(**overrides))


def test_budget_counts_all_replicas_at_maximum():
    config = RuntimeConfig.from_env(runtime_env(CELERY_WORKER_REPLICAS="2", CELERY_TOTAL_CONCURRENCY_LIMIT="34", CELERY_RUN_BEAT="false"))
    assert config.maximum_concurrency == 34
    assert "[program:beat]" not in config.supervisor_config()


def test_multiple_replicas_require_explicit_beat_owner():
    with pytest.raises(ValueError, match="CELERY_RUN_BEAT"):
        RuntimeConfig.from_env(runtime_env(CELERY_WORKER_REPLICAS="2", CELERY_TOTAL_CONCURRENCY_LIMIT="34"))


def test_missing_budget_uses_fixed_limit_and_still_rejects_excess_capacity():
    env = runtime_env()
    del env["CELERY_TOTAL_CONCURRENCY_LIMIT"]
    assert RuntimeConfig.from_env(env).total_limit == 17
    env["CELERY_BACKGROUND_MAX"] = "5"
    with pytest.raises(ValueError, match="CELERY_TOTAL_CONCURRENCY_LIMIT"):
        RuntimeConfig.from_env(env)


def test_enabled_celery_starts_with_bounded_defaults():
    config = RuntimeConfig.from_env({"ENABLE_CELERY": "true"})
    assert [(pool.name, pool.minimum, pool.maximum) for pool in config.pools] == [
        ("critical", 1, 2),
        ("notification", 1, 2),
        ("state", 1, 2),
        ("background", 1, 4),
    ]
    assert config.maximum_concurrency == config.total_limit == 17
    assert config.supervisor_config().count("[program:") == 5


def test_partial_overrides_preserve_defaults_and_budget():
    config = RuntimeConfig.from_env({"ENABLE_CELERY": "true", "CELERY_CRITICAL_MAX": "3", "CELERY_TOTAL_CONCURRENCY_LIMIT": "18"})
    assert "--autoscale=3,1" in config.worker_args("critical")
    assert "--autoscale=4,1" in config.worker_args("background")
    assert config.maximum_concurrency == 18


@pytest.mark.parametrize("legacy", ["2", "100"])
def test_legacy_concurrency_does_not_block_or_expand_new_workers(legacy, caplog):
    config = RuntimeConfig.from_env({"ENABLE_CELERY": "true", "CELERY_CONCURRENCY": legacy})
    assert config.maximum_concurrency == 17
    assert "CELERY_CONCURRENCY" in caplog.text
    assert "忽略" in caplog.text


def test_disabled_celery_needs_no_capacity_and_generates_no_programs():
    config = RuntimeConfig.from_env({"ENABLE_CELERY": "false"})
    assert config.pools == ()
    assert "[program:" not in config.supervisor_config()
    with pytest.raises(ValueError):
        config.worker_args("critical")


def test_supervisor_has_only_four_workers_and_one_beat():
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(RuntimeConfig.from_env(runtime_env()).supervisor_config())
    assert set(parser.sections()) == {
        "program:celery_critical",
        "program:celery_notification",
        "program:celery_state",
        "program:celery_background",
        "program:beat",
    }
    for section in parser.sections():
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
    env = runtime_env(INSTALL_APPS="", CELERY_TOTAL_CONCURRENCY_LIMIT="14")
    with pytest.raises(ValueError, match="预算|总和"):
        RuntimeConfig.from_env(env)
    config = RuntimeConfig.from_env(env | {"CELERY_TOTAL_CONCURRENCY_LIMIT": "17"})
    assert config.maximum_concurrency == 17


def test_job_worker_capacity_follows_installed_apps():
    env = runtime_env(INSTALL_APPS="job_mgmt", JOB_CELERY_CONCURRENCY="3")
    assert {p.name: p.maximum for p in RuntimeConfig.from_env(env).dedicated}["job"] == 3
    assert "job" not in {p.name for p in RuntimeConfig.from_env(env | {"INSTALL_APPS": "itsm"}).dedicated}
