from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.inbox.models import Attachment, RawItem
from tests.test_attachments import minimal_pdf


def test_file_import_requires_auth(db):
    upload = SimpleUploadedFile("report.pdf", minimal_pdf(), content_type="application/pdf")
    response = APIClient().post("/api/v1/import/file/", {"file": upload}, format="multipart")
    assert response.status_code == 401


def test_file_import_requires_csrf(db, demo_user):
    client = APIClient(enforce_csrf_checks=True)
    client.force_login(demo_user)
    token = client.get("/api/v1/auth/session/").json()["csrf_token"]
    upload = SimpleUploadedFile("report.pdf", minimal_pdf(), content_type="application/pdf")
    assert client.post("/api/v1/import/file/", {"file": upload}, format="multipart").status_code == 403
    upload = SimpleUploadedFile("report.pdf", minimal_pdf(), content_type="application/pdf")  # the first request consumed it
    response = client.post("/api/v1/import/file/", {"file": upload}, format="multipart", HTTP_X_CSRFTOKEN=token)
    assert response.status_code == 201


def test_file_import_rejects_wrong_type_and_too_large(settings, tmp_path, api_client):
    settings.MEDIA_ROOT = str(tmp_path)
    settings.ATTACHMENT_MAX_BYTES = 20
    text = SimpleUploadedFile("notes.txt", b"just some plain text", content_type="text/plain")
    response = api_client.post("/api/v1/import/file/", {"file": text}, format="multipart")
    assert response.status_code == 400
    assert "PDF" in response.json()["file"]

    big = SimpleUploadedFile("big.pdf", b"%PDF-1.4" + b"x" * 100, content_type="application/pdf")
    response = api_client.post("/api/v1/import/file/", {"file": big}, format="multipart")
    assert response.status_code == 400
    assert "too large" in response.json()["file"]
    assert not RawItem.objects.exists()


def test_file_import_stores_and_ingests_pdf(settings, tmp_path, api_client, demo_user):
    settings.MEDIA_ROOT = str(tmp_path)
    pdf = minimal_pdf("Send the report by Friday")
    upload = SimpleUploadedFile("report.pdf", pdf, content_type="application/pdf")
    response = api_client.post(
        "/api/v1/import/file/", {"file": upload, "subject": "Report", "content": "See attached"}, format="multipart"
    )
    assert response.status_code == 201
    raw = RawItem.objects.get(pk=response.json()["raw_item_id"])
    assert raw.connection.user_id == demo_user.id
    assert raw.event_type == "manual_text"
    attachment = Attachment.objects.get(raw_item=raw)
    assert attachment.filename == "report.pdf"
    assert attachment.mime_type == "application/pdf"
    assert attachment.local_path.endswith(".pdf")
    assert (tmp_path / "attachments" / str(demo_user.id) / f"{attachment.checksum}.pdf").exists()


def test_file_import_requires_a_file(api_client):
    response = api_client.post("/api/v1/import/file/", {}, format="multipart")
    assert response.status_code == 400
    assert "file" in response.json()
