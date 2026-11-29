from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import pytest

from apps.integrations.providers.errors import ProviderError
from apps.integrations.providers.zoom.client import API_URL, SCOPES, ZoomClient, checked_response
from apps.ai.time_extraction import parse_structured_time
from apps.ai.router import ModelRouter
from apps.ai.schemas import ContentBundle


def response(data, status=200, headers=None):
    return Mock(status_code=status, ok=status < 400, json=Mock(return_value=data), headers=headers or {})


def meeting(**changes):
    return {"id": 123456789, "topic": "Planning", "agenda": "Send the report tomorrow",
            "start_time": "2026-10-06T03:00:00Z", "duration": 30, "timezone": "Australia/Sydney",
            "join_url": "https://us02web.zoom.us/j/123456789?pwd=secret", **changes}


def artifact(**changes):
    return {"id": "file-id", "recording_type": "audio_transcript", "status": "completed", "file_type": "TRANSCRIPT",
            "file_extension": "VTT", "download_url": "https://us02web.zoom.us/rec/download/example", **changes}


@pytest.fixture
def client(settings):
    settings.ZOOM_OAUTH_CLIENT_ID = "client-id"
    settings.ZOOM_OAUTH_CLIENT_SECRET = "not-a-real-secret"
    settings.ZOOM_OAUTH_PUBLIC_CLIENT = True
    return ZoomClient()


def test_public_pkce_and_confidential_token_exchange(client, settings):
    url = client.authorization_url(state="nonce", redirect_uri="http://127.0.0.1:5173/callback", verifier="v" * 64)
    query = parse_qs(urlsplit(url).query)
    assert query["code_challenge_method"] == ["S256"]
    assert query["state"] == ["nonce"]
    assert "code_verifier" not in query
    with patch.object(client, "request", return_value=response({"access_token": "a"})) as request:
        client.exchange(code="code", redirect_uri="http://127.0.0.1:5173/callback", verifier="v" * 64)
        assert request.call_args.kwargs["data"]["client_id"] == "client-id"
        assert "auth" not in request.call_args.kwargs
        settings.ZOOM_OAUTH_PUBLIC_CLIENT = False
        client.refresh("refresh")
        assert request.call_args.kwargs["auth"] == ("client-id", "not-a-real-secret")
        client.revoke("access")
        assert request.call_args.args[1] == "https://zoom.us/oauth/revoke"


def test_identity_and_required_scopes(client):
    with patch.object(client, "request", return_value=response({"id": "zoom-user", "email": "qa@example.invalid", "pmi": "private"})):
        assert client.identity("token") == {"sub": "zoom-user", "email": "qa@example.invalid"}
    assert "cloud_recording:read:list_user_recordings" in SCOPES


@pytest.mark.parametrize("status,kind", [(401, "reauth"), (403, "permissions"), (429, "rate_limit"), (503, "temporary"), (302, "invalid")])
def test_safe_error_mapping(status, kind):
    with pytest.raises(ProviderError) as exc:
        checked_response(response({"message": "sensitive-provider-detail"}, status, {"Retry-After": "not-an-int"}))
    assert exc.value.kind == kind
    assert "sensitive" not in str(exc.value)


def test_calendar_normalization_dedup_and_update(client):
    first = client.normalize(meeting(start_url="https://secret", password="secret"), 8, account_email="qa@example.invalid")
    assert first.event_id == client.normalize(meeting(), 8).event_id
    assert first.event_id != client.normalize(meeting(agenda="Revised agenda"), 8).event_id
    assert "secret" not in str(first)
    assert first.permalink == "https://us02web.zoom.us/j/123456789"
    signal = parse_structured_time(first.raw_payload, "Australia/Sydney")
    assert signal.found
    assert first.raw_payload["calendar_event"]["end"] == "2026-10-06T03:30:00+00:00"


def test_meeting_pagination_then_recording_phase(client):
    with patch.object(client, "request", side_effect=[response({"meetings": [meeting()], "next_page_token": "next"}), response({"meetings": []})]) as request:
        events, state, more = client.fetch_page("token", {}, 8)
        assert len(events) == 1 and more
        _, state, more = client.fetch_page("token", state, 8)
        assert request.call_args.kwargs["params"]["next_page_token"] == "next"
        assert state["phase"] == "recordings" and more


def test_recording_poll_downloads_only_completed_text_transcripts(client):
    files = [artifact(), artifact(id="video", recording_type="shared_screen", file_extension="MP4"),
             artifact(id="pending", status="processing"), artifact(id="audio", file_extension="M4A")]
    with patch.object(client, "request", return_value=response({"meetings": [meeting(recording_files=files)]})) as request, patch.object(client, "download_transcript", return_value="WEBVTT\n\n00:00:01.000 --> 00:00:05.000\nAlex: Please send report tomorrow.") as download:
        events, state, more = client.fetch_page("token", {"phase": "recordings", "from": "2026-09-07", "to": "2026-10-06"}, 8)
    download.assert_called_once()
    assert request.call_args.args[1] == API_URL + "users/me/recordings"
    assert len(events) == 1 and not more and state["transcript_status"] == "available"
    assert events[0].event_type == "meeting_transcript"
    assert "00:00:01.000" in events[0].text
    assert "calendar_event" not in events[0].raw_payload
    assert events[0].raw_payload["zoom_recording_file_id"] == "file-id"


def test_recordings_missing_transcripts_is_explicit(client):
    with patch.object(client, "request", return_value=response({"meetings": [meeting(recording_files=[])]})):
        events, state, more = client.fetch_page("token", {"phase": "recordings", "from": "2026-09-07", "to": "2026-10-06"}, 8)
    assert events == [] and not more
    assert state["transcript_status"] == "unavailable"
    assert state["recording_meeting_count"] == 1


@pytest.mark.parametrize("url", ["http://zoom.us/rec/download/a", "https://zoom.us.evil.invalid/rec/download/a", "https://127.0.0.1/rec/download/a", "https://zoom.us@evil.invalid/rec/download/a", "https://zoom.us:8443/rec/download/a", "https://zoom.us/oauth/token"])
def test_reject_unsafe_download_before_network(client, url):
    with patch("requests.Session") as session, pytest.raises(ProviderError):
        client.download_transcript(url, "private-token")
    session.assert_not_called()


def test_stream_limit_and_redirect_authorization(client):
    first = Mock(status_code=302, headers={"Location": "https://us03web.zoom.us/rec/download/example"})
    first.__enter__ = Mock(return_value=first)
    first.__exit__ = Mock(return_value=False)
    second = Mock(status_code=200, ok=True, headers={"Content-Type": "text/vtt"})
    second.iter_content.return_value = [b"WEBVTT\nhello"]
    second.__enter__ = Mock(return_value=second)
    second.__exit__ = Mock(return_value=False)
    with patch("requests.Session") as factory:
        session = factory.return_value.__enter__.return_value
        session.get.side_effect = [first, second]
        assert client.download_transcript("https://us02web.zoom.us/rec/download/a", "token") == "WEBVTT\nhello"
        assert session.get.call_args_list[0].kwargs["headers"]["Authorization"] == "Bearer token"
        assert session.get.call_args_list[1].kwargs["headers"] == {}
        second.iter_content.return_value = [b"x" * (2 * 1024 * 1024 + 1)]
        session.get.side_effect = [second]
        with pytest.raises(ProviderError):
            client.download_transcript("https://us02web.zoom.us/rec/download/a", "token")


def test_repeated_cursor_rejected(client):
    with patch.object(client, "request", return_value=response({"meetings": [], "next_page_token": "repeat"})), pytest.raises(ProviderError):
        client.fetch_page("token", {"next_page_token": "repeat"}, 8)


def test_expired_pagination_restarts_without_stale_token(client):
    with patch.object(client, "request", return_value=response({"meetings": []})) as request:
        client.fetch_page("token", {"phase": "recordings", "next_page_token": "expired", "page_started_at": "2020-01-01T00:00:00Z"}, 8)
    assert request.call_args.args[1] == API_URL + "users/me/meetings"
    assert "next_page_token" not in request.call_args.kwargs["params"]


def test_transcript_generates_followup_tasks_not_calendar_event(client, settings):
    settings.AI_TEXT_PROVIDER = "mock"
    source = client.normalize_transcript(meeting(), artifact(), "WEBVTT\n\n00:00:01.000 --> 00:00:05.000\nAlex: Please send the report tomorrow.\n\n00:00:06.000 --> 00:00:10.000\nSam: Please prepare slides by Friday.", 8)
    bundle = ContentBundle(subject=source.subject, text=source.text, attachments=[], source_label="Zoom",
                           event_type=source.event_type, structured_payload=source.raw_payload, reference_at=source.occurred_at)
    result, route, _, _ = ModelRouter().extract(bundle)
    assert route == "mock"
    assert len(result.tasks) == 2
    assert any("report" in task.description and task.due_date is not None for task in result.tasks)
    assert any("slides" in task.description for task in result.tasks)
    assert all(task.starts_at is None for task in result.tasks)


@pytest.mark.parametrize("status,code", [(403, 200), (400, 200), (200, 200), (401, 4711)])
def test_recording_permission_failure_keeps_meeting_feed_available(client, status, code):
    with patch.object(client, "request", side_effect=[response({"meetings": [meeting()]}), response({"code": code}, status), response({"meetings": [meeting()]})]):
        events, state, more = client.fetch_page("token", {}, 8)
        assert len(events) == 1 and more
        transcripts, state, more = client.fetch_page("token", state, 8)
        assert transcripts == [] and not more
        assert state["transcript_status"] == "unavailable"
        assert state["transcript_reason"] == "recording_permission_or_license_required"
        events, _, _ = client.fetch_page("token", state, 8)
        assert len(events) == 1
    assert "cloud_recording:read:list_user_recordings" not in client.required_scopes


def test_recording_expired_auth_not_silently_degraded(client):
    with patch.object(client, "request", return_value=response({"code": 124}, 401)), pytest.raises(ProviderError) as exc:
        client.fetch_page("token", {"phase": "recordings", "from": "2026-09-07", "to": "2026-10-06"}, 8)
    assert exc.value.kind == "reauth"


def test_archived_download_path_allowed(client):
    assert client._download_url("https://us02web.zoom.us/rec/archive/download/example")


@pytest.mark.django_db
def test_cloud_permission_does_not_revoke_meeting_connection(client, demo_user, settings, monkeypatch):
    from datetime import timedelta
    from cryptography.fernet import Fernet
    from django.utils import timezone
    from apps.inbox.models import RawItem
    from apps.integrations.models import OAuthCredential, SyncCursor, SyncRun
    from apps.integrations.security import seal
    from apps.integrations.services import get_provider_connection
    from apps.integrations.sync import queue_sync

    settings.SOURCE_TOKEN_ENCRYPTION_KEYS = [Fernet.generate_key().decode()]
    settings.SOURCE_SYNC_PAGES_PER_RUN = 5
    connection = get_provider_connection(demo_user, "zoom", "zoom-test-user")
    connection.authorization_status = "authorized"
    connection.save()
    OAuthCredential.objects.create(connection=connection,
        encrypted_tokens=seal({"access_token": "test-access", "refresh_token": "test-refresh"}, connection=connection),
        expires_at=timezone.now() + timedelta(hours=1), scopes=list(client.required_scopes))
    def request(self, method, url, **kwargs):
        return response({"code": 200}, 403) if url.endswith("recordings") else response({"meetings": [meeting()]})
    monkeypatch.setattr(ZoomClient, "request", request)
    queue_sync(connection.id, user_id=demo_user.id)
    connection.refresh_from_db()
    assert connection.authorization_status == "authorized" and connection.status == "connected"
    assert RawItem.objects.filter(connection=connection, event_type="calendar_event").count() == 1
    assert SyncRun.objects.get(connection=connection).status == "finished"
    assert SyncCursor.objects.get(connection=connection).cursor_data["transcript_status"] == "unavailable"
    queue_sync(connection.id, user_id=demo_user.id)
    assert RawItem.objects.filter(connection=connection).count() == 1
