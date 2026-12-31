"""基线管理视图"""

from django.db import transaction
from django.db.models import OuterRef, Subquery
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.fields import DateTimeField
from rest_framework.response import Response

from apps.core.decorators.api_permission import HasPermission
from apps.core.utils.drf_response import drf_coded_detail
from apps.core.utils.viewset_utils import AuthViewSet
from apps.patch_mgmt.constants import ComplianceStatus, GovernanceTaskStatus, GovernanceTaskType
from apps.patch_mgmt.filters.baseline import PatchBaselineFilter
from apps.patch_mgmt.models import (
    BaselineRequirement,
    GovernanceTask,
    GovernanceTaskHost,
    HostBaselineBinding,
    HostComplianceSnapshot,
    HostPatchDecision,
    Patch,
    PatchBaseline,
    PatchTarget,
)
from apps.patch_mgmt.serializers.baseline import (
    BaselineComplianceDetailsQuerySerializer,
    BaselineComplianceObjectsQuerySerializer,
    BaselineRequirementSerializer,
    BaselineSaveSerializer,
    HostBaselineBindingSerializer,
    PatchBaselineDetailSerializer,
    PatchBaselineListSerializer,
)
from apps.patch_mgmt.services.target_access import GlobalSharedResourceMixin, require_target_ids, target_access_scope
from apps.patch_mgmt.utils.i18n import patch_message, render_business_error


class PatchBaselineViewSet(GlobalSharedResourceMixin, AuthViewSet):
    """补丁基线视图集"""

    queryset = PatchBaseline.objects.prefetch_related(
        "requirements__patch__windows_detail",
        "requirements__patch__linux_detail",
        "requirements__patch__sources",
    ).all()
    serializer_class = PatchBaselineListSerializer
    filterset_class = PatchBaselineFilter
    search_fields = ["name"]
    ORGANIZATION_FIELD = "team"
    permission_key = "patch_baseline"

    def get_queryset(self):
        queryset = super().get_queryset()
        visible_target_ids = target_access_scope(self.request).queryset("View").values("id")
        latest_assessment = (
            HostBaselineBinding.objects.filter(
                baseline_id=OuterRef("pk"),
                target_id__in=visible_target_ids,
                last_evaluated_at__isnull=False,
            )
            .order_by("-last_evaluated_at")
            .values("last_evaluated_at")[:1]
        )
        return queryset.annotate(last_evaluated_at=Subquery(latest_assessment))

    def get_serializer_class(self):
        if self.action == "retrieve":
            return PatchBaselineDetailSerializer
        return PatchBaselineListSerializer

    @HasPermission("patch_baseline-View")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @HasPermission("patch_baseline-View")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @HasPermission("patch_baseline-Add")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @HasPermission("patch_baseline-Edit")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @action(detail=False, methods=["post"], url_path="save")
    @HasPermission("patch_baseline-Add")
    def create_save(self, request):
        """创建基线主体与要求集，同一事务提交。"""
        serializer = BaselineSaveSerializer(data=request.data, creating=True)
        serializer.is_valid(raise_exception=True)
        payload = serializer.validated_data
        subject = PatchBaselineListSerializer(
            data={
                "name": payload["name"],
                "os_type": payload["os_type"],
                "description": payload.get("description") or "",
            },
            context=self.get_serializer_context(),
        )
        subject.is_valid(raise_exception=True)
        with transaction.atomic():
            self.perform_create(subject)
            baseline = subject.instance
            self._replace_requirements(request, baseline, payload["patch_ids"])
        return Response(self._saved_baseline_payload(baseline), status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["put"], url_path="save")
    @HasPermission("patch_baseline-Edit")
    def update_save(self, request, pk=None):
        """更新基线名称/说明并替换要求集，同一事务提交。"""
        serializer = BaselineSaveSerializer(data=request.data, creating=False)
        serializer.is_valid(raise_exception=True)
        payload = serializer.validated_data
        baseline = self.get_object()
        with transaction.atomic():
            baseline = PatchBaseline.objects.select_for_update().get(pk=baseline.pk)
            if not self._same_baseline_version(baseline.updated_at, payload["expected_updated_at"]):
                return drf_coded_detail(
                    "stale_baseline",
                    patch_message(
                        request,
                        "error.stale_baseline",
                        "The baseline was updated by another request; reload and try again",
                    ),
                    status=status.HTTP_409_CONFLICT,
                )
            subject = PatchBaselineListSerializer(
                baseline,
                data={"name": payload["name"], "description": payload.get("description") or ""},
                partial=True,
                context=self.get_serializer_context(),
            )
            subject.is_valid(raise_exception=True)
            self.perform_update(subject)
            requirements_changed = self._replace_requirements(request, baseline, payload["patch_ids"])
            if requirements_changed:
                self._invalidate_active_assessments(baseline)
                self._reset_bindings_to_pending(baseline)
        return Response(self._saved_baseline_payload(baseline))

    @HasPermission("patch_baseline-Delete")
    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        self._assert_not_locked(request, instance)
        if instance.host_bindings.exists():
            raise DRFValidationError(patch_message(request, "error.baseline_bound", "Unbind all targets before deleting this baseline"))
        instance.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["get"])
    @HasPermission("patch_baseline-View")
    def requirements(self, request, pk=None):
        """查询补丁要求清单。"""
        baseline = self.get_object()
        reqs = baseline.requirements.select_related("patch__windows_detail", "patch__linux_detail").prefetch_related("patch__sources")
        serializer = BaselineRequirementSerializer(reqs, many=True)
        return Response(serializer.data)

    @requirements.mapping.post
    @HasPermission("patch_baseline-Edit")
    def add_requirements(self, request, pk=None):
        """添加补丁要求。"""
        baseline = self.get_object()
        patch_ids = request.data.get("patch_ids", [])
        missing_patch_ids = sorted({int(value) for value in patch_ids} - set(Patch.objects.filter(pk__in=patch_ids).values_list("pk", flat=True)))
        if missing_patch_ids:
            raise DRFValidationError(
                patch_message(
                    request,
                    "error.patch_not_found",
                    "Some selected patches do not exist: {ids}",
                    ids=missing_patch_ids,
                )
            )
        condition = request.data.get("condition", "")
        created = []
        for pid in patch_ids:
            _, created_flag = BaselineRequirement.objects.get_or_create(
                baseline=baseline,
                patch_id=pid,
                defaults={"condition": condition},
            )
            if created_flag:
                created.append(pid)
        if created:
            self._invalidate_active_assessments(baseline)
            self._reset_bindings_to_pending(baseline)
        return Response({"created": created, "count": len(created)})

    @requirements.mapping.delete
    @HasPermission("patch_baseline-Edit")
    def delete_requirements(self, request, pk=None):
        """移除补丁要求。"""
        baseline = self.get_object()
        req_ids = request.data.get("requirement_ids", [])
        deleted_count, _ = BaselineRequirement.objects.filter(id__in=req_ids, baseline=baseline).delete()
        if deleted_count:
            self._invalidate_active_assessments(baseline)
            self._reset_bindings_to_pending(baseline)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    @HasPermission("patch_target-Edit")
    def bind_hosts(self, request, pk=None):
        """绑定主机到基线"""
        baseline = self.get_object()
        target_ids = sorted({int(target_id) for target_id in request.data.get("target_ids", []) if target_id})
        if not target_ids:
            raise DRFValidationError(patch_message(request, "error.target_ids_required", "Select at least one target"))
        require_target_ids(request, target_ids, "Operate")
        if PatchTarget.objects.filter(id__in=target_ids).exclude(os_type=baseline.os_type).exists():
            raise DRFValidationError(
                {
                    "detail": patch_message(
                        request,
                        "error.baseline_target_os_mismatch",
                        "Selected targets must use the same operating system as the baseline",
                    )
                }
            )
        operable_target_ids = target_access_scope(request).queryset("Operate").values("id")
        current_operable_target_ids = set(baseline.host_bindings.filter(target_id__in=operable_target_ids).values_list("target_id", flat=True))
        if current_operable_target_ids == set(target_ids):
            return Response({"bound": len(target_ids), "changed": False})

        previous_baselines = list(PatchBaseline.objects.filter(host_bindings__target_id__in=target_ids).exclude(pk=baseline.pk).distinct())
        self._invalidate_active_assessments(baseline)
        for previous_baseline in previous_baselines:
            self._invalidate_active_assessments(previous_baseline)
            self._reset_bindings_to_pending(previous_baseline)
        with transaction.atomic():
            baseline.host_bindings.filter(target_id__in=operable_target_ids).exclude(target_id__in=target_ids).delete()
            for tid in target_ids:
                binding, created = HostBaselineBinding.objects.update_or_create(
                    target_id=tid,
                    defaults={
                        "baseline": baseline,
                        "created_by": (request.user.username if hasattr(request.user, "username") else ""),
                        "compliance_status": ComplianceStatus.PENDING,
                        "missing_count": 0,
                        "last_evaluated_at": None,
                    },
                )
                if not created:
                    HostComplianceSnapshot.objects.filter(binding=binding).delete()
                    HostPatchDecision.objects.filter(binding=binding).delete()
        return Response({"bound": len(target_ids), "changed": True})

    @staticmethod
    def _invalidate_active_assessments(baseline: PatchBaseline) -> None:
        """需求或绑定变化时取消未开始评估；运行结果由快照签名防止回写。"""
        tasks = GovernanceTask.objects.filter(
            task_type=GovernanceTaskType.ASSESS,
            status__in=GovernanceTaskStatus.ACTIVE_STATES,
            risk_snapshot__contains=[{"baseline_id": baseline.id}],
        )
        now = timezone.now()
        for task in tasks:
            GovernanceTaskHost.objects.filter(task=task, stage="waiting").update(
                stage="cancelled",
                stage_color="default",
                reason="基线要求或绑定关系已变化，本次评估已失效",
                can_retry=False,
            )
            task.status = GovernanceTaskStatus.CANCELLED
            task.finished_at = now
            task.save(update_fields=["status", "finished_at", "updated_at"])

    @action(detail=True, methods=["get"])
    @HasPermission("patch_baseline-View")
    def hosts(self, request, pk=None):
        """已绑定主机列表"""
        baseline = self.get_object()
        visible_targets = target_access_scope(request).queryset("View").values("id")
        bindings = baseline.host_bindings.filter(target_id__in=visible_targets).select_related("target", "baseline")
        serializer = HostBaselineBindingSerializer(
            bindings,
            many=True,
            context=self.get_serializer_context(),
        )
        return Response(serializer.data)

    @action(detail=True, methods=["get"])
    @HasPermission("patch_baseline-View")
    def compliance_matrix_objects(self, request, pk=None):
        """返回当前视角的合规矩阵对象全集。"""
        from apps.patch_mgmt.services.baseline_compliance_detail import build_baseline_compliance_objects

        query_serializer = BaselineComplianceObjectsQuerySerializer(data=request.query_params)
        query_serializer.is_valid(raise_exception=True)
        return Response(
            build_baseline_compliance_objects(
                request,
                self.get_object(),
                query_serializer.validated_data,
            )
        )

    @action(detail=True, methods=["get"], filter_backends=[])
    @HasPermission("patch_baseline-View")
    def compliance_matrix_details(self, request, pk=None):
        """返回当前视角下一个选中对象的分页合规明细。"""
        from apps.patch_mgmt.services.baseline_compliance_detail import build_baseline_compliance_details

        query_serializer = BaselineComplianceDetailsQuerySerializer(data=request.query_params)
        query_serializer.is_valid(raise_exception=True)
        return Response(
            build_baseline_compliance_details(
                request,
                self.get_object(),
                query_serializer.validated_data,
            )
        )

    @action(detail=True, methods=["post"])
    @HasPermission("patch_risk-Add")
    def confirm_patch_decision(self, request, pk=None):
        """确认无法识别的带外补丁是否安装。"""
        from apps.patch_mgmt.exceptions import PatchBusinessError
        from apps.patch_mgmt.services.requirement_decision import confirm_patch_decision

        decision = str(request.data.get("decision") or "").strip()
        baseline = self.get_object()
        raw_items = request.data.get("items")
        if raw_items is None:
            raw_items = [
                {
                    "binding_id": request.data.get("binding_id"),
                    "requirement_id": request.data.get("requirement_id"),
                }
            ]
        if not isinstance(raw_items, list) or not raw_items:
            return drf_coded_detail(
                "invalid_patch_decision",
                patch_message(request, "error.invalid_patch_decision", "Choose a host requirement to confirm"),
                status=status.HTTP_400_BAD_REQUEST,
            )
        parsed_items = []
        try:
            for item in raw_items:
                parsed_items.append((int(item.get("binding_id")), int(item.get("requirement_id"))))
        except (AttributeError, TypeError, ValueError):
            return drf_coded_detail(
                "invalid_patch_decision",
                patch_message(request, "error.invalid_patch_decision", "Choose a host requirement to confirm"),
                status=status.HTTP_400_BAD_REQUEST,
            )
        bindings = {
            binding.id: binding
            for binding in HostBaselineBinding.objects.select_related("target").filter(
                id__in=[binding_id for binding_id, _requirement_id in parsed_items],
                baseline=baseline,
            )
        }
        missing_bindings = [binding_id for binding_id, _requirement_id in parsed_items if binding_id not in bindings]
        if missing_bindings:
            return drf_coded_detail(
                "binding_not_found",
                patch_message(request, "error.binding_not_found", "The host is not bound to this baseline"),
                status=status.HTTP_400_BAD_REQUEST,
            )
        require_target_ids(request, [bindings[binding_id].target_id for binding_id, _requirement_id in parsed_items], "Operate")
        from apps.patch_mgmt.utils.operation_log import log_patch_decision

        results = []
        errors = []
        for binding_id, requirement_id in parsed_items:
            try:
                payload = confirm_patch_decision(
                    request,
                    baseline,
                    binding_id=binding_id,
                    requirement_id=requirement_id,
                    decision=decision,
                )
            except PatchBusinessError as exc:
                if len(parsed_items) == 1:
                    return drf_coded_detail(exc.code, render_business_error(request, exc), status=status.HTTP_400_BAD_REQUEST)
                errors.append(
                    {
                        "binding_id": binding_id,
                        "requirement_id": requirement_id,
                        "code": exc.code,
                        "detail": render_business_error(request, exc),
                    }
                )
                continue
            log_patch_decision(request, bindings[binding_id].target.name, payload.get("catalog_url", ""), decision)
            results.append(payload)
        if not results:
            first = errors[0]
            return drf_coded_detail(first["code"], first["detail"], status=status.HTTP_400_BAD_REQUEST)
        if len(parsed_items) == 1:
            return Response(results[0])
        return Response(
            {
                "decision": decision,
                "succeeded": len(results),
                "failed": len(errors),
                "results": results,
                "errors": errors,
            }
        )

    @action(detail=True, methods=["post"])
    @HasPermission("patch_governance-Add")
    def assess(self, request, pk=None):
        """对基线当前绑定的全部主机创建一次并行评估任务。"""
        from apps.patch_mgmt.services.governance_service import HostBusyError, create_assess_task

        baseline = self.get_object()
        requirements = list(baseline.requirements.order_by("id"))
        if not requirements:
            return drf_coded_detail(
                "no_requirements",
                patch_message(request, "error.baseline_no_requirements", "The baseline has no patch requirements and cannot be assessed"),
                status=status.HTTP_400_BAD_REQUEST,
            )
        bindings = list(
            baseline.host_bindings.filter(target_id__in=target_access_scope(request).queryset("Operate").values("id"))
            .select_related("target")
            .order_by("id")
        )
        if not bindings:
            return drf_coded_detail(
                "no_hosts",
                patch_message(request, "error.baseline_no_targets", "The baseline has no bound targets and cannot be assessed"),
                status=status.HTTP_400_BAD_REQUEST,
            )

        target_ids = [binding.target_id for binding in bindings]
        busy_target_ids = list(
            GovernanceTask.objects.filter(
                host_results__target_id__in=target_ids,
                task_type__in=(
                    GovernanceTaskType.ASSESS,
                    GovernanceTaskType.INSTALL,
                    GovernanceTaskType.REBOOT,
                    GovernanceTaskType.VERIFY,
                ),
                status__in=GovernanceTaskStatus.ACTIVE_STATES,
            )
            .values_list("host_results__target_id", flat=True)
            .distinct()
        )
        if busy_target_ids:
            return Response(
                {
                    "code": "host_busy",
                    "detail": patch_message(
                        request, "error.assessment_hosts_busy", "Some targets are running patch tasks; the assessment was not created"
                    ),
                    "target_ids": busy_target_ids,
                },
                status=status.HTTP_409_CONFLICT,
            )

        snapshot = [
            {
                "baseline_id": baseline.id,
                "baseline_name": baseline.name,
                "baseline_updated_at": baseline.updated_at.isoformat(),
                "requirements_signature": "|".join(
                    f"{requirement.id}:{requirement.patch_id}:{requirement.updated_at.isoformat()}" for requirement in requirements
                ),
                "bindings_signature": "|".join(f"{binding.id}:{binding.target_id}" for binding in bindings),
                "requirement_ids": [requirement.id for requirement in requirements],
                "patch_ids": [requirement.patch_id for requirement in requirements],
                "targets": [
                    {
                        "binding_id": binding.id,
                        "target_id": binding.target_id,
                        "target_name": binding.target.name,
                    }
                    for binding in bindings
                ],
            }
        ]
        try:
            task = create_assess_task(
                request,
                target_ids,
                {
                    "execution_mode": "now",
                    "name": patch_message(
                        request,
                        "message.baseline_assessment_name",
                        "Assessment · {name} · {count} targets",
                        name=baseline.name,
                        count=len(target_ids),
                    ),
                    "risk_snapshot": snapshot,
                },
            )
        except HostBusyError as exc:
            return Response(
                {
                    "code": "host_busy",
                    "detail": render_business_error(request, exc),
                    "target_ids": exc.target_ids,
                },
                status=status.HTTP_409_CONFLICT,
            )
        except (RuntimeError, ValueError) as exc:
            return drf_coded_detail("dispatch_failed", str(exc), status=status.HTTP_503_SERVICE_UNAVAILABLE)

        HostBaselineBinding.objects.filter(pk__in=[binding.id for binding in bindings]).update(
            compliance_status=ComplianceStatus.EVALUATING,
            missing_count=0,
        )
        return Response(
            {"task_id": task.id, "name": task.name, "host_count": len(target_ids)},
            status=status.HTTP_201_CREATED,
        )

    @staticmethod
    def _assert_not_locked(request, baseline: PatchBaseline):
        """有进行中治理任务时禁止修改"""
        active_count = GovernanceTask.objects.filter(
            risk_snapshot__contains=[{"baseline_id": baseline.id}],
            status__in=GovernanceTaskStatus.ACTIVE_STATES,
        ).count()
        if active_count > 0:
            raise DRFValidationError(
                patch_message(
                    request,
                    "error.baseline_locked",
                    "The baseline has {count} active governance tasks; try again after they finish",
                    count=active_count,
                )
            )

    @staticmethod
    def _same_baseline_version(stored, expected) -> bool:
        """用接口输出精度比较乐观版本，忽略微秒差。"""
        field = DateTimeField()
        return field.to_representation(stored) == field.to_representation(expected)

    def _saved_baseline_payload(self, baseline: PatchBaseline) -> dict:
        instance = self.get_queryset().get(pk=baseline.pk)
        return PatchBaselineDetailSerializer(instance, context=self.get_serializer_context()).data

    def _replace_requirements(self, request, baseline: PatchBaseline, patch_ids) -> bool:
        """按 patch_ids 增删要求，保留仍在清单中的 condition。缺补丁则抛错回滚。"""
        normalized = list(dict.fromkeys(int(patch_id) for patch_id in patch_ids))
        missing_patch_ids = sorted(set(normalized) - set(Patch.objects.filter(pk__in=normalized).values_list("pk", flat=True)))
        if missing_patch_ids:
            raise DRFValidationError(
                {
                    "detail": patch_message(
                        request,
                        "error.patch_not_found",
                        "Some selected patches do not exist: {ids}",
                        ids=", ".join(str(patch_id) for patch_id in missing_patch_ids),
                    )
                }
            )
        current_ids = set(baseline.requirements.values_list("patch_id", flat=True))
        desired_ids = set(normalized)
        to_remove = current_ids - desired_ids
        to_add = [patch_id for patch_id in normalized if patch_id not in current_ids]
        if to_remove:
            BaselineRequirement.objects.filter(baseline=baseline, patch_id__in=to_remove).delete()
        for patch_id in to_add:
            BaselineRequirement.objects.create(baseline=baseline, patch_id=patch_id)
        return bool(to_remove or to_add)

    @staticmethod
    def _reset_bindings_to_pending(baseline: PatchBaseline) -> int:
        """将基线下所有已绑定主机重置为待评估，清除旧快照。返回重置数量。"""
        bindings = HostBaselineBinding.objects.filter(baseline=baseline)
        count = bindings.update(
            compliance_status=ComplianceStatus.PENDING,
            missing_count=0,
            last_evaluated_at=None,
        )
        if count:
            binding_ids = list(bindings.values_list("id", flat=True))
            HostComplianceSnapshot.objects.filter(binding_id__in=binding_ids).delete()
            HostPatchDecision.objects.filter(binding_id__in=binding_ids).delete()
        return count
