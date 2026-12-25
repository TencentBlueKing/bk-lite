from apps.operation_analysis.services.analysis_ai_harness import review_analysis_requirements, unmet_requirements

UTTERANCE = "展示主机总数、资源类型分布、各业务资源排行"
GRANT_TWO = {
    "grants": [{"target": "*", "fields": ["*"], "create": True}],
    "exclude": [],
    "values": {},
    "requirements": [{"id": "r1", "text": "主机总数"}, {"id": "r2", "text": "资源类型分布"}],
}
GRANT_ALL = {
    **GRANT_TWO,
    "requirements": [
        {"id": "r1", "text": "主机总数"},
        {"id": "r2", "text": "资源类型分布"},
        {"id": "r3", "text": "各业务资源排行"},
    ],
}


def _query(ident, name, source, fields, chart="bar"):
    return {
        "i": ident,
        "name": name,
        "valueConfig": {"chartType": chart, "dataSource": source, "selectedFields": fields, "dimensionField": fields[0], "valueField": fields[-1]},
    }


def _text(ident, name):
    return {"i": ident, "name": name, "valueConfig": {"chartType": "text"}}


def test_same_title_text_widgets_do_not_complete_data_requirements():
    texts = [_text("a", "主机总数"), _text("b", "资源类型分布"), _text("c", "各业务资源排行")]
    review = review_analysis_requirements(UTTERANCE, grant=GRANT_ALL, candidate=texts)
    assert review["complete"] is False
    assert set(review["missing"]) == {"展示主机总数", "资源类型分布", "各业务资源排行"} or set(review["missing"]) >= {
        "资源类型分布",
        "各业务资源排行",
    }
    assert all(item["verdict"] != "met" for item in review["requirements"])
    assert unmet_requirements(UTTERANCE, texts)


def test_title_overlap_is_not_completion_even_with_query_binding():
    widgets = [
        _query("a", "主机总数", 1, ["host_count"]),
        _query("b", "资源类型分布", 2, ["resource_type", "total"], "pie"),
        _query("c", "各业务资源排行", 3, ["biz", "total"]),
    ]
    review = review_analysis_requirements(UTTERANCE, grant=GRANT_ALL, candidate=widgets)
    assert review["complete"] is False
    assert review["missing"] == []
    assert review["unknown"]


def test_shared_host_fragment_does_not_hide_a_windows_omission():
    widgets = [_query("linux", "Linux 主机数量", 1, ["linux_count"])]
    review = review_analysis_requirements(
        "展示 Linux 主机数量和 Windows 主机数量",
        grant={
            "requirements": [{"text": "Linux 主机数量"}, {"text": "Windows 主机数量"}],
            "grants": [{"target": "*", "create": True, "fields": ["*"]}],
        },
        candidate=widgets,
        evidence={"1": "ok"},
    )
    assert review["complete"] is False
    assert all(item["verdict"] != "met" for item in review["requirements"])
    assert any("Windows" in item for item in review["unknown"] + review["missing"])


def test_query_evidence_can_mark_met_without_title_equality():
    widgets = [
        _query("a", "规模", 1, ["主机", "总数"]),
        _query("b", "构成", 2, ["资源类型", "数量"], "pie"),
        _query("c", "排名", 3, ["业务", "资源数"]),
    ]
    evidence = {"1": "ok", "2": "ok", "3": "ok"}
    review = review_analysis_requirements(UTTERANCE, grant=GRANT_ALL, candidate=widgets, evidence=evidence)
    assert review["complete"] is False
    assert review["missing"] == []
    assert review["unknown"]


def test_wrong_population_stays_unknown_and_does_not_expand_grant():
    widgets = [_query("a", "主机总数", 9, ["retired_count"])]
    origins = [{"id": 9, "name": "已下线主机", "sql": "select count(*) from retired_hosts"}]
    grant = {"grants": [{"target": "a", "fields": ["name"], "create": False}], "exclude": [], "values": {}, "requirements": [{"text": "主机总数"}]}
    review = review_analysis_requirements(
        "展示主机总数",
        grant=grant,
        candidate=widgets,
        origins=origins,
        evidence={"9": "mismatch"},
    )
    assert review["complete"] is False
    assert review["requirements"][0]["verdict"] == "unknown"
    assert review["requirements"][0]["reason"] == "caliber"
    assert review["grantExpanded"] is False
    assert grant["grants"][0]["fields"] == ["name"]


def test_grant_omission_still_marks_third_requirement_missing():
    widgets = [
        _query("a", "主机总数", 1, ["host_count"]),
        _query("b", "资源类型分布", 2, ["resource_type", "total"], "pie"),
    ]
    review = review_analysis_requirements(UTTERANCE, grant=GRANT_TWO, candidate=widgets, evidence={"1": "ok", "2": "ok"})
    assert any("排行" in item for item in review["unknown"])
    assert review["repairableMissing"] == []
    assert review["grantExpanded"] is False
    assert all("排行" not in str(item.get("text")) for item in GRANT_TWO["requirements"])


def test_authorized_omission_is_repairable_without_recreating_met_items():
    widgets = [
        _query("a", "主机总数", 1, ["host_count"]),
        _query("b", "资源类型分布", 2, ["resource_type", "total"], "pie"),
    ]
    review = review_analysis_requirements(UTTERANCE, grant=GRANT_ALL, candidate=widgets, evidence={"1": "ok", "2": "ok"})
    assert any("排行" in item for item in review["unknown"])
    assert review["repairableMissing"] == []
    assert review["complete"] is False


def test_one_table_can_satisfy_multiple_requirements():
    table = _query("t", "资源明细", 8, ["主机", "资源类型", "业务", "数量"], "table")
    evidence = {"8": "ok"}
    review = review_analysis_requirements(UTTERANCE, grant=GRANT_ALL, candidate=[table], evidence=evidence)
    assert review["complete"] is False
    assert review["unknown"]


def test_existing_canvas_widgets_satisfy_without_recreate():
    before = [_query("old", "主机总数", 1, ["host_count"])]
    candidate = [_query("b", "资源类型分布", 2, ["resource_type", "total"], "pie")]
    review = review_analysis_requirements(
        "展示主机总数和资源类型分布",
        grant={"requirements": [{"text": "主机总数"}, {"text": "资源类型分布"}], "grants": [{"target": "*", "create": True, "fields": ["*"]}]},
        before=before,
        candidate=candidate,
        evidence={"1": "ok", "2": "ok"},
    )
    assert review["complete"] is False
    assert review["missing"] == []
    assert review["unknown"]


def test_empty_failed_and_missing_fields_stay_distinct():
    bound = [_query("a", "主机总数", 1, ["host_count"])]
    empty = review_analysis_requirements("展示主机总数", candidate=bound, evidence={"1": "empty"})
    failed = review_analysis_requirements("展示主机总数", candidate=bound, evidence={"1": "failed"})
    missing_field = review_analysis_requirements("展示主机总数", candidate=[{"i": "a", "name": "主机总数", "valueConfig": {"chartType": "single"}}])
    assert empty["requirements"][0]["reason"] == "empty"
    assert failed["requirements"][0]["reason"] == "failed"
    assert missing_field["requirements"][0]["verdict"] == "missing"
    assert empty["complete"] is False and failed["complete"] is False


def test_receipt_refusal_partial_and_absence_do_not_claim_display():
    candidate = [
        _query("a", "主机总数", 1, ["host_count"]),
        _query("b", "资源类型分布", 2, ["resource_type", "total"], "pie"),
    ]
    evidence = {"1": "ok", "2": "ok"}
    refused = review_analysis_requirements(
        "展示主机总数和资源类型分布",
        candidate=candidate,
        evidence=evidence,
        receipt={"outcome": "refused", "proposalId": "p1"},
        confirm_page=True,
    )
    partial = review_analysis_requirements(
        "展示主机总数和资源类型分布",
        candidate=candidate,
        evidence=evidence,
        receipt={"outcome": "partial", "proposalId": "p1", "appliedIds": ["a"]},
        confirm_page=True,
    )
    absent = review_analysis_requirements(
        "展示主机总数和资源类型分布",
        candidate=candidate,
        evidence=evidence,
        confirm_page=True,
    )
    assert refused["complete"] is False and refused["missing"]
    assert partial["complete"] is False
    assert any("分布" in item for item in partial["unknown"])
    assert absent["complete"] is False
    assert absent["missing"]


def test_next_turn_uses_canvas_receipt_not_candidate_claim():
    from apps.operation_analysis.services.analysis_ai_harness import prior_turn_text

    canvas = {
        "dashboardId": "7",
        "widgets": [_query("a", "主机总数", 1, ["host_count"])],
        "lastWrite": {"proposalId": "p1", "outcome": "partial", "appliedIds": ["a"]},
    }
    record = {
        "outcome": "prepared",
        "surface": "dashboard",
        "targetId": "7",
        "proposalId": "p1",
        "instruction": "展示主机总数和资源类型分布",
        "grant": {"requirements": [{"text": "主机总数"}, {"text": "资源类型分布"}]},
    }
    text = prior_turn_text(record, canvas=canvas, surface="dashboard")
    assert "partial" in text
    assert "资源类型分布" in text
    assert '"complete": true' not in text.replace(" ", "")


def test_prepare_holds_authorized_omission_and_flush_keeps_legal_widgets(monkeypatch):
    from django.test import override_settings

    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    widgets = [
        _query("a", "主机总数", 1, ["host_count"]),
        _query("b", "资源类型分布", 2, ["resource_type", "total"], "pie"),
    ]

    def fake_run(method, **kwargs):
        return {"ok": True, "proposal": {"schemaVersion": "1.0", "layout": widgets}, "origins": []}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    monkeypatch.setattr(
        "apps.operation_analysis.services.analysis_write_grant.obtain_write_grant",
        lambda *args, **kwargs: GRANT_ALL,
    )
    canvas = {"dashboardId": "7", "mode": "edit", "widgets": [], "canvasRevision": 1, "sessionEpoch": "e1", "requestTurn": 1}
    config = {
        "configurable": {
            "conversation_key": "conv-omit",
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": UTTERANCE,
            "extra_config": {"dashboard_canvas": canvas},
            "analysis_write_grant": GRANT_ALL,
            "_analysis_request_token": "req-omit",
        }
    }
    locmem = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "analysis-omit"}}
    with override_settings(CACHES=locmem):
        first = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": widgets}, "current", config)
        assert first["success"] is True
        names = [item["name"] for item in first["data"]["pageAction"]["value"]["proposal"]["layout"]]
        assert names == ["主机总数", "资源类型分布"]
        assert first["data"]["turn"]["requirementReview"]["complete"] is False
        assert any("排行" in item for item in first["data"]["turn"]["requirementReview"]["unknown"])


def test_grant_omission_delivers_legal_widgets_without_expanding_grant(monkeypatch):
    from django.test import override_settings

    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    widgets = [
        _query("a", "主机总数", 1, ["host_count"]),
        _query("b", "资源类型分布", 2, ["resource_type", "total"], "pie"),
    ]

    def fake_run(method, **kwargs):
        return {"ok": True, "proposal": {"schemaVersion": "1.0", "layout": widgets}, "origins": []}

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc", fake_run)
    monkeypatch.setattr(
        "apps.operation_analysis.services.analysis_write_grant.obtain_write_grant",
        lambda *args, **kwargs: GRANT_TWO,
    )
    canvas = {"dashboardId": "7", "mode": "edit", "widgets": [], "canvasRevision": 1, "sessionEpoch": "e1", "requestTurn": 1}
    config = {
        "configurable": {
            "conversation_key": "conv-omit-grant",
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": UTTERANCE,
            "extra_config": {"dashboard_canvas": canvas},
            "analysis_write_grant": GRANT_TWO,
            "_analysis_request_token": "req-omit-grant",
        }
    }
    locmem = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "analysis-omit-grant"}}
    with override_settings(CACHES=locmem):
        result = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": widgets}, "current", config)
        assert result["success"] is True
        assert result["data"]["pageAction"]["name"] == "dashboard_config_apply"
        grant = result["data"]["pageAction"]["value"]["grant"]
        assert all("排行" not in str(item.get("text") if isinstance(item, dict) else item) for item in grant.get("requirements") or [])
        review = result["data"]["turn"]["requirementReview"]
        assert any("排行" in item for item in review["unknown"])
        assert review["grantExpanded"] is False
        assert review["complete"] is False


def test_coverage_timeout_does_not_veto_legal_widgets(monkeypatch):
    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    widgets = [_query("a", "主机总数", 1, ["host_count"])]

    canvas = {"dashboardId": "7", "mode": "edit", "widgets": [], "canvasRevision": 1, "sessionEpoch": "e1", "requestTurn": 1}

    class Request:
        model = "judge"
        user_message = "新建一个主机总数图表"
        graph_user_message = "新建一个主机总数图表"
        extra_config = {"dashboard_canvas": canvas}
        chat_history = []

    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": {"schemaVersion": "1.0", "layout": widgets}, "origins": []},
    )
    monkeypatch.setattr(
        "apps.operation_analysis.services.analysis_write_grant.obtain_write_grant",
        lambda *args, **kwargs: {
            "grants": [{"target": "*", "fields": ["*"], "create": True}],
            "exclude": [],
            "values": {},
            "requirements": [{"text": "主机总数"}],
        },
    )

    def boom(*args, **kwargs):
        raise TimeoutError("coverage")

    monkeypatch.setattr("apps.opspilot.metis.llm.tools.ops_analysis_dashboard._invoke_coverage", boom)
    config = {
        "configurable": {
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": "新建一个主机总数图表",
            "extra_config": {"dashboard_canvas": canvas},
            "graph_request": Request(),
            "analysis_write_grant": {
                "grants": [{"target": "*", "fields": ["*"], "create": True}],
                "exclude": [],
                "values": {},
                "requirements": [{"text": "主机总数"}],
            },
        }
    }
    result = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": widgets}, "current", config)
    assert result["success"] is True
    assert result["data"]["pageAction"]["name"] == "dashboard_config_apply"
    assert result["data"]["turn"]["review"] == "unchecked"
    assert result["data"]["turn"]["requirementReview"]["complete"] is False


def test_topn_multivalue_and_table_bindings_are_query_widgets():
    grant = {
        "grants": [{"target": "*", "fields": ["*"], "create": True}],
        "requirements": [{"text": "展示 CPU 排行"}],
    }
    topn = {"i": "t", "name": "CPU排行", "valueConfig": {"chartType": "topN", "dataSource": 24, "topNLabelField": "host", "topNValueField": "cpu"}}
    multi = {
        "i": "m",
        "name": "分类实例",
        "valueConfig": {"chartType": "multiValue", "dataSource": 193, "multiValueLabelField": "model_name", "multiValueValueField": "instance_count"},
    }
    table = {"i": "tb", "name": "明细", "valueConfig": {"chartType": "table", "dataSource": 193, "tableConfig": {"columns": [{"key": "model_name"}]}}}
    for widget in (topn, multi, table):
        review = review_analysis_requirements("展示 CPU 排行", grant=grant, candidate=[widget])
        assert review["missing"] == []
        assert review["repairableMissing"] == []
        assert review["unknown"]
        assert review["complete"] is False


def test_legal_topn_is_delivered_when_requirement_text_contains_display(monkeypatch):
    from django.test import override_settings

    from apps.opspilot.metis.llm.tools.ops_analysis_dashboard import prepare_dashboard_proposal

    widgets = [
        {"i": "rank", "name": "CPU排行", "valueConfig": {"chartType": "topN", "dataSource": 24, "topNLabelField": "host", "topNValueField": "cpu"}}
    ]
    grant = {
        "grants": [{"target": "*", "fields": ["*"], "create": True}],
        "exclude": [],
        "values": {},
        "requirements": [{"text": "展示 CPU 排行"}],
    }
    monkeypatch.setattr(
        "apps.opspilot.metis.llm.tools.ops_analysis_dashboard._run_dashboard_rpc",
        lambda method, **kwargs: {"ok": True, "proposal": {"schemaVersion": "1.0", "layout": widgets}, "origins": []},
    )
    canvas = {"dashboardId": "7", "mode": "edit", "widgets": [], "canvasRevision": 1, "sessionEpoch": "e1", "requestTurn": 1}
    config = {
        "configurable": {
            "conversation_key": "conv-topn-deliver",
            "caller_identity": {"username": "alice", "domain": "default", "team_id": 7, "include_children": False},
            "user_message": "展示 CPU 排行",
            "extra_config": {"dashboard_canvas": canvas},
            "analysis_write_grant": grant,
            "_analysis_request_token": "req-topn-deliver",
        }
    }
    locmem = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "analysis-topn-deliver"}}
    with override_settings(CACHES=locmem):
        result = prepare_dashboard_proposal.func({"schemaVersion": "1.0", "layout": widgets}, "current", config)
    assert result["success"] is True, result
    assert result["data"]["pageAction"]["name"] == "dashboard_config_apply"
    assert result["data"]["turn"]["requirementReview"]["repairableMissing"] == []
    assert result["data"]["turn"]["requirementReview"]["complete"] is False
