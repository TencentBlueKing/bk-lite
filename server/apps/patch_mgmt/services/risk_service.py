"""风险计算服务

从 HostBaselineBinding + BaselineRequirement 动态计算风险项，
支持三视角聚合（主机/补丁/基线）。MVP 阶段无扫描结果，
合规状态统一按缺失评估；治理状态由 GovernanceTask 推断。
"""

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable

from django.db.models import Q

from apps.core.utils.projection import pick_attrs
from apps.patch_mgmt.constants import (
    ComplianceStatus,
    GovernanceTaskStatus,
    GovernanceTaskType,
    PatchInstallDecision,
    RemediationStatus,
    RequirementAssessmentStatus,
    RiskCompliance,
)
from apps.patch_mgmt.models import (
    BaselineRequirement,
    GovernanceTask,
    GovernanceTaskHost,
    HostBaselineBinding,
    HostComplianceSnapshot,
    Patch,
    PatchTarget,
)
from apps.patch_mgmt.services.requirement_decision import (
    DISPLAY_DECLINED,
    load_current_decisions,
    load_post_install_unknown_keys,
    load_rebooted_install_host_ids,
    overlay_risk_compliance,
    windows_package_present,
)


@dataclass
class RiskItem:
    """风险项"""

    host_id: int
    host_name: str
    host_ip: str
    patch_id: int
    patch_title: str
    patch_severity: str
    baseline_id: int
    baseline_name: str
    compliance: str
    remediation: str
    in_other_task: bool = False
    condition: str = ""
    os_type: str = ""
    kb_number: str = ""
    pkg_name: str = ""
    pkg_version: str = ""
    version: str = ""
    arch: str = ""
    deps: str = ""
    install_impact: dict = field(default_factory=dict)
    evaluated_at: Any = None
    can_remediate: bool = False
    can_reboot: bool = False
    requires_manual_package: bool = False
    has_manual_package: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            **pick_attrs(
                self,
                "host_id",
                "host_name",
                "host_ip",
                "patch_id",
                "patch_title",
                "patch_severity",
                "baseline_id",
                "baseline_name",
                "compliance",
                "remediation",
                "in_other_task",
                "condition",
                "os_type",
                "kb_number",
                "pkg_name",
                "pkg_version",
                "version",
                "arch",
                "deps",
                "install_impact",
            ),
            "evaluated_at": self.evaluated_at.isoformat() if self.evaluated_at else None,
            "can_remediate": self.can_remediate,
            "can_reboot": self.can_reboot,
            "requires_manual_package": self.requires_manual_package,
            "has_manual_package": self.has_manual_package,
        }


def _get_patch_detail_fields(patch) -> dict:
    """从 patch 的 detail 中提取展示字段"""
    fields = {
        "patch_title": patch.title,
        "patch_severity": patch.severity,
        "os_type": patch.os_type,
        "kb_number": "",
        "pkg_name": "",
        "pkg_version": "",
        "version": "",
        "arch": "",
    }
    if patch.os_type == "windows":
        try:
            d = patch.windows_detail
            fields["kb_number"] = d.kb_number or ""
            fields["version"] = ", ".join(d.product_list or [])
            fields["arch"] = ", ".join(d.architectures or [])
        except Exception:
            pass
    else:
        try:
            d = patch.linux_detail
            fields["pkg_name"] = d.pkg_name or ""
            fields["pkg_version"] = d.pkg_version or ""
            fields["version"] = d.distro_name or ""
            fields["arch"] = ", ".join(d.architectures or [])
        except Exception:
            pass
    return fields


def _compute_compliance(has_binding: bool) -> str:
    if not has_binding:
        return "unconfigured"
    return RiskCompliance.MISSING


def _is_satisfied_by_task(target_id: int, patch_id: int) -> bool:
    """已通过其他任务/补丁满足：检查最近的 install/verify 任务是否完成。

    MVP 没有扫描结果表，按治理任务推断 SATISFIED：存在一个 target+patch 已 completed 的任务
    即视为已满足（避免永远 100% 不合规）。
    """
    tasks = GovernanceTask.objects.filter(
        task_type__in=("install", "verify"),
        status=GovernanceTaskStatus.COMPLETED,
        target_list__contains=[target_id],
        patch_list__contains=[patch_id],
    ).order_by("-created_at")
    return any(_task_contains_pair(task, target_id, patch_id) for task in tasks)


def _task_contains_pair(task: GovernanceTask, target_id: int, patch_id: int) -> bool:
    """按创建时风险快照判断主机补丁关系。

    target_list/patch_list 只是批量索引，两者笛卡尔积并不代表用户
    选中了每一种主机补丁组合。旧任务没有快照时才回退到列表判断。
    """
    snapshot = task.risk_snapshot or []
    if snapshot:
        return any(item.get("host_id") == target_id and item.get("patch_id") == patch_id for item in snapshot)
    return target_id in (task.target_list or []) and patch_id in (task.patch_list or [])


def _latest_task_for_pair(tasks, target_id: int, patch_id: int):
    return next(
        (
            task
            for task in tasks
            if target_id in (task.target_list or []) and patch_id in (task.patch_list or []) and _task_contains_pair(task, target_id, patch_id)
        ),
        None,
    )


def _task_finished_after_evaluation(task: GovernanceTask, evaluated_at) -> bool:
    """终态治理结果只能影响它之前的合规快照。"""
    if evaluated_at is None:
        return True
    return (task.finished_at or task.created_at) > evaluated_at


def _task_finished_before(task: GovernanceTask, later_task: GovernanceTask | None) -> bool:
    if later_task is None:
        return False
    return (task.finished_at or task.created_at) < (later_task.finished_at or later_task.created_at)


def _is_reboot_completed(target_id: int) -> bool:
    """检查该主机是否已有完成的 reboot 任务。"""
    return GovernanceTask.objects.filter(
        task_type=GovernanceTaskType.REBOOT,
        status=GovernanceTaskStatus.COMPLETED,
        target_list__contains=[target_id],
    ).exists()


_FAILED_REBOOT_STAGES = {"reboot_failed", "pending_confirmation"}


class _RemediationIndex:
    """按创建时间倒序缓存候选治理任务与主机结果，避免逐 pair 查库。"""

    def __init__(self, tasks_newest_first: list[GovernanceTask], hosts: list[GovernanceTaskHost]):
        self._tasks = tasks_newest_first
        self._host_by_task_target = {(host.task_id, host.target_id): host for host in hosts}
        install_task_ids = {task.id for task in tasks_newest_first if task.task_type == GovernanceTaskType.INSTALL}
        self._rebooted_host_ids = load_rebooted_install_host_ids(
            host
            for host in hosts
            if host.task_id in install_task_ids
            and host.stage == "pending_reboot"
            and (host.boot_marker_before or host.error_code in {"install_boot_marker_unavailable", "reboot_requirement_unknown"})
        )

    def latest(self, target_id: int, patch_id: int, task_type: str, statuses: tuple[str, ...]):
        return _latest_task_for_pair(
            (task for task in self._tasks if task.task_type == task_type and task.status in statuses),
            target_id,
            patch_id,
        )

    def host(self, task: GovernanceTask | None, target_id: int) -> GovernanceTaskHost | None:
        if task is None:
            return None
        return self._host_by_task_target.get((task.id, target_id))

    def latest_ended(self, target_id: int, patch_id: int, task_type: str) -> GovernanceTask | None:
        """最近一次对本机真正执行过并已结束的任务；本机被取消的不算，否则会盖掉更早的结果。"""
        return _latest_task_for_pair(
            (
                task
                for task in self._tasks
                if task.task_type == task_type
                and task.status in GovernanceTaskStatus.TERMINAL_STATES
                and getattr(self.host(task, target_id), "stage", None) != "cancelled"
            ),
            target_id,
            patch_id,
        )

    def install_awaiting_reboot(self, target_id: int, patch_id: int) -> GovernanceTask | None:
        """确知还没重启的安装。之后失败或结果不明的重装不会取消它，成功的安装会取代它。"""
        task = _latest_task_for_pair(
            (
                task
                for task in self._tasks
                if task.task_type == GovernanceTaskType.INSTALL
                and task.status in GovernanceTaskStatus.TERMINAL_STATES
                and getattr(self.host(task, target_id), "stage", None) in {"completed", "pending_reboot"}
            ),
            target_id,
            patch_id,
        )
        host = self.host(task, target_id)
        return task if host and host.stage == "pending_reboot" and self.awaits_reboot(host) else None

    def awaits_reboot(self, install_host: GovernanceTaskHost) -> bool:
        """确知安装后还没重启。没有启动标识的旧记录无从判断，不算确知。"""
        if install_host.id in self._rebooted_host_ids:
            return False
        if install_host.boot_marker_before:
            return True
        return install_host.error_code in {"install_boot_marker_unavailable", "reboot_requirement_unknown"}


def _load_remediation_index(target_ids: list[int] | None) -> _RemediationIndex:
    qs = GovernanceTask.objects.filter(
        task_type__in=(
            GovernanceTaskType.INSTALL,
            GovernanceTaskType.REBOOT,
            GovernanceTaskType.VERIFY,
        )
    ).order_by("-created_at")
    if target_ids is not None:
        scoped = Q(host_results__target_id__in=target_ids)
        for target_id in target_ids:
            scoped |= Q(target_list__contains=[target_id])
        qs = qs.filter(scoped).distinct()
    tasks = list(qs)
    if not tasks:
        return _RemediationIndex([], [])
    host_qs = GovernanceTaskHost.objects.filter(task_id__in=[task.id for task in tasks])
    if target_ids is not None:
        host_qs = host_qs.filter(target_id__in=target_ids)
    return _RemediationIndex(tasks, list(host_qs))


def _compute_remediation(
    target_id: int,
    patch_id: int,
    compliance: str,
    evaluated_at=None,
    *,
    index: _RemediationIndex,
) -> str:
    # 活动状态按安装 > 重启 > 验证优先展示，避免重启过程中仍显示“待重启”。
    install_task = index.latest(
        target_id,
        patch_id,
        GovernanceTaskType.INSTALL,
        (GovernanceTaskStatus.PENDING, GovernanceTaskStatus.RUNNING),
    )
    if install_task:
        host = index.host(install_task, target_id)
        host_stage = host.stage if host else None
        return RemediationStatus.SCHEDULED if host_stage == "waiting" else "installing"

    reboot_task = index.latest(
        target_id,
        patch_id,
        GovernanceTaskType.REBOOT,
        GovernanceTaskStatus.ACTIVE_STATES,
    )
    if reboot_task:
        host = index.host(reboot_task, target_id)
        reboot_stage = host.stage if host else None
        if reboot_stage in _FAILED_REBOOT_STAGES:
            return RemediationStatus.FAILED
        return RemediationStatus.SCHEDULED if reboot_stage == "waiting" else "rebooting"

    # 安装后无需重启会直接创建验证任务；验证完成前仍属于治理中。
    verifying = index.latest(
        target_id,
        patch_id,
        GovernanceTaskType.VERIFY,
        (GovernanceTaskStatus.PENDING, GovernanceTaskStatus.RUNNING),
    )
    if verifying:
        return "verifying"

    # 技术性验证失败不覆盖当前合规快照，但风险项必须明确显示治理失败。
    failed_verify = index.latest(
        target_id,
        patch_id,
        GovernanceTaskType.VERIFY,
        (GovernanceTaskStatus.FAILED, GovernanceTaskStatus.PARTIAL_SUCCESS),
    )
    install_task = index.latest_ended(target_id, patch_id, GovernanceTaskType.INSTALL)
    if failed_verify and _task_finished_after_evaluation(failed_verify, evaluated_at):
        verify_host = index.host(failed_verify, target_id)
        host_verified = verify_host is not None and verify_host.stage == "completed"
        if not host_verified and not _task_finished_before(failed_verify, install_task):
            return RemediationStatus.FAILED

    # 批量重启的汇总状态可能是完成，这台机器是否失败看它自己的阶段。
    ended_reboot = index.latest_ended(target_id, patch_id, GovernanceTaskType.REBOOT)
    reboot_host = index.host(ended_reboot, target_id)
    reboot_failed = bool(reboot_host and reboot_host.stage in _FAILED_REBOOT_STAGES and not _task_finished_before(ended_reboot, install_task))
    if reboot_failed and _task_finished_after_evaluation(ended_reboot, evaluated_at):
        return RemediationStatus.FAILED

    # 主机自己的阶段决定这台机器的下一步。
    install_host = index.host(install_task, target_id)
    if install_host and not _task_finished_after_evaluation(install_task, evaluated_at):
        # 新评估会取代更早的安装结果，但不能取消确实还没做的重启。
        awaiting_install = index.install_awaiting_reboot(target_id, patch_id)
        if awaiting_install:
            reboot_failed = bool(
                reboot_host and reboot_host.stage in _FAILED_REBOOT_STAGES and not _task_finished_before(ended_reboot, awaiting_install)
            )
            return RemediationStatus.FAILED if reboot_failed else RemediationStatus.PENDING_REBOOT
        install_host = None
    if install_host:
        if install_host.stage == "pending_reboot":
            finished_statuses = (GovernanceTaskStatus.COMPLETED, GovernanceTaskStatus.PARTIAL_SUCCESS)
            completed_reboot = index.latest(target_id, patch_id, GovernanceTaskType.REBOOT, finished_statuses)
            completed_verify = index.latest(target_id, patch_id, GovernanceTaskType.VERIFY, finished_statuses)
            if completed_reboot and completed_verify:
                reboot_host = index.host(completed_reboot, target_id)
                verify_host = index.host(completed_verify, target_id)
                install_finished = install_task.finished_at or install_task.created_at
                reboot_finished = completed_reboot.finished_at or completed_reboot.created_at
                verify_finished = completed_verify.finished_at or completed_verify.created_at
                if (
                    reboot_host
                    and reboot_host.stage == "completed"
                    and verify_host
                    and verify_host.stage == "completed"
                    and reboot_finished >= install_finished
                    and verify_finished >= reboot_finished
                ):
                    return RemediationStatus.FIXED if compliance == RiskCompliance.SATISFIED else RemediationStatus.FAILED
            return RemediationStatus.PENDING_REBOOT
        if install_host.stage in {"failed", "pending_confirmation"}:
            return RemediationStatus.FAILED
        if install_host.stage == "completed":
            # 安装+验证已完成，快照仍未满足 -> 安装可能未生效
            return RemediationStatus.FIXED if compliance == RiskCompliance.SATISFIED else RemediationStatus.FAILED
    if compliance == RiskCompliance.SATISFIED:
        return RemediationStatus.FIXED
    return RemediationStatus.UNPLANNED


def compute_risk_items(target_ids: Iterable[int] | None = None) -> list[RiskItem]:
    """计算风险项。

    target_ids 为已授权主机范围：空列表立即返回；None 保留给现有单测的全量调用。
    遍历范围内主机基线绑定，对每个绑定的主机×要求组合计算合规和治理状态。
    """
    scoped_ids: list[int] | None
    if target_ids is None:
        scoped_ids = None
    else:
        scoped_ids = [int(target_id) for target_id in target_ids]
        if not scoped_ids:
            return []

    binding_qs = HostBaselineBinding.objects.select_related("target", "baseline")
    if scoped_ids is not None:
        binding_qs = binding_qs.filter(target_id__in=scoped_ids)
    bindings = list(binding_qs)
    if not bindings:
        return []

    # 预加载基线要求
    baseline_ids = [b.baseline_id for b in bindings]
    requirements = (
        BaselineRequirement.objects.filter(baseline_id__in=baseline_ids).select_related("patch__windows_detail", "patch__linux_detail").all()
    )
    req_by_baseline: dict[int, list[BaselineRequirement]] = defaultdict(list)
    for req in requirements:
        req_by_baseline[req.baseline_id].append(req)

    # 预加载最新合规快照
    binding_ids = [b.id for b in bindings]
    snapshots = {
        (s.binding_id, s.requirement_id): s
        for s in HostComplianceSnapshot.objects.filter(binding_id__in=binding_ids).select_related(
            "binding",
            "requirement__patch",
        )
    }
    decisions = load_current_decisions(binding_ids)
    post_install_keys = load_post_install_unknown_keys(snapshots.values(), decisions)

    # 预加载依赖/替代补丁标题，用于展示连带升级信息
    related_patch_ids: set[int] = set()
    for req in requirements:
        related_patch_ids.update(req.patch.dependency_ids or [])
        related_patch_ids.update(req.patch.replacement_ids or [])
    related_titles = {p["id"]: p["title"] for p in Patch.objects.filter(pk__in=related_patch_ids).values("id", "title")}

    index = _load_remediation_index(scoped_ids)

    risk_items: list[RiskItem] = []
    for binding in bindings:
        target = binding.target
        baseline = binding.baseline
        reqs = req_by_baseline.get(baseline.id, [])

        # 只有当前有效评估结果才能生成风险；旧快照仅作为历史证据保留。
        # 无法判定的主机仍可能已有确认结果，需要继续按要求投影。
        if binding.compliance_status in (
            ComplianceStatus.PENDING,
            ComplianceStatus.EVALUATING,
            ComplianceStatus.UNCONFIGURED,
            ComplianceStatus.FAILED,
            ComplianceStatus.NOT_APPLICABLE,
        ):
            continue

        for req in reqs:
            patch = req.patch
            snapshot = snapshots.get((binding.id, req.id))
            decision = decisions.get((binding.id, req.id))

            if snapshot:
                compliance = overlay_risk_compliance(
                    snapshot,
                    decision,
                    post_install_unknown=(binding.id, req.id) in post_install_keys,
                )
                if compliance is None:
                    continue
            else:
                if binding.compliance_status == ComplianceStatus.UNKNOWN:
                    continue
                compliance = _compute_compliance(has_binding=True)

            if compliance == RiskCompliance.DECLINED:
                remediation = DISPLAY_DECLINED
            else:
                remediation = _compute_remediation(
                    target.id,
                    patch.id,
                    compliance,
                    snapshot.evaluated_at if snapshot else None,
                    index=index,
                )

            # 跳过已满足+已修复的，不展示
            if compliance == RiskCompliance.SATISFIED and remediation == RemediationStatus.FIXED:
                continue

            detail_fields = _get_patch_detail_fields(patch)
            condition = req.condition
            if not condition:
                if patch.os_type == "windows" and detail_fields["kb_number"]:
                    evidence = snapshot.evidence if snapshot and isinstance(snapshot.evidence, dict) else {}
                    replacements = [str(kb).strip().upper() for kb in (evidence.get("replacement_kbs") or []) if str(kb).strip()]
                    superseded_by = str(evidence.get("superseded_by") or "").strip().upper()
                    if superseded_by and superseded_by not in replacements:
                        replacements.append(superseded_by)
                    if replacements:
                        condition = f"装 {detail_fields['kb_number']}，或安装替代 {'、'.join(replacements)}"
                    else:
                        condition = f"装 {detail_fields['kb_number']} 或有效替代 KB"
                elif patch.os_type == "linux" and detail_fields["pkg_name"]:
                    condition = f"包版本 ≥ {detail_fields['pkg_version']}"

            dep_ids = list(dict.fromkeys((patch.dependency_ids or []) + (patch.replacement_ids or [])))
            dep_titles = [related_titles.get(pid, "") for pid in dep_ids]
            deps = "、".join([t for t in dep_titles if t]) or ""

            # 从快照 evidence 中提取安装影响信息
            install_impact = {}
            if snapshot and isinstance(snapshot.evidence, dict):
                install_impact = snapshot.evidence.get("install_impact", {})

            requires_manual_package = bool(
                snapshot and snapshot.status == RequirementAssessmentStatus.UNKNOWN and decision and decision.decision == PatchInstallDecision.INSTALL
            )
            risk_items.append(
                RiskItem(
                    host_id=target.id,
                    host_name=target.name,
                    host_ip=target.ip,
                    patch_id=patch.id,
                    baseline_id=baseline.id,
                    baseline_name=baseline.name,
                    compliance=compliance,
                    remediation=remediation,
                    requires_manual_package=requires_manual_package,
                    has_manual_package=windows_package_present(patch) if patch.os_type == "windows" else True,
                    condition=condition,
                    deps=deps,
                    install_impact=install_impact,
                    evaluated_at=snapshot.evaluated_at if snapshot else None,
                    **detail_fields,
                )
            )

    return risk_items


def aggregate_by_host(risk_items: list[RiskItem]) -> list[dict]:
    """按主机视角聚合"""
    by_host: dict[int, list[RiskItem]] = defaultdict(list)
    for item in risk_items:
        by_host[item.host_id].append(item)

    result = []
    for host_id, items in by_host.items():
        first = items[0]
        dist = _compute_dist(items)
        result.append(
            {
                "key": f"h-{host_id}",
                "host": first.host_name,
                "host_ip": first.host_ip,
                "os_type": first.os_type,
                "baseline": first.baseline_name,
                "baseline_id": first.baseline_id,
                "missing": sum(1 for i in items if i.compliance == RiskCompliance.MISSING),
                "evaluated_at": _latest_evaluated_at(items),
                "dist": dist,
                "items": [i.to_dict() for i in items],
            }
        )
    return result


def aggregate_by_patch(risk_items: list[RiskItem]) -> list[dict]:
    """按补丁视角聚合"""
    by_patch: dict[int, list[RiskItem]] = defaultdict(list)
    for item in risk_items:
        by_patch[item.patch_id].append(item)

    result = []
    for patch_id, items in by_patch.items():
        first = items[0]
        dist = _compute_dist(items)
        patch_label = first.kb_number or first.pkg_name or first.patch_title
        result.append(
            {
                "key": f"p-{patch_id}",
                "patch": patch_label,
                "sub": first.patch_title,
                "sev": first.patch_severity,
                "hosts": len(items),
                "evaluated_at": _latest_evaluated_at(items),
                "dist": dist,
                "items": [i.to_dict() for i in items],
            }
        )
    return result


def _build_apply_label(items: list[RiskItem]) -> str:
    """根据风险项推断基线适用范围，如 'Windows · Windows Server 2019 · x64'。"""
    if not items:
        return ""
    first = items[0]
    os_label = "Windows" if first.os_type == "windows" else "Linux" if first.os_type == "linux" else (first.os_type or "")
    parts = [os_label]

    versions = sorted({i.version for i in items if i.version})
    if versions:
        parts.append(", ".join(versions)[:64])

    archs = sorted({i.arch for i in items if i.arch})
    if archs:
        parts.append(", ".join(archs)[:32])

    return " · ".join(parts)


def aggregate_by_baseline(risk_items: list[RiskItem]) -> list[dict]:
    """按基线视角聚合"""
    by_baseline: dict[int, list[RiskItem]] = defaultdict(list)
    for item in risk_items:
        by_baseline[item.baseline_id].append(item)

    result = []
    for baseline_id, items in by_baseline.items():
        first = items[0]
        dist = _compute_dist(items)
        result.append(
            {
                "key": f"b-{baseline_id}",
                "baseline": first.baseline_name,
                "baseline_id": baseline_id,
                "apply": _build_apply_label(items),
                "evaluated_at": _latest_evaluated_at(items),
                "dist": dist,
                "items": [i.to_dict() for i in items],
            }
        )
    return result


def _latest_evaluated_at(items: list[RiskItem]) -> str | None:
    values = [item.evaluated_at for item in items if item.evaluated_at]
    return max(values).isoformat() if values else None


def _compute_dist(items: list[RiskItem]) -> list[dict]:
    """计算治理状态分布"""
    supported_statuses = {
        RemediationStatus.UNPLANNED,
        RemediationStatus.SCHEDULED,
        RemediationStatus.REMEDIATING,
        "installing",
        "rebooting",
        "verifying",
        RemediationStatus.PENDING_REBOOT,
        RemediationStatus.FAILED,
        RemediationStatus.FIXED,
        RemediationStatus.DECLINED,
    }
    counts: dict[str, int] = defaultdict(int)
    for item in items:
        if item.compliance == RiskCompliance.INVALIDATED:
            counts["invalidated"] += 1
        else:
            counts[item.remediation if item.remediation in supported_statuses else RemediationStatus.UNPLANNED] += 1

    color_map = {
        "unplanned": "warning",
        "scheduled": "processing",
        "remediating": "purple",
        "installing": "processing",
        "rebooting": "processing",
        "verifying": "processing",
        "pending_reboot": "default",
        "failed": "error",
        "fixed": "success",
        "invalidated": "default",
        "declined": "default",
    }
    return [{"status": status_code, "count": count, "color": color_map.get(status_code, "default")} for status_code, count in counts.items()]


def _has_active_assessment(target_id: int) -> bool:
    """是否存在正在运行的 assess/verify 任务会重新计算该目标合规状态。"""
    return GovernanceTask.objects.filter(
        host_results__target_id=target_id,
        task_type__in=(GovernanceTaskType.ASSESS, GovernanceTaskType.VERIFY),
        status__in=GovernanceTaskStatus.ACTIVE_STATES,
    ).exists()


_PROJECTED_UNSET = object()


def compute_host_compliance_status(target: PatchTarget, projected=_PROJECTED_UNSET) -> str:
    """计算单台主机的合规状态

    优先读 HostBaselineBinding 持久化字段（由评估任务写回）；
    无 binding 时返回 UNCONFIGURED；
    已绑定且存在进行中的 assess/verify 任务时返回 EVALUATING；
    已绑定但尚未完成过评估时返回 PENDING；
    评估完成后按 persistence 状态或 missing_count 推断。
    projected 可传入已批量算好的活动评估投影，避免再查库。
    """
    binding = getattr(target, "baseline_binding", None)
    if not binding:
        return ComplianceStatus.UNCONFIGURED

    if projected is _PROJECTED_UNSET:
        from apps.patch_mgmt.services.governance_convergence import project_target_assessment_status

        projected = project_target_assessment_status(target.id)
    if projected == "failed":
        return ComplianceStatus.FAILED
    if projected == "evaluating":
        return ComplianceStatus.EVALUATING

    # 已绑定但还未执行过评估：显示待评估
    if binding.compliance_status == ComplianceStatus.PENDING and not binding.last_evaluated_at:
        return ComplianceStatus.PENDING

    if binding.compliance_status and binding.compliance_status != ComplianceStatus.PENDING:
        return binding.compliance_status

    # 兼容旧数据：binding 状态仍为 PENDING 但已有评估时间时，按成功任务/缺失数推断
    if _binding_has_recent_success(binding):
        return ComplianceStatus.COMPLIANT
    if binding.missing_count and binding.missing_count > 0:
        return ComplianceStatus.NON_COMPLIANT
    return ComplianceStatus.COMPLIANT


def _binding_has_recent_success(binding) -> bool:
    """该 binding 全部要求都已有成功完成的治理任务（最近一次评估结果）"""
    reqs = binding.baseline.requirements.all()
    if not reqs:
        return True
    for req in reqs:
        if not _is_satisfied_by_task(binding.target_id, req.patch_id):
            return False
    return True


def filter_risk_items(items: list[RiskItem], query_params) -> list[RiskItem]:
    """按查询参数过滤风险项

    支持：
    - compliance: 风险项合规状态（missing/satisfied/invalidated）
    - remediation: 治理状态（unplanned/scheduled/remediating/pending_reboot/failed/fixed）
    - severity: 严重级别（critical/important/moderate/low/unspecified）
    - os_type: windows/linux
    - host_id: 单主机
    - baseline_id: 单基线
    - patch_id: 单补丁
    - host_name: 模糊匹配主机名/IP
    - patch_name: 模糊匹配补丁标题/KB/包名
    - baseline_name: 模糊匹配基线名称
    - search: 全局模糊匹配 host_name/host_ip/patch_title/kb/pkg/baseline
    """
    compliance = (query_params.get("compliance") or "").strip()
    remediation = (query_params.get("remediation") or "").strip()
    severity = (query_params.get("severity") or "").strip()
    os_type = (query_params.get("os_type") or "").strip()
    host_id = query_params.get("host_id")
    baseline_id = query_params.get("baseline_id")
    patch_id = query_params.get("patch_id")
    host_name = (query_params.get("host_name") or "").strip().lower()
    patch_name = (query_params.get("patch_name") or "").strip().lower()
    baseline_name = (query_params.get("baseline_name") or "").strip().lower()
    search = (query_params.get("search") or "").strip().lower()

    def _match(item: RiskItem) -> bool:
        if compliance and item.compliance != compliance:
            return False
        if remediation and item.remediation != remediation:
            return False
        if severity and (item.patch_severity or "") != severity:
            return False
        if os_type and item.os_type != os_type:
            return False
        if host_id and str(item.host_id) != str(host_id):
            return False
        if baseline_id and str(item.baseline_id) != str(baseline_id):
            return False
        if patch_id and str(item.patch_id) != str(patch_id):
            return False
        if host_name:
            if host_name not in (item.host_name or "").lower():
                return False
        if patch_name:
            hay = " ".join(
                [
                    item.patch_title or "",
                    item.kb_number or "",
                    item.pkg_name or "",
                ]
            ).lower()
            if patch_name not in hay:
                return False
        if baseline_name:
            if baseline_name not in (item.baseline_name or "").lower():
                return False
        if search:
            hay = " ".join(
                [
                    item.host_name or "",
                    item.host_ip or "",
                    item.patch_title or "",
                    item.kb_number or "",
                    item.pkg_name or "",
                    item.baseline_name or "",
                ]
            ).lower()
            if search not in hay:
                return False
        return True

    return [i for i in items if _match(i)]
