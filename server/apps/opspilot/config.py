import os

from celery.schedules import crontab

from apps.core.celery_schedule import beat_crontab

# BOT 环境变量
KUBE_NAMESPACE = os.getenv("KUBE_NAMESPACE", "lite")
MUNCHKIN_BASE_URL = os.getenv("MUNCHKIN_BASE_URL", "http://munchkin")

CONVERSATION_MQ_HOST = os.getenv("CONVERSATION_MQ_HOST", "rabbitmq.ops-pilot")
CONVERSATION_MQ_PORT = int(os.getenv("CONVERSATION_MQ_PORT", 5672))
CONVERSATION_MQ_USER = os.getenv("CONVERSATION_MQ_USER", "admin")
CONVERSATION_MQ_PASSWORD = os.getenv("CONVERSATION_MQ_PASSWORD", "password")
CONVERSATION_DOCKER_NETWORK = os.getenv("CONVERSATION_DOCKER_NETWORK", "bklite-prod")

# MINIO 配置 - 注意：不要覆盖全局配置，桶配置统一在 config/components/minio.py 中管理
# 如需添加 opspilot 专用桶，请在 config/components/minio.py 中添加


KUBE_CONFIG_FILE = os.getenv("KUBE_CONFIG_FILE", "")
OPSPILOT_WEB_URL = os.getenv("OPSPILOT_WEB_URL", "https://ops-pilot.canway.net/")

# 运行时环境配置，kubernetes 或 docker
PILOT_RUNTIME = os.getenv("PILOT_RUNTIME", "kubernetes")
LAB_RUNTIME = os.getenv("LAB_RUNTIME", "kubernetes")

LOGIN_URL = os.getenv("LOGIN_URL", "http://bklite-server:8000/api/v1/core/api/login/")


CELERY_BEAT_SCHEDULE = {
    "cleanup-expired-workflow-attachments": {
        "task": "apps.opspilot.tasks.cleanup_expired_workflow_attachments_task",
        "schedule": crontab(hour=3, minute=0),
    },
    "cleanup-chat-attachments": {
        "task": "apps.opspilot.tasks.cleanup_chat_attachments_task",
        "schedule": crontab(minute=0),
    },
    "recover-opspilot-conversation-runs": {
        "task": "apps.opspilot.tasks.recover_conversation_runs",
        "schedule": beat_crontab(minute="*"),
    },
    "scan-opspilot-job-watches": {
        "task": "apps.opspilot.tasks.scan_opspilot_job_watches",
        "schedule": beat_crontab(minute="*"),
    },
    "cleanup-opspilot-job-staged-files": {
        "task": "apps.opspilot.tasks.cleanup_opspilot_job_staged_files",
        "schedule": beat_crontab(minute="15"),
    },
    "flush-pending-memory-write-cache": {
        "task": "apps.opspilot.tasks.flush_all_pending_memory_write_cache",
        "schedule": crontab(hour=0, minute=0),
    },
    "flush-idle-skill-conversation-memory": {
        "task": "apps.opspilot.tasks.flush_idle_skill_conversation_memory",
        "schedule": crontab(hour=0, minute=0),
    },
    "wiki-refresh-web-materials": {
        "task": "apps.opspilot.tasks.wiki_refresh_web_materials_task",
        "schedule": crontab(hour=4, minute=0),
    },
}
