"""
统一初始化命令 - 在单个 Python 进程中执行所有初始化任务
避免多次启动 Python 进程，大幅提升启动速度
"""

import os
from pathlib import Path

from django.apps import apps as django_apps
from django.core.exceptions import MultipleObjectsReturned
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from apps.core.logger import logger, safe_exception_info
from apps.core.utils.loader import preload_language_cache

_ADMIN_PASSWORD_FILE_MAX_CHARS = 4096


class Command(BaseCommand):
    help = "批量执行初始化命令，根据 INSTALL_APPS 环境变量选择性初始化"

    def add_arguments(self, parser):
        parser.add_argument("--apps", type=str, default="", help="逗号分隔的应用列表，为空则初始化所有应用")
        parser.add_argument(
            "--continue-on-error",
            action="store_true",
            help="初始化失败时继续执行后续模块，并在末尾输出失败列表",
        )

    def handle(self, *args, **options):
        self._verify_critical_schema()

        apps = options["apps"].strip()
        continue_on_error = options["continue_on_error"]

        # 如果为空，初始化所有应用
        if not apps:
            apps_list = [
                "system_mgmt",
                "cmdb",
                "monitor",
                "node_mgmt",
                "alerts",
                "operation_analysis",
                "opspilot",
                "log",
                "mlops",
                "patch_mgmt",
                "workflow",
                "itsm",
            ]
        else:
            apps_list = [app.strip() for app in apps.split(",")]

        if not django_apps.is_installed("apps.itsm"):
            apps_list = [app for app in apps_list if app != "itsm"]

        self.stdout.write(self.style.SUCCESS(f"开始批量初始化，目标模块: {', '.join(apps_list)}"))

        # 预热语言缓存
        self._preload_language_cache()

        # 按模块执行初始化
        failed_apps = []
        for app in apps_list:
            try:
                if app == "system_mgmt":
                    self._init_system_mgmt()
                elif app == "cmdb":
                    self._init_cmdb()
                elif app == "console_mgmt":
                    self._init_console_mgmt()
                elif app == "monitor":
                    self._init_monitor()
                elif app == "node_mgmt":
                    self._init_node_mgmt()
                elif app == "alerts":
                    self._init_alerts()
                elif app == "operation_analysis":
                    self._init_operation_analysis()
                elif app == "opspilot":
                    self._init_opspilot()
                elif app == "log":
                    self._init_log()
                elif app == "mlops":
                    self._init_mlops()
                elif app == "patch_mgmt":
                    self._init_patch_mgmt()
                elif app == "workflow":
                    self._init_workflow()
                elif app == "itsm":
                    self._init_itsm()
                else:
                    self.stdout.write(self.style.WARNING(f"未知模块: {app}"))
            except Exception as e:
                self.stdout.write(self.style.ERROR(f"初始化 {app} 失败: {str(e)}"))
                if not continue_on_error:
                    raise
                failed_apps.append((app, str(e)))
                continue

        if failed_apps:
            failed_summary = "; ".join(f"{app}: {error}" for app, error in failed_apps)
            self.stdout.write(self.style.WARNING(f"批量初始化完成，失败模块: {failed_summary}"))
            return

        self.stdout.write(self.style.SUCCESS("批量初始化完成"))

    @staticmethod
    def _verify_critical_schema():
        """确保被权限读写链路硬依赖的表已完成迁移。"""
        try:
            permission_version_model = django_apps.get_model("system_mgmt", "UserPermissionVersion")
        except LookupError as error:
            raise RuntimeError("关键应用 system_mgmt 未安装，无法启动权限服务") from error
        permission_version_model.objects.values_list("id", flat=True).first()

    def _init_system_mgmt(self):
        """系统管理资源初始化"""
        self.stdout.write("系统管理资源初始化...")
        call_command("cleanup_opspilot_legacy_knowledge_menus")
        call_command("init_realm_resource")
        call_command("init_login_settings")
        self._bootstrap_admin()
        call_command("init_custom_menu")
        call_command("init_bk_login_settings")
        call_command("clean_group_data")
        try:
            call_command("init_notification_tags")
        except Exception as error:  # noqa: BLE001 - 非关键可重建数据不得阻断启动
            logger.warning(
                "event=notification_tag_init_failed failed_stage=init_notification_tags error_type=%s",
                type(error).__name__,
                exc_info=safe_exception_info(error),
            )
            self.stdout.write(self.style.WARNING(f"通知渠道标签初始化跳过（{type(error).__name__}），可运行 init_notification_tags 重试"))

    def _bootstrap_admin(self) -> None:
        migrate_existing_password = self._should_migrate_admin_password()
        with transaction.atomic():
            if not (self._any_admin_username_exists() and not migrate_existing_password):
                admin_password = self._get_admin_password()
                call_command(
                    "create_user",
                    "admin",
                    admin_password,
                    email="admin@bklite.net",
                    is_superuser=True,
                    update_existing_password=migrate_existing_password,
                )
        self._ensure_admin_runtime_user()

    def _ensure_admin_runtime_user(self) -> None:
        """补齐默认域 admin 的 AUTH_USER_MODEL 行。失败不得回滚或阻断初始化。"""
        try:
            self._create_admin_runtime_user()
        except Exception as error:  # noqa: BLE001 - 运行时账号可在首次登录补齐，不得阻断启动
            logger.warning(
                "event=admin_runtime_user_init_failed failed_stage=ensure_admin_runtime_user error_type=%s",
                type(error).__name__,
                exc_info=safe_exception_info(error),
            )
            self.stdout.write(self.style.WARNING(f"默认域 admin 运行时账号初始化跳过（{type(error).__name__}），首次登录后仍可自动补齐"))

    @staticmethod
    def _create_admin_runtime_user() -> None:
        from apps.base.models.user import User as BaseUser
        from apps.system_mgmt.models import User as SystemUser

        sys_user = SystemUser.objects.filter(username="admin", domain="domain.com").first()
        if sys_user is None:
            return
        defaults = {
            "email": sys_user.email or "admin@bklite.net",
            "is_superuser": True,
            "is_staff": True,
            "is_active": True,
        }
        try:
            BaseUser._default_manager.get_or_create(
                username="admin",
                domain="domain.com",
                defaults=defaults,
            )
        except IntegrityError:
            if BaseUser._default_manager.filter(username="admin", domain="domain.com").exists():
                return
            raise
        except MultipleObjectsReturned:
            return

    @staticmethod
    def _any_admin_username_exists() -> bool:
        user_model = django_apps.get_model("system_mgmt", "User")
        # create_user 历史上对任意域的同名用户均 no-op；这里保持同一存量判定，
        # 避免仅有外域 admin 的合法升级环境被新 Secret 门禁意外阻断。
        # 不用 exists()：它带 LIMIT 1，达梦不支持 FOR UPDATE 与 LIMIT 同用。
        return bool(user_model.objects.select_for_update().filter(username="admin").values_list("pk", flat=True))

    @staticmethod
    def _has_managed_admin_password() -> bool:
        return bool(os.getenv("BK_INIT_ADMIN_PASSWORD", "").strip() or os.getenv("BK_INIT_ADMIN_PASSWORD_FILE", "").strip())

    @staticmethod
    def _get_admin_password() -> str:
        admin_password = os.getenv("BK_INIT_ADMIN_PASSWORD", "").strip()
        if admin_password:
            return admin_password

        password_file = os.getenv("BK_INIT_ADMIN_PASSWORD_FILE", "").strip()
        if not password_file:
            logger.warning("未配置管理员引导凭据，按产品默认使用内置初始密码；请登录后尽快修改")
            return "password"
        try:
            with Path(password_file).open(encoding="utf-8") as file:
                password = file.read(_ADMIN_PASSWORD_FILE_MAX_CHARS + 1)
        except (OSError, UnicodeError) as error:
            raise CommandError(f"无法读取管理员密码 Secret 文件: {type(error).__name__}") from error
        if len(password) > _ADMIN_PASSWORD_FILE_MAX_CHARS:
            raise CommandError("管理员密码 Secret 文件内容过大")
        password = password.strip()
        if not password:
            raise CommandError("管理员密码 Secret 文件不能为空")
        return password

    @staticmethod
    def _should_migrate_admin_password() -> bool:
        value = os.getenv("BK_INIT_ADMIN_PASSWORD_MIGRATE_EXISTING", "").strip().lower()
        if value in {"", "false", "0", "no"}:
            return False
        if value in {"true", "1", "yes"}:
            if not Command._has_managed_admin_password():
                raise CommandError("迁移既有管理员密码必须配置 BK_INIT_ADMIN_PASSWORD 或 BK_INIT_ADMIN_PASSWORD_FILE")
            return True
        raise CommandError("BK_INIT_ADMIN_PASSWORD_MIGRATE_EXISTING 仅支持 true/false")

    def _init_cmdb(self):
        """CMDB资源初始化。种子哈希没变、一次性阶段已完成时不再执行对应命令。"""
        from apps.cmdb.services.startup_seed import (
            SEED_MODEL,
            SEED_OID,
            SEED_PORT,
            SEED_PROCESS,
            STAGE_COLLECT_TASK_TEAM,
            STAGE_FIELD_CONSTRAINTS,
            STAGE_FIELD_GROUPS,
            STAGE_MODEL_ORGANIZATION,
            mark_seed,
            mark_stage_complete,
            model_config_fingerprint,
            oid_fingerprint,
            port_catalog_fingerprint,
            process_catalog_fingerprint,
            repair_model_organization,
            seed_is_current,
            stage_completed,
            startup_step_succeeded,
        )

        self.stdout.write("CMDB资源初始化...")
        model_fingerprint = model_config_fingerprint()
        if not seed_is_current(SEED_MODEL, model_fingerprint):
            call_command("model_init", skip_seed_record=True)
            display_ready = call_command("init_display_fields", models_only=True)
            if startup_step_succeeded(display_ready):
                mark_seed(SEED_MODEL, model_fingerprint)
            else:
                self.stdout.write(self.style.WARNING("CMDB 展示字段定义未完成，下次启动会再导入模型种子"))
        if not stage_completed(STAGE_FIELD_GROUPS):
            if startup_step_succeeded(call_command("init_field_groups", missing_only=True)):
                mark_stage_complete(STAGE_FIELD_GROUPS)
        if not stage_completed(STAGE_FIELD_CONSTRAINTS):
            if startup_step_succeeded(call_command("migrate_field_constraints")):
                mark_stage_complete(STAGE_FIELD_CONSTRAINTS)
        if not stage_completed(STAGE_MODEL_ORGANIZATION):
            if repair_model_organization():
                mark_stage_complete(STAGE_MODEL_ORGANIZATION)
            else:
                self.stdout.write(self.style.WARNING("CMDB 模型组织修补未完成，下次启动会再执行"))
        if not stage_completed(STAGE_COLLECT_TASK_TEAM):
            call_command("update_collect_task_data")
            mark_stage_complete(STAGE_COLLECT_TASK_TEAM)
        oid_hash = oid_fingerprint()
        if not seed_is_current(SEED_OID, oid_hash):
            call_command("init_oid")
            mark_seed(SEED_OID, oid_hash)
        port_hash = port_catalog_fingerprint()
        if not seed_is_current(SEED_PORT, port_hash):
            call_command("init_port_fingerprint")
            mark_seed(SEED_PORT, port_hash)
        process_hash = process_catalog_fingerprint()
        if not seed_is_current(SEED_PROCESS, process_hash):
            call_command("init_process_fingerprint")
            mark_seed(SEED_PROCESS, process_hash)
        self._schedule_display_field_backfill()
        self._schedule_instance_shape_repair()
        call_command("reconcile_node_mgmt_sync")
        self._schedule_ci_context_rebuild()
        # UUID 存量清洗改为手工 manage.py；启动只拆除历史周期任务，禁止同步 --apply。
        try:
            from apps.cmdb.tasks.uuid_migration import disable_uuid_migration_periodic_task

            disable_uuid_migration_periodic_task()
            self.stdout.write("已停用 CMDB UUID 周期清洗（改为手工 migrate_cmdb_instance_uuid_runtime）")
        except Exception as exc:
            logger.warning("停用 CMDB UUID 周期清洗失败（不阻断启动）: %s", exc)
            self.stdout.write(self.style.WARNING(f"CMDB UUID 周期任务拆除跳过: {exc}"))

    def _schedule_display_field_backfill(self) -> None:
        """实例 _display 回填是可重建派生数据。启动期不扫实例；做完后不再投递。"""
        try:
            from apps.cmdb.tasks.display_field_backfill import (
                backfill_cmdb_display_fields,
                disable_display_field_backfill_periodic_task,
                display_backfill_pending,
            )

            disable_display_field_backfill_periodic_task()
            if not display_backfill_pending():
                self.stdout.write("CMDB 显示字段已回填，跳过投递")
                return
            try:
                backfill_cmdb_display_fields.delay(force=False)
            except Exception as exc:
                logger.warning(
                    "event=display_backfill_enqueue_failed failed_stage=enqueue error_type=%s",
                    type(exc).__name__,
                    exc_info=safe_exception_info(exc),
                )
                self.stdout.write(self.style.WARNING(f"CMDB 显示字段回填投递跳过（{type(exc).__name__}），下次启动会再投递"))
            else:
                self.stdout.write("已投递 CMDB 显示字段回填（一次性，不阻断启动）")
        except Exception as exc:
            logger.warning(
                "event=display_backfill_register_failed failed_stage=register error_type=%s",
                type(exc).__name__,
                exc_info=safe_exception_info(exc),
            )
            self.stdout.write(self.style.WARNING(f"CMDB 显示字段回填注册跳过: {type(exc).__name__}"))

    def _schedule_instance_shape_repair(self) -> None:
        """实例组织、标量改列表和变更过的唯一规则只在未完成时投递一次。"""
        try:
            from apps.cmdb.services.instance_shape_repair import instance_shape_repair_pending
            from apps.cmdb.tasks.instance_shape_repair import repair_cmdb_instance_shape

            if not instance_shape_repair_pending():
                self.stdout.write("CMDB 实例形态已完成，跳过清洗投递")
                return
            try:
                repair_cmdb_instance_shape.delay()
            except Exception as exc:
                logger.warning(
                    "event=instance_shape_repair_enqueue_failed failed_stage=enqueue error_type=%s",
                    type(exc).__name__,
                    exc_info=safe_exception_info(exc),
                )
                self.stdout.write(self.style.WARNING(f"CMDB 实例形态清洗投递跳过（{type(exc).__name__}），下次启动会再投递"))
            else:
                self.stdout.write("已投递 CMDB 实例形态清洗（一次性，不阻断启动）")
        except Exception as exc:
            logger.warning(
                "event=instance_shape_repair_register_failed failed_stage=register error_type=%s",
                type(exc).__name__,
                exc_info=safe_exception_info(exc),
            )
            self.stdout.write(self.style.WARNING(f"CMDB 实例形态清洗注册跳过: {type(exc).__name__}"))

    def _schedule_ci_context_rebuild(self) -> None:
        """ci_context 全量重摊是可重建投影，启动期只入队，不扫图。"""
        try:
            from apps.cmdb.tasks.ci_context import ensure_ci_context_rebuild_periodic_task, rebuild_ci_context_runtime

            task = ensure_ci_context_rebuild_periodic_task()
            if task is not None and not getattr(task, "enabled", True):
                self.stdout.write("CMDB ci_context 全量重摊已完成，跳过")
                return
            try:
                rebuild_ci_context_runtime.delay()
            except Exception as exc:
                logger.warning(
                    "event=ci_context_rebuild_enqueue_failed failed_stage=enqueue error_type=%s",
                    type(exc).__name__,
                    exc_info=safe_exception_info(exc),
                )
                self.stdout.write(self.style.WARNING(f"CMDB ci_context 全量重摊投递跳过（{type(exc).__name__}），周期任务会重试"))
            else:
                self.stdout.write("已注册 CMDB ci_context 全量重摊任务（异步收敛，不阻断启动）")
        except Exception as exc:
            logger.warning(
                "event=ci_context_rebuild_register_failed failed_stage=register error_type=%s",
                type(exc).__name__,
                exc_info=safe_exception_info(exc),
            )
            self.stdout.write(self.style.WARNING(f"CMDB ci_context 全量重摊注册跳过: {type(exc).__name__}"))

    def _init_console_mgmt(self):
        """控制台管理资源初始化"""
        self.stdout.write("控制台管理资源初始化...")
        # 如果有控制台管理相关的初始化命令，在这里添加

    def _init_monitor(self):
        """监控资源初始化"""
        self.stdout.write("初始化监控资源...")
        call_command("plugin_init")
        try:
            call_command("init_default_policy_groups")
        except Exception as error:  # noqa: BLE001 - 非关键可重建数据不得阻断启动
            logger.warning(
                "event=policy_group_default_init_failed failed_stage=init_default_policy_groups error_type=%s",
                type(error).__name__,
                exc_info=safe_exception_info(error),
            )
            self.stdout.write(self.style.WARNING(f"默认策略组初始化跳过（{type(error).__name__}），可运行 init_default_policy_groups 重试"))

    def _init_node_mgmt(self):
        """节点管理初始化"""
        self.stdout.write("初始化节点管理...")
        call_command("node_init")

    def _init_alerts(self):
        """告警系统资源初始化"""
        self.stdout.write("告警系统资源初始化...")
        call_command("init_alert_sources")
        call_command("init_alert_levels")
        call_command("init_system_settings")
        call_command("init_alert_rules")
        call_command("init_itsm_integration")
        call_command("backfill_alert_dimensions")
        call_command("backfill_event_default_team")

    def _init_operation_analysis(self):
        """运营分析系统资源初始化"""
        self.stdout.write("运营分析系统资源初始化...")
        try:
            call_command("init_default_namespace")
        except CommandError as error:
            self.stdout.write(self.style.WARNING(f"默认命名空间初始化跳过（{type(error).__name__}）: {error}"))
        call_command("init_default_groups")
        try:
            call_command("init_builtin_canvases")
        except Exception as error:
            # 内置画布/数据源是可重建的非关键资源，同步失败不应阻断服务启动。
            self.stdout.write(self.style.WARNING(f"内置画布与数据源同步跳过（{type(error).__name__}）: {error}"))

    def _init_opspilot(self):
        """OpsPilot资源初始化"""
        self.stdout.write("OpsPilot资源初始化...")
        call_command("init_skill_templates")
        call_command("parse_tools_yml")
        call_command("retire_kubernetes_data_collection")
        try:
            call_command("init_opspilot_credential_types")
        except Exception as error:  # noqa: BLE001 - 非关键可重建数据不得阻断启动
            self.stdout.write(self.style.WARNING(f"OpsPilot 凭据类型初始化跳过（{type(error).__name__}）: {error}"))
        try:
            call_command("init_skill_packages")
        except Exception as error:  # noqa: BLE001 - 非关键可重建数据不得阻断启动
            self.stdout.write(self.style.WARNING(f"内置技能包同步跳过（{type(error).__name__}）: {error}"))
        try:
            call_command("init_opspilot_builtin_openapi_token")
        except Exception as error:  # noqa: BLE001 - 非关键可重建数据不得阻断启动
            self.stdout.write(self.style.WARNING(f"OpsPilot 内置 OpenAPI 令牌初始化跳过（{type(error).__name__}）: {error}"))

    def _init_log(self):
        """日志模块初始化"""
        self.stdout.write("日志模块初始化...")
        call_command("log_init")

    def _init_mlops(self):
        """MLOPS资源初始化"""
        self.stdout.write("MLOPS资源初始化...")
        call_command("init_algorithm_config")
        try:
            call_command("init_builtin_timeseries")
        except Exception as error:  # noqa: BLE001 - 非关键可重建数据不得阻断启动
            logger.warning(
                "event=builtin_timeseries_init_failed failed_stage=init_builtin_timeseries error_type=%s error=%s",
                type(error).__name__,
                str(error),
                exc_info=safe_exception_info(error),
            )
            self.stdout.write(self.style.WARNING(f"预置时序发布初始化跳过（{type(error).__name__}），可运行 init_builtin_timeseries 重试"))
        try:
            call_command("init_builtin_log_clustering")
        except Exception as error:  # noqa: BLE001 - 非关键可重建数据不得阻断启动
            logger.warning(
                "event=builtin_log_clustering_init_failed failed_stage=init_builtin_log_clustering error_type=%s error=%s",
                type(error).__name__,
                str(error),
                exc_info=safe_exception_info(error),
            )
            self.stdout.write(self.style.WARNING(f"预置日志聚类发布初始化跳过（{type(error).__name__}），可运行 init_builtin_log_clustering 重试"))

    def _init_patch_mgmt(self):
        """补丁管理本地内置数据初始化。"""
        self.stdout.write("补丁管理资源初始化...")
        # 权限资源已由前序 system_mgmt 初始化创建；补丁专属迁移失败必须阻断启动。
        call_command("migrate_patch_settings_split")
        try:
            call_command("init_patch_sources")
        except Exception as error:  # noqa: BLE001 - 非关键可重建数据不得阻断启动
            logger.warning("内置补丁源初始化失败，可运行 init_patch_sources 重试", exc_info=True)
            self.stdout.write(self.style.WARNING(f"内置补丁源初始化跳过（{type(error).__name__}）: {error}"))

    def _init_itsm(self):
        self.stdout.write("ITSM 内置数据初始化...")
        for command in ("init_itsm", "init_itsm_itil"):
            try:
                call_command(command)
            except Exception as error:  # noqa: BLE001 - 内置数据可在运行期补装
                logger.warning(
                    "event=itsm_seed_failed failed_stage=%s error_type=%s",
                    command,
                    type(error).__name__,
                    exc_info=safe_exception_info(error),
                )
                self.stdout.write(self.style.WARNING(f"{command} 初始化跳过（{type(error).__name__}），可运行 batch_init --apps itsm 重试"))
                break

    def _init_workflow(self):
        """编排中心内置巡检流程（按团队幂等，失败不阻断启动）。"""
        self.stdout.write("编排中心内置流程初始化...")
        try:
            call_command("init_workflow_builtins", skip_conductor=True)
        except Exception as error:  # noqa: BLE001 - 非关键可重建数据不得阻断启动
            logger.warning("编排内置巡检初始化失败，可运行 init_workflow_builtins 重试", exc_info=True)
            self.stdout.write(self.style.WARNING(f"编排内置巡检初始化跳过（{type(error).__name__}）: {error}"))

    def _preload_language_cache(self):
        """预热语言缓存"""
        self.stdout.write("预热语言缓存...")
        try:
            result = preload_language_cache()
            self.stdout.write(self.style.SUCCESS(f"语言缓存预热完成: {len(result['loaded'])} 已加载, {len(result['skipped'])} 已跳过, {len(result['failed'])} 失败"))
        except Exception as e:
            self.stdout.write(self.style.WARNING(f"语言缓存预热失败: {str(e)}"))
