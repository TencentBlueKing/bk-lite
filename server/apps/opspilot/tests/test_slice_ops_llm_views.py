"""opspilot-ops 切片: viewsets/llm_view 真实 DRF + DB 测试。

补齐既有 test_llm_viewset_views.py（聚焦安全/序列化器，不入库）未覆盖的视图层：
- LLMViewSet: get_template_list / create（重名校验、成功）/ update（成功、重名）/
  destroy / list（超管）。
- LLMModelViewSet: list / search_by_groups / create（team 为空、重名、成功）/
  update / destroy / _validate_llm_model_name。
- SkillRequestLogViewSet: list（缺 skill_id、skill 不存在、超管正常）/ retrieve 405。
- SkillToolsViewSet: test_{redis,mysql,oracle,mssql,postgres,es,jenkins,kubernetes}_connection
  的成功/失败/SSRF 分支；get_mcp_tools 缓存命中；import_zip 入参校验。

真实 ORM 落库 + 真实 DRF 分发；仅 mock 真实外部边界：DB driver / ES / Jenkins / k8s
连接探测函数、MCP 缓存、log_operation、SkillPackageImporter。断言 HTTP 状态 / JSON
body / DB 副作用 / 传给探测函数的实例契约。跳过 execute / execute_agui 纯 LLM 流式端点。
"""

import json
import logging

import pydantic.root_model  # noqa  预热避免 cov 竞态
import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.opspilot.models import LLMModel, LLMSkill, ModelVendor, SkillRequestLog
from apps.opspilot.viewsets.llm_view import LLMModelViewSet, LLMViewSet, SkillRequestLogViewSet, SkillToolsViewSet

pytestmark = pytest.mark.django_db

LLM_MOD = "apps.opspilot.viewsets.llm_view"


def _body(resp):
    if hasattr(resp, "data"):
        return resp.data
    return json.loads(resp.content.decode("utf-8"))


def _su():
    from apps.base.models import User

    u = User.objects.create_user(
        username=f"llm_su_{User.objects.count()}",
        password="x",
        domain="domain.com",
        locale="en",
        group_list=[{"id": 1, "name": "T1"}],
    )
    u.is_superuser = True
    u.save()
    return u


def _dispatch(viewset, action_name, method, *, data=None, query="", user=None, pk=None, fmt="json", headers=None):
    factory = APIRequestFactory()
    path = f"/{query}"
    extra = headers or {}
    if method in ("post", "put", "patch"):
        request = getattr(factory, method)(path, data=data or {}, format=fmt, **extra)
    elif method == "delete":
        request = factory.delete(path)
    else:
        request = factory.get(path)
    force_authenticate(request, user=user or _su())
    request.COOKIES["current_team"] = "1"
    view = viewset.as_view({method: action_name})
    if pk is not None:
        return view(request, pk=pk)
    return view(request)


def _vendor(name="v"):
    return ModelVendor.objects.create(name=name, api_base="https://api.example.com", api_key="k")


# ---------------------------------------------------------------------------
# LLMViewSet
# ---------------------------------------------------------------------------
class TestLLMViewSet:
    def test_retrieve_shows_only_bound_vendor_name_and_availability_across_teams(self, mocker):
        from apps.base.models import User
        from apps.opspilot.viewsets.model_vendor_view import ModelVendorViewSet

        user = User.objects.create_user(username="skill_viewer", group_list=[{"id": 1, "name": "Default"}])
        user.permission = {"opspilot": {"skill_list-View", "provide_list-View"}}
        mocker.patch("apps.core.utils.permission_utils.SystemMgmt.get_user_rules_by_app", return_value={"team": [1], "instance": []})
        vendor = ModelVendor.objects.create(name="绑定供应商", team=[2], api_base="https://private.example.org", api_key="test-secret")
        other = ModelVendor.objects.create(name="其他供应商", team=[2])
        model = LLMModel.objects.create(name="巡检模型", team=[2], vendor=vendor)
        skill = LLMSkill.objects.create(name="巡检助手", team=[1, 2], llm_model=model)
        hidden = LLMSkill.objects.create(name="其他助手", team=[2], llm_model=model)

        assert _body(_dispatch(ModelVendorViewSet, "list", "get", user=user))["data"] == []
        assert _body(_dispatch(LLMViewSet, "retrieve", "get", pk=hidden.pk, user=user))["result"] is False
        [listed] = _body(_dispatch(LLMViewSet, "list", "get", user=user))
        assert "llm_model_vendor_name" not in listed
        assert "llm_model_available" not in listed

        detail = _body(_dispatch(LLMViewSet, "retrieve", "get", pk=skill.pk, user=user))
        assert detail["llm_model"] == model.pk
        assert detail["llm_model_name"] == model.name
        assert detail["llm_model_vendor_name"] == vendor.name
        assert detail["llm_model_available"] is True
        assert detail.keys() - listed.keys() == {"llm_model_vendor_name", "llm_model_available"}
        rendered = json.dumps(detail, ensure_ascii=False)
        for forbidden in (other.name, vendor.api_base, vendor.api_key, "test-secret"):
            assert forbidden not in rendered

    @pytest.mark.parametrize(
        ("model_enabled", "vendor_enabled", "available"),
        [(True, False, False), (False, True, False), (True, None, None), (None, None, None)],
    )
    def test_retrieve_distinguishes_disabled_and_missing_model_bindings(self, model_enabled, vendor_enabled, available):
        vendor = ModelVendor.objects.create(name="供应商", enabled=vendor_enabled) if vendor_enabled is not None else None
        model = LLMModel.objects.create(name="模型", enabled=model_enabled, vendor=vendor) if model_enabled is not None else None
        skill = LLMSkill.objects.create(name="助手", team=[1], llm_model=model)

        detail = _body(_dispatch(LLMViewSet, "retrieve", "get", pk=skill.pk))
        assert detail["llm_model_name"] == (model.name if model else "")
        assert detail["llm_model_vendor_name"] == (vendor.name if vendor else "")
        assert detail["llm_model_available"] is available

    def test_get_template_list(self):
        LLMSkill.objects.create(name="tpl", team=[], is_template=True, is_builtin=True)
        LLMSkill.objects.create(name="normal", team=[1], is_template=False)
        resp = _dispatch(LLMViewSet, "get_template_list", "get")
        body = _body(resp)
        names = {i["name"] for i in body}
        assert names == {"tpl"}

    def test_create_保留请求中的提示词和空参数工具(self, mocker):
        mocker.patch(f"{LLM_MOD}.log_operation")
        resp = _dispatch(
            LLMViewSet,
            "create",
            "post",
            data={
                "name": "from-template",
                "introduction": "Kubernetes 助手",
                "skill_type": 3,
                "skill_prompt": "巡检提示词",
                "tools": [{"id": 8, "name": "kubernetes", "kwargs": []}],
            },
        )
        assert resp.status_code == 201
        obj = LLMSkill.objects.get(name="from-template")
        assert obj.skill_prompt == "巡检提示词"
        assert obj.skill_type == 3
        assert obj.introduction == "Kubernetes 助手"
        assert obj.tools == [{"id": 8, "name": "kubernetes", "kwargs": []}]
        assert obj.llm_model_id is None
        assert obj.enable_conversation_history is True
        assert obj.is_template is False
        assert obj.is_builtin is False
        assert obj.team == [1]

    def test_create_空白提示词仍用默认文案(self, mocker):
        mocker.patch(f"{LLM_MOD}.log_operation")
        resp = _dispatch(LLMViewSet, "create", "post", data={"name": "blank-prompt", "team": [1], "skill_prompt": "  "})
        assert resp.status_code == 201
        assert "professional assistant" in LLMSkill.objects.get(name="blank-prompt").skill_prompt

    def test_create_成功落库(self, mocker):
        mocker.patch(f"{LLM_MOD}.log_operation")
        resp = _dispatch(LLMViewSet, "create", "post", data={"name": "skill-a", "team": [1]})
        assert resp.status_code == 201
        obj = LLMSkill.objects.get(name="skill-a")
        # create 强制写入默认 prompt 与开启对话历史
        assert obj.enable_conversation_history is True
        assert "professional assistant" in obj.skill_prompt

    def test_create_中文用户写入中文默认提示词(self, mocker):
        mocker.patch(f"{LLM_MOD}.log_operation")
        user = _su()
        user.locale = "zh-Hans"
        user.save(update_fields=["locale"])
        resp = _dispatch(LLMViewSet, "create", "post", data={"name": "skill-zh", "team": [1]}, user=user)
        assert resp.status_code == 201
        obj = LLMSkill.objects.get(name="skill-zh")
        assert "专业机器人" in obj.skill_prompt

    def test_create_页面英文覆盖账号中文(self, mocker):
        mocker.patch(f"{LLM_MOD}.log_operation")
        user = _su()
        user.locale = "zh-Hans"
        user.save(update_fields=["locale"])
        resp = _dispatch(
            LLMViewSet,
            "create",
            "post",
            data={"name": "skill-ui-en", "team": [1]},
            user=user,
            headers={"HTTP_X_BK_LOCALE": "en"},
        )
        assert resp.status_code == 201
        obj = LLMSkill.objects.get(name="skill-ui-en")
        assert "professional assistant" in obj.skill_prompt

    def test_create_重名返回false(self, mocker):
        mocker.patch(f"{LLM_MOD}.log_operation")
        LLMSkill.objects.create(name="dup", team=[1])
        resp = _dispatch(LLMViewSet, "create", "post", data={"name": "dup", "team": [1]})
        assert _body(resp)["result"] is False

    def test_update_成功(self, mocker):
        mocker.patch(f"{LLM_MOD}.log_operation")
        skill = LLMSkill.objects.create(name="old", team=[1])
        data = {"name": "renamed", "team": [1], "skill_prompt": "新提示"}
        resp = _dispatch(LLMViewSet, "update", "put", data=data, pk=skill.id)
        assert _body(resp)["result"] is True
        skill.refresh_from_db()
        assert skill.name == "renamed"
        assert skill.skill_prompt == "新提示"

    @pytest.mark.parametrize(("method", "action"), [("patch", "partial_update"), ("put", "update")])
    def test_adding_management_and_usage_teams_keeps_kubernetes_bindings(self, mocker, method, action):
        mocker.patch(f"{LLM_MOD}.log_operation")
        bindings = [
            {"name": name, "id": tool_id, "kwargs": [{"key": "kubernetes_instances", "value": [{"id": "first-cluster"}]}]}
            for name, tool_id in [("kubernetes", 7), ("kubernetes_data_collection", 8)]
        ]
        skill = LLMSkill.objects.create(name="巡检助手", team=[1], usage_team=[1], tools=bindings)
        data = {"name": skill.name, "team": [1, 2], "usage_team": [1, 2, 3]}
        assert _body(_dispatch(LLMViewSet, action, method, data=data, pk=skill.id))["result"]
        skill.refresh_from_db()
        assert skill.team == [1, 2]
        assert skill.usage_team == [1, 2, 3]
        assert skill.tools == bindings

    def test_unrelated_save_preserves_concurrently_bound_tools_and_explicit_empty_removes_them(self, mocker, caplog):
        mocker.patch(f"{LLM_MOD}.log_operation")
        skill = LLMSkill.objects.create(name="assistant", team=[1])
        # Another editor commits tools after this request has read the instance.
        tools = [
            {
                "id": 7,
                "name": "alerts\nSENTINEL-NAME",
                "kwargs": [{"key": "password", "type": "password", "value": "SENTINEL-PASSWORD-9f3a"}],
            }
        ]
        LLMSkill.objects.filter(pk=skill.pk).update(tools=tools)
        mocker.patch.object(LLMViewSet, "get_object", return_value=skill)
        user = _su()
        data = {"name": skill.name, "team": [1], "skill_prompt": "changed"}
        caplog.set_level(logging.INFO, logger="opspilot")
        assert _body(_dispatch(LLMViewSet, "update", "put", data=data, pk=skill.id, user=user))["result"]
        skill.refresh_from_db()
        assert skill.tools == tools
        assert not [rec for rec in caplog.records if rec.msg.startswith("event=skill_tools_replaced")]
        assert _body(_dispatch(LLMViewSet, "update", "put", data={**data, "tools": []}, pk=skill.id, user=user))["result"]
        skill.refresh_from_db()
        assert skill.tools == []
        records = [rec for rec in caplog.records if rec.name == "opspilot" and rec.msg.startswith("event=skill_tools_replaced")]
        assert len(records) == 1
        record = records[0]
        assert record.msg == "event=skill_tools_replaced skill_id=%s actor=%s before_count=%s after_count=%s before=%s after=%s"
        assert record.args == (skill.id, user.username, 1, 0, "7:alerts SENTINEL-NAME", "-")
        rendered = record.getMessage()
        assert rendered == (
            f"event=skill_tools_replaced skill_id={skill.id} actor={user.username} "
            "before_count=1 after_count=0 before=7:alerts SENTINEL-NAME after=-"
        )
        formatted = logging.Formatter("%(levelname)s %(message)s").format(record)
        assert "SENTINEL-PASSWORD-9f3a" not in rendered
        assert "SENTINEL-PASSWORD-9f3a" not in formatted
        assert "\n" not in rendered

    def test_update_重名返回false(self, mocker):
        mocker.patch(f"{LLM_MOD}.log_operation")
        LLMSkill.objects.create(name="taken", team=[1])
        skill = LLMSkill.objects.create(name="me", team=[1])
        data = {"name": "taken", "team": [1]}
        resp = _dispatch(LLMViewSet, "update", "put", data=data, pk=skill.id)
        assert _body(resp)["result"] is False

    def test_destroy_记录操作(self, mocker):
        log = mocker.patch(f"{LLM_MOD}.log_operation")
        skill = LLMSkill.objects.create(name="todel", team=[1])
        resp = _dispatch(LLMViewSet, "destroy", "delete", pk=skill.id)
        assert resp.status_code == 204
        assert not LLMSkill.objects.filter(id=skill.id).exists()
        log.assert_called_once()


# ---------------------------------------------------------------------------
# LLMModelViewSet
# ---------------------------------------------------------------------------
class TestLLMModelViewSet:
    def test_search_by_groups(self):
        LLMModel.objects.create(name="m1", team=[1], model="x")
        resp = _dispatch(LLMModelViewSet, "search_by_groups", "post", data={})
        body = _body(resp)
        assert body["result"] is True
        assert "m1" in body["data"]

    def test_create_team为空(self):
        resp = _dispatch(LLMModelViewSet, "create", "post", data={"name": "m", "team": []})
        assert _body(resp)["result"] is False

    def test_create_成功落库(self, mocker):
        mocker.patch(f"{LLM_MOD}.log_operation")
        vendor = _vendor()
        data = {"name": "model-x", "team": [1], "vendor": vendor.id, "model": "gpt"}
        resp = _dispatch(LLMModelViewSet, "create", "post", data=data)
        assert _body(resp)["result"] is True
        obj = LLMModel.objects.get(name="model-x")
        assert obj.vendor_id == vendor.id
        assert obj.is_build_in is False
        assert obj.context_window_tokens == 200_000

    def test_create_拒绝越界上下文窗口(self, mocker):
        mocker.patch(f"{LLM_MOD}.log_operation")
        vendor = _vendor()
        data = {
            "name": "model-oob",
            "team": [1],
            "vendor": vendor.id,
            "model": "gpt",
            "context_window_tokens": 7999,
        }
        resp = _dispatch(LLMModelViewSet, "create", "post", data=data)
        assert _body(resp)["result"] is False
        assert not LLMModel.objects.filter(name="model-oob").exists()

    def test_create_同供应商同团队重名(self, mocker):
        mocker.patch(f"{LLM_MOD}.log_operation")
        vendor = _vendor()
        LLMModel.objects.create(name="dup-m", team=[1], vendor=vendor, model="a")
        data = {"name": "dup-m", "team": [1], "vendor": vendor.id, "model": "b"}
        resp = _dispatch(LLMModelViewSet, "create", "post", data=data)
        assert _body(resp)["result"] is False

    def test_validate_name_不同供应商不冲突(self):
        v1 = _vendor("v1")
        v2 = _vendor("v2")
        LLMModel.objects.create(name="same", team=[1], vendor=v1, model="a")
        vs = LLMModelViewSet()
        # 同名但不同供应商 -> 不冲突，返回空串
        msg = vs._validate_llm_model_name("same", [{"id": 1, "name": "T1"}], [1], v2.id)
        assert msg == ""
        # 同名同供应商 -> 冲突，返回团队名
        msg2 = vs._validate_llm_model_name("same", [{"id": 1, "name": "T1"}], [1], v1.id)
        assert msg2 == "T1"

    def test_destroy_保留关联智能体并置空模型(self, mocker):
        from apps.base.models import User

        mocker.patch(f"{LLM_MOD}.log_operation")
        mocker.patch(
            "apps.core.utils.viewset_utils.get_permission_rules",
            side_effect=lambda user, team, app, permission_key, include_children: {
                "team": [1] if permission_key == "provider.llm_model" else [],
                "instance": [],
            },
        )
        user = User.objects.create_user(username="model_operator", group_list=[{"id": 1, "name": "T1"}])
        user.permission = {"opspilot": {"provide_list-Delete"}}
        vendor = _vendor()
        m = LLMModel.objects.create(name="del-m", team=[1, 2], vendor=vendor, model="x")
        skill = LLMSkill.objects.create(name="keep-skill", team=[2], llm_model=m, is_template=False)

        resp = _dispatch(LLMModelViewSet, "destroy", "delete", user=user, pk=m.id)

        assert resp.status_code == 204
        assert not LLMModel.objects.filter(id=m.id).exists()
        assert LLMSkill.objects.filter(id=skill.id).exists()
        skill.refresh_from_db()
        assert skill.llm_model_id is None

    def test_update_重名返回false(self, mocker):
        mocker.patch(f"{LLM_MOD}.log_operation")
        vendor = _vendor()
        LLMModel.objects.create(name="taken-m", team=[1], vendor=vendor, model="a")
        m = LLMModel.objects.create(name="mine", team=[1], vendor=vendor, model="b")
        data = {"name": "taken-m", "team": [1], "vendor": vendor.id, "model": "b"}
        resp = _dispatch(LLMModelViewSet, "update", "put", data=data, pk=m.id)
        assert _body(resp)["result"] is False


# ---------------------------------------------------------------------------
# SkillRequestLogViewSet
# ---------------------------------------------------------------------------
class TestSkillRequestLogViewSet:
    def test_缺少skill_id(self):
        resp = _dispatch(SkillRequestLogViewSet, "list", "get")
        assert _body(resp)["result"] is False

    def test_skill不存在(self):
        resp = _dispatch(SkillRequestLogViewSet, "list", "get", query="?skill_id=999999")
        assert _body(resp)["result"] is False

    def test_超管正常返回日志(self):
        skill = LLMSkill.objects.create(name="logskill", team=[1])
        SkillRequestLog.objects.create(skill=skill, current_ip="10.0.0.1", request_detail={}, response_detail={})
        resp = _dispatch(SkillRequestLogViewSet, "list", "get", query=f"?skill_id={skill.id}")
        body = _body(resp)
        items = body.get("results") if isinstance(body, dict) else body
        assert len(items) == 1

    def test_retrieve_禁用405(self):
        skill = LLMSkill.objects.create(name="s", team=[1])
        log = SkillRequestLog.objects.create(skill=skill, current_ip="10.0.0.1", request_detail={}, response_detail={})
        resp = _dispatch(SkillRequestLogViewSet, "retrieve", "get", pk=log.id)
        assert resp.status_code == 405


# ---------------------------------------------------------------------------
# SkillToolsViewSet - 连接测试动作
# ---------------------------------------------------------------------------
class TestConnectionActions:
    def test_redis_成功(self, mocker):
        mocker.patch(f"{LLM_MOD}.SSRFValidator.validate", return_value=None)
        mocker.patch(f"{LLM_MOD}.normalize_redis_instance", return_value="inst")
        mocker.patch(f"{LLM_MOD}.test_redis_instance", return_value=True)
        resp = _dispatch(SkillToolsViewSet, "test_redis_connection", "post", data={"host": "redis.example.com", "port": 6379})
        body = _body(resp)
        assert body["result"] is True
        assert body["data"]["success"] is True

    def test_redis_ssrf拦截(self, mocker):
        # 私网地址应被 SSRFValidator 拦截，不应进入 normalize
        norm = mocker.patch(f"{LLM_MOD}.normalize_redis_instance")
        resp = _dispatch(SkillToolsViewSet, "test_redis_connection", "post", data={"host": "127.0.0.1", "port": 6379})
        assert resp.status_code == 400
        assert _body(resp)["result"] is False
        norm.assert_not_called()

    def test_redis_探测失败返回400(self, mocker):
        mocker.patch(f"{LLM_MOD}.SSRFValidator.validate", return_value=None)
        mocker.patch(f"{LLM_MOD}.normalize_redis_instance", return_value="inst")
        mocker.patch(f"{LLM_MOD}.test_redis_instance", return_value=False)
        resp = _dispatch(SkillToolsViewSet, "test_redis_connection", "post", data={"host": "redis.example.com"})
        assert resp.status_code == 400
        assert _body(resp)["result"] is False

    def test_redis_url_takes_precedence_over_host(self, mocker):
        validate = mocker.patch(f"{LLM_MOD}.SSRFValidator.validate")
        mocker.patch(f"{LLM_MOD}.normalize_redis_instance", return_value="inst")
        mocker.patch(f"{LLM_MOD}.test_redis_instance", side_effect=TypeError("invalid instance"))
        data = {"url": "https://redis.example.com", "host": "fallback.example.com"}
        response = _dispatch(SkillToolsViewSet, "test_redis_connection", "post", data=data)
        validate.assert_called_once_with(data["url"])
        assert response.status_code == 400
        assert _body(response) == {"result": False, "message": "Redis connection test failed: invalid instance"}

    def test_redis_unexpected_driver_error_propagates(self, mocker):
        mocker.patch(f"{LLM_MOD}.SSRFValidator.validate")
        mocker.patch(f"{LLM_MOD}.normalize_redis_instance", return_value="inst")
        error = RuntimeError("unexpected")
        mocker.patch(f"{LLM_MOD}.test_redis_instance", side_effect=error)
        with pytest.raises(RuntimeError) as caught:
            _dispatch(SkillToolsViewSet, "test_redis_connection", "post", data={"host": "redis.example.com"})
        assert caught.value is error

    def test_mysql_成功(self, mocker):
        mocker.patch(f"{LLM_MOD}.SSRFValidator.validate", return_value=None)
        mocker.patch(f"{LLM_MOD}.normalize_mysql_instance", return_value="inst")
        mocker.patch(f"{LLM_MOD}.test_mysql_instance", return_value=True)
        resp = _dispatch(SkillToolsViewSet, "test_mysql_connection", "post", data={"host": "db.example.com", "port": 3306})
        assert _body(resp)["result"] is True

    def test_mysql_异常返回400(self, mocker):
        mocker.patch(f"{LLM_MOD}.SSRFValidator.validate", return_value=None)
        mocker.patch(f"{LLM_MOD}.normalize_mysql_instance", side_effect=RuntimeError("boom"))
        resp = _dispatch(SkillToolsViewSet, "test_mysql_connection", "post", data={"host": "db.example.com"})
        assert resp.status_code == 400
        assert "boom" in _body(resp)["message"]

    def test_oracle_成功(self, mocker):
        mocker.patch(f"{LLM_MOD}.SSRFValidator.validate", return_value=None)
        mocker.patch(f"{LLM_MOD}.normalize_oracle_instance", return_value="inst")
        mocker.patch(f"{LLM_MOD}.test_oracle_instance", return_value=True)
        resp = _dispatch(SkillToolsViewSet, "test_oracle_connection", "post", data={"host": "ora.example.com", "port": 1521})
        assert _body(resp)["result"] is True

    def test_postgres_成功(self, mocker):
        mocker.patch(f"{LLM_MOD}.SSRFValidator.validate", return_value=None)
        mocker.patch(f"{LLM_MOD}.normalize_postgres_instance", return_value="inst")
        mocker.patch(f"{LLM_MOD}.test_postgres_instance", return_value=True)
        resp = _dispatch(SkillToolsViewSet, "test_postgres_connection", "post", data={"host": "pg.example.com", "port": 5432})
        assert _body(resp)["result"] is True

    def test_mssql_成功(self, mocker):
        mocker.patch(f"{LLM_MOD}.SSRFValidator.validate", return_value=None)
        mocker.patch("apps.opspilot.metis.llm.tools.mssql.connection.normalize_mssql_instance", return_value="inst")
        mocker.patch("apps.opspilot.metis.llm.tools.mssql.connection.test_mssql_instance", return_value=True)
        resp = _dispatch(SkillToolsViewSet, "test_mssql_connection", "post", data={"host": "mssql.example.com", "port": 1433})
        assert _body(resp)["result"] is True

    def test_es_成功(self, mocker):
        mocker.patch(f"{LLM_MOD}.SSRFValidator.validate", return_value=None)
        mocker.patch(f"{LLM_MOD}.normalize_es_instance", return_value="inst")
        mocker.patch(f"{LLM_MOD}.test_es_instance", return_value=True)
        resp = _dispatch(SkillToolsViewSet, "test_es_connection", "post", data={"url": "https://es.example.com:9200"})
        assert _body(resp)["result"] is True

    def test_es_url_ssrf拦截(self, mocker):
        norm = mocker.patch(f"{LLM_MOD}.normalize_es_instance")
        resp = _dispatch(SkillToolsViewSet, "test_es_connection", "post", data={"url": "http://169.254.169.254/"})
        body = _body(resp)
        assert resp.status_code == 400
        assert body["code"] == "CONNECTION_TARGET_FORBIDDEN"
        assert "data" not in body
        norm.assert_not_called()

    def test_jenkins_成功(self, mocker):
        mocker.patch(f"{LLM_MOD}.SSRFValidator.validate", return_value=None)
        mocker.patch(f"{LLM_MOD}.normalize_jenkins_instance", return_value="inst")
        mocker.patch(f"{LLM_MOD}.test_jenkins_instance", return_value=True)
        resp = _dispatch(SkillToolsViewSet, "test_jenkins_connection", "post", data={"jenkins_url": "https://ci.example.com"})
        assert _body(resp)["result"] is True

    def test_kubernetes_成功(self, mocker):
        mocker.patch(f"{LLM_MOD}.SSRFValidator.validate", return_value=None)
        mocker.patch(f"{LLM_MOD}.normalize_kubernetes_instance", return_value="inst")
        mocker.patch(f"{LLM_MOD}.test_kubernetes_instance", return_value=True)
        kubeconfig = "apiVersion: v1\nclusters:\n- cluster:\n    server: https://k8s.example.com:6443\n"
        resp = _dispatch(SkillToolsViewSet, "test_kubernetes_connection", "post", data={"kubeconfig_data": kubeconfig})
        assert _body(resp)["result"] is True

    def test_kubernetes_kubeconfig私网server拦截(self, mocker):
        norm = mocker.patch(f"{LLM_MOD}.normalize_kubernetes_instance")
        kubeconfig = "apiVersion: v1\nclusters:\n- cluster:\n    server: https://10.0.0.5:6443\n"
        resp = _dispatch(SkillToolsViewSet, "test_kubernetes_connection", "post", data={"kubeconfig_data": kubeconfig})
        body = _body(resp)
        assert resp.status_code == 400
        assert body["code"] == "NETWORK_WHITELIST_REQUIRED"
        assert body["message"] == "The target IP is not in the allowlist. Add it in System Management > Network Allowlist."
        assert body["data"]["network_whitelist_url"] == "/system-manager/settings/network-whitelist"
        assert body["data"]["action_label"] == "Open Network Allowlist"
        norm.assert_not_called()


class TestGetMcpTools:
    def test_缓存命中(self, mocker):
        mocker.patch(f"{LLM_MOD}.SSRFValidator.validate", return_value=None)
        mocker.patch(f"{LLM_MOD}.get_cached_mcp_tools", return_value=[{"name": "tool"}])
        resp = _dispatch(SkillToolsViewSet, "get_mcp_tools", "post", data={"server_url": "https://mcp.example.com"})
        body = _body(resp)
        assert body["result"] is True
        assert body["cached"] is True
        assert body["data"] == [{"name": "tool"}]

    def test_缺少server_url(self):
        resp = _dispatch(SkillToolsViewSet, "get_mcp_tools", "post", data={})
        assert _body(resp)["result"] is False

    def test_启用认证缺token(self, mocker):
        mocker.patch(f"{LLM_MOD}.SSRFValidator.validate", return_value=None)
        mocker.patch(f"{LLM_MOD}.get_cached_mcp_tools", return_value=None)
        resp = _dispatch(
            SkillToolsViewSet,
            "get_mcp_tools",
            "post",
            data={"server_url": "https://mcp.example.com", "enable_auth": True, "auth_token": ""},
        )
        assert _body(resp)["result"] is False


class TestImportZip:
    def test_无文件返回400(self):
        from apps.opspilot.viewsets.llm_view import SkillPackageViewSet

        factory = APIRequestFactory()
        request = factory.post("/", data={}, format="multipart")
        force_authenticate(request, user=_su())
        request.COOKIES["current_team"] = "1"
        r = SkillPackageViewSet.as_view({"post": "import_zip"})(request)
        assert r.status_code == 400
        assert _body(r)["result"] is False

    def test_非zip后缀返回400(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from apps.opspilot.viewsets.llm_view import SkillPackageViewSet

        upload = SimpleUploadedFile("pkg.txt", b"data", content_type="text/plain")
        factory = APIRequestFactory()
        request = factory.post("/", data={"file": upload}, format="multipart")
        force_authenticate(request, user=_su())
        request.COOKIES["current_team"] = "1"
        r = SkillPackageViewSet.as_view({"post": "import_zip"})(request)
        assert r.status_code == 400

    def test_导入zip成功落库(self, mocker):
        from pathlib import Path

        from django.core.files.uploadedfile import SimpleUploadedFile

        from apps.opspilot.models import SkillPackage
        from apps.opspilot.services.skill_package.importer import SkillPackageImportResult
        from apps.opspilot.viewsets.llm_view import SkillPackageViewSet

        result = SkillPackageImportResult(
            skill_id="k8s-pack",
            name="K8s Pack",
            version="1.0.0",
            description="desc",
            category="ops",
            required_tools=["kubernetes"],
            triggers=["异常"],
            storage_path=Path("/tmp/k8s-pack"),
            manifest={"id": "k8s-pack"},
            skill_markdown="# guide",
        )
        mocker.patch(f"{LLM_MOD}.SkillPackageImporter.import_zip", return_value=result)
        mocker.patch(f"{LLM_MOD}.log_operation")
        # 构造真实 ZIP 字节流喂入存储边界（importer 已打桩，不真正解压）
        zip_bytes = b"PK\x03\x04fake-zip-content"
        upload = SimpleUploadedFile("pkg.zip", zip_bytes, content_type="application/zip")
        factory = APIRequestFactory()
        request = factory.post("/", data={"file": upload}, format="multipart")
        force_authenticate(request, user=_su())
        request.COOKIES["current_team"] = "1"
        r = SkillPackageViewSet.as_view({"post": "import_zip"})(request)
        body = _body(r)
        assert body["result"] is True
        pkg = SkillPackage.objects.get(package_id="k8s-pack")
        assert pkg.name == "K8s Pack"
        assert pkg.team == [1]
