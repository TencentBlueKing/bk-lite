"""node_mgmt 视图层真实行为测试：list/create/destroy/download。

通过 DRF api_client 真实路由调用。仅 mock S3/PackageService 文件边界与权限校验。
断言真实 HTTP 状态码与 DB 副作用。
"""
from unittest.mock import patch

import pytest

from apps.node_mgmt.models import Collector, Controller, PackageVersion
from apps.node_mgmt.models.cloud_region import CloudRegion, SidecarEnv

BASE = "/api/v1/node_mgmt"
pytestmark = pytest.mark.integration


def _grant_node_permissions(user, *permissions):
    user.permission = {"node": set(permissions)}


# --------------------------------------------------------------------------- #
# Controller list
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_controller_list_returns_display_fields(api_client):
    Controller.objects.create(os="linux", cpu_architecture="x86_64", name="Controller", description="desc")
    resp = api_client.get(f"{BASE}/api/controller/")
    assert resp.status_code == 200
    # list 视图为每条记录补充翻译 display 字段
    body = resp.content.decode()
    assert "display_name" in body
    assert "architecture_display" in body


# --------------------------------------------------------------------------- #
# Collector list / create
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_collector_list(api_client):
    Collector.objects.create(
        id="col-view",
        name="Telegraf",
        service_type="svc",
        node_operating_system="linux",
        cpu_architecture="x86_64",
        executable_path="/bin",
        execute_parameters="-c",
    )
    resp = api_client.get(f"{BASE}/api/collector/")
    assert resp.status_code == 200


@pytest.mark.django_db
def test_collector_create(api_client, authenticated_user):
    authenticated_user.permission = {"node": {"collector_list-Add"}}
    payload = {
        "id": "col-created",
        "name": "NewCollector",
        "service_type": "svc",
        "node_operating_system": "linux",
        "cpu_architecture": "x86_64",
        "executable_path": "/bin/x",
        "execute_parameters": "-c",
    }
    resp = api_client.post(f"{BASE}/api/collector/", payload, format="json")
    assert resp.status_code == 201
    assert Collector.objects.filter(id="col-created").exists()


# --------------------------------------------------------------------------- #
# CloudRegion list / retrieve
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_cloud_region_list(api_client):
    CloudRegion.objects.create(name="cr-view", introduction="intro")
    resp = api_client.get(f"{BASE}/api/cloud_region/")
    assert resp.status_code == 200


@pytest.mark.django_db
def test_cloud_region_retrieve(api_client):
    region = CloudRegion.objects.create(name="cr-view-retrieve")
    resp = api_client.get(f"{BASE}/api/cloud_region/{region.id}/")
    assert resp.status_code == 200


# --------------------------------------------------------------------------- #
# SidecarEnv list / bulk_delete
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_sidecar_env_list(api_client):
    region = CloudRegion.objects.create(name="cr-env-view")
    SidecarEnv.objects.create(cloud_region=region, key="K", value="V", type="str")
    resp = api_client.get(f"{BASE}/api/sidecar_env/")
    assert resp.status_code == 200


# --------------------------------------------------------------------------- #
# Package list / create / destroy / download
# --------------------------------------------------------------------------- #
@pytest.mark.django_db
def test_package_list(api_client):
    PackageVersion.objects.create(
        type="collector",
        os="linux",
        cpu_architecture="x86_64",
        object="telegraf",
        version="1.0.0",
        name="telegraf.tar.gz",
    )
    resp = api_client.get(f"{BASE}/api/package/")
    assert resp.status_code == 200


@pytest.mark.django_db
def test_package_create_without_file_returns_error(api_client):
    resp = api_client.post(f"{BASE}/api/package/", {"type": "collector"}, format="multipart")
    assert resp.status_code == 400
    assert resp.json()["result"] is False


@pytest.mark.django_db
def test_package_create_missing_params_returns_error(api_client):
    from django.core.files.uploadedfile import SimpleUploadedFile

    file = SimpleUploadedFile("telegraf-1.0.0.tar.gz", b"content")
    resp = api_client.post(
        f"{BASE}/api/package/",
        {"file": file, "type": "collector"},
        format="multipart",
    )
    assert resp.status_code == 400
    assert resp.json()["result"] is False


@pytest.mark.django_db
def test_package_create_success_uploads(api_client, authenticated_user):
    from django.core.files.uploadedfile import SimpleUploadedFile

    authenticated_user.permission = {"controller_packet-AddPacket"}
    file = SimpleUploadedFile("fusion-collectors-1.0.0.tar.gz", b"content")
    with patch("apps.node_mgmt.views.package.PackageService.upload_file") as upload:
        resp = api_client.post(
            f"{BASE}/api/package/",
            {
                "file": file,
                "type": "controller",
                "os": "linux",
                "object": "fusion-collectors",
                "cpu_architecture": "x86_64",
            },
            format="multipart",
        )
    assert resp.status_code == 200
    upload.assert_called_once()
    assert PackageVersion.objects.filter(object="fusion-collectors", version="1.0.0").exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("permission", "filename", "package_type", "object_name"),
    [
        ("controller_list-AddPacket", "fusion-collectors-1.0.0.tar.gz", "controller", "fusion-collectors"),
        ("controller_packet-AddPacket", "fusion-collectors-1.0.0.tar.gz", "controller", "fusion-collectors"),
    ],
)
def test_package_create_accepts_existing_write_permissions(
    api_client,
    authenticated_user,
    permission,
    filename,
    package_type,
    object_name,
):
    from django.core.files.uploadedfile import SimpleUploadedFile

    _grant_node_permissions(authenticated_user, permission)
    file = SimpleUploadedFile(filename, b"content")
    with patch("apps.node_mgmt.views.package.PackageService.upload_file") as upload:
        resp = api_client.post(
            f"{BASE}/api/package/",
            {
                "file": file,
                "type": package_type,
                "os": "linux",
                "object": object_name,
                "cpu_architecture": "x86_64",
            },
            format="multipart",
        )
    assert resp.status_code == 200
    upload.assert_called_once()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "permission",
    ["collector_list-AddPacket", "collector_packet-AddPacket"],
)
def test_package_create_rejects_collector_old_upload(api_client, authenticated_user, permission):
    from django.core.files.uploadedfile import SimpleUploadedFile

    _grant_node_permissions(authenticated_user, permission)
    file = SimpleUploadedFile("telegraf-1.0.0.tar.gz", b"content")
    with patch("apps.node_mgmt.views.package.PackageService.upload_file") as upload:
        resp = api_client.post(
            f"{BASE}/api/package/",
            {
                "file": file,
                "type": "collector",
                "os": "linux",
                "object": "telegraf",
                "cpu_architecture": "x86_64",
            },
            format="multipart",
        )
    assert resp.status_code == 400
    assert resp.json()["result"] is False
    assert "导入包" in resp.json()["message"]
    upload.assert_not_called()
    assert not PackageVersion.objects.filter(object="telegraf", version="1.0.0").exists()


@pytest.mark.django_db
def test_package_create_allows_node_admin_without_explicit_permission(api_client, authenticated_user):
    from django.core.files.uploadedfile import SimpleUploadedFile

    authenticated_user.roles = ["node--admin"]
    file = SimpleUploadedFile("fusion-collectors-1.0.0.tar.gz", b"content")
    with patch("apps.node_mgmt.views.package.PackageService.upload_file") as upload:
        resp = api_client.post(
            f"{BASE}/api/package/",
            {
                "file": file,
                "type": "controller",
                "os": "linux",
                "object": "fusion-collectors",
                "cpu_architecture": "x86_64",
            },
            format="multipart",
        )
    assert resp.status_code == 200
    upload.assert_called_once()


@pytest.mark.django_db
def test_package_create_overwrites_latest_with_matching_permission(api_client, authenticated_user):
    from django.core.files.uploadedfile import SimpleUploadedFile

    _grant_node_permissions(authenticated_user, "controller_packet-AddPacket")
    existing = PackageVersion.objects.create(
        type="controller",
        os="linux",
        cpu_architecture="x86_64",
        object="fusion-collectors",
        version="latest",
        name="fusion-collectors.tar.gz",
        description="old",
    )
    file = SimpleUploadedFile("fusion-collectors-latest.tar.gz", b"new-content")
    parsed_info = {
        "version": "latest",
        "name_without_version": "fusion-collectors.tar.gz",
        "existing_package": existing,
    }
    with (
        patch(
            "apps.node_mgmt.views.package.PackageService.validate_package",
            return_value=(True, "", parsed_info),
        ),
        patch("apps.node_mgmt.views.package.PackageService.upload_file") as upload,
    ):
        resp = api_client.post(
            f"{BASE}/api/package/",
            {
                "file": file,
                "type": "controller",
                "os": "linux",
                "object": "fusion-collectors",
                "cpu_architecture": "x86_64",
                "description": "new",
            },
            format="multipart",
        )
    assert resp.status_code == 200
    upload.assert_called_once()
    existing.refresh_from_db()
    assert existing.description == "new"
    assert PackageVersion.objects.filter(object="fusion-collectors", version="latest").count() == 1


@pytest.mark.django_db
def test_package_create_rejects_user_without_package_permission(api_client):
    from django.core.files.uploadedfile import SimpleUploadedFile

    file = SimpleUploadedFile("fusion-collectors-1.0.0.tar.gz", b"content")
    with patch("apps.node_mgmt.views.package.PackageService.upload_file") as upload:
        resp = api_client.post(
            f"{BASE}/api/package/",
            {
                "file": file,
                "type": "controller",
                "os": "linux",
                "object": "fusion-collectors",
                "cpu_architecture": "x86_64",
            },
            format="multipart",
        )
    assert resp.status_code == 403
    upload.assert_not_called()
    assert not PackageVersion.objects.filter(object="fusion-collectors", version="1.0.0").exists()


@pytest.mark.django_db
def test_package_create_rejects_permission_for_other_package_type(api_client, authenticated_user):
    from django.core.files.uploadedfile import SimpleUploadedFile

    _grant_node_permissions(authenticated_user, "collector_packet-AddPacket")
    file = SimpleUploadedFile("fusion-collectors-1.0.0.tar.gz", b"content")
    with patch("apps.node_mgmt.views.package.PackageService.upload_file") as upload:
        resp = api_client.post(
            f"{BASE}/api/package/",
            {
                "file": file,
                "type": "controller",
                "os": "linux",
                "object": "fusion-collectors",
                "cpu_architecture": "x86_64",
            },
            format="multipart",
        )
    assert resp.status_code == 403
    upload.assert_not_called()


@pytest.mark.django_db
@pytest.mark.parametrize("admin_kind", ["superuser", "node_admin"])
def test_package_create_rejects_unknown_package_type(api_client, authenticated_user, admin_kind):
    from django.core.files.uploadedfile import SimpleUploadedFile

    if admin_kind == "superuser":
        authenticated_user.is_superuser = True
    else:
        authenticated_user.roles = ["node--admin"]
    _grant_node_permissions(
        authenticated_user,
        "controller_list-AddPacket",
        "controller_packet-AddPacket",
        "collector_list-AddPacket",
        "collector_packet-AddPacket",
    )
    file = SimpleUploadedFile("unknown-1.0.0.tar.gz", b"content")
    with patch("apps.node_mgmt.views.package.PackageService.upload_file") as upload:
        resp = api_client.post(
            f"{BASE}/api/package/",
            {
                "file": file,
                "type": "unknown",
                "os": "linux",
                "object": "unknown",
                "cpu_architecture": "x86_64",
            },
            format="multipart",
        )
    assert resp.status_code == 400
    upload.assert_not_called()
    assert not PackageVersion.objects.filter(type="unknown").exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("package_type", "permission", "object_name"),
    [
        ("collector", "collector_packet-Delete", "telegraf"),
        ("controller", "controller_packet-Delete", "fusion-collectors"),
    ],
)
def test_package_destroy_deletes_file_and_record(
    api_client,
    authenticated_user,
    package_type,
    permission,
    object_name,
):
    _grant_node_permissions(authenticated_user, permission)
    pkg = PackageVersion.objects.create(
        type=package_type,
        os="linux",
        cpu_architecture="x86_64",
        object=object_name,
        version="2.0.0",
        name=f"{object_name}.tar.gz",
    )
    with patch("apps.node_mgmt.views.package.PackageService.delete_file") as delete:
        resp = api_client.delete(f"{BASE}/api/package/{pkg.id}/")
    delete.assert_called_once()
    assert resp.status_code in (200, 204)
    assert not PackageVersion.objects.filter(id=pkg.id).exists()


@pytest.mark.django_db
def test_package_destroy_allows_superuser_without_explicit_permission(api_client, authenticated_user):
    authenticated_user.is_superuser = True
    pkg = PackageVersion.objects.create(
        type="controller",
        os="linux",
        cpu_architecture="x86_64",
        object="fusion-collectors",
        version="2.0.0",
        name="fusion-collectors.tar.gz",
    )
    with patch("apps.node_mgmt.views.package.PackageService.delete_file") as delete:
        resp = api_client.delete(f"{BASE}/api/package/{pkg.id}/")
    delete.assert_called_once()
    assert resp.status_code in (200, 204)
    assert not PackageVersion.objects.filter(id=pkg.id).exists()


@pytest.mark.django_db
def test_package_destroy_rejects_user_without_matching_permission(api_client, authenticated_user):
    _grant_node_permissions(authenticated_user, "controller_packet-Delete")
    pkg = PackageVersion.objects.create(
        type="collector",
        os="linux",
        cpu_architecture="x86_64",
        object="telegraf",
        version="2.0.0",
        name="telegraf.tar.gz",
    )
    with patch("apps.node_mgmt.views.package.PackageService.delete_file") as delete:
        resp = api_client.delete(f"{BASE}/api/package/{pkg.id}/")
    delete.assert_not_called()
    assert resp.status_code == 403
    assert PackageVersion.objects.filter(id=pkg.id).exists()


@pytest.mark.django_db
def test_package_destroy_rejects_unknown_type_for_superuser(api_client, authenticated_user):
    authenticated_user.is_superuser = True
    pkg = PackageVersion.objects.create(
        type="unknown",
        os="linux",
        cpu_architecture="x86_64",
        object="unknown",
        version="2.0.0",
        name="unknown.tar.gz",
    )
    with patch("apps.node_mgmt.views.package.PackageService.delete_file") as delete:
        resp = api_client.delete(f"{BASE}/api/package/{pkg.id}/")
    delete.assert_not_called()
    assert resp.status_code == 400
    assert PackageVersion.objects.filter(id=pkg.id).exists()


@pytest.mark.django_db
def test_package_destroy_succeeds_after_delete_file_marks_deleting(api_client, authenticated_user):
    """delete_file 会把 status 标成 deleting；ready queryset 二次 get 不得再 404。"""
    authenticated_user.is_superuser = True
    pkg = PackageVersion.objects.create(
        type="collector",
        os="linux",
        cpu_architecture="x86_64",
        object="telegraf",
        version="2.0.0",
        name="telegraf.tar.gz",
        status=PackageVersion.STATUS_READY,
    )

    def mark_deleting(obj):
        PackageVersion.objects.filter(pk=obj.pk).update(status=PackageVersion.STATUS_DELETING)
        obj.status = PackageVersion.STATUS_DELETING

    with patch("apps.node_mgmt.views.package.PackageService.delete_file", side_effect=mark_deleting) as delete:
        resp = api_client.delete(f"{BASE}/api/package/{pkg.id}/")
    delete.assert_called_once()
    assert resp.status_code in (200, 204)
    assert not PackageVersion.objects.filter(id=pkg.id).exists()


@pytest.mark.django_db
def test_package_download(api_client):
    pkg = PackageVersion.objects.create(
        type="collector",
        os="linux",
        cpu_architecture="x86_64",
        object="telegraf",
        version="3.0.0",
        name="telegraf.tar.gz",
    )
    with patch(
        "apps.node_mgmt.views.package.PackageService.download_file",
        return_value=(b"filecontent", "telegraf.tar.gz"),
    ):
        resp = api_client.get(f"{BASE}/api/package/download/{pkg.id}/")
    assert resp.status_code == 200
