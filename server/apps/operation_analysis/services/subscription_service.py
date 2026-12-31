from copy import deepcopy

from django.db import DatabaseError, OperationalError, transaction
from django.db.models import F
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError

from apps.core.logger import operation_analysis_logger as logger
from apps.core.utils.projection import pick_attrs
from apps.core.utils.team_utils import get_current_team
from apps.operation_analysis.models.models import Dashboard
from apps.operation_analysis.models.subscription_models import DashboardReportExecution, DashboardReportSubscription
from apps.operation_analysis.services.filter_snapshot import normalize_applied_filter_values
from apps.operation_analysis.services.schedule_calculator import ScheduleSpec, next_run, validate_iana_timezone
from apps.operation_analysis.services.user_messages import oa_message
from apps.system_mgmt.models import Channel

SCHEDULE_FIELDS = frozenset(
    {
        "schedule_type",
        "schedule_hour",
        "schedule_minute",
        "schedule_weekday",
        "schedule_day_of_month",
        "timezone",
    }
)

TERMINATION_REASON_DASHBOARD_DELETED = "dashboard_deleted"


class SubscriptionRevisionConflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_code = "subscription_revision_conflict"

    def __init__(self, detail=None, code=None):
        if detail is None:
            detail = oa_message("messages.sub_revision_conflict", "订阅已被其他请求修改，请刷新后重试")
        super().__init__(detail, code)


class DashboardSubscriptionService:
    @staticmethod
    def require_current_team_id(request) -> int:
        try:
            return int(get_current_team(request))
        except (TypeError, ValueError) as exc:
            raise ValidationError({"team": oa_message("messages.subscription_team_required", "必须指定当前组织")}) from exc

    @staticmethod
    def can_view_dashboard(request, dashboard: Dashboard) -> bool:
        from apps.operation_analysis.services.canvas_report.permissions import can_view_canvas
        from apps.operation_analysis.services.canvas_report.types import RESOURCE_TYPE_DASHBOARD

        return can_view_canvas(
            request,
            RESOURCE_TYPE_DASHBOARD,
            dashboard.id,
        )

    @classmethod
    def require_dashboard_view(cls, request, dashboard: Dashboard) -> None:
        if not cls.can_view_dashboard(request, dashboard):
            raise PermissionDenied(oa_message("messages.dashboard_view_denied", "无权查看该仪表盘"))

    @classmethod
    def can_view_resource(
        cls,
        request,
        resource_type: str,
        resource_id: int,
    ) -> bool:
        """统一画布查看入口。

        Dashboard 仍经 can_view_dashboard，以保留 MVP 测试缝与既有错误语义；
        其他类型一律走 can_view_canvas → Adapter → ViewSet。
        """
        from apps.operation_analysis.services.canvas_report.permissions import can_view_canvas
        from apps.operation_analysis.services.canvas_report.types import RESOURCE_TYPE_DASHBOARD

        if resource_type == RESOURCE_TYPE_DASHBOARD:
            try:
                dashboard = Dashboard.objects.get(pk=resource_id)
            except Dashboard.DoesNotExist:
                return False
            return cls.can_view_dashboard(request, dashboard)
        return can_view_canvas(request, resource_type, resource_id)

    @classmethod
    def require_canvas_view(
        cls,
        request,
        resource_type: str,
        resource_id: int | None,
        *,
        missing_message: str | None = None,
        denied_message: str | None = None,
    ) -> None:
        from apps.operation_analysis.services.canvas_report.permissions import canvas_resource_exists

        if missing_message is None:
            missing_message = oa_message("messages.canvas_missing_action", "源画布已不存在，不能执行该操作")
        if denied_message is None:
            denied_message = oa_message("messages.canvas_view_denied", "无权查看该画布")
        if resource_id is None or not canvas_resource_exists(resource_type, resource_id):
            raise PermissionDenied(missing_message)
        if not cls.can_view_resource(request, resource_type, resource_id):
            raise PermissionDenied(denied_message)

    @classmethod
    def scan_resource_datasources(
        cls,
        request,
        *,
        resource_type: str,
        resource,
    ) -> None:
        """创建/恢复订阅时复核画布引用的数据源仍存在。

        不叠加数据源数据权限规则。瞬时网络/DB 错误允许保存并记 warning。
        不发起真实业务查询。复用 Adapter widget→datasource 解析。
        """
        from apps.operation_analysis.models.datasource_models import DataSourceAPIModel
        from apps.operation_analysis.services.canvas_report.registry import get_canvas_report_adapter

        resource_id = getattr(resource, "id", None)
        try:
            adapter = get_canvas_report_adapter(resource_type)
            manifest = adapter.build_manifest(resource)
            ds_ids = {entry["datasource_id"] for entry in manifest if entry.get("datasource_id") is not None}
            if not ds_ids:
                return

            found = {ds.id: ds for ds in DataSourceAPIModel.objects.filter(id__in=ds_ids)}
        except (OperationalError, DatabaseError, ConnectionError, TimeoutError) as exc:
            logger.warning(
                "创建期 DataSource 扫描瞬时失败，允许保存: " "resource_type=%s resource_id=%s err=%s",
                resource_type,
                resource_id,
                type(exc).__name__,
            )
            return

        missing = sorted(ds_ids - set(found))
        if missing:
            raise ValidationError(
                {"resource_id": oa_message("messages.referenced_datasource_missing", "画布引用的数据源不存在: {ids}", ids=", ".join(map(str, missing)))}
            )

    @classmethod
    def scan_dashboard_datasources(cls, request, dashboard: Dashboard) -> None:
        from apps.operation_analysis.services.canvas_report.types import RESOURCE_TYPE_DASHBOARD

        cls.scan_resource_datasources(
            request,
            resource_type=RESOURCE_TYPE_DASHBOARD,
            resource=dashboard,
        )

    @classmethod
    def build_filter_config(
        cls,
        *,
        filter_definitions,
        applied_filter_values,
        existing_config: dict | None = None,
        dashboard: Dashboard | None = None,
    ) -> dict:
        config = deepcopy(existing_config or {})
        definitions = filter_definitions
        if definitions is None and dashboard is not None:
            definitions = dashboard.filters
        snapshot = normalize_applied_filter_values(
            applied_filter_values if applied_filter_values is not None else {},
            definitions,
        )
        config["filter_snapshot"] = snapshot
        return config

    @classmethod
    def validate_email_channel(
        cls,
        request,
        channel: Channel | None,
        *,
        required_team_id: int | None = None,
    ) -> None:
        if channel is None:
            raise ValidationError({"email_channel": oa_message("messages.email_channel_required", "报告订阅必须指定邮件通道")})
        if channel.channel_type != "email":
            raise ValidationError({"email_channel": oa_message("messages.email_channel_type", "所选通道不是邮件类型")})
        current_team_id = cls.require_current_team_id(request)
        resolved_team_id = required_team_id or current_team_id
        if not getattr(request.user, "is_superuser", False) and current_team_id != resolved_team_id:
            raise ValidationError({"email_channel": oa_message("messages.email_channel_org", "只能在订阅所属组织内修改邮件通道")})
        if resolved_team_id not in (channel.team or []):
            raise ValidationError({"email_channel": oa_message("messages.email_channel_denied", "无权使用该邮件通道")})

    @classmethod
    def build_schedule_spec(
        cls,
        *,
        schedule_type: str | None,
        schedule_hour: int | None,
        schedule_minute: int | None,
        schedule_weekday: int | None,
        schedule_day_of_month: int | None,
    ) -> ScheduleSpec | None:
        if schedule_type is None:
            return None
        if schedule_hour is None or schedule_minute is None:
            raise ValidationError({"schedule_hour": oa_message("messages.schedule_time_required", "已配置调度时必须指定时分")})
        return ScheduleSpec(
            schedule_type=schedule_type,
            hour=schedule_hour,
            minute=schedule_minute,
            weekday=schedule_weekday,
            day_of_month=schedule_day_of_month,
        )

    @classmethod
    def compute_next_run_at(
        cls,
        *,
        schedule_type: str | None,
        schedule_hour: int | None,
        schedule_minute: int | None,
        schedule_weekday: int | None,
        schedule_day_of_month: int | None,
        timezone_name: str | None,
        after=None,
    ):
        spec = cls.build_schedule_spec(
            schedule_type=schedule_type,
            schedule_hour=schedule_hour,
            schedule_minute=schedule_minute,
            schedule_weekday=schedule_weekday,
            schedule_day_of_month=schedule_day_of_month,
        )
        if spec is None:
            return None
        if not timezone_name:
            raise ValidationError({"timezone": oa_message("messages.timezone_required", "已配置调度时必须指定 IANA 时区")})
        try:
            tz = validate_iana_timezone(timezone_name)
            spec.validate()
        except ValueError as exc:
            raise ValidationError({"schedule_type": str(exc)}) from exc
        result = next_run(spec, tz, after=after or timezone.now())
        return result.utc

    @classmethod
    def _schedule_values_from_instance(cls, subscription: DashboardReportSubscription) -> dict:
        return pick_attrs(
            subscription, "schedule_type", "schedule_hour", "schedule_minute", "schedule_weekday", "schedule_day_of_month",
            "timezone",
        )

    @classmethod
    def _merge_schedule_values(
        cls,
        subscription: DashboardReportSubscription | None,
        validated_data: dict,
    ) -> dict:
        base = (
            cls._schedule_values_from_instance(subscription)
            if subscription is not None
            else {
                "schedule_type": None,
                "schedule_hour": None,
                "schedule_minute": None,
                "schedule_weekday": None,
                "schedule_day_of_month": None,
                "timezone": None,
            }
        )
        for field in SCHEDULE_FIELDS:
            if field in validated_data:
                base[field] = validated_data[field]
        return base

    @classmethod
    def _schedule_changed(
        cls,
        subscription: DashboardReportSubscription,
        validated_data: dict,
    ) -> bool:
        current = cls._schedule_values_from_instance(subscription)
        for field in SCHEDULE_FIELDS:
            if field in validated_data and validated_data[field] != current[field]:
                return True
        return False

    @classmethod
    def create(cls, request, serializer) -> DashboardReportSubscription:
        from apps.operation_analysis.services.canvas_report.registry import get_canvas_report_adapter
        from apps.operation_analysis.services.canvas_report.types import RESOURCE_TYPE_DASHBOARD

        resource_type = serializer.validated_data.get("resource_type") or RESOURCE_TYPE_DASHBOARD
        resource_id = serializer.validated_data.get("resource_id")
        if resource_id is None and serializer.validated_data.get("dashboard"):
            resource_id = serializer.validated_data["dashboard"].id
        adapter = get_canvas_report_adapter(resource_type)
        cls.require_canvas_view(
            request,
            resource_type,
            resource_id,
            missing_message=oa_message("messages.subscription_source_missing_create", "源画布已不存在，不能创建该订阅"),
            denied_message=(
                oa_message("messages.dashboard_view_denied", "无权查看该仪表盘")
                if resource_type == RESOURCE_TYPE_DASHBOARD
                else oa_message("messages.canvas_view_denied", "无权查看该画布")
            ),
        )
        from django.core.exceptions import ObjectDoesNotExist

        try:
            resource = adapter.load_resource(resource_id)
        except ObjectDoesNotExist as exc:
            # 与 require_canvas_view 之间的竞态或 Adapter 加载失败：不得泄漏为 500
            raise PermissionDenied(oa_message("messages.subscription_source_missing_create", "源画布已不存在，不能创建该订阅")) from exc
        cls.validate_email_channel(
            request,
            serializer.validated_data.get("email_channel"),
        )
        applied = serializer.validated_data.pop("applied_filter_values", {})
        cls.scan_resource_datasources(
            request,
            resource_type=resource_type,
            resource=resource,
        )
        schedule = cls._merge_schedule_values(None, serializer.validated_data)
        next_run_at = cls.compute_next_run_at(
            schedule_type=schedule["schedule_type"],
            schedule_hour=schedule["schedule_hour"],
            schedule_minute=schedule["schedule_minute"],
            schedule_weekday=schedule["schedule_weekday"],
            schedule_day_of_month=schedule["schedule_day_of_month"],
            timezone_name=schedule["timezone"],
        )
        config = cls.build_filter_config(
            filter_definitions=adapter.load_filters(resource),
            applied_filter_values=applied,
        )
        return serializer.save(
            creator=request.user.username,
            creator_domain=request.user.domain,
            team_id=cls.require_current_team_id(request),
            next_run_at=next_run_at,
            version=1,
            config=config,
        )

    @classmethod
    def update(
        cls,
        request,
        subscription: DashboardReportSubscription,
        serializer,
    ) -> DashboardReportSubscription:
        if (subscription.creator != request.user.username or subscription.creator_domain != request.user.domain) and not getattr(
            request.user, "is_superuser", False
        ):
            raise PermissionDenied(oa_message("messages.subscription_owner_only_update", "只能修改自己的报告订阅"))
        if subscription.deleted_at is not None:
            raise PermissionDenied(oa_message("messages.subscription_deleted_immutable", "已删除的报告订阅不可修改"))
        if subscription.status == DashboardReportSubscription.Status.TERMINATED:
            raise ValidationError({"status": oa_message("messages.subscription_terminated", "已终止的报告订阅不可修改或恢复")})
        if subscription.resource_id is None and subscription.dashboard is None:
            raise PermissionDenied(oa_message("messages.subscription_source_missing_update", "源画布已不存在，不能修改该订阅"))

        from apps.operation_analysis.services.canvas_report.registry import get_canvas_report_adapter
        from apps.operation_analysis.services.canvas_report.types import RESOURCE_TYPE_DASHBOARD

        resource_type = subscription.resource_type or RESOURCE_TYPE_DASHBOARD
        resource_id = subscription.resource_id if subscription.resource_id is not None else subscription.dashboard_id

        requested_fields = set(serializer.validated_data)
        pause_only = (
            subscription.status == DashboardReportSubscription.Status.ACTIVE
            and serializer.validated_data.get("status") == DashboardReportSubscription.Status.PAUSED
            and requested_fields <= {"status", "revision", "version"}
        )
        if not pause_only:
            cls.require_canvas_view(
                request,
                resource_type,
                resource_id,
                missing_message=oa_message("messages.subscription_source_missing_update", "源画布已不存在，不能修改该订阅"),
                denied_message=(
                    oa_message("messages.dashboard_view_denied", "无权查看该仪表盘")
                    if resource_type == RESOURCE_TYPE_DASHBOARD
                    else oa_message("messages.canvas_view_denied", "无权查看该画布")
                ),
            )
            cls.validate_email_channel(
                request,
                serializer.validated_data.get(
                    "email_channel",
                    subscription.email_channel,
                ),
                required_team_id=subscription.team_id,
            )

        expected_revision = serializer.validated_data.pop("revision", None)
        expected_version = serializer.validated_data.pop("version", None)
        applied_provided = "applied_filter_values" in serializer.validated_data
        applied = serializer.validated_data.pop("applied_filter_values", None)
        schedule_changed = cls._schedule_changed(subscription, serializer.validated_data)
        if schedule_changed:
            if expected_version is not None and expected_version != subscription.version:
                raise ValidationError({"version": oa_message("messages.schedule_version_conflict", "调度配置版本冲突，请刷新后重试")})

        new_status = serializer.validated_data.get("status", subscription.status)
        pausing = subscription.status == DashboardReportSubscription.Status.ACTIVE and new_status == DashboardReportSubscription.Status.PAUSED
        resuming = subscription.status == DashboardReportSubscription.Status.PAUSED and new_status == DashboardReportSubscription.Status.ACTIVE

        # 恢复订阅时复核引用数据源仍存在；不叠加数据源数据权限规则。
        if resuming:
            adapter = get_canvas_report_adapter(resource_type)
            resource = adapter.load_resource(resource_id)
            cls.scan_resource_datasources(
                request,
                resource_type=resource_type,
                resource=resource,
            )

        schedule = cls._merge_schedule_values(subscription, serializer.validated_data)
        extra = {}
        if schedule_changed:
            extra["next_run_at"] = cls.compute_next_run_at(
                schedule_type=schedule["schedule_type"],
                schedule_hour=schedule["schedule_hour"],
                schedule_minute=schedule["schedule_minute"],
                schedule_weekday=schedule["schedule_weekday"],
                schedule_day_of_month=schedule["schedule_day_of_month"],
                timezone_name=schedule["timezone"],
            )
            extra["version"] = subscription.version + 1
        elif resuming and schedule["schedule_type"] is not None:
            # 恢复：从恢复时刻重算未来计划，不递增 schedule version，不立即发送
            extra["next_run_at"] = cls.compute_next_run_at(
                schedule_type=schedule["schedule_type"],
                schedule_hour=schedule["schedule_hour"],
                schedule_minute=schedule["schedule_minute"],
                schedule_weekday=schedule["schedule_weekday"],
                schedule_day_of_month=schedule["schedule_day_of_month"],
                timezone_name=schedule["timezone"],
            )

        if pausing or resuming:
            extra["last_lifecycle_action"] = (
                DashboardReportSubscription.LifecycleAction.PAUSE if pausing else DashboardReportSubscription.LifecycleAction.RESUME
            )
            extra["last_lifecycle_actor"] = request.user.username
            extra["last_lifecycle_actor_domain"] = request.user.domain
            extra["last_lifecycle_at"] = timezone.now()

        if applied_provided:
            adapter = get_canvas_report_adapter(resource_type)
            resource = adapter.load_resource(resource_id)
            extra["config"] = cls.build_filter_config(
                filter_definitions=adapter.load_filters(resource),
                applied_filter_values=applied,
                existing_config=subscription.config,
            )

        update_values = dict(serializer.validated_data)
        update_values.update(extra)
        normalized_updates = {}
        for field_name, value in update_values.items():
            field = DashboardReportSubscription._meta.get_field(field_name)
            if field.is_relation:
                normalized_updates[field.attname] = value.pk if value is not None else None
            else:
                normalized_updates[field_name] = value
        normalized_updates["revision"] = F("revision") + 1
        normalized_updates["updated_at"] = timezone.now()
        updated = DashboardReportSubscription.all_objects.filter(
            pk=subscription.pk,
            revision=expected_revision,
            deleted_at__isnull=True,
        ).update(**normalized_updates)
        if updated != 1:
            raise SubscriptionRevisionConflict
        subscription.refresh_from_db()
        serializer.instance = subscription
        return subscription

    @classmethod
    @transaction.atomic
    def soft_delete(
        cls,
        request,
        subscription: DashboardReportSubscription,
    ) -> DashboardReportSubscription:
        """逻辑删除 Subscription；不取消已有 pending/running Execution。"""
        locked = DashboardReportSubscription.all_objects.get(pk=subscription.pk)
        if (locked.creator != request.user.username or locked.creator_domain != request.user.domain) and not getattr(
            request.user, "is_superuser", False
        ):
            raise PermissionDenied(oa_message("messages.subscription_owner_only_delete", "只能删除自己的报告订阅"))
        if locked.deleted_at is not None:
            return locked

        now = timezone.now()
        try:
            expected_revision = int(request.query_params.get("revision", ""))
        except (TypeError, ValueError) as exc:
            raise ValidationError({"revision": oa_message("messages.subscription_revision_required", "删除订阅必须携带当前 revision")}) from exc
        updated = DashboardReportSubscription.all_objects.filter(
            pk=locked.pk,
            revision=expected_revision,
            deleted_at__isnull=True,
        ).update(
            deleted_at=now,
            deleted_by=request.user.username,
            deleted_by_domain=request.user.domain,
            revision=F("revision") + 1,
            updated_at=now,
        )
        if updated != 1:
            raise SubscriptionRevisionConflict
        locked.refresh_from_db()
        return locked

    @classmethod
    @transaction.atomic
    def terminate_for_resource_deletion(
        cls,
        *,
        resource_type: str,
        resource_id: int,
        actor: str,
        actor_domain: str = "",
        reason: str,
    ) -> int:
        """画布删除前终止关联未删除订阅，并标记在途 Execution。"""
        now = timezone.now()
        subscriptions = list(
            DashboardReportSubscription.all_objects.select_for_update()
            .filter(
                resource_type=resource_type,
                resource_id=resource_id,
                deleted_at__isnull=True,
            )
            .exclude(status=DashboardReportSubscription.Status.TERMINATED)
        )
        if not subscriptions:
            return 0

        subscription_ids = [item.pk for item in subscriptions]
        in_flight = (
            DashboardReportExecution.Status.PENDING,
            DashboardReportExecution.Status.RUNNING,
        )
        DashboardReportExecution.objects.filter(
            subscription_id__in=subscription_ids,
            status__in=in_flight,
        ).update(source_canvas_deleted_during_execution=True)

        DashboardReportSubscription.all_objects.filter(pk__in=subscription_ids).update(
            status=DashboardReportSubscription.Status.TERMINATED,
            terminated_at=now,
            terminated_by=actor or "",
            terminated_by_domain=actor_domain or "",
            termination_reason=reason,
            next_run_at=None,
            revision=F("revision") + 1,
            updated_at=now,
        )
        return len(subscription_ids)

    @classmethod
    @transaction.atomic
    def terminate_for_dashboard_deletion(
        cls,
        dashboard: Dashboard,
        *,
        actor: str,
        actor_domain: str = "",
        reason: str = TERMINATION_REASON_DASHBOARD_DELETED,
    ) -> int:
        """Dashboard 删除前终止关联未删除订阅（兼容入口）。"""
        from apps.operation_analysis.services.canvas_report.types import RESOURCE_TYPE_DASHBOARD

        return cls.terminate_for_resource_deletion(
            resource_type=RESOURCE_TYPE_DASHBOARD,
            resource_id=dashboard.pk,
            actor=actor,
            actor_domain=actor_domain,
            reason=reason,
        )
