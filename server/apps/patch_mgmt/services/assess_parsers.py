"""评估结果解析器

把 assess 任务在目标主机上收集到的原始输出，解析成基线要求级别的满足状态。

支持的输入：
- Linux 主机/包结构化事实，兼容旧 apt、yum、dnf 输出；
- Windows 主机事实、WUA 当前已安装/待安装更新，以及 `Get-HotFix` 兼容补充。

解析后统一交由合规评估器生成 `satisfied`、`missing`、`not_applicable`、
`unknown` 四态结果；只有明确适用且低于最低版本或未安装时才进入待治理。
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Iterable

from django.db.models import prefetch_related_objects

from apps.core.logger import patch_mgmt_logger as logger
from apps.patch_mgmt.constants import OSType, RequirementAssessmentStatus
from apps.patch_mgmt.services.compliance_evaluator import (
    HostAssessmentFacts,
    LinuxPackageFact,
    RequirementAssessment,
    RequirementSpec,
    WindowsHostFacts,
    WindowsUpdateFacts,
    evaluate_requirements,
)
from apps.patch_mgmt.services.linux_platform import package_manager_family, parse_linux_host_facts, validate_linux_host_facts
from apps.patch_mgmt.services.windows_dotnet import parse_windows_dotnet_release
from apps.patch_mgmt.utils.i18n import patch_message

# WUA MsrcSeverity -> PatchSeverity 映射
_WUA_SEVERITY_MAP = {
    "Critical": "critical",
    "Important": "important",
    "Moderate": "moderate",
    "Low": "low",
}


def _backfill_patch_severity(patch, severity_text: str) -> None:
    """WUA 评估返回的 MsrcSeverity 回填到 Patch 记录。"""
    if not severity_text:
        return
    mapped = _WUA_SEVERITY_MAP.get(severity_text.strip())
    if not mapped:
        return
    if patch.severity == mapped or patch.severity not in ("", "unspecified"):
        return
    patch.severity = mapped
    patch.save(update_fields=["severity", "updated_at"])
    logger.info("WUA 回填 severity: patch_id=%s -> %s", patch.id, mapped)


def _strip_arch(name: str) -> str:
    """去掉包名末尾的架构后缀，如 `gzip.x86_64` -> `gzip`。"""
    if "." in name:
        return name.rsplit(".", 1)[0]
    return name


def parse_apt_upgradable(stdout: str) -> set[str]:
    """解析 apt-get -s upgrade 输出，返回可升级包名集合。"""
    packages: set[str] = set()
    lines = stdout.splitlines()
    in_list = False

    marker = "The following packages will be upgraded:"
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(marker):
            in_list = True
            continue

        if in_list:
            # apt 的包列表可能跨多行，直到遇到空行或以数字开头的汇总行
            if not stripped or re.match(r"^\d+\s+upgraded", stripped):
                in_list = False
                continue
            # 去掉行首的 "Inst "（某些格式会带）
            if stripped.startswith("Inst "):
                stripped = stripped[5:].strip()
            # 包名是空格分隔的第一个 token
            pkg = stripped.split()[0]
            if pkg:
                packages.add(pkg)

        # 独立成行的 Inst 行也包含包名：
        # Inst gzip [1.10-10ubuntu4] (...)
        if stripped.startswith("Inst "):
            parts = stripped.split()
            if len(parts) >= 2:
                packages.add(parts[1])

    return packages


def _looks_like_version(token: str) -> bool:
    """粗略判断 token 是否像版本号（包含数字和 . 或 -）。"""
    return bool(re.search(r"\d", token)) and ("." in token or "-" in token)


def parse_yum_dnf_upgradable(stdout: str) -> set[str]:
    """解析 yum/dnf check-update 输出，返回可升级包名集合。"""
    packages: set[str] = set()
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("=") or line.startswith("Last metadata"):
            continue

        parts = line.split()
        if len(parts) < 3:
            continue

        name_with_arch = parts[0]
        version_token = parts[1]
        # 第一列必须是 name.arch，版本列必须像版本号
        if "." not in name_with_arch or not _looks_like_version(version_token):
            continue

        packages.add(_strip_arch(name_with_arch))

    return packages


def parse_windows_hotfixes(stdout: str) -> set[str]:
    """解析 Get-HotFix HotFixID 输出，返回大写 KB 号集合。

    保留用于向后兼容，新评估走 WUA Search 输出。
    """
    kbs: set[str] = set()
    for line in stdout.splitlines():
        for match in re.findall(r"KB\d+", line, flags=re.IGNORECASE):
            kbs.add(match.upper())
    return kbs


def parse_wua_search(stdout: str) -> dict[str, dict]:
    """解析 WUA Search 输出，返回 {KB号: {severity, title}} 字典。

    WUA 输出格式（每行）: KB号|Severity|Title
    例如: KB5040430|Important|2024-07 Cumulative Update for Windows Server 2019
    """
    results: dict[str, dict] = {}
    for line in stdout.splitlines():
        line = line.strip()
        if not line or "|" not in line:
            continue
        parts = line.split("|", 2)
        if len(parts) < 3:
            continue
        kb = parts[0].strip().upper()
        if not kb:
            continue
        # 确保 KB 号格式正确
        if not re.match(r"^KB\d+$", kb, re.IGNORECASE):
            # 尝试从中提取 KB 号
            match = re.search(r"KB\d+", kb, re.IGNORECASE)
            if match:
                kb = match.group(0).upper()
            else:
                continue
        results[kb] = {
            "severity": parts[1].strip(),
            "title": parts[2].strip(),
        }
    return results


def _detect_linux_parser(stdout: str):
    """根据输出特征选择 Linux 解析器。"""
    if "The following packages will be upgraded" in stdout or "Inst " in stdout:
        return parse_apt_upgradable
    return parse_yum_dnf_upgradable


def _linux_specs(requirements: list) -> dict[int, list[RequirementSpec]]:
    specs: dict[int, list[RequirementSpec]] = {}
    for requirement in requirements:
        try:
            detail = requirement.patch.linux_detail
            distro_name = (getattr(detail, "distro_name", "") or "").strip()
            os_version_range = (getattr(detail, "os_version_range", "") or "").strip()
            architectures = tuple(getattr(detail, "architectures", None) or ())
            package_manager = (getattr(detail, "repo_type", "") or "").strip()
            source_families = {
                package_manager_family(source.source_type) for source in requirement.patch.sources.all() if package_manager_family(source.source_type)
            }
            source_families.update(
                package_manager_family(snapshot.get("source_type", ""))
                for snapshot in (requirement.patch.deleted_source_snapshots or [])
                if isinstance(snapshot, dict) and package_manager_family(snapshot.get("source_type", ""))
            )
            if package_manager_family(package_manager):
                source_families.add(package_manager_family(package_manager))
            configuration_error = "conflicting linux package families" if len(source_families) > 1 else ""
            package_items = getattr(detail, "package_items", None)
            if callable(package_items):
                items = package_items()
            else:
                package_name = (getattr(detail, "pkg_name", "") or "").strip()
                items = (
                    [
                        {
                            "name": package_name,
                            "version": (getattr(detail, "pkg_version", "") or "").strip(),
                        }
                    ]
                    if package_name
                    else []
                )
        except Exception:  # noqa: BLE001
            specs[requirement.id] = [
                RequirementSpec(
                    requirement.id,
                    OSType.LINUX,
                    "",
                    configuration_error="missing linux_detail",
                )
            ]
            continue
        if not items:
            specs[requirement.id] = [
                RequirementSpec(
                    requirement.id,
                    OSType.LINUX,
                    "",
                    configuration_error="missing package name",
                )
            ]
            continue
        specs[requirement.id] = [
            RequirementSpec(
                requirement.id,
                OSType.LINUX,
                item["name"],
                required_version=item["version"],
                distro_name=distro_name,
                os_version_range=os_version_range,
                architectures=architectures,
                package_manager=package_manager,
                configuration_error=configuration_error,
            )
            for item in items
        ]
    return specs


def linux_requirement_specs(requirements: Iterable) -> dict[int, list[RequirementSpec]]:
    """构造 Linux 要求规格，供评估与治理前适用性复核共享。"""
    materialized = list(requirements)
    patches = []
    seen_ids: set[int] = set()
    for requirement in materialized:
        patch = getattr(requirement, "patch", None)
        patch_pk = getattr(patch, "pk", None)
        if patch is None or patch_pk is None or patch_pk in seen_ids:
            continue
        if not hasattr(patch, "sources"):
            continue
        seen_ids.add(patch_pk)
        patches.append(patch)
    if patches:
        prefetch_related_objects(patches, "sources")
    return _linux_specs(materialized)


def _parse_linux_fact_line(raw_line: str) -> tuple[int | None, int | None, str, LinuxPackageFact] | None:
    if not raw_line.startswith("BKPATCH_LINUX|"):
        return None
    parts = raw_line.split("|", 7)
    if len(parts) == 8:
        _, requirement_id, spec_index, package_name, state, installed_version, comparison, error = parts
        try:
            fact_key = (int(requirement_id), int(spec_index))
        except ValueError:
            fact_key = (None, None)
    elif len(parts) == 7:
        _, _requirement_id, package_name, state, installed_version, comparison, error = parts
        fact_key = (None, None)
    else:
        return None
    package_name = package_name.strip()
    if not package_name:
        return None
    parsed_comparison = None
    if comparison.strip() in {"-1", "0", "1"}:
        parsed_comparison = int(comparison.strip())
    installed = {"installed": True, "absent": False}.get(state.strip())
    return (
        fact_key[0],
        fact_key[1],
        package_name,
        LinuxPackageFact(
            installed=installed,
            installed_version=installed_version.strip(),
            comparison=parsed_comparison,
            error=error.strip(),
        ),
    )


def _parse_linux_facts(stdout: str) -> HostAssessmentFacts:
    packages: dict[str, LinuxPackageFact] = {}
    linux_host = parse_linux_host_facts(stdout)
    parsed_lines = 0
    for raw_line in stdout.splitlines():
        if raw_line.startswith("BKPATCH_HOST|LINUX|"):
            continue
        parsed = _parse_linux_fact_line(raw_line)
        if parsed is None:
            continue
        _, _, package_name, fact = parsed
        package_name = package_name.strip()
        parsed_lines += 1
        packages[package_name] = fact
    if parsed_lines == 0:
        return HostAssessmentFacts(
            linux_host=linux_host,
            collection_error=patch_message(
                None,
                "assessment.missing_linux_package_facts",
                "Assessment output is missing structured Linux package facts",
            ),
        )
    return HostAssessmentFacts(linux_packages=packages, linux_host=linux_host)


def linux_assessment_host_error(stdout: str) -> str:
    """校验本次 Linux 评估是否取得了足以安全判断适用性的主机事实。"""
    return validate_linux_host_facts(parse_linux_host_facts(stdout))


def _parse_linux_requirement_facts(stdout: str) -> dict[tuple[int, int, str], LinuxPackageFact]:
    facts: dict[tuple[int, int, str], LinuxPackageFact] = {}
    for raw_line in stdout.splitlines():
        parsed = _parse_linux_fact_line(raw_line)
        if parsed is None:
            continue
        requirement_id, spec_index, package_name, fact = parsed
        if requirement_id is None or spec_index is None:
            continue
        facts[(requirement_id, spec_index, package_name)] = fact
    return facts


def assess_linux_requirements(stdout: str, requirements: Iterable) -> dict[int, RequirementAssessment]:
    """使用目标机原生版本比较结果评估 Linux 基线要求。"""
    requirements = list(requirements)
    facts = _parse_linux_facts(stdout)
    requirement_facts = _parse_linux_requirement_facts(stdout)
    result: dict[int, RequirementAssessment] = {}
    for requirement_id, specs in linux_requirement_specs(requirements).items():
        assessments = []
        for spec_index, spec in enumerate(specs):
            fact_key = (requirement_id, spec_index, spec.identifier)
            if fact_key in requirement_facts:
                spec_facts = HostAssessmentFacts(
                    linux_packages={spec.identifier: requirement_facts[fact_key]},
                    linux_host=facts.linux_host,
                )
            elif requirement_facts:
                # 新格式按要求与规格序号隔离；已有结构化事实时，缺失规格不得回退复用同名包的其他规格结果。
                spec_facts = HostAssessmentFacts(
                    linux_packages={},
                    linux_host=facts.linux_host,
                )
            else:
                # 兼容升级前已下发、尚未完成的旧格式评估输出。
                spec_facts = facts
            assessments.append(evaluate_requirements([spec], spec_facts)[requirement_id])
        if len(assessments) == 1:
            result[requirement_id] = assessments[0]
            continue

        missing_pkg_names = [
            spec.identifier for spec, assessment in zip(specs, assessments) if assessment.status == RequirementAssessmentStatus.MISSING
        ]
        unknown_pkg_names = [
            spec.identifier for spec, assessment in zip(specs, assessments) if assessment.status == RequirementAssessmentStatus.UNKNOWN
        ]
        not_applicable_pkg_names = [
            spec.identifier for spec, assessment in zip(specs, assessments) if assessment.status == RequirementAssessmentStatus.NOT_APPLICABLE
        ]
        if missing_pkg_names:
            status = RequirementAssessmentStatus.MISSING
            reason = patch_message(
                None,
                "assessment.packages_below_minimum",
                "{packages} do not meet the minimum version requirement",
                packages="、".join(missing_pkg_names),
            )
        elif unknown_pkg_names:
            status = RequirementAssessmentStatus.UNKNOWN
            reason = patch_message(
                None,
                "assessment.packages_status_unknown",
                "Unable to confirm compliance status for {packages}",
                packages="、".join(unknown_pkg_names),
            )
        elif len(not_applicable_pkg_names) == len(specs):
            status = RequirementAssessmentStatus.NOT_APPLICABLE
            reason = assessments[0].reason
        else:
            status = RequirementAssessmentStatus.SATISFIED
            reason = patch_message(
                None,
                "assessment.packages_all_satisfied",
                "{packages} all meet the version requirement",
                packages="、".join(spec.identifier for spec in specs),
            )
        result[requirement_id] = RequirementAssessment(
            requirement_id=requirement_id,
            status=status,
            evidence={
                "pkg_name": specs[0].identifier,
                "pkg_names": [spec.identifier for spec in specs],
                "missing_pkg_names": missing_pkg_names,
                "unknown_pkg_names": unknown_pkg_names,
                "not_applicable_pkg_names": not_applicable_pkg_names,
                "packages": [
                    {
                        "name": spec.identifier,
                        "required_version": spec.required_version,
                        "status": assessment.status,
                        **assessment.evidence,
                    }
                    for spec, assessment in zip(specs, assessments)
                ],
            },
            reason=reason,
        )
    return result


def _replacement_kbs(requirement, index: dict | None = None) -> tuple[str, ...]:
    from apps.patch_mgmt.services.windows_supersedence import replacement_kbs_for_requirement

    return replacement_kbs_for_requirement(requirement, index or {})


def assess_windows_requirements(stdout: str, requirements: Iterable) -> dict[int, RequirementAssessment]:
    """对 Windows 基线要求做评估。

    解析 combined WUA Search + Get-HotFix 输出：
    - ===WUA=== 段：WUA Search IsInstalled=0 返回的未安装更新（KB号|Severity|Title）
    - ===WUA_INSTALLED=== 段：WUA Search IsInstalled=1 返回的当前已安装更新
    - ===HOTFIX=== 段：Get-HotFix 返回的已安装 KB 号列表

    判断逻辑：
    - KB 在已安装列表 -> 满足
    - KB 在未安装列表 -> 未满足（缺失，可安装）
    - KB 两个列表都没有 -> 未知；只有目录确认替代关系后，才改为满足或缺失
    """
    # 分段解析。Defender 安全情报等 WUA 更新不会出现在
    # Get-HotFix 中，必须使用 IsInstalled=1 才能证明其当前安装状态。
    if "===WUA_INSTALLED===" in stdout:
        wua_part, _, installed_and_hotfix = stdout.partition("===WUA_INSTALLED===")
        installed_part, hotfix_marker, hotfix_part = installed_and_hotfix.partition("===HOTFIX===")
        wua_results = parse_wua_search(wua_part)
        installed_kbs = parse_windows_hotfixes(installed_part)
        if hotfix_marker:
            installed_kbs.update(parse_windows_hotfixes(hotfix_part))
    elif "===HOTFIX===" in stdout:
        wua_part, _, hotfix_part = stdout.partition("===HOTFIX===")
        wua_results = parse_wua_search(wua_part)
        installed_kbs = parse_windows_hotfixes(hotfix_part)
    elif "|" in stdout:
        # 纯 WUA 格式（向后兼容）
        wua_results = parse_wua_search(stdout)
        installed_kbs = set()
    else:
        # 纯 Get-HotFix 格式（向后兼容）
        wua_results = {}
        installed_kbs = parse_windows_hotfixes(stdout)

    missing_kbs = set(wua_results.keys())
    dotnet_release = parse_windows_dotnet_release(stdout)
    windows_host = WindowsHostFacts(dotnet_release=dotnet_release)
    for raw_line in stdout.splitlines():
        if not raw_line.startswith("BKPATCH_HOST|WINDOWS|"):
            continue
        parts = raw_line.split("|", 5)
        if len(parts) == 6:
            _, _, product_name, version, build_number, architecture = parts
            windows_host = WindowsHostFacts(
                product_name=product_name.strip(),
                version=version.strip(),
                build_number=build_number.strip(),
                architecture=architecture.strip(),
                dotnet_release=dotnet_release,
            )
        break
    requirements = list(requirements)
    from apps.patch_mgmt.services.windows_supersedence import catalog_index_for_assessment

    catalog_index = catalog_index_for_assessment()
    specs = []
    for req in requirements:
        try:
            detail = req.patch.windows_detail
            kb_number = (detail.kb_number or "").upper()
            products = tuple(getattr(detail, "product_list", ()) or ())
            architectures = tuple(getattr(detail, "architectures", ()) or ())
            configuration_error = "" if kb_number else "missing KB number"
            package_dotnet_version = getattr(detail, "package_dotnet_version", "") or ""
        except Exception:  # noqa: BLE001
            logger.warning("要求 %s 缺少 Windows 补丁详情，无法评估", req.id)
            kb_number = ""
            products = ()
            architectures = ()
            configuration_error = "missing windows_detail"
            package_dotnet_version = ""
        specs.append(
            RequirementSpec(
                req.id,
                OSType.WINDOWS,
                kb_number,
                replacement_identifiers=_replacement_kbs(req, catalog_index),
                products=products,
                architectures=architectures,
                configuration_error=configuration_error,
                package_dotnet_version=package_dotnet_version,
            )
        )

    facts = HostAssessmentFacts(
        windows=WindowsUpdateFacts(
            installed_kbs=frozenset(installed_kbs),
            applicable_missing_kbs=frozenset(missing_kbs),
        ),
        windows_host=windows_host,
        collection_error=""
        if stdout.strip()
        else patch_message(
            None,
            "assessment.windows_assessment_empty",
            "Windows update assessment output is empty",
        ),
    )
    result = evaluate_requirements(specs, facts)
    for req in requirements:
        assessment = result.get(req.id)
        if assessment and assessment.status == RequirementAssessmentStatus.MISSING:
            kb_number = assessment.evidence.get("required_kb", "")
            wua_info = wua_results.get(kb_number, {})
            severity = wua_info.get("severity", "")
            if severity:
                result[req.id] = replace(
                    assessment,
                    evidence={**assessment.evidence, "severity": severity},
                )
                _backfill_patch_severity(req.patch, severity)
    return result


def assess_requirements(os_type: str, stdout: str, requirements: Iterable) -> dict[int, RequirementAssessment]:
    """入口：根据 OS 类型分发到对应解析器。"""
    if os_type == "windows":
        return assess_windows_requirements(stdout, requirements)
    return assess_linux_requirements(stdout, requirements)
