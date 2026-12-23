from types import SimpleNamespace

import pytest

from apps.opspilot.metis.llm.tools.kubernetes.utils import pod_containers_ready


@pytest.mark.parametrize(
    ("phase", "readiness", "expected"),
    [
        ("Running", [True], True),
        ("Running", [True, True], True),
        ("Running", [True, False], False),
        ("Running", [], False),
        ("Running", None, False),
        ("Pending", [True], False),
        ("Failed", [True], False),
    ],
)
def test_pod_containers_ready(phase, readiness, expected):
    statuses = None if readiness is None else [SimpleNamespace(ready=ready) for ready in readiness]
    pod = SimpleNamespace(status=SimpleNamespace(phase=phase, container_statuses=statuses))

    assert pod_containers_ready(pod) is expected
