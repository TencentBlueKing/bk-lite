from __future__ import annotations

from apps.module_link.services.application_relations import project_association_peers
from apps.operation_analysis.services.application3d.constants import (
    APPLICATION3D_RELATION_BATCH_SIZE,
    APPLICATION_RUN_HOST_ASST,
    SYSTEM_CONTAINS_APPLICATION_ASST,
)


def project_application_hosts(application_uuids: list[str]) -> dict[str, list[str]]:
    return project_association_peers(application_uuids, APPLICATION_RUN_HOST_ASST, "application", "host", batch_size=APPLICATION3D_RELATION_BATCH_SIZE)


def project_system_applications(system_uuids: list[str]) -> dict[str, list[str]]:
    return project_association_peers(system_uuids, SYSTEM_CONTAINS_APPLICATION_ASST, "system", "application", batch_size=APPLICATION3D_RELATION_BATCH_SIZE)
