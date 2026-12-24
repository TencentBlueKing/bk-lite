import json

import pytest

from apps.itsm.models.extend import SurveyTemplate
from apps.itsm.tests.test_review_regressions import request
from apps.itsm.views.extend import resources

pytestmark = pytest.mark.django_db


def test_resource_pagination_does_not_truncate_at_one_hundred():
    SurveyTemplate.objects.bulk_create([SurveyTemplate(name=f"模板{i}") for i in range(105)])
    SurveyTemplate.objects.create(name="其他域", domain="other")
    first = json.loads(resources(request(payload={"page": 1, "page_size": 100}, permissions=["survey-View"]), "surveys").content)["data"]
    second = json.loads(resources(request(payload={"page": 2, "page_size": 100}, permissions=["survey-View"]), "surveys").content)["data"]
    assert first["count"] == second["count"] == 105
    assert len(first["items"]) == 100
    assert len(second["items"]) == 5
    assert not ({item["id"] for item in first["items"]} & {item["id"] for item in second["items"]})


def test_resource_pagination_keeps_permission_check():
    assert resources(request(payload={"page": 2}), "surveys").status_code == 403
