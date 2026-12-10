"""opspilot-views2 切片: viewsets/model_vendor_view.ModelVendorViewSet 真实 DRF + DB 测试。

- list: 真实 ORM 统计每个 vendor 的启用模型数(model_count),超管走全量;
- test_connection action(经 __wrapped__ 绕鉴权): openai/anthropic 各路由到对应
  ModelVendorSyncService 方法,异常被包装为 {"result": False};serializer 校验失败抛 400;
- sync_models action: 委托 sync_vendor_models,ValueError/Exception 转 {"result": False};
- destroy: 在组织和模型授权范围内，级联删除供应商和四类模型。
数据库和序列化器走真实路径，供应商外部调用和授权规则查询使用替身。
"""

import json
from types import SimpleNamespace

import pydantic.root_model  # noqa
import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.opspilot.models import Bot, BotWorkFlow, EmbedProvider, LLMModel, LLMSkill, OCRProvider, RerankProvider, WikiKnowledgeBase
from apps.opspilot.models.model_provider_mgmt import ModelVendor
from apps.opspilot.viewsets.model_vendor_view import ModelVendorViewSet

pytestmark = pytest.mark.django_db


def _body(resp):
    if hasattr(resp, "data") and not hasattr(resp, "content"):
        return resp.data
    return json.loads(resp.content.decode("utf-8"))


def _su():
    from apps.base.models import User

    u = User.objects.create_user(
        username=f"mv_su_{User.objects.count()}",
        password="x",
        domain="domain.com",
        locale="en",
        group_list=[{"id": 1, "name": "T1"}],
    )
    u.is_superuser = True
    u.save()
    return u


def _vendor(name="v", team=None):
    return ModelVendor.objects.create(name=name, vendor_type="openai", api_base="http://api", api_key="sk", team=team or [1])


class TestList:
    def test_统计启用模型数(self):
        user = _su()
        v1 = _vendor("v1")
        v2 = _vendor("v2")
        # v1: 2 个启用 LLM + 1 个禁用(不计) + 1 个启用 Embed = 3
        LLMModel.objects.create(name="a", vendor=v1, model="a", enabled=True)
        LLMModel.objects.create(name="b", vendor=v1, model="b", enabled=True)
        LLMModel.objects.create(name="c", vendor=v1, model="c", enabled=False)
        EmbedProvider.objects.create(name="e", vendor=v1, model="e", enabled=True)
        # v2: 无模型 -> 0
        factory = APIRequestFactory()
        request = factory.get("/")
        force_authenticate(request, user=user)
        request.COOKIES["current_team"] = "1"
        resp = ModelVendorViewSet.as_view({"get": "list"})(request)

        assert resp.status_code == 200
        body = _body(resp)
        assert body["result"] is True
        counts = {item["id"]: item["model_count"] for item in body["data"]}
        assert counts[v1.id] == 3
        assert counts[v2.id] == 0


class TestTestConnection:
    def _call(self, data):
        viewset = ModelVendorViewSet()
        viewset.loader = None
        request = SimpleNamespace(data=data, user=SimpleNamespace(locale="en"))
        return ModelVendorViewSet.test_connection.__wrapped__(viewset, request)

    def test_openai路由到fetch_models(self, mocker):
        m = mocker.patch("apps.opspilot.viewsets.model_vendor_view.ModelVendorSyncService.fetch_models_with_credentials")
        resp = self._call({"api_base": "http://api.x", "api_key": "sk-1", "protocol_type": "openai"})
        assert _body(resp) == {"result": True}
        m.assert_called_once()
        assert m.call_args.kwargs["protocol_type"] == "openai"

    def test_anthropic真供应商路由到test_anthropic(self, mocker):
        m = mocker.patch("apps.opspilot.viewsets.model_vendor_view.ModelVendorSyncService.test_anthropic_connection")
        resp = self._call({"api_base": "http://api.x", "api_key": "sk-1", "protocol_type": "anthropic", "vendor_type": "anthropic"})
        assert _body(resp)["result"] is True
        # 真 anthropic 不传 model 参数(用默认 claude)
        assert "model" not in m.call_args.kwargs

    def test_deepseek_anthropic协议用deepseek模型(self, mocker):
        m = mocker.patch("apps.opspilot.viewsets.model_vendor_view.ModelVendorSyncService.test_anthropic_connection")
        resp = self._call({"api_base": "http://api.x", "api_key": "sk-1", "protocol_type": "anthropic", "vendor_type": "deepseek"})
        assert _body(resp)["result"] is True
        assert m.call_args.kwargs["model"] == "deepseek-chat"

    def test_异常被包装为result_false(self, mocker):
        mocker.patch(
            "apps.opspilot.viewsets.model_vendor_view.ModelVendorSyncService.fetch_models_with_credentials",
            side_effect=Exception("connect refused"),
        )
        resp = self._call({"api_base": "http://api.x", "api_key": "sk-1", "protocol_type": "openai"})
        body = _body(resp)
        assert body["result"] is False
        assert "connect refused" in body["message"]

    def test_缺api_key校验失败抛400(self):
        # password_changed 默认 True 时 api_key 必填,serializer.is_valid(raise_exception)
        viewset = ModelVendorViewSet()
        viewset.loader = None
        request = SimpleNamespace(data={"api_base": "http://api.x"}, user=SimpleNamespace(locale="en"))
        from rest_framework.exceptions import ValidationError

        with pytest.raises(ValidationError):
            ModelVendorViewSet.test_connection.__wrapped__(viewset, request)


class TestSyncModels:
    def _call(self, vendor):
        viewset = ModelVendorViewSet()
        viewset.loader = None
        viewset.get_object = lambda: vendor
        request = SimpleNamespace(user=SimpleNamespace(locale="en"))
        return ModelVendorViewSet.sync_models.__wrapped__(viewset, request, pk=vendor.id)

    def test_成功委托服务(self, mocker):
        v = _vendor()
        m = mocker.patch("apps.opspilot.viewsets.model_vendor_view.ModelVendorSyncService.sync_vendor_models")
        resp = self._call(v)
        assert _body(resp) == {"result": True}
        m.assert_called_once()
        assert m.call_args[0][0] is v

    def test_valueerror转result_false(self, mocker):
        v = _vendor()
        mocker.patch(
            "apps.opspilot.viewsets.model_vendor_view.ModelVendorSyncService.sync_vendor_models",
            side_effect=ValueError("not supported"),
        )
        body = _body(self._call(v))
        assert body["result"] is False
        assert "not supported" in body["message"]

    def test_泛异常转result_false(self, mocker):
        v = _vendor()
        mocker.patch(
            "apps.opspilot.viewsets.model_vendor_view.ModelVendorSyncService.sync_vendor_models",
            side_effect=RuntimeError("boom"),
        )
        body = _body(self._call(v))
        assert body["result"] is False
        assert "boom" in body["message"]


class TestDestroy:
    @staticmethod
    def _normal_user():
        from apps.base.models import User

        user = User.objects.create_user(username="vendor_operator", group_list=[{"id": 1, "name": "T1"}])
        user.permission = {"opspilot": {"provide_list-Delete"}}
        return user

    @staticmethod
    def _delete(vendor, user):
        factory = APIRequestFactory()
        request = factory.delete("/")
        request.COOKIES["current_team"] = "1"
        force_authenticate(request, user=user)
        return ModelVendorViewSet.as_view({"delete": "destroy"})(request, pk=vendor.id)

    def test_仅有模型管理权限即可删除供应商及模型(self, mocker):
        allowed = {"provider.llm_model", "provider.embed_model", "provider.ocr_model", "provider.rerank_model"}
        mocker.patch(
            "apps.core.utils.viewset_utils.get_permission_rules",
            side_effect=lambda user, team, app, permission_key, include_children: {
                "team": [1] if permission_key in allowed else [],
                "instance": [],
            },
        )
        user = self._normal_user()
        vendor = _vendor()
        other_vendor = _vendor("other")
        models = []
        for provider_class in (LLMModel, EmbedProvider, OCRProvider, RerankProvider):
            models.append(provider_class.objects.create(name="enabled", vendor=vendor, team=[1, 2]))
            models.append(provider_class.objects.create(name="disabled", vendor=vendor, team=[1], enabled=False))
        other_model = LLMModel.objects.create(name="other", vendor=other_vendor, team=[1])
        llm = LLMModel.objects.get(vendor=vendor, enabled=True)
        embed = EmbedProvider.objects.get(vendor=vendor, enabled=True)
        skill = LLMSkill.objects.create(name="Agent", llm_model=llm, team=[2])
        wiki = WikiKnowledgeBase.objects.create(name="Wiki", team=[2], llm_model=llm, embed_provider=embed, vision_model=llm)
        bot = Bot.objects.create(name="Workbench", team=[2])
        node = {"id": "intent", "type": "intent_classification", "data": {"type": "intent_classification", "config": {"llmModel": llm.pk}}}
        flow = {"nodes": [node], "edges": []}
        workflow = BotWorkFlow.objects.create(bot=bot, flow_json=flow, web_json=flow)

        response = self._delete(vendor, user)

        assert response.status_code == 204
        response.render()
        assert response.status_code == 200
        assert _body(response) == {"result": True, "code": "20000", "message": "success", "data": None}
        assert not ModelVendor.objects.filter(id=vendor.id).exists()
        for model in models:
            assert not type(model).objects.filter(id=model.id).exists()
        assert ModelVendor.objects.filter(id=other_vendor.id).exists()
        assert LLMModel.objects.filter(id=other_model.id, vendor=other_vendor).exists()
        skill.refresh_from_db()
        assert skill.llm_model_id is None
        wiki.refresh_from_db()
        assert (wiki.llm_model_id, wiki.embed_provider_id, wiki.vision_model_id) == (None, None, None)
        workflow.refresh_from_db()
        assert workflow.flow_json == flow
        assert workflow.web_json == flow

    def test_无权删除其他组织的供应商(self):
        vendor = _vendor(team=[2])
        llm = LLMModel.objects.create(name="llm", vendor=vendor, team=[2])

        response = self._delete(vendor, self._normal_user())

        assert response.status_code == 403
        assert ModelVendor.objects.filter(id=vendor.id).exists()
        assert LLMModel.objects.filter(id=llm.id, vendor=vendor).exists()

    @pytest.mark.parametrize(("embed_team", "embed_permission"), [([1], "View"), ([2], "Operate")])
    def test_任一模型无删除权限时完整保留(self, mocker, embed_team, embed_permission):
        vendor = _vendor()
        llm = LLMModel.objects.create(name="llm", vendor=vendor, team=[1])
        embed = EmbedProvider.objects.create(name="embed", vendor=vendor, team=embed_team, enabled=False)
        rules = {
            "provider.llm_model": {"team": [], "instance": [{"id": llm.id, "permission": ["Operate"]}]},
            "provider.embed_model": {"team": [], "instance": [{"id": embed.id, "permission": [embed_permission]}]},
        }
        mocker.patch(
            "apps.core.utils.viewset_utils.get_permission_rules",
            side_effect=lambda user, team, app, permission_key, include_children: rules[permission_key],
        )

        response = self._delete(vendor, self._normal_user())

        assert response.status_code == 403
        assert ModelVendor.objects.filter(id=vendor.id).exists()
        assert LLMModel.objects.filter(id=llm.id, vendor=vendor).exists()
        assert EmbedProvider.objects.filter(id=embed.id, vendor=vendor).exists()

    def test_模块审计员不能删除供应商(self, mocker):
        vendor = _vendor()
        llm = LLMModel.objects.create(name="llm", vendor=vendor, team=[1])
        user = self._normal_user()
        user.roles = ["opspilot--module_auditor"]
        audit_log = mocker.patch("apps.opspilot.viewsets.model_vendor_view.log_operation")

        response = self._delete(vendor, user)

        assert response.status_code == 403
        assert ModelVendor.objects.filter(id=vendor.id).exists()
        assert LLMModel.objects.filter(id=llm.id, vendor=vendor).exists()
        audit_log.assert_not_called()

    def test_无引用正常删除(self):
        vendor = _vendor()

        response = self._delete(vendor, _su())

        assert response.status_code == 204
        assert not ModelVendor.objects.filter(id=vendor.id).exists()
