"""
Workflow E2E test fixtures.

Provides reusable fixtures for creating Bot, BotWorkFlow and
injecting fake node executors so the full ChatFlowEngine path
runs without hitting real LLM / external services.
"""

import json
from pathlib import Path

import pytest

from apps.opspilot.models.bot_mgmt import Bot, BotWorkFlow

FIXTURE_DIR = Path(__file__).parent


# ---------------------------------------------------------------------------
# Minimal flow_json builders
# ---------------------------------------------------------------------------


def build_two_node_flow(entry_type="openai"):
    """Return a minimal two-node flow_json: entry -> agents."""
    return {
        "nodes": [
            {
                "id": "entry_node",
                "type": entry_type,
                "data": {"label": "Entry", "config": {}},
            },
            {
                "id": "agent_node",
                "type": "agents",
                "data": {
                    "label": "Test Agent",
                    "config": {
                        "inputParams": "last_message",
                        "outputParams": "last_message",
                    },
                },
            },
        ],
        "edges": [
            {"id": "edge_1", "source": "entry_node", "target": "agent_node"},
        ],
    }


# ---------------------------------------------------------------------------
# Database fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def bot(db):
    """Create a minimal online Bot for testing."""
    return Bot.objects.create(
        name="test-bot",
        team=[1],
        online=True,
        created_by="tester",
        domain="test.com",
    )


@pytest.fixture
def bot_workflow(bot, mocker):
    """Create a BotWorkFlow with a two-node flow.

    Mocks ChatApplication.sync_applications_from_workflow to avoid
    side-effects during save().
    """
    mocker.patch(
        "apps.opspilot.models.bot_mgmt.ChatApplication.sync_applications_from_workflow",
        return_value=(0, 0, 0),
    )
    return BotWorkFlow.objects.create(
        bot=bot,
        flow_json=build_two_node_flow(),
    )


@pytest.fixture
def intent_workflow(bot, mocker):
    """Create a BotWorkFlow using the exported flow_json from production id=4.

    The flow has 5 entry nodes, 1 intent classifier, and 12 intent->agent branches.
    """
    mocker.patch(
        "apps.opspilot.models.bot_mgmt.ChatApplication.sync_applications_from_workflow",
        return_value=(0, 0, 0),
    )
    from apps.opspilot.metis.llm.chain.entity import BasicLLMRequest

    mocker.patch(
        "apps.opspilot.utils.chat_flow_utils.nodes.intent.intent_classifier._intent_request",
        side_effect=lambda *_: BasicLLMRequest(extra_config={"_isolated_finish_reason": "stop"}),
    )
    data = json.loads((FIXTURE_DIR / "scenarios" / "flow_json_id4.json").read_text(encoding="utf-16"))
    return BotWorkFlow.objects.create(
        bot=bot,
        flow_json=data["flow_json"],
    )
