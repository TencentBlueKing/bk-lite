"""内置服务台浏览器上传和下载经过已鉴权的站内接口。"""

import json
from unittest.mock import Mock

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory
from minio.error import S3Error
from urllib3.exceptions import HTTPError

from apps.itsm.models import ItsmSetting
from apps.itsm.models.extend import KnowledgeArticle
from apps.itsm.services.attachment import BUCKET
from apps.itsm.tests import test_review_regressions as review
from apps.itsm.views.attachments import presign_attachment
from apps.itsm.views.knowledge import download_knowledge_attachment
from apps.itsm.views.m2 import attachment_item, attachments

pytestmark = pytest.mark.django_db
sample = review.sample


@pytest.fixture
def ticket(sample):
    return sample[0]


@pytest.fixture
def storage(monkeypatch, settings):
    settings.MINIO_ACCESS_KEY = "test"
    settings.MINIO_SECRET_KEY = "test"
    client = Mock()
    client.bucket_exists.return_value = True
    monkeypatch.setattr("apps.itsm.services.attachment.storage_client", lambda: client)
    return client


def upload(context, name="说明.pdf", **kw):
    body = {"context": json.dumps(context)}
    if name:
        body["file"] = SimpleUploadedFile(name, b"pdf")
    req = RequestFactory().post("/", body)
    req.user = review.request(**kw).user
    return req


def data(response):
    assert response.status_code == 200
    return json.loads(response.content)["data"]


def test_ticket_upload_receipt_and_owner_download(ticket, storage):
    req = upload({"ticket_id": ticket.id}, username="owner")
    uploaded = data(presign_attachment(req))
    assert set(uploaded) == {"object_name", "receipt"}
    storage.put_object.assert_called_once_with(BUCKET, uploaded["object_name"], req.FILES["file"], 3, content_type="application/octet-stream")
    storage.presigned_put_object.assert_not_called()
    storage.stat_object.return_value.size = 3
    payload = {"receipt": uploaded["receipt"]}
    assert attachments(review.request("post", payload, "handler"), ticket.id).status_code == 403
    item = data(attachments(review.request("post", payload, "owner"), ticket.id))
    assert item["name"] == "说明.pdf"
    for identity in ({"username": "other"}, {"username": "owner", "domain": "other"}):
        assert attachment_item(review.request(payload={"download": "1"}, **identity), ticket.id, item["id"]).status_code == 404
    storage.get_object.assert_not_called()

    stream = storage.get_object.return_value
    stream.read.side_effect = [b"pdf", b""]
    response = attachment_item(review.request(payload={"download": "1"}, username="owner"), ticket.id, item["id"])
    storage.get_object.assert_called_once_with(BUCKET, uploaded["object_name"])
    storage.presigned_get_object.assert_not_called()
    stream.read.assert_not_called()
    assert response.streaming and response["Content-Type"] == "application/octet-stream"
    assert response["Content-Disposition"].lower().startswith("attachment; filename*=utf-8''%e8%af%b4")
    assert "no-store" in response["Cache-Control"]
    assert b"".join(response.streaming_content) == b"pdf"
    response.close()
    stream.close.assert_called_once()
    stream.release_conn.assert_called_once()


def test_knowledge_download_keeps_visibility_and_releases_on_abort(storage):
    article = KnowledgeArticle.objects.create(title="维修", created_by="alice")
    item = article.attachments.create(name="memo.txt", size=1, object_name="knowledge/file")
    req = review.request(payload={"download": "1"}, permissions=["knowledge-View"])
    assert download_knowledge_attachment(req, article.id, item.id).status_code == 404
    storage.get_object.assert_not_called()
    article.status = "published"
    article.save()
    response = download_knowledge_attachment(req, article.id, item.id)
    assert response.streaming
    storage.get_object.assert_called_once_with(BUCKET, item.object_name)
    response.close()
    storage.get_object.return_value.release_conn.assert_called_once()


def test_upload_validates_real_file_and_permissions_before_writing(ticket, storage):
    context = {"ticket_id": ticket.id}
    assert presign_attachment(upload(context, username="other")).status_code == 404
    assert presign_attachment(upload({**context, "field": "secret"}, username="handler")).status_code == 403
    assert presign_attachment(upload({})).status_code == 403
    assert presign_attachment(upload([], username="owner")).status_code == 400
    assert presign_attachment(upload(context, name=None, username="owner")).status_code == 400
    ItsmSetting.objects.create(key="basic", domain=ticket.domain, value={"attachment_types": "pdf"})
    assert presign_attachment(upload({**context, "filename": "ok.pdf"}, "bad.txt", username="owner")).status_code == 400
    large = upload(context, username="owner")
    large.FILES["file"].size = 20 * 1024 * 1024 + 1
    assert presign_attachment(large).status_code == 400
    storage.put_object.assert_not_called()
    storage.presigned_put_object.assert_not_called()
    storage.bucket_exists.assert_not_called()


def test_browser_form_and_legacy_presign_work_with_new_bucket(storage):
    storage.bucket_exists.side_effect = [False, True]
    permissions = ["ticket-View", "ticket-Add"]
    result = data(presign_attachment(upload({}, permissions=permissions)))
    assert set(result) == {"object_name"}
    storage.presigned_put_object.return_value = "https://storage.example.test/signed"
    legacy = data(presign_attachment(review.request("post", {"filename": "a.pdf"}, permissions=permissions)))
    assert legacy["method"] == "PUT" and legacy["url"] == storage.presigned_put_object.return_value
    storage.make_bucket.assert_called_once_with(BUCKET)
    storage.put_object.assert_called_once()


@pytest.mark.parametrize("code, expected", [("BucketAlreadyOwnedByYou", 200), ("AccessDenied", 502)])
def test_first_write_handles_bucket_race_without_masking_failures(storage, code, expected):
    storage.bucket_exists.return_value = False
    storage.make_bucket.side_effect = S3Error(code, "storage", None, None, None, None)
    req = upload({}, permissions=["ticket-View", "ticket-Add"])
    assert presign_attachment(req).status_code == expected
    assert storage.put_object.called == (expected == 200)


def test_storage_outage_is_retryable_with_no_internal_url(ticket, storage):
    storage.put_object.side_effect = HTTPError("minio:9000")
    response = presign_attachment(upload({"ticket_id": ticket.id}, username="owner"))
    assert response.status_code == 502 and b"minio:9000" not in response.content
    assert not ticket.attachments.exists()
