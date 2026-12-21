from django.apps import AppConfig


class OpspilotConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.opspilot"
    verbose_name = "opspilot management"

    def ready(self):
        from apps.opspilot.services.wiki.wiki_budget_service import load_wiki_budget_config

        load_wiki_budget_config(force_reload=True)
        import apps.opspilot.nats_api  # noqa

        # ready 里导入。模块顶层会在应用就绪前拉起模型，注册装饰器也只能执行一次。
        import apps.opspilot.nats_credential_refs  # noqa: F401
        import apps.opspilot.signals  # noqa: F401  # 注册信号处理器
        from apps.opspilot.memory.engines.local_engine import LocalMemoryEngine
        from apps.opspilot.memory.engines.registry import MemoryEngineRegistry

        MemoryEngineRegistry.register("local", LocalMemoryEngine)
