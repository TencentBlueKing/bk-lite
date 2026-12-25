import pytest


@pytest.fixture(autouse=True)
def use_dummy_cache_backend(settings):
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.dummy.DummyCache",
        }
    }


@pytest.fixture(autouse=True)
def stub_credential_ref_queriers(monkeypatch):
    def zeros(credential_ids, **kwargs):
        return {
            "result": True,
            "data": {"counts": {credential_id: 0 for credential_id in credential_ids or ()}},
        }

    monkeypatch.setattr(
        "apps.system_mgmt.services.credential_ref_count._live_queriers",
        lambda: (("cmdb", zeros), ("monitor", zeros)),
    )


@pytest.fixture
def sqlite_openapi_contains(monkeypatch):
    """仅为这两组 SQLite 测试把 PostgreSQL JSON 成员谓词展开成样本上的等值谓词。"""
    from django.db import connection
    from django.db.models import Q

    if connection.features.supports_json_field_contains:
        return

    from apps.system_mgmt import openapi_api as api

    def emulate(original, field, models):
        def matching_rows(group_ids):
            query = original(group_ids)
            if not query:
                return query
            expected = set()
            for lookup, value in query.children:
                assert lookup == f"{field}__contains"
                item = value[0] if isinstance(value, list) else value
                expected.add((type(item), item))
            matched = Q(pk__in=[])
            for model in models:
                for members in model.objects.values_list(field, flat=True):
                    values = members if isinstance(members, list) else [members]
                    if any((type(item), item) in expected for item in values if type(item) in (int, str)):
                        matched |= Q(**{field: members})
            return matched

        return matching_rows

    monkeypatch.setattr(api, "_users_in_groups_query", emulate(api._users_in_groups_query, "group_list", [api.SystemUser]))
    monkeypatch.setattr(api, "_team_overlap_q", emulate(api._team_overlap_q, "team", [api.Channel, api.IMNotificationChannel]))
