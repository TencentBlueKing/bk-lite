import logging

import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.log.constants.victoriametrics import VictoriaLogsConstants
from apps.mlops.constants import TrainJobStatus
from apps.mlops.models.log_clustering import LogClusteringServing, LogClusteringTrainJob
from apps.opspilot.metis.llm.tools.mlops.bindings import prompts_by_tool
from apps.opspilot.metis.llm.tools.mlops.cluster import mlops_predict_log_clustering
from apps.opspilot.metis.llm.tools.mlops.predict import mlops_predict_timeseries
from apps.opspilot.metis.llm.tools.tools_loader import ToolsLoader
from apps.opspilot.models import ChatAttachment
from apps.opspilot.services.builtin_tools import BUILTIN_LOG_TOOL_ID, BUILTIN_MLOPS_TOOL_ID, BUILTIN_MLOPS_TOOL_NAME
from apps.opspilot.services.python_sandbox.attachments import issue_attachment_grant
from apps.opspilot.viewsets.llm_view import SkillToolsViewSet

pytestmark = pytest.mark.django_db

CALLER = {
    "username": "alice",
    "domain": "domain.com",
    "team_id": 1,
    "include_children": False,
}


def _serving(name, *, port=3000, builtin=False):
    train_job = LogClusteringTrainJob.objects.create(
        name=f"job-{name}",
        description="",
        team=[1],
        status=TrainJobStatus.COMPLETED,
        algorithm="Spell",
        dataset_version=None,
        hyperopt_config={},
        is_builtin=builtin,
    )
    return LogClusteringServing.objects.create(
        name=name,
        description="",
        team=[1],
        train_job=train_job,
        model_version="latest",
        status="inactive",
        container_info={"port": port} if port else {},
        is_builtin=builtin,
    )


def _config(**extra):
    configurable = {
        "caller_identity": CALLER,
        "locale": "zh-Hans",
        "user_timezone": "Asia/Shanghai",
        "cluster_user_text": "说明在上一行\nERROR disk full",
        "cluster_attachment_ids": [],
        "log_tool_selected": False,
    }
    configurable.update(extra)
    return {"configurable": configurable}


def _upstream():
    return {
        "summary": {
            "total_logs": 2,
            "matched_logs": 1,
            "unknown_logs": 6,
            "num_templates": 1,
            "coverage_rate": 0.5,
            "processing_time_ms": 3.0,
        },
        "template_groups": [
            {
                "cluster_id": 1,
                "template": "ERROR disk full",
                "count": 1,
                "percentage": 50.0,
                "log_indices": [0, 1, 2, 3, 4, 5],
                "sample_logs": ["s1", "s2", "s3", "s4", "s5", "s6"],
            }
        ],
        "unknown_logs": [{"index": index, "log": f"unknown-{index}", "reason": "no_matching_template"} for index in range(6)],
        "model_info": {"source": "Spell"},
        "details": [{"log": "full detail"}],
    }


def test_one_bound_serving_ignores_model_serving_id_and_clusters_the_paste(monkeypatch):
    serving = _serving("Spell")
    calls = []
    log_calls = []

    class FakeMLOps:
        def predict_log_clustering_serving(self, **kwargs):
            calls.append(kwargs)
            return {"result": True, "data": _upstream()}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.mlops.cluster.MLOps", FakeMLOps)
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.mlops.cluster.call_log_rpc",
        lambda *args, **kwargs: log_calls.append((args, kwargs)) or {"success": True, "data": []},
    )

    result = mlops_predict_log_clustering.invoke(
        {"use_user_message": True, "serving_id": serving.id + 50, "keyword": "disk"},
        config=_config(log_clustering_serving_ids=f"[{serving.id}]", log_tool_selected=True),
    )

    assert result["success"] is True
    assert result["dropped_lines"] == 0
    assert result["summary"]["unknown_logs"] == 6
    assert result["unknown_count"] == 6
    assert result["unknown_samples"] == [f"unknown-{index}" for index in range(5)]
    assert "unknown_logs" not in result
    assert "model_info" not in result
    assert "details" not in result
    group = result["template_groups"][0]
    assert group == {
        "cluster_id": 1,
        "template": "ERROR disk full",
        "count": 1,
        "percentage": 50.0,
        "sample_logs": ["s1", "s2", "s3", "s4", "s5"],
    }
    assert log_calls == []
    assert len(calls) == 1
    assert calls[0]["serving_id"] == serving.id
    assert calls[0]["data"] == ["说明在上一行", "ERROR disk full"]
    assert calls[0]["config"] == {"return_details": False, "max_samples": 5}
    assert "request" not in calls[0]
    assert calls[0]["actor_context"]["username"] == "alice"
    assert calls[0]["actor_context"]["domain"] == "domain.com"
    assert calls[0]["actor_context"]["team_id"] == 1
    assert "permission" not in calls[0]["actor_context"]


def _patch_boundaries(monkeypatch, calls, log_calls, payload=None, rpc_data=None):
    body = _upstream() if payload is None else payload

    class FakeMLOps:
        def predict_log_clustering_serving(self, **kwargs):
            calls.append(kwargs)
            return {"result": True, "data": body}

    def _rpc(*args, **kwargs):
        log_calls.append((args, kwargs))
        return {"success": True, "data": [] if rpc_data is None else rpc_data}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.mlops.cluster.MLOps", FakeMLOps)
    monkeypatch.setattr("apps.opspilot.metis.llm.tools.mlops.cluster.call_log_rpc", _rpc)


def _invoke(arguments, **config):
    return mlops_predict_log_clustering.invoke(arguments, config=_config(**config))


def test_several_bound_ids_without_serving_id_lists_names_and_does_not_predict(monkeypatch):
    first = _serving("alpha")
    second = _serving("beta")
    calls = []
    log_calls = []
    _patch_boundaries(monkeypatch, calls, log_calls)

    result = _invoke(
        {"use_user_message": True},
        log_clustering_serving_ids=f"[{first.id}, {second.id}]",
        log_tool_selected=True,
    )

    assert result["success"] is False
    assert f"{first.id}:alpha" in result["error"]
    assert f"{second.id}:beta" in result["error"]
    assert calls == []
    assert log_calls == []


def test_serving_id_outside_the_bound_list_is_rejected_before_any_log_fetch(monkeypatch):
    first = _serving("alpha")
    second = _serving("beta")
    calls = []
    log_calls = []
    _patch_boundaries(monkeypatch, calls, log_calls)
    attachment_reads = []
    original_filter = ChatAttachment.objects.filter
    monkeypatch.setattr(
        ChatAttachment.objects,
        "filter",
        lambda *args, **kwargs: attachment_reads.append(kwargs) or original_filter(*args, **kwargs),
    )

    result = _invoke(
        {"use_user_message": True, "serving_id": second.id + 50},
        log_clustering_serving_ids=f"[{first.id}, {second.id}]",
        log_tool_selected=True,
        cluster_attachment_ids=[1],
    )

    assert result["success"] is False
    assert result["error"].startswith("serving_id 必须是已绑定的服务之一")
    assert f"{first.id}:alpha" in result["error"]
    assert f"{second.id}:beta" in result["error"]
    assert calls == []
    assert log_calls == []
    assert attachment_reads == []


def test_named_group_instruction_points_at_log_list_groups():
    assert "log_list_groups" in mlops_predict_log_clustering.description
    assert "log_list_groups" in mlops_predict_log_clustering.args_schema.model_fields["log_group_ids"].description


def test_unbound_serving_fails_before_any_log_fetch(monkeypatch):
    calls = []
    log_calls = []
    _patch_boundaries(monkeypatch, calls, log_calls)

    attachment_reads = []
    original_filter = ChatAttachment.objects.filter
    monkeypatch.setattr(
        ChatAttachment.objects,
        "filter",
        lambda *args, **kwargs: attachment_reads.append(kwargs) or original_filter(*args, **kwargs),
    )

    result = _invoke({}, log_tool_selected=True, cluster_attachment_ids=[1])

    assert result == {"success": False, "error": "智能体还没有绑定日志聚类发布记录"}
    assert calls == []
    assert log_calls == []
    assert attachment_reads == []


def test_attachment_beats_paste_and_log_center(monkeypatch):
    serving = _serving("Spell")
    first, second = ChatAttachment.objects.bulk_create(
        [
            ChatAttachment(
                file="chat/first.txt",
                original_name="first.txt",
                mime_type="text/plain",
                size=4,
                status=ChatAttachment.STATUS_READY,
                parsed_text="from-first",
                owner_key="alice",
                team_id="1",
            ),
            ChatAttachment(
                file="chat/second.txt",
                original_name="second.txt",
                mime_type="text/plain",
                size=8,
                status=ChatAttachment.STATUS_READY,
                parsed_text="from-second",
                owner_key="alice",
                team_id="1",
            ),
        ]
    )
    calls = []
    log_calls = []
    _patch_boundaries(monkeypatch, calls, log_calls)

    result = _invoke(
        {"use_user_message": True, "keyword": "disk"},
        log_clustering_serving_ids=f"[{serving.id}]",
        log_tool_selected=True,
        cluster_user_text="ERROR disk full",
        cluster_attachment_ids=[second.id, first.id],
        sandbox_attachment_grant=issue_attachment_grant(owner_key="alice", team_id="1", attachments=[second, first]),
    )

    assert result["success"] is True
    assert calls[0]["data"] == ["from-second", "from-first"]
    assert log_calls == []


def test_attachment_without_grant_does_not_read_another_owners_text(monkeypatch):
    serving = _serving("Spell")
    foreign = ChatAttachment.objects.create(
        file="chat/foreign.txt",
        original_name="foreign.txt",
        mime_type="text/plain",
        size=8,
        status=ChatAttachment.STATUS_READY,
        parsed_text="SENTINEL-FOREIGN-LOG",
        owner_key="bob",
        team_id="2",
    )
    owned = ChatAttachment.objects.create(
        file="chat/owned.txt",
        original_name="owned.txt",
        mime_type="text/plain",
        size=5,
        status=ChatAttachment.STATUS_READY,
        parsed_text="owned-line",
        owner_key="alice",
        team_id="1",
    )
    calls = []
    log_calls = []
    _patch_boundaries(monkeypatch, calls, log_calls)

    stolen = _invoke(
        {},
        log_clustering_serving_ids=f"[{serving.id}]",
        cluster_attachment_ids=[foreign.id],
    )
    mixed = _invoke(
        {},
        log_clustering_serving_ids=f"[{serving.id}]",
        cluster_attachment_ids=[foreign.id, owned.id],
        sandbox_attachment_grant=issue_attachment_grant(owner_key="alice", team_id="1", attachments=[owned]),
    )

    assert stolen == {"success": False, "error": "没有可聚类的内容"}
    assert mixed["success"] is True
    assert len(calls) == 1
    assert calls[0]["data"] == ["owned-line"]
    assert "SENTINEL-FOREIGN-LOG" not in str(calls)


def test_predict_rejection_is_a_warning_and_omits_the_upstream_message(monkeypatch, caplog):
    serving = _serving("Spell")
    calls = []
    log_calls = []

    class FakeMLOps:
        def predict_log_clustering_serving(self, **kwargs):
            calls.append(kwargs)
            return {"result": False, "message": "SENTINEL-UPSTREAM-REJECT"}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.mlops.cluster.MLOps", FakeMLOps)
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.mlops.cluster.call_log_rpc",
        lambda *args, **kwargs: log_calls.append((args, kwargs)) or {"success": True, "data": []},
    )

    with caplog.at_level(logging.INFO, logger="opspilot"):
        result = mlops_predict_log_clustering.invoke(
            {"use_user_message": True},
            config=_config(log_clustering_serving_ids=f"[{serving.id}]"),
        )

    assert result == {"success": False, "error": "SENTINEL-UPSTREAM-REJECT"}
    assert "SENTINEL-UPSTREAM-REJECT" not in caplog.text
    rejected = [
        record
        for record in caplog.records
        if record.msg == "event=mlops_log_clustering_rejected serving_id=%s failed_stage=%s error_type=%s lines=%s dropped_lines=%s"
    ]
    assert rejected[-1].levelno == logging.WARNING
    assert rejected[-1].args[:3] == (serving.id, "predict", "rejected")
    assert not any(str(record.msg).startswith("event=mlops_log_clustering_finished") for record in caplog.records)


def test_missing_log_tells_the_user_to_paste_or_upload(monkeypatch):
    serving = _serving("Spell")
    calls = []
    log_calls = []
    _patch_boundaries(monkeypatch, calls, log_calls)

    result = _invoke(
        {"use_user_message": False},
        log_clustering_serving_ids=f"[{serving.id}]",
        log_tool_selected=False,
        cluster_user_text="ERROR disk full",
    )

    assert result == {"success": False, "error": "没有日志可聚类。请把日志贴进对话，或上传 txt。"}
    assert calls == []
    assert log_calls == []


def test_log_center_sends_message_lines_and_an_empty_keyword_list(monkeypatch):
    serving = _serving("Spell")
    calls = []
    log_calls = []
    hits = [{"message": "ERROR disk full", "host": "secret-host"}, {"message": "", "host": "skip"}, "plain line"]
    _patch_boundaries(monkeypatch, calls, log_calls, rpc_data=hits)

    result = _invoke(
        {},
        log_clustering_serving_ids=f"[{serving.id}]",
        log_tool_selected=True,
        cluster_user_text="请看一下磁盘",
        cluster_attachment_ids=[],
    )

    assert result["success"] is True
    assert result["template_groups"][0]["template"] == "ERROR disk full"
    assert "secret-host" not in str(result)
    assert calls[0]["data"] == ["ERROR disk full", "plain line"]
    method, kwargs = log_calls[0][0][0], log_calls[0][1]
    assert method == "search_structured"
    assert kwargs["query_data"]["keywords"] == []
    assert kwargs["query_data"]["log_group_ids"] == []
    assert kwargs["query_data"]["limit"] == min(1000, VictoriaLogsConstants.QUERY_LIMIT_MAX)
    assert len(kwargs["query_data"]["time_range"]) == 2


def test_keyword_must_be_a_case_insensitive_substring_before_rpc(monkeypatch):
    serving = _serving("Spell")
    calls = []
    log_calls = []
    _patch_boundaries(monkeypatch, calls, log_calls, rpc_data=[{"message": "ERROR disk full", "host": "secret-host"}])

    refused = _invoke(
        {"keyword": "network"},
        log_clustering_serving_ids=f"[{serving.id}]",
        log_tool_selected=True,
        cluster_user_text="ERROR disk full",
    )
    assert refused == {"success": False, "error": "关键字必须出现在用户文本中"}
    assert calls == []
    assert log_calls == []

    accepted = _invoke(
        {"keyword": "DISK", "start": "2026-10-21 14:53:09", "end": "2026-10-21 15:03:09", "log_group_ids": ["g-1", ""], "limit": 3},
        log_clustering_serving_ids=f"[{serving.id}]",
        log_tool_selected=True,
        cluster_user_text="ERROR disk full",
    )

    assert len(log_calls) == 1
    query = log_calls[0][1]["query_data"]
    assert query["keywords"] == ["DISK"]
    assert query["limit"] == 3
    assert query["log_group_ids"] == ["g-1"]
    assert query["time_range"] == ["2026-10-21T06:53:09.000Z", "2026-10-21T07:03:09.000Z"]
    assert accepted["success"] is True
    assert calls[0]["data"] == ["ERROR disk full"]
    assert "secret-host" not in str(accepted)


def test_limit_zero_fails_and_oversized_limit_uses_the_configured_max(monkeypatch):
    serving = _serving("Spell")
    calls = []
    log_calls = []
    _patch_boundaries(monkeypatch, calls, log_calls)
    monkeypatch.setattr(VictoriaLogsConstants, "QUERY_LIMIT_MAX", 50)

    refused = _invoke(
        {"limit": 0},
        log_clustering_serving_ids=f"[{serving.id}]",
        log_tool_selected=True,
    )
    _invoke(
        {"limit": 80},
        log_clustering_serving_ids=f"[{serving.id}]",
        log_tool_selected=True,
    )

    assert refused == {"success": False, "error": "limit 必须是正整数"}
    assert log_calls[0][1]["query_data"]["limit"] == 50
    one_sided = _invoke(
        {"start": "2026-10-21 14:53:09"},
        log_clustering_serving_ids=f"[{serving.id}]",
        log_tool_selected=True,
    )
    assert "start and end" in one_sided["error"]
    assert len(log_calls) == 1


def test_lines_over_10240_bytes_are_dropped_before_predict(monkeypatch, caplog):
    serving = _serving("Spell")
    calls = []
    log_calls = []
    _patch_boundaries(monkeypatch, calls, log_calls)
    kept = "k" * 10240
    dropped = "SENTINEL-LONG-LINE" + ("d" * 10241)

    with caplog.at_level(logging.INFO, logger="opspilot"):
        result = _invoke(
            {"use_user_message": True},
            log_clustering_serving_ids=f"[{serving.id}]",
            cluster_user_text=f"{kept}\n{dropped}",
        )
        empty = _invoke(
            {"use_user_message": True},
            log_clustering_serving_ids=f"[{serving.id}]",
            cluster_user_text=dropped,
        )

    assert result["success"] is True
    assert result["dropped_lines"] == 1
    assert calls[0]["data"] == [kept]
    assert empty == {"success": False, "error": "没有可聚类的内容"}
    assert len(calls) == 1
    assert "SENTINEL-LONG-LINE" not in caplog.text
    finished = [record for record in caplog.records if str(record.msg).startswith("event=mlops_log_clustering_finished")]
    assert finished[-1].args[:3] == (serving.id, 1, 1)


def test_prompts_by_tool_stop_before_the_package_sentence(monkeypatch):
    serving = _serving("Spell")
    prompts = prompts_by_tool({"log_clustering_serving_ids": f"[{serving.id}]"})
    assert prompts["mlops_predict_timeseries"] == "尚未绑定时序预测服务。"
    assert f"{serving.id}:Spell" in prompts["mlops_predict_log_clustering"]
    assert "不用传 serving_id" in prompts["mlops_predict_log_clustering"]

    original = mlops_predict_timeseries.description
    silent = ToolsLoader.load_tools(
        "langchain:mlops",
        extra_tools_prompt="PACKAGE SENTENCE",
        extra_param_prompt={
            "prompts_by_tool": {"mlops_predict_timeseries": "", "mlops_predict_log_clustering": "聚类只此一句"},
            "serving_ids": "[7]",
        },
    )
    by_name = {tool.name: tool.description for tool in silent}
    assert by_name["mlops_predict_timeseries"] == original
    assert "PACKAGE SENTENCE" not in by_name["mlops_predict_log_clustering"]
    assert "param json" not in by_name["mlops_predict_log_clustering"]
    assert "[7]" not in by_name["mlops_predict_log_clustering"]
    assert by_name["mlops_predict_log_clustering"].endswith("聚类只此一句")

    legacy = ToolsLoader.load_tools("langchain:mlops", extra_tools_prompt="PACKAGE SENTENCE", extra_param_prompt={"serving_ids": "[7]"})
    assert "PACKAGE SENTENCE" in legacy[0].description
    assert "param json" in legacy[0].description


def _chat_kwargs(mocker, tools, **extra):
    from apps.opspilot.services.chat_service import ChatService

    llm_model = mocker.Mock()
    llm_model.openai_api_base = "https://example.com/v1"
    llm_model.openai_api_key = "key"
    llm_model.model_name = "gpt-4o"
    llm_model.protocol_type = "openai"
    llm_model.vendor_id = None
    llm_model.pk = 1
    llm_model.context_window_tokens = 128000
    mocker.patch("apps.opspilot.services.history_service.history_service.process_user_message_and_images", return_value=("COMPOSED", []))
    mocker.patch("apps.opspilot.services.history_service.history_service.process_chat_history", return_value=[])
    mocker.patch("apps.opspilot.services.chat_service.resolve_skill_params", return_value="system")
    mocker.patch(
        "apps.opspilot.metis.llm.tools.mlops.bindings.prompts_by_tool",
        return_value={"mlops_predict_timeseries": "时序一句", "mlops_predict_log_clustering": "聚类一句"},
    )
    request = {
        "user_message": "COMPOSED MESSAGE",
        "chat_history": [],
        "skill_prompt": "system",
        "skill_params": [],
        "temperature": 0.1,
        "user_id": 1,
        "enable_rag": False,
        "enable_rag_knowledge_source": False,
        "skill_type": 1,
        "locale": "zh-Hans",
        "tools": tools,
    }
    request.update(extra)
    if "skill_tools" in request:
        rows = request.pop("skill_tools")
        mocker.patch("apps.opspilot.services.chat_service.SkillTools.objects.filter", return_value=rows)
    else:
        mocker.patch("apps.opspilot.services.chat_service.SkillTools.objects.filter", return_value=[])
    chat_kwargs, _, _ = ChatService.format_chat_server_kwargs(request, llm_model)
    return chat_kwargs


def test_skill_kwargs_round_trip_writes_only_non_empty_mlops_ids(mocker):
    class SkillRow:
        id = 42
        name = "mlops"
        is_build_in = True
        params = {"name": "mlops", "url": "http://old"}

    chat_kwargs = _chat_kwargs(
        mocker,
        [
            {
                "id": 42,
                "name": "ignored-by-server",
                "kwargs": [
                    {"key": "serving_ids", "value": "[7]", "type": "string"},
                    {"key": "log_clustering_serving_ids", "value": "", "type": "string"},
                ],
            },
            {
                "id": 99,
                "name": "widget",
                "kwargs": [
                    {"key": "serving_ids", "value": "[99]", "type": "string"},
                    {"key": "note", "value": "keep", "type": "string"},
                ],
            },
        ],
        skill_tools=[SkillRow()],
        cluster_user_text="STAMP",
        choice_reply_text="CHOICE",
        cluster_attachment_ids=[True, "4", "no", 8],
    )

    extra = chat_kwargs["extra_config"]
    assert extra["serving_ids"] == "[7]"
    assert "log_clustering_serving_ids" not in extra
    assert extra["note"] == "keep"
    assert extra["cluster_user_text"] == "STAMP"
    assert extra["cluster_attachment_ids"] == [4, 8]
    assert extra["log_tool_selected"] is False
    mlops_server = next(item for item in chat_kwargs["tools_servers"] if item.get("name") == BUILTIN_MLOPS_TOOL_NAME)
    assert mlops_server["extra_tools_prompt"] == ""
    assert list(mlops_server["extra_param_prompt"]) == ["prompts_by_tool"]
    assert "serving_ids" not in mlops_server["extra_param_prompt"]


def test_cluster_turn_prefers_choice_reply_then_user_message(mocker):
    choice = _chat_kwargs(
        mocker,
        [{"id": BUILTIN_LOG_TOOL_ID, "name": "log", "kwargs": []}],
        choice_reply_text="CHOICE RAW",
    )
    assert choice["extra_config"]["cluster_user_text"] == "CHOICE RAW"
    assert choice["extra_config"]["log_tool_selected"] is True

    listed = _chat_kwargs(
        mocker,
        [{"id": BUILTIN_MLOPS_TOOL_ID, "name": BUILTIN_MLOPS_TOOL_NAME, "kwargs": []}],
        user_message=[{"type": "text", "text": "RAW LIST"}],
    )
    assert listed["extra_config"]["cluster_user_text"] == "RAW LIST"
    assert listed["extra_config"]["log_tool_selected"] is False
    assert "serving_ids" not in listed["extra_config"]
    assert "log_clustering_serving_ids" not in listed["extra_config"]


def _patch_log_team_contains(monkeypatch):
    original = LogClusteringServing.objects.filter

    def _filter(**kwargs):
        team_id = kwargs.pop("team__contains", None)
        queryset = original(**kwargs)
        if team_id is None:
            return queryset
        matched = [row.id for row in queryset if team_id in (row.team or [])]
        return original(id__in=matched)

    monkeypatch.setattr(LogClusteringServing.objects, "filter", _filter)


def test_log_clustering_servings_action_lists_only_predictable_rows(monkeypatch):
    monkeypatch.delenv("MLOPS_PRESET_BASE_URL", raising=False)
    _patch_log_team_contains(monkeypatch)
    ready = _serving("ready")
    _serving("quiet", port=0)
    builtin = _serving("preset", port=0, builtin=True)
    factory = APIRequestFactory()
    request = factory.get("/opspilot/model_provider_mgmt/skill_tools/log_clustering_servings/")
    request.COOKIES["current_team"] = "1"
    force_authenticate(request, user=type("User", (), {"is_superuser": True, "is_authenticated": True, "locale": "zh-Hans", "group_list": []})())
    response = SkillToolsViewSet.as_view({"get": "log_clustering_servings"})(request)

    assert response.status_code == 200
    assert {item["name"] for item in response.data["items"]} == {ready.name}

    monkeypatch.setenv("MLOPS_PRESET_BASE_URL", "http://mlops-preset:3000")
    again = factory.get("/opspilot/model_provider_mgmt/skill_tools/log_clustering_servings/")
    again.COOKIES["current_team"] = "1"
    force_authenticate(again, user=request.user)
    listed = SkillToolsViewSet.as_view({"get": "log_clustering_servings"})(again)
    assert {item["name"] for item in listed.data["items"]} == {ready.name, builtin.name}
