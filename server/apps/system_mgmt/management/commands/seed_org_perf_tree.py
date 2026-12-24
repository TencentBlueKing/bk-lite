"""Idempotent 400-org / 7-level tree for org-scope performance baselines.

This command is a runtime operator tool. Do not call it from batch_init.
Do not run it against a shared database that already holds unrelated orgs.
"""

from __future__ import annotations

import os
import re
import uuid
from argparse import RawTextHelpFormatter

from django.contrib.auth.hashers import make_password
from django.core.management import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError, RestrictedError

from apps.core.logger import system_mgmt_logger as logger
from apps.core.utils.permission_cache import clear_user_permission_cache
from apps.system_mgmt.models import Group, Menu, Role, User
from apps.system_mgmt.models.operation_log import OperationLog
from apps.system_mgmt.models.user_login_log import UserLoginLog

DEFAULT_ORGS = 400
DEFAULT_DEPTH = 7
DEFAULT_ROOT_NAME = "PerfRoot"
DEFAULT_SEED = 42
DEFAULT_ROWS_PER_ORG = 20
DEFAULT_LEVEL1_START = 6
PROTECTED_GROUP_NAMES = frozenset({"Default", "Guest"})
PERF_USER = "perf_scope_user"
PERF_ADMIN = "perf_scope_admin"
PERF_READER_ROLE = "org_perf_reader"
PERF_PASSWORD_ENV = "ORG_PERF_SEED_PASSWORD"
# HasPermission 按 app 映射后的菜单名。只给 View，不给 admin / auditor。
PERF_READER_MENUS = (
    ("system-manager", "user_group-View"),
    ("system-manager", "audit_log-View"),
    ("cmdb", "asset_info-View"),
    ("alarm", "Alarms-View"),
    ("job", "target-View"),
)
MONITOR_OBJECT_NAME = "org_perf_seed"
LOGIN_AGENT_PREFIX = "orgperf-login/"
OPLOG_KEY_PREFIX = "orgperf-oplog-"
ALERT_ID_PREFIX = "orgperf-alert-"
MONITOR_ID_PREFIX = "orgperf-mon-"
NODE_ID_PREFIX = "orgperf-node-"
TARGET_NAME_PREFIX = "orgperf-tgt-"
CMDB_INST_PREFIX = "orgperf-ci-"
CMDB_ROWS_PER_ORG = 2

HELP = """
Seed a deterministic organization tree for include-children performance baselines.

Tree shape
  level_counts(orgs, depth) returns one count per level. Length equals depth,
  sum equals orgs, level 0 is 1 (the root). When orgs >= depth every later
  level has at least one node. Default 400/7 is exactly
  (1, 6, 12, 24, 48, 96, 213). Level 1 starts at 6 then doubles until the
  remainder is dumped on the last level. Nodes are not a 399-child fan plus
  a depth spine. Parent of child index i at a level is
  i * prev_count // this_count (0-based). Same args always rebuild the same
  names and parent links. --seed default is 42 and is unused: the tree does
  not call a PRNG.

Names
  Root is --root-name (default PerfRoot, parent_id=0). Other nodes are
  {{root}}-L{{level}}-{{index:04d}} with level 2..depth and per-level index
  starting at 0001. Idempotency key is Group unique (name, parent_id).
  Re-run restores is_delete=False on owned rows and does not duplicate.

Users (skipped on --cleanup)
  perf_scope_user: group_list=[PerfRoot.id] as int, same as create_user /
  user_viewset._normalize_group_ids. Role org_perf_reader (app="") holds the
  View menus the bench lists require: user_group-View, audit_log-View,
  asset_info-View, Alarms-View, target-View. It is not admin or auditor, so
  is_platform_admin stays false and group_list stays [PerfRoot].
  perf_scope_admin: Role admin/app="", which is_platform_admin treats as a
  superuser. Password comes from ORG_PERF_SEED_PASSWORD and is required only
  when a user row is created. Re-run updates membership and roles and does
  not print the password. Role changes clear that user's permission cache.

--with-module-data (ORM tables; org field type is the real write path)
  system_mgmt_userloginlog     no organization column (filtered via User.group_list)
  system_mgmt_operationlog     no organization column (idempotency_key owned)
  alerts_alert.team            JSON list of int
  monitor_monitorinstanceorganization.organization  int
  node_mgmt_nodeorganization.organization          int
  job_target.team              JSON list of int
  CMDB instances               2 hosts per org, not --rows-per-org. organization is a
                               list of int via InstanceManage.instance_create
                               (schedule_post_actions=False, same as the page Confirm
                               button). ip_addr plus the default cloud region are required.
                               Graph-backed. Skipped when the Django vendor is
                               sqlite (tests cannot boot FalkorDB). On other
                               backends a graph failure also skips CMDB only
                               and does not open a second write path.

--cleanup
  Deletes only this command's subtree: the named root at parent_id=0 and
  descendants whose names match the pattern above. Refuses if the root is
  Default/Guest, or if any descendant is not owned by this command.
  Prefers hard delete of owned Group rows. If FK blocks that, archives only
  those rows (is_delete=True) and does not touch unrelated groups.
  Also deletes owned module-data rows (name/id/key prefixes above).
  Does not delete Default, Guest, or the two perf users.

Not part of server startup. Never point it at a shared Postgres that already
holds live orgs such as org-scope-load-root or archived perf-root.
"""


def level_counts(orgs: int, depth: int) -> tuple[int, ...]:
    if depth < 1:
        raise ValueError("depth must be >= 1")
    if orgs < 1:
        raise ValueError("orgs must be >= 1")
    if orgs < depth:
        raise ValueError("orgs must be >= depth so every level has at least one node")
    remaining = orgs - 1
    counts = [1]
    for level in range(1, depth):
        levels_after = depth - 1 - level
        max_this = remaining - levels_after
        if level == depth - 1:
            counts.append(remaining)
            break
        desired = DEFAULT_LEVEL1_START if level == 1 else counts[-1] * 2
        take = max(1, min(desired, max_this))
        counts.append(take)
        remaining -= take
    return tuple(counts)


def child_name(root_name: str, display_level: int, index_1based: int) -> str:
    return f"{root_name}-L{display_level}-{index_1based:04d}"


def owned_name_re(root_name: str) -> re.Pattern[str]:
    return re.compile(rf"^{re.escape(root_name)}-L([2-9]|[1-9]\d+)-\d{{4}}$")


def parent_index(child_index: int, child_count: int, parent_count: int) -> int:
    return child_index * parent_count // child_count


def seed_ip(group_id: int, row: int) -> str:
    """Stable unique host address for one org row. Does not depend on rows-per-org."""
    slot = group_id * 4 + row
    return f"10.248.{(slot // 250) % 256}.{slot % 250 + 1}"


def _bulk_missing(model, key_attr: str, rows: list, lookup: dict):
    existing = set(model.objects.filter(**lookup).values_list(key_attr, flat=True))
    pending = [row for row in rows if getattr(row, key_attr) not in existing]
    if not pending:
        return []
    return model.objects.bulk_create(pending, batch_size=1000)


class Command(BaseCommand):
    help = HELP

    def create_parser(self, *args, **kwargs):
        kwargs.setdefault("formatter_class", RawTextHelpFormatter)
        return super().create_parser(*args, **kwargs)

    def add_arguments(self, parser):
        parser.add_argument("--orgs", type=int, default=DEFAULT_ORGS, help="Total Group nodes including the root (default 400).")
        parser.add_argument("--depth", type=int, default=DEFAULT_DEPTH, help="Exact number of levels including the root (default 7).")
        parser.add_argument("--root-name", default=DEFAULT_ROOT_NAME, help="Root Group.name, parent_id=0 (default PerfRoot).")
        parser.add_argument(
            "--seed",
            type=int,
            default=DEFAULT_SEED,
            help="Documented RNG seed (default 42). Unused; the tree is fully determined by orgs/depth/root-name.",
        )
        parser.add_argument("--with-module-data", action="store_true", help="Seed baseline-list ORM rows. See command help for tables and int/str.")
        parser.add_argument("--rows-per-org", type=int, default=DEFAULT_ROWS_PER_ORG, help="Rows per org when --with-module-data (default 20).")
        parser.add_argument("--cleanup", action="store_true", help="Delete only this command's subtree and owned module rows.")

    def handle(self, *args, **options):
        root_name = options["root_name"]
        if root_name in PROTECTED_GROUP_NAMES:
            raise CommandError(f"root-name {root_name} is protected")
        if options["cleanup"]:
            self._cleanup(root_name)
            return
        orgs = options["orgs"]
        depth = options["depth"]
        try:
            counts = level_counts(orgs, depth)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        rows_per_org = options["rows_per_org"]
        if rows_per_org < 1:
            raise CommandError("rows-per-org must be >= 1")
        logger.info("event=org_perf_seed_start orgs=%s depth=%s", orgs, depth)
        with transaction.atomic():
            groups = self._seed_tree(root_name, counts)
            self._seed_users(groups[0])
            if options["with_module_data"]:
                self._seed_module_data(groups, rows_per_org)
        if options["with_module_data"]:
            self._seed_cmdb(groups, rows_per_org)
        logger.info("event=org_perf_seed_done group_count=%s", len(groups))
        self.stdout.write(self.style.SUCCESS(f"seeded {len(groups)} groups levels={counts}"))

    def _seed_tree(self, root_name: str, counts: tuple[int, ...]) -> list[Group]:
        root, _ = Group.objects.get_or_create(name=root_name, parent_id=0)
        if root.is_delete:
            root.is_delete = False
            root.save(update_fields=["is_delete"])
        levels: list[list[Group]] = [[root]]
        for level, count in enumerate(counts):
            if level == 0:
                continue
            parents = levels[level - 1]
            parent_count = len(parents)
            nodes: list[Group] = []
            display_level = level + 1
            for child_index in range(count):
                parent = parents[parent_index(child_index, count, parent_count)]
                name = child_name(root_name, display_level, child_index + 1)
                node, created = Group.objects.get_or_create(name=name, parent_id=parent.id)
                if not created and node.is_delete:
                    node.is_delete = False
                    node.save(update_fields=["is_delete"])
                nodes.append(node)
            levels.append(nodes)
        return [node for level_nodes in levels for node in level_nodes]

    def _reader_role(self) -> Role:
        menu_ids = []
        for app, name in PERF_READER_MENUS:
            menu, _created = Menu.objects.get_or_create(
                name=name,
                app=app,
                defaults={"display_name": name, "url": f"/org-perf/{name}"},
            )
            menu_ids.append(menu.id)
        role, _created = Role.objects.get_or_create(
            name=PERF_READER_ROLE,
            app="",
            defaults={"menu_list": menu_ids, "description": "org-perf bench view menus"},
        )
        if set(role.menu_list or []) != set(menu_ids):
            role.menu_list = menu_ids
            role.save(update_fields=["menu_list"])
        return role

    def _seed_users(self, root: Group) -> None:
        admin_role, _ = Role.objects.get_or_create(name="admin", app="")
        reader = self._reader_role()
        self._upsert_user(PERF_USER, group_ids=[root.id], role_ids=[reader.id])
        self._upsert_user(PERF_ADMIN, group_ids=[root.id], role_ids=[admin_role.id])

    def _upsert_user(self, username: str, group_ids: list[int], role_ids: list[int]) -> None:
        user = User.objects.filter(username=username, domain="domain.com").first()
        if user is None:
            password = os.environ.get(PERF_PASSWORD_ENV, "")
            if not password:
                raise CommandError(f"{PERF_PASSWORD_ENV} is required to create {username}")
            User.objects.create(
                user_id=str(uuid.uuid4()),
                username=username,
                display_name=username,
                email=f"{username}@domain.com",
                password=make_password(password),
                group_list=list(group_ids),
                role_list=list(role_ids),
            )
            return
        user.group_list = list(group_ids)
        user.role_list = list(role_ids)
        user.save(update_fields=["group_list", "role_list"])
        clear_user_permission_cache(username, user.domain or "domain.com")

    def _seed_module_data(self, groups: list[Group], rows_per_org: int) -> None:
        self._seed_logs(groups, rows_per_org)
        self._seed_alerts(groups, rows_per_org)
        self._seed_monitor(groups, rows_per_org)
        self._seed_nodes(groups, rows_per_org)
        self._seed_targets(groups, rows_per_org)

    def _seed_logs(self, groups: list[Group], rows_per_org: int) -> None:
        login_rows = []
        op_rows = []
        for group in groups:
            for row in range(1, rows_per_org + 1):
                login_rows.append(
                    UserLoginLog(
                        username=PERF_USER,
                        domain="domain.com",
                        user_agent=f"{LOGIN_AGENT_PREFIX}{group.id}/{row}",
                        source_ip="127.0.0.1",
                        status=UserLoginLog.STATUS_SUCCESS,
                    )
                )
                op_rows.append(
                    OperationLog(
                        idempotency_key=f"{OPLOG_KEY_PREFIX}{group.id}-{row}",
                        username=PERF_USER,
                        source_ip="127.0.0.1",
                        app="system-manager",
                        action_type=OperationLog.ACTION_CREATE,
                        summary="org-perf seed",
                        domain="domain.com",
                        outcome=OperationLog.OUTCOME_SUCCESS,
                    )
                )
        _bulk_missing(UserLoginLog, "user_agent", login_rows, {"user_agent__startswith": LOGIN_AGENT_PREFIX})
        _bulk_missing(OperationLog, "idempotency_key", op_rows, {"idempotency_key__startswith": OPLOG_KEY_PREFIX})

    def _seed_alerts(self, groups: list[Group], rows_per_org: int) -> None:
        from apps.alerts.models import Alert

        rows = []
        for group in groups:
            for row in range(1, rows_per_org + 1):
                alert_id = f"{ALERT_ID_PREFIX}{group.id}-{row}"
                rows.append(
                    Alert(
                        alert_id=alert_id,
                        level="warning",
                        title=alert_id,
                        content="org-perf seed",
                        fingerprint=alert_id[:32],
                        team=[group.id],
                    )
                )
        _bulk_missing(Alert, "alert_id", rows, {"alert_id__startswith": ALERT_ID_PREFIX})

    def _seed_monitor(self, groups: list[Group], rows_per_org: int) -> None:
        from apps.monitor.models.monitor_object import MonitorInstance, MonitorInstanceOrganization, MonitorObject, MonitorObjectType

        obj_type, _ = MonitorObjectType.objects.get_or_create(id="org_perf_seed", defaults={"name": MONITOR_OBJECT_NAME})
        monitor_object, _ = MonitorObject.objects.get_or_create(name=MONITOR_OBJECT_NAME, defaults={"type": obj_type})
        instances = []
        for group in groups:
            for row in range(1, rows_per_org + 1):
                instance_id = f"{MONITOR_ID_PREFIX}{group.id}-{row}"
                instances.append(MonitorInstance(id=instance_id, name=instance_id, monitor_object=monitor_object))
        _bulk_missing(MonitorInstance, "id", instances, {"id__startswith": MONITOR_ID_PREFIX})
        existing_links = set(
            MonitorInstanceOrganization.objects.filter(monitor_instance__id__startswith=MONITOR_ID_PREFIX).values_list(
                "monitor_instance_id", "organization"
            )
        )
        links = []
        for group in groups:
            for row in range(1, rows_per_org + 1):
                instance_id = f"{MONITOR_ID_PREFIX}{group.id}-{row}"
                if (instance_id, group.id) not in existing_links:
                    links.append(MonitorInstanceOrganization(monitor_instance_id=instance_id, organization=group.id))
        if links:
            MonitorInstanceOrganization.objects.bulk_create(links, batch_size=1000)

    def _seed_nodes(self, groups: list[Group], rows_per_org: int) -> None:
        from apps.node_mgmt.constants.database import CloudRegionConstants
        from apps.node_mgmt.models.cloud_region import CloudRegion
        from apps.node_mgmt.models.sidecar import Node, NodeOrganization

        region, _ = CloudRegion.objects.get_or_create(
            id=CloudRegionConstants.DEFAULT_CLOUD_REGION_ID,
            defaults={
                "name": CloudRegionConstants.DEFAULT_CLOUD_REGION_NAME,
                "zone_name": CloudRegionConstants.DEFAULT_CLOUD_REGION_NAME,
                "introduction": CloudRegionConstants.DEFAULT_CLOUD_REGION_INTRODUCTION,
            },
        )
        nodes = []
        links = []
        for group in groups:
            for row in range(1, rows_per_org + 1):
                node_id = f"{NODE_ID_PREFIX}{group.id}-{row}"
                nodes.append(
                    Node(
                        id=node_id,
                        name=node_id,
                        ip="127.0.0.1",
                        operating_system="linux",
                        collector_configuration_directory="/etc/collector",
                        cloud_region=region,
                    )
                )
                links.append(NodeOrganization(node_id=node_id, organization=group.id))
        _bulk_missing(Node, "id", nodes, {"id__startswith": NODE_ID_PREFIX})
        existing_links = set(NodeOrganization.objects.filter(node__id__startswith=NODE_ID_PREFIX).values_list("node_id", "organization"))
        pending_links = [link for link in links if (link.node_id, link.organization) not in existing_links]
        if pending_links:
            NodeOrganization.objects.bulk_create(pending_links, batch_size=1000, ignore_conflicts=True)

    def _seed_targets(self, groups: list[Group], rows_per_org: int) -> None:
        from apps.job_mgmt.models.target import Target, _replace_target_team_memberships

        rows = []
        for group in groups:
            for row in range(1, rows_per_org + 1):
                rows.append(Target(name=f"{TARGET_NAME_PREFIX}{group.id}-{row:04d}", ip="127.0.0.1", team=[group.id]))
        created = _bulk_missing(Target, "name", rows, {"name__startswith": TARGET_NAME_PREFIX})
        if created:
            _replace_target_team_memberships([(target.pk, target.team) for target in created])

    def _seed_cmdb(self, groups: list[Group], _rows_per_org: int) -> None:
        from django.db import connection

        if connection.vendor == "sqlite":
            self.stdout.write(self.style.WARNING("CMDB seed skipped: sqlite cannot boot the graph service"))
            return

        from apps.cmdb.services.instance import InstanceManage
        from apps.node_mgmt.constants.database import CloudRegionConstants

        planned = [(f"{CMDB_INST_PREFIX}{group.id}-{row:04d}", group.id, row) for group in groups for row in range(1, CMDB_ROWS_PER_ORG + 1)]
        try:
            existing = set()
            for offset in range(0, len(planned), 400):
                chunk = [name for name, _org_id, _row in planned[offset : offset + 400]]
                existing.update(InstanceManage.search_inst_batch("host", inst_names=chunk))
        except Exception as exc:
            logger.warning("event=org_perf_cmdb_seed_skipped error_type=%s", type(exc).__name__)
            self.stdout.write(self.style.WARNING("CMDB seed skipped: graph service unavailable"))
            return
        missing_count = sum(1 for name, _org_id, _row in planned if name not in existing)
        self.stdout.write(f"CMDB host rows to create: {missing_count}")
        created = 0
        cloud_id = CloudRegionConstants.DEFAULT_CLOUD_REGION_ID
        try:
            for name, org_id, row in planned:
                if name in existing:
                    continue
                InstanceManage.instance_create(
                    "host",
                    {
                        "inst_name": name,
                        "organization": [org_id],
                        "ip_addr": seed_ip(org_id, row),
                        "cloud": cloud_id,
                    },
                    PERF_ADMIN,
                    allowed_org_ids=[org_id],
                    record_change=False,
                    schedule_post_actions=False,
                )
                created += 1
                if created % 100 == 0:
                    self.stdout.write(f"CMDB created {created}/{missing_count}")
        except Exception as exc:
            logger.warning(
                "event=org_perf_cmdb_seed_skipped error_type=%s created=%s",
                type(exc).__name__,
                created,
            )
            self.stdout.write(self.style.WARNING(f"CMDB seed stopped after {created} rows: {type(exc).__name__}"))
            return
        self.stdout.write(self.style.SUCCESS(f"CMDB created {created} host rows"))

    def _cleanup(self, root_name: str) -> None:
        logger.info("event=org_perf_cleanup_start")
        root = Group.objects.filter(name=root_name, parent_id=0).first()
        if root is None:
            self._delete_owned_module_rows()
            self.stdout.write(self.style.SUCCESS("cleanup: no matching root"))
            return
        if root.name in PROTECTED_GROUP_NAMES:
            raise CommandError("refusing to delete a protected root")
        owned = self._owned_subtree(root, root_name)
        self._delete_owned_module_rows()
        archived = self._delete_or_archive_groups(owned)
        logger.info("event=org_perf_cleanup_done archived=%s", archived)
        if archived:
            self.stdout.write(self.style.WARNING("cleanup archived owned groups because FK blocked hard delete"))
        else:
            self.stdout.write(self.style.SUCCESS("cleanup hard-deleted owned groups"))

    def _owned_subtree(self, root: Group, root_name: str) -> list[Group]:
        pattern = owned_name_re(root_name)
        by_id = {root.id: root}
        frontier = [root.id]
        while frontier:
            children = list(Group.objects.filter(parent_id__in=frontier))
            frontier = []
            for child in children:
                if child.name in PROTECTED_GROUP_NAMES:
                    raise CommandError("refusing to delete Default or Guest")
                if not pattern.match(child.name):
                    raise CommandError("refusing to delete a root that is not this tree")
                by_id[child.id] = child
                frontier.append(child.id)
        return list(by_id.values())

    def _delete_or_archive_groups(self, groups: list[Group]) -> bool:
        ids = [group.id for group in groups]
        try:
            with transaction.atomic():
                Group.objects.filter(id__in=ids).delete()
            return False
        except (ProtectedError, RestrictedError, IntegrityError):
            Group.objects.filter(id__in=ids).update(is_delete=True)
            return True

    def _delete_owned_module_rows(self) -> None:
        UserLoginLog.objects.filter(user_agent__startswith=LOGIN_AGENT_PREFIX).delete()
        OperationLog.objects.filter(idempotency_key__startswith=OPLOG_KEY_PREFIX).delete()
        try:
            from apps.alerts.models import Alert

            Alert.objects.filter(alert_id__startswith=ALERT_ID_PREFIX).delete()
        except Exception as exc:
            logger.warning("event=org_perf_cleanup_module_skip table=alert error_type=%s", type(exc).__name__)
        try:
            from apps.monitor.models.monitor_object import MonitorInstance

            MonitorInstance.objects.filter(id__startswith=MONITOR_ID_PREFIX).delete()
        except Exception as exc:
            logger.warning("event=org_perf_cleanup_module_skip table=monitor error_type=%s", type(exc).__name__)
        try:
            from apps.node_mgmt.models.sidecar import Node

            Node.objects.filter(id__startswith=NODE_ID_PREFIX).delete()
        except Exception as exc:
            logger.warning("event=org_perf_cleanup_module_skip table=node error_type=%s", type(exc).__name__)
        try:
            from apps.job_mgmt.models.target import Target

            Target.objects.filter(name__startswith=TARGET_NAME_PREFIX).delete()
        except Exception as exc:
            logger.warning("event=org_perf_cleanup_module_skip table=target error_type=%s", type(exc).__name__)
