from types import SimpleNamespace

import pytest

from apps.core.utils.target_import_scope import TargetImportScope
from apps.system_mgmt.models import Group


def test_menu_and_write_scope_are_bound_to_current_module():
    user = SimpleNamespace(group_list=[7], permission={"alpha": {"add"}, "beta": {"edit"}}, roles=[])
    scope = TargetImportScope(user, "alpha")
    assert scope.writable_org_ids() == {7}
    assert scope.can("add")
    assert not scope.can("edit")
    user.roles = ["beta--module_admin"]
    assert not scope.can("edit")
    assert TargetImportScope(user, "beta").writable_org_ids() is None


@pytest.mark.parametrize("roles, auditor", [(["alpha--module_auditor"], False), (["alpha--module_admin"], True)])
def test_readonly_scope_overrides_explicit_permission(roles, auditor):
    user = SimpleNamespace(roles=roles, is_auditor=auditor, group_list=[7], permission={"edit"})
    scope = TargetImportScope(user, "alpha")
    assert scope.writable_org_ids() == set()
    assert not scope.can("edit")


@pytest.mark.django_db
def test_tree_keeps_ambiguous_names_and_excludes_inactive_groups():
    root = Group.objects.create(name="ops")
    child = Group.objects.create(name="ops", parent_id=root.id)
    removed = Group.objects.create(name="removed", is_delete=True)
    tree = [
        {"id": root.id, "name": " ops ", "subGroups": [{"id": child.id, "name": "ops"}]},
        {"id": removed.id, "name": "removed"},
    ]
    user = SimpleNamespace(group_tree=tree, group_list=[root.id])
    scope = TargetImportScope(user, "alpha")
    assert scope.organization_index() == {"ops": [root.id, child.id]}
    assert scope.writable_org_ids() == {root.id}
