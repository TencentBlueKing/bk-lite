"""无法识别的带外补丁由用户确认是否安装。"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from urllib.parse import quote

from django.db import transaction
from django.db.models import Q

from apps.core.models.maintainer_info import maintainer_kwargs
from apps.patch_mgmt.constants import (
    ComplianceStatus,
    GovernanceTaskStatus,
    GovernanceTaskType,
    PatchInstallDecision,
    RequirementAssessmentStatus,
    RiskCompliance,
)
from apps.patch_mgmt.exceptions import PatchBusinessError
from apps.patch_mgmt.models import GovernanceTaskHost, HostBaselineBinding, HostComplianceSnapshot, HostPatchDecision
from apps.patch_mgmt.utils.i18n import patch_message

CATALOG_SEARCH = "https://www.catalog.update.microsoft.com/Search.aspx?q="
SUPPORT_HELP = "https://support.microsoft.com/help/"
DISPLAY_PENDING_CONFIRM = "pending_confirm"
DISPLAY_DECLINED = "declined"
_UNIDENTIFIED_KB_REASON_PATTERNS = (
    re.compile(r"^Unable to confirm install, applicability, or replacement status for KB\d+$"),
    re.compile(r"^无法确认 KB\d+ 的安装、适用或替代状态$"),
)
_REASON_PATTERNS = (
    (
        re.compile(r"^Unable to confirm install, applicability, or replacement status for (?P<kb>KB\d+)$"),
        "assessment.kb_status_unknown",
        "Unable to confirm install, applicability, or replacement status for {kb}",
    ),
    (
        re.compile(r"^Patch architecture is not applicable to this host \(required (?P<expected>.+), host (?P<actual>.+)\)$"),
        "assessment.arch_not_applicable",
        "Patch architecture is not applicable to this host (required {expected}, host {actual})",
    ),
    (
        re.compile(r"^Patch Windows build (?P<expected>.+) is not applicable to host build (?P<actual>.+)$"),
        "assessment.build_not_applicable",
        "Patch Windows build {expected} is not applicable to host build {actual}",
    ),
    (
        re.compile(r"^Patch product scope is not applicable to host (?P<product>.+)$"),
        "assessment.product_not_applicable",
        "Patch product scope is not applicable to host {product}",
    ),
    (
        re.compile(r"^Windows build was not collected, so version applicability cannot be decided$"),
        "assessment.build_unknown",
        "Windows build was not collected, so version applicability cannot be decided",
    ),
    (
        re.compile(r"^(?P<kb>KB\d+) is applicable but not installed$"),
        "assessment.kb_applicable_not_installed",
        "{kb} is applicable but not installed",
    ),
    (
        re.compile(r"^(?P<kb>KB\d+) is installed$"),
        "assessment.kb_installed",
        "{kb} is installed",
    ),
    (
        re.compile(r"^(?P<kb>KB\d+) is covered by installed superseding update (?P<replacement>KB\d+)$"),
        "assessment.kb_superseded_installed",
        "{kb} is covered by installed superseding update {replacement}",
    ),
    (
        re.compile(r"^(?P<kb>KB\d+) is superseded by (?P<replacement>KB\d+); install (?P=replacement)$"),
        "assessment.kb_superseded_missing",
        "{kb} is superseded by {replacement}; install {replacement}",
    ),
    (
        re.compile(r"^(?P<kb>KB\d+) is not applicable to this host$"),
        "assessment.kb_not_applicable",
        "{kb} is not applicable to this host",
    ),
)


def catalog_search_url(kb_number: str) -> str:
    kb = str(kb_number or "").strip().upper()
    return f"{CATALOG_SEARCH}{quote(kb)}" if kb else CATALOG_SEARCH.rstrip("?q=")


def catalog_support_url(kb_number: str) -> str:
    digits = re.sub(r"^KB", "", str(kb_number or "").strip().upper())
    return f"{SUPPORT_HELP}{digits}" if digits.isdigit() else ""


def _text_list(values) -> list[str]:
    if isinstance(values, str):
        values = [values]
    return [str(value).strip() for value in (values or []) if str(value).strip()]


def decision_context(requirement, snapshot, target) -> dict:
    patch = requirement.patch
    detail = getattr(patch, "windows_detail", None)
    evidence = snapshot.evidence if snapshot and isinstance(snapshot.evidence, dict) else {}
    kb_number, _package_sha256 = patch_identity(patch)
    replacement_kbs = _text_list(evidence.get("replacement_kbs"))
    superseded_by = str(evidence.get("superseded_by") or "").strip().upper()
    if superseded_by and superseded_by not in replacement_kbs:
        replacement_kbs.append(superseded_by)
    installed_kbs = [kb.upper() for kb in _text_list(evidence.get("installed_kbs"))]
    installed_set = set(installed_kbs)
    return {
        "host_product": str(evidence.get("host_product") or "").strip(),
        "host_build": str(evidence.get("host_build") or "").strip(),
        "host_architecture": str(evidence.get("host_architecture") or getattr(target, "arch", "") or "").strip(),
        "patch_products": _text_list(evidence.get("patch_products") or getattr(detail, "product_list", None)),
        "patch_architectures": _text_list(evidence.get("patch_architectures") or getattr(detail, "architectures", None)),
        "replacement_kbs": replacement_kbs,
        "installed_kbs": installed_kbs,
        "replacement_installed_kbs": [kb for kb in replacement_kbs if kb.upper() in installed_set],
        "catalog_url": catalog_search_url(kb_number) if patch.os_type == "windows" else "",
        "support_url": catalog_support_url(kb_number) if patch.os_type == "windows" else "",
    }


def windows_package_present(patch) -> bool:
    _kb_number, package_sha256 = patch_identity(patch)
    return bool(package_sha256)


def host_has_active_patch_task(target_id: int) -> bool:
    return GovernanceTaskHost.objects.filter(
        target_id=target_id,
        task__status__in=GovernanceTaskStatus.ACTIVE_STATES,
    ).exists()


def localize_assessment_reason(request, reason: str) -> str:
    text = str(reason or "").strip()
    if not text:
        return ""
    for pattern, key, default in _REASON_PATTERNS:
        matched = pattern.match(text)
        if matched:
            return patch_message(request, key, default, **matched.groupdict())
    return text


def patch_identity(patch) -> tuple[str, str]:
    detail = getattr(patch, "windows_detail", None)
    kb_number = str(getattr(detail, "kb_number", "") or "").strip().upper()
    package_sha256 = str(getattr(detail, "package_sha256", "") or "").strip()
    return kb_number, package_sha256


def decision_is_current(decision: HostPatchDecision | None, requirement) -> bool:
    if decision is None:
        return False
    patch = requirement.patch
    kb_number, package_sha256 = patch_identity(patch)
    return decision.patch_id == requirement.patch_id and decision.kb_number == kb_number and decision.package_sha256 == package_sha256


def load_current_decisions(binding_ids) -> dict[tuple[int, int], HostPatchDecision]:
    if not binding_ids:
        return {}
    decisions = HostPatchDecision.objects.filter(binding_id__in=list(binding_ids)).select_related("requirement__patch__windows_detail")
    current = {}
    stale_ids = []
    for decision in decisions:
        if decision_is_current(decision, decision.requirement):
            current[(decision.binding_id, decision.requirement_id)] = decision
        else:
            stale_ids.append(decision.id)
    if stale_ids:
        stale_binding_ids = list(HostPatchDecision.objects.filter(id__in=stale_ids).values_list("binding_id", flat=True).distinct())
        HostPatchDecision.objects.filter(id__in=stale_ids).delete()
        _recompute_bindings(stale_binding_ids)
    return current


def is_unidentified_kb_unknown(snapshot) -> bool:
    if snapshot is None or snapshot.status != RequirementAssessmentStatus.UNKNOWN:
        return False
    reason = str(getattr(snapshot, "reason", "") or "").strip()
    return any(pattern.match(reason) for pattern in _UNIDENTIFIED_KB_REASON_PATTERNS)


def _task_contains_pair(task, target_id: int, patch_id: int) -> bool:
    snapshot = task.risk_snapshot or []
    if snapshot:
        return any(item.get("host_id") == target_id and item.get("patch_id") == patch_id for item in snapshot)
    return target_id in (task.target_list or []) and patch_id in (task.patch_list or [])


# Windows 启动时间由当前时钟反推，校时会让它小幅漂移，不能按字符串不等判断重启。
_BOOT_TIME_DRIFT = timedelta(minutes=2)


def boot_marker_changed(before: str, current: str) -> bool:
    """两次启动标识是否说明主机重启过；任一缺失时无法判断，返回 False。"""
    if not before or not current:
        return False
    try:
        return abs(datetime.fromisoformat(current) - datetime.fromisoformat(before)) > _BOOT_TIME_DRIFT
    except (TypeError, ValueError):
        return before != current


def _boot_time_after(marker: str, moment) -> bool:
    """Windows 启动时间晚于给定时刻，说明这之后重启过。Linux 的 boot_id 无法这样比。"""
    if not marker or moment is None:
        return False
    try:
        boot = datetime.fromisoformat(marker)
    except (TypeError, ValueError):
        return False
    if boot.tzinfo is None and getattr(moment, "tzinfo", None) is not None:
        return False
    return boot > moment


def load_rebooted_install_host_ids(install_hosts) -> set[int]:
    """待重启的安装主机中，已有证据表明之后重启过的记录 ID。"""
    install_hosts = list(install_hosts)
    if not install_hosts:
        return set()
    evidence = {}
    rows = (
        GovernanceTaskHost.objects.filter(target_id__in={host.target_id for host in install_hosts}, stage="completed")
        .filter(
            Q(task__task_type=GovernanceTaskType.REBOOT)
            | (Q(task__task_type__in=(GovernanceTaskType.VERIFY, GovernanceTaskType.ASSESS)) & ~Q(boot_marker_before=""))
        )
        .values_list("target_id", "created_at", "task__task_type", "boot_marker_before")
    )
    for target_id, created_at, task_type, marker in rows:
        evidence.setdefault(target_id, []).append((created_at, task_type, marker))
    finished = {
        host.id: host.task.finished_at or host.updated_at
        for host in GovernanceTaskHost.objects.filter(pk__in=[host.id for host in install_hosts]).select_related("task")
    }
    rebooted = set()
    for host in install_hosts:
        for created_at, task_type, marker in evidence.get(host.target_id, ()):
            if created_at <= host.created_at:
                continue
            if task_type == GovernanceTaskType.REBOOT or boot_marker_changed(host.boot_marker_before, marker):
                rebooted.add(host.id)
                break
            # 安装时没留下启动标识时，Windows 仍可用之后读到的启动时间判断。
            if not host.boot_marker_before and _boot_time_after(marker, finished.get(host.id)):
                rebooted.add(host.id)
                break
    return rebooted


def load_post_install_unknown_keys(snapshots, decisions) -> set[tuple[int, int]]:
    """确认安装后，复评仍无法识别的主机要求。"""
    pending = []
    target_ids = set()
    patch_ids = set()
    for snapshot in snapshots:
        decision = decisions.get((snapshot.binding_id, snapshot.requirement_id))
        if decision is None or decision.decision != PatchInstallDecision.INSTALL or not is_unidentified_kb_unknown(snapshot):
            continue
        pending.append((snapshot, decision))
        target_ids.add(snapshot.binding.target_id)
        patch_ids.add(snapshot.requirement.patch_id)
    if not pending:
        return set()

    finished_statuses = (
        GovernanceTaskStatus.COMPLETED,
        GovernanceTaskStatus.PARTIAL_SUCCESS,
        GovernanceTaskStatus.PARTIAL_CANCELLED,
    )
    finished_at = {}
    pending_reboot_finished = {}
    install_markers = {}
    hosts = (
        GovernanceTaskHost.objects.filter(
            target_id__in=target_ids,
            stage__in=("completed", "pending_reboot"),
            task__task_type=GovernanceTaskType.INSTALL,
            task__status__in=finished_statuses,
        )
        .select_related("task")
        .order_by("-task__finished_at", "-updated_at")
    )
    for host in hosts:
        task = host.task
        finished = task.finished_at or host.updated_at
        for patch_id in patch_ids:
            key = (host.target_id, patch_id)
            if key in finished_at or key in pending_reboot_finished:
                continue
            if not _task_contains_pair(task, host.target_id, patch_id):
                continue
            if host.stage == "pending_reboot":
                pending_reboot_finished[key] = finished
                install_markers[key] = host.boot_marker_before
            else:
                finished_at[key] = finished

    if pending_reboot_finished:
        reboot_finished = {}
        reboot_hosts = (
            GovernanceTaskHost.objects.filter(
                target_id__in=target_ids,
                stage="completed",
                task__task_type=GovernanceTaskType.REBOOT,
                task__status__in=finished_statuses,
            )
            .select_related("task")
            .order_by("-task__finished_at", "-updated_at")
        )
        for host in reboot_hosts:
            finished = host.task.finished_at or host.updated_at
            previous = reboot_finished.get(host.target_id)
            if previous is None or (finished and finished > previous):
                reboot_finished[host.target_id] = finished
        reassess_hosts = (
            GovernanceTaskHost.objects.filter(
                target_id__in=target_ids,
                stage="completed",
                task__task_type__in=(GovernanceTaskType.VERIFY, GovernanceTaskType.ASSESS),
                # 主机合规在任务收口前汇总，本机已完成即可作为复评证据。
                task__status__in=(*finished_statuses, GovernanceTaskStatus.RUNNING),
            )
            .select_related("task")
            .order_by("-task__finished_at", "-updated_at")
        )
        for host in reassess_hosts:
            finished = host.task.finished_at or host.updated_at
            reboot_done = reboot_finished.get(host.target_id)
            for patch_id in patch_ids:
                key = (host.target_id, patch_id)
                install_finished = pending_reboot_finished.get(key)
                marker_changed = boot_marker_changed(install_markers.get(key, ""), host.boot_marker_before)
                observed_reboot = install_finished if marker_changed else reboot_done
                if (
                    key in finished_at
                    or install_finished is None
                    or observed_reboot is None
                    or not finished
                    or observed_reboot < install_finished
                    or finished < observed_reboot
                ):
                    continue
                finished_at[key] = install_finished

    keys = set()
    for snapshot, decision in pending:
        finished = finished_at.get((snapshot.binding.target_id, snapshot.requirement.patch_id))
        if finished and snapshot.evaluated_at and snapshot.evaluated_at >= finished and decision.updated_at <= finished:
            keys.add((snapshot.binding_id, snapshot.requirement_id))
    return keys


def overlay_requirement_status(
    snapshot,
    decision: HostPatchDecision | None,
    *,
    post_install_unknown: bool = False,
) -> str:
    snapshot_status = snapshot.status if hasattr(snapshot, "status") else snapshot
    if snapshot_status != RequirementAssessmentStatus.UNKNOWN:
        return snapshot_status
    if hasattr(snapshot, "status") and not is_unidentified_kb_unknown(snapshot):
        return RequirementAssessmentStatus.UNKNOWN
    if decision is None or post_install_unknown:
        return DISPLAY_PENDING_CONFIRM
    if decision.decision == PatchInstallDecision.INSTALL:
        return RequirementAssessmentStatus.MISSING
    if decision.decision == PatchInstallDecision.SKIP:
        return DISPLAY_DECLINED
    return DISPLAY_PENDING_CONFIRM


def overlay_risk_compliance(
    snapshot,
    decision: HostPatchDecision | None,
    *,
    post_install_unknown: bool = False,
) -> str | None:
    """返回风险合规状态；None 表示该项不进入风险治理。"""
    if snapshot is None:
        return RiskCompliance.MISSING
    if snapshot.status == RequirementAssessmentStatus.NOT_APPLICABLE:
        return None
    if snapshot.status == RequirementAssessmentStatus.UNKNOWN:
        if not is_unidentified_kb_unknown(snapshot) or decision is None or post_install_unknown:
            return None
        if decision.decision == PatchInstallDecision.INSTALL:
            return RiskCompliance.MISSING
        if decision.decision == PatchInstallDecision.SKIP:
            return RiskCompliance.DECLINED
        return None
    if snapshot.satisfied or snapshot.status == RequirementAssessmentStatus.SATISFIED:
        return RiskCompliance.SATISFIED
    return RiskCompliance.MISSING


def apply_binding_decision_overlay(binding: HostBaselineBinding) -> None:
    """按当前快照和确认结果重算主机合规，不改写评估快照。"""
    snapshots = list(
        HostComplianceSnapshot.objects.filter(binding=binding).select_related(
            "binding",
            "requirement__patch__windows_detail",
        )
    )
    if not snapshots:
        return
    decisions = load_current_decisions([binding.id])
    post_install_keys = load_post_install_unknown_keys(snapshots, decisions)
    missing_count = 0
    pending_count = 0
    declined_count = 0
    satisfied_count = 0
    not_applicable_count = 0
    for snapshot in snapshots:
        display = overlay_requirement_status(
            snapshot,
            decisions.get((binding.id, snapshot.requirement_id)),
            post_install_unknown=(binding.id, snapshot.requirement_id) in post_install_keys,
        )
        if display == RequirementAssessmentStatus.MISSING:
            missing_count += 1
        elif display == DISPLAY_PENDING_CONFIRM:
            pending_count += 1
        elif display == DISPLAY_DECLINED:
            declined_count += 1
        elif display == RequirementAssessmentStatus.SATISFIED:
            satisfied_count += 1
        elif display == RequirementAssessmentStatus.NOT_APPLICABLE:
            not_applicable_count += 1
        elif display == RequirementAssessmentStatus.UNKNOWN:
            pending_count += 1

    binding.missing_count = missing_count
    if missing_count:
        binding.compliance_status = ComplianceStatus.NON_COMPLIANT
    elif pending_count:
        binding.compliance_status = ComplianceStatus.UNKNOWN
    elif satisfied_count or declined_count:
        binding.compliance_status = ComplianceStatus.COMPLIANT
    elif not_applicable_count:
        binding.compliance_status = ComplianceStatus.NOT_APPLICABLE
    else:
        binding.compliance_status = ComplianceStatus.UNKNOWN
    binding.save(update_fields=["compliance_status", "missing_count", "updated_at"])


def confirm_patch_decision(request, baseline, *, binding_id: int, requirement_id: int, decision: str) -> dict:
    if decision not in {PatchInstallDecision.INSTALL, PatchInstallDecision.SKIP}:
        raise PatchBusinessError("invalid_patch_decision", "Choose install or skip")

    with transaction.atomic():
        binding = (
            HostBaselineBinding.objects.select_for_update().select_related("target", "baseline").filter(id=binding_id, baseline=baseline).first()
        )
        if binding is None:
            raise PatchBusinessError("binding_not_found", "The host is not bound to this baseline")
        requirement = baseline.requirements.select_related("patch__windows_detail").filter(id=requirement_id).first()
        if requirement is None:
            raise PatchBusinessError("requirement_not_found", "The baseline requirement does not exist")
        if requirement.patch.os_type != "windows":
            raise PatchBusinessError("patch_decision_windows_only", "Only unidentified Windows patches need confirmation")

        snapshot = HostComplianceSnapshot.objects.filter(
            binding=binding,
            requirement=requirement,
            evaluated_at=binding.last_evaluated_at,
        ).first()
        if snapshot is None or not is_unidentified_kb_unknown(snapshot):
            raise PatchBusinessError(
                "patch_decision_not_required",
                "This requirement is not waiting for an install decision",
            )
        if host_has_active_patch_task(binding.target_id):
            raise PatchBusinessError(
                "patch_decision_host_busy",
                "This host is running a patch task; the install decision cannot be changed yet",
            )

        kb_number, package_sha256 = patch_identity(requirement.patch)
        if decision == PatchInstallDecision.INSTALL and not package_sha256:
            raise PatchBusinessError(
                "patch_decision_package_required",
                "Upload an MSU or CAB package before confirming that this unidentified patch should be installed",
            )
        actor = maintainer_kwargs(
            {
                "username": getattr(request.user, "username", "") or "",
                "domain": getattr(request.user, "domain", "") or "domain.com",
            }
        )
        HostPatchDecision.objects.update_or_create(
            binding=binding,
            requirement=requirement,
            defaults={
                "patch": requirement.patch,
                "kb_number": kb_number,
                "package_sha256": package_sha256,
                "decision": decision,
                **actor,
            },
        )
        apply_binding_decision_overlay(binding)

    return {
        "binding_id": binding.id,
        "requirement_id": requirement.id,
        "decision": decision,
        "display_status": overlay_requirement_status(
            snapshot,
            HostPatchDecision.objects.get(binding=binding, requirement=requirement),
        ),
        "compliance_status": binding.compliance_status,
        "catalog_url": catalog_search_url(kb_number),
    }


def _recompute_bindings(binding_ids) -> None:
    for binding in HostBaselineBinding.objects.filter(id__in=list(binding_ids)):
        apply_binding_decision_overlay(binding)


def invalidate_decisions_for_patch(patch_id: int) -> None:
    binding_ids = list(HostPatchDecision.objects.filter(patch_id=patch_id).values_list("binding_id", flat=True).distinct())
    HostPatchDecision.objects.filter(patch_id=patch_id).delete()
    _recompute_bindings(binding_ids)


def invalidate_decisions_for_bindings(binding_ids) -> None:
    if binding_ids:
        binding_ids = list(binding_ids)
        HostPatchDecision.objects.filter(binding_id__in=binding_ids).delete()
        _recompute_bindings(binding_ids)


def remediable_unknown_pairs(bindings, patch_ids) -> set[tuple[int, int]]:
    """确认需要安装、且最新评估仍无法识别的主机补丁对。"""
    binding_ids = [binding.id for binding in bindings.values()]
    if not binding_ids:
        return set()
    decisions = load_current_decisions(binding_ids)
    snapshots = HostComplianceSnapshot.objects.filter(
        binding_id__in=binding_ids,
        requirement__patch_id__in=patch_ids,
        status=RequirementAssessmentStatus.UNKNOWN,
        evaluated_at__isnull=False,
    ).select_related("binding", "requirement__patch__windows_detail")
    pairs = set()
    binding_by_id = {binding.id: binding for binding in bindings.values()}
    current_snapshots = []
    for snapshot in snapshots:
        binding = binding_by_id.get(snapshot.binding_id)
        if binding is None or snapshot.evaluated_at != binding.last_evaluated_at:
            continue
        current_snapshots.append(snapshot)
    post_install_keys = load_post_install_unknown_keys(current_snapshots, decisions)
    for snapshot in current_snapshots:
        if not is_unidentified_kb_unknown(snapshot):
            continue
        if (snapshot.binding_id, snapshot.requirement_id) in post_install_keys:
            continue
        decision = decisions.get((snapshot.binding_id, snapshot.requirement_id))
        if decision and decision.decision == PatchInstallDecision.INSTALL and windows_package_present(snapshot.requirement.patch):
            pairs.add((snapshot.binding.target_id, snapshot.requirement.patch_id))
    return pairs
