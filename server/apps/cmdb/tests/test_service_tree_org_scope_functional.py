"""服务树创建、重命名、导入使用真实 _get_allowed_org_ids(request) 的组织结果。"""

from types import SimpleNamespace

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework import status
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.cmdb.views.service_tree import ServiceTreeViewSet
from apps.system_mgmt.models import Group

VIEWS = "apps.cmdb.views.service_tree"
SYS_UUID = "cccccccc-dddd-4eee-8fff-000000000000"


def _user(group_id):
    return SimpleNamespace(
        username="ops",
        is_superuser=False,
        is_auditor=False,
        is_authenticated=True,
        is_active=True,
        roles=[],
        group_list=[{"id": group_id}],
        group_tree=[],
        permission={"cmdb": {"asset_info-Add", "asset_info-Edit"}},
        locale="zh-Hans",
    )


def _post(user, group_id, data, *, multipart=False):
    request = APIRequestFactory().post("/x/", data, format="multipart" if multipart else "json")
    request.COOKIES["current_team"] = str(group_id)
    request.COOKIES["include_children"] = "0"
    force_authenticate(request, user=user)
    return request


@pytest.mark.django_db
def test_mutations_receive_current_org_from_request(monkeypatch):
    root = Group.objects.create(name="tree_fn_root")
    user = _user(root.id)
    monkeypatch.setattr(
        f"{VIEWS}.InstanceManage.query_entity_by_uuid",
        lambda uuid: {"inst_uuid": uuid, "model_id": "system", "inst_name": "门户"},
    )
    monkeypatch.setattr(
        f"{VIEWS}.ServiceTreeViewSet.require_instance_permission",
        lambda self, request, instance, operator=None: None,
    )
    seen = {}

    def _create(cls, **kwargs):
        seen["create"] = kwargs["allowed_org_ids"]
        return {"inst_uuid": "child"}

    def _rename(cls, **kwargs):
        seen["rename"] = kwargs["allowed_org_ids"]
        return {"inst_uuid": "node"}

    def _import(cls, **kwargs):
        seen["import"] = kwargs["allowed_org_ids"]
        return {"created": 0}

    monkeypatch.setattr(f"{VIEWS}.ServiceTreeService.create_child", classmethod(_create))
    monkeypatch.setattr(f"{VIEWS}.ServiceTreeService.rename_node", classmethod(_rename))
    monkeypatch.setattr(f"{VIEWS}.ServiceTreeService.import_rows", classmethod(_import))
    monkeypatch.setattr(f"{VIEWS}._read_import_rows", lambda upload: [])

    create_resp = ServiceTreeViewSet.as_view({"post": "create_child"})(
        _post(user, root.id, {"parent_uuid": SYS_UUID, "kind": "application", "inst_name": "应用"}),
        system_uuid=SYS_UUID,
    )
    rename_resp = ServiceTreeViewSet.as_view({"post": "rename"})(
        _post(user, root.id, {"node_uuid": "n1", "inst_name": "新名"}),
        system_uuid=SYS_UUID,
    )
    upload = SimpleUploadedFile("tree.csv", b"app,host\nportal,h1\n", content_type="text/csv")
    import_resp = ServiceTreeViewSet.as_view({"post": "import_tree"})(
        _post(user, root.id, {"file": upload}, multipart=True),
        system_uuid=SYS_UUID,
    )

    assert create_resp.status_code == status.HTTP_200_OK
    assert rename_resp.status_code == status.HTTP_200_OK
    assert import_resp.status_code == status.HTTP_200_OK
    assert seen == {"create": [root.id], "rename": [root.id], "import": [root.id]}
