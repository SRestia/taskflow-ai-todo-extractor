"""Read-only Zoom meetings adapter. Network calls and response reduction live here."""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit, urlunsplit, urljoin

import requests
from django.conf import settings

from apps.inbox.schemas import EventEnvelope
from apps.integrations.providers.errors import ProviderError, normalized_or_none
from apps.integrations.providers.http import pkce_challenge

SCOPES = ("user:read:user", "meeting:read:list_meetings", "cloud_recording:read:list_user_recordings")
TOKEN_URL = "https://zoom.us/oauth/token"
API_URL = "https://api.zoom.us/v2/"


def checked_response(response):
    if response.status_code == 429:
        try:
            retry = int(response.headers.get("Retry-After", 60))
        except (TypeError, ValueError):
            retry = 60
        raise ProviderError("rate_limit", retry)
    if response.status_code >= 500:
        raise ProviderError("temporary")
    if response.status_code == 401:
        raise ProviderError("reauth")
    if response.status_code == 403:
        raise ProviderError("permissions")
    try:
        data = response.json()
    except ValueError:
        raise ProviderError("invalid") from None
    if not isinstance(data, dict):
        raise ProviderError("invalid")
    if not response.ok or 300 <= response.status_code < 400:
        error = data.get("error")
        raise ProviderError("reauth" if error in ("invalid_grant", "invalid_token", "invalid_client") else "invalid")
    return data


def _instant(value):
    if not isinstance(value, str):
        raise ValueError()
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError()
    return result.astimezone(timezone.utc)


class ZoomClient:
    # Cloud recording is optional: Basic accounts can still sync their scheduled meetings.
    required_scopes = SCOPES[:2]

    def request(self, method, url, **kwargs):
        # URLs are fixed by adapter code; pagination tokens are never URLs.
        if not (url.startswith(API_URL) or url in {TOKEN_URL, "https://zoom.us/oauth/revoke"}):
            raise ProviderError("invalid")
        try:
            with requests.Session() as session:
                session.trust_env = False
                response = session.request(method, url, timeout=(5, 20), allow_redirects=False, **kwargs)
            if len(response.content) > 5 * 1024 * 1024:
                raise ProviderError("invalid")
            return response
        except requests.RequestException:
            raise ProviderError("temporary") from None

    def authorization_url(self, *, state, redirect_uri, verifier):
        challenge = pkce_challenge(verifier)
        return "https://zoom.us/oauth/authorize?" + urlencode({
            "response_type": "code", "client_id": settings.ZOOM_OAUTH_CLIENT_ID,
            "redirect_uri": redirect_uri, "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256",
        })

    def _token_request(self, url, data):
        kwargs = {}
        if settings.ZOOM_OAUTH_PUBLIC_CLIENT:
            data = {**data, "client_id": settings.ZOOM_OAUTH_CLIENT_ID}
        else:
            kwargs["auth"] = (settings.ZOOM_OAUTH_CLIENT_ID, settings.ZOOM_OAUTH_CLIENT_SECRET)
        return checked_response(self.request("POST", url, data=data, **kwargs))

    def exchange(self, *, code, redirect_uri, verifier):
        return self._token_request(TOKEN_URL, {
            "grant_type": "authorization_code", "code": code,
            "redirect_uri": redirect_uri, "code_verifier": verifier,
        })

    def refresh(self, refresh_token):
        return self._token_request(TOKEN_URL, {"grant_type": "refresh_token", "refresh_token": refresh_token})

    def revoke(self, token):
        return self._token_request("https://zoom.us/oauth/revoke", {"token": token})

    def identity(self, access_token):
        data = checked_response(self.request("GET", API_URL + "users/me", headers={"Authorization": f"Bearer {access_token}"}))
        if not isinstance(data.get("id"), str) or not 0 < len(data["id"]) <= 255:
            raise ProviderError("invalid")
        if not isinstance(data.get("email"), str) or not data["email"]:
            raise ProviderError("invalid")
        return {"sub": data["id"], "email": data["email"]}

    def fetch_page(self, token, state, connection_id, account_email=""):
        now = datetime.now(timezone.utc)
        if state.get("page_started_at"):
            try:
                expired = (now - _instant(state["page_started_at"])).total_seconds() >= 14 * 60
            except (ValueError, TypeError):
                raise ProviderError("invalid") from None
            if expired:
                # Zoom page tokens expire; stable envelope IDs make restart safe.
                state = {"seen_transcripts": state.get("seen_transcripts", [])}
        if state.get("phase") == "recordings":
            return self._recordings_page(token, state, connection_id, account_email)
        cursor = state.get("next_page_token", "")
        if not isinstance(cursor, str) or len(cursor) > 4096:
            raise ProviderError("invalid")
        params = {"type": "upcoming", "page_size": 100}
        if cursor:
            params["next_page_token"] = cursor
        data = checked_response(self.request("GET", API_URL + "users/me/meetings", headers={"Authorization": f"Bearer {token}"}, params=params))
        meetings, next_token = data.get("meetings"), data.get("next_page_token", "")
        if not isinstance(meetings, list) or len(meetings) > 300 or not isinstance(next_token, str) or len(next_token) > 4096:
            raise ProviderError("invalid")
        if next_token and next_token == cursor:
            raise ProviderError("invalid")
        events = []
        for meeting in meetings:
            if not isinstance(meeting, dict):
                raise ProviderError("invalid")
            # No-fixed-time recurring meetings cannot be put on a calendar honestly.
            if meeting.get("type") == 3 and not meeting.get("start_time"):
                continue
            events.append(normalized_or_none(self.normalize, meeting, connection_id, account_email=account_email))
        seen = {"seen_transcripts": state.get("seen_transcripts", [])}
        if next_token:
            return events, {"phase": "meetings", "next_page_token": next_token,
                            "page_started_at": state.get("page_started_at", now.isoformat()), **seen}, True
        today = datetime.now(timezone.utc).date()
        return events, {"phase": "recordings", "from": (today - timedelta(days=29)).isoformat(),
                        "to": today.isoformat(), "page_started_at": now.isoformat(), **seen}, True

    @staticmethod
    def _download_url(value):
        if not isinstance(value, str):
            raise ProviderError("invalid")
        try:
            parts = urlsplit(value)
            host = parts.hostname or ""
            allowed_host = host in {"zoom.us", "zoom.com"} or host.endswith((".zoom.us", ".zoom.com"))
            if parts.scheme != "https" or not allowed_host or parts.port not in (None, 443) or parts.username or parts.password or parts.fragment:
                raise ValueError()
            if not parts.path.startswith(("/rec/download/", "/rec/archive/download/", "/recording/download/")):
                raise ValueError()
        except ValueError:
            raise ProviderError("invalid") from None
        return value

    def download_transcript(self, url, token):
        url = self._download_url(url)
        initial_host = urlsplit(url).hostname
        try:
            with requests.Session() as session:
                session.trust_env = False
                for _ in range(4):
                    headers = {"Authorization": f"Bearer {token}"} if urlsplit(url).hostname == initial_host else {}
                    with session.get(url, headers=headers, timeout=(5, 20), allow_redirects=False, stream=True) as response:
                        if response.status_code in {301, 302, 303, 307, 308}:
                            url = self._download_url(urljoin(url, response.headers.get("Location", "")))
                            continue
                        if not response.ok:
                            checked_response(response)
                        content_type = response.headers.get("Content-Type", "").lower().split(";")[0]
                        if content_type not in {"text/vtt", "text/plain", "application/octet-stream"}:
                            raise ProviderError("invalid")
                        chunks, size = [], 0
                        for chunk in response.iter_content(chunk_size=65536):
                            size += len(chunk)
                            if size > 2 * 1024 * 1024:
                                raise ProviderError("invalid")
                            chunks.append(chunk)
                        try:
                            result = b"".join(chunks).decode("utf-8-sig")
                        except UnicodeDecodeError:
                            raise ProviderError("invalid") from None
                        if not result.strip() or "\x00" in result or result.lstrip().lower().startswith(("<!doctype", "<html")):
                            raise ProviderError("invalid")
                        return result
        except requests.RequestException:
            raise ProviderError("temporary") from None
        raise ProviderError("invalid")

    def _recordings_page(self, token, state, connection_id, account_email):
        try:
            start = datetime.fromisoformat(state["from"]).date()
            end = datetime.fromisoformat(state["to"]).date()
            if not 0 <= (end - start).days <= 30:
                raise ValueError()
            cursor = state.get("next_page_token", "")
            if not isinstance(cursor, str) or len(cursor) > 4096:
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            raise ProviderError("invalid") from None
        params = {"from": start.isoformat(), "to": end.isoformat(), "page_size": 30}
        if cursor:
            params["next_page_token"] = cursor
        response = self.request("GET", API_URL + "users/me/recordings", headers={"Authorization": f"Bearer {token}"}, params=params)
        # Recording entitlement/scope restrictions must not disable the independent meeting feed.
        try:
            error_data = response.json()
        except ValueError:
            error_data = {}
        code = error_data.get("code") if isinstance(error_data, dict) else None
        if response.status_code == 403 or (response.status_code in {200, 400} and code == 200) or (response.status_code == 401 and code == 4711):
            return [], {"phase": "complete", "transcript_status": "unavailable",
                        "transcript_reason": "recording_permission_or_license_required",
                        "transcript_count": state.get("transcript_count", 0),
                        "recording_meeting_count": state.get("recording_meeting_count", 0)}, False
        if response.status_code == 404 and code == 3301:
            return [], {"phase": "complete", "transcript_status": "unavailable",
                        "transcript_reason": "no_cloud_recordings", "transcript_count": 0, "recording_meeting_count": 0}, False
        data = checked_response(response)
        meetings, next_token = data.get("meetings"), data.get("next_page_token", "")
        if not isinstance(meetings, list) or len(meetings) > 300 or not isinstance(next_token, str) or len(next_token) > 4096 or (next_token and next_token == cursor):
            raise ProviderError("invalid")
        events = []
        blocked = state.get("transcript_blocked_count", 0)
        # Completed transcript files do not change; download each file ID once per 30-day window.
        seen = set(state.get("seen_transcripts", []))
        listed = list(state.get("listed_transcripts", []))
        already = state.get("transcript_seen_count", 0)
        for meeting in meetings:
            if not isinstance(meeting, dict) or not isinstance(meeting.get("recording_files", []), list):
                raise ProviderError("invalid")
            for artifact in meeting.get("recording_files", []):
                if not isinstance(artifact, dict):
                    raise ProviderError("invalid")
                if artifact.get("recording_type") != "audio_transcript" or artifact.get("status") != "completed":
                    continue
                if str(artifact.get("file_extension") or artifact.get("file_type", "")).upper() not in {"VTT", "TXT"}:
                    continue
                file_id = artifact.get("id")
                if isinstance(file_id, str) and file_id in seen:
                    listed.append(file_id)
                    already += 1
                    continue
                if isinstance(artifact.get("file_size"), int) and artifact["file_size"] > 2 * 1024 * 1024:
                    events.append(None)  # Oversized transcripts fail alone, not the whole Zoom feed.
                    continue
                try:
                    transcript = self.download_transcript(artifact.get("download_url"), token)
                except ProviderError as exc:
                    if exc.kind == "invalid":
                        events.append(None)
                        continue
                    if exc.kind != "permissions":
                        raise
                    blocked += 1
                    continue
                event = normalized_or_none(self.normalize_transcript, meeting, artifact, transcript, connection_id, account_email)
                events.append(event)
                if event is not None:
                    listed.append(file_id)
        new_state = {**state, "next_page_token": next_token,
                     "transcript_count": state.get("transcript_count", 0) + sum(event is not None for event in events),
                     "recording_meeting_count": state.get("recording_meeting_count", 0) + len(meetings),
                     "transcript_blocked_count": blocked, "listed_transcripts": listed, "transcript_seen_count": already}
        if not next_token:
            new_state.pop("page_started_at", None)
            # Only IDs still listed in this window are kept, so the set stays bounded.
            new_state["seen_transcripts"] = list(dict.fromkeys(listed))[-1000:]
            new_state.pop("listed_transcripts")
            new_state.pop("transcript_seen_count")
            new_state["transcript_count"] += already
            new_state["phase"] = "complete"
            new_state["transcript_status"] = "available" if new_state["transcript_count"] else "unavailable"
            if blocked:
                new_state["transcript_reason"] = "some_recording_downloads_not_permitted"
        return events, new_state, bool(next_token)

    def normalize_transcript(self, meeting, artifact, transcript, connection_id, account_email=""):
        try:
            meeting_id, file_id = str(meeting["id"]), artifact["id"]
            if not meeting_id.isdigit() or not isinstance(file_id, str) or not 0 < len(file_id) <= 255:
                raise ValueError()
            start = _instant(meeting["start_time"])
            topic = meeting.get("topic") or "Zoom meeting"
            if not isinstance(topic, str):
                raise ValueError()
            digest = hashlib.sha256((topic + "\n" + transcript).encode()).hexdigest()
            return EventEnvelope(
                event_id=f"zoom:transcript:{file_id}:{digest}", provider="zoom", connection_id=connection_id,
                event_type="meeting_transcript", external_id=file_id, conversation_id=meeting_id,
                occurred_at=start, author={"email": account_email}, recipients=[], subject=topic,
                text=f"Subject: {topic}\nRecorded at: {start.isoformat()}\n\n{transcript}",
                permalink="https://zoom.us/recording", raw_payload={"zoom_meeting_id": meeting_id,
                    "zoom_recording_file_id": file_id, "meeting_start": start.isoformat(), "source_kind": "cloud_transcript"},
            )
        except (KeyError, TypeError, ValueError, OverflowError):
            raise ProviderError("invalid") from None

    def normalize(self, data, connection_id, *, account_email=""):
        try:
            meeting_id = str(data["id"])
            if not meeting_id.isdigit() or len(meeting_id) > 32:
                raise ValueError()
            start = _instant(data["start_time"])
            duration = data.get("duration")
            if isinstance(duration, bool) or not isinstance(duration, int) or not 0 < duration <= 10080:
                raise ValueError()
            end = start + timedelta(minutes=duration)
            topic, agenda = data.get("topic", "Zoom meeting"), data.get("agenda", "")
            if not isinstance(topic, str) or not isinstance(agenda, str):
                raise ValueError()
            zone = data.get("timezone") or "UTC"
            if not isinstance(zone, str):
                raise ValueError()
            # Drop query strings (including embedded passwords), host start URLs, and all unrelated fields.
            link = urlsplit(data.get("join_url", ""))
            host = link.hostname or ""
            permalink = urlunsplit(("https", host, link.path, "", "")) if link.scheme == "https" and not link.username and not link.password and (host == "zoom.us" or host.endswith(".zoom.us")) else ""
            calendar = {"start": start.isoformat(), "end": end.isoformat(), "timezone": zone}
            stable = {"id": meeting_id, "topic": topic, "agenda": agenda, "calendar": calendar, "link": permalink}
            digest = hashlib.sha256(json.dumps(stable, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            external_id = f"{meeting_id}:{start.isoformat()}"
            return EventEnvelope(
                event_id=f"zoom:meeting:{meeting_id}:{digest}", provider="zoom", connection_id=connection_id,
                event_type="calendar_event", external_id=external_id, conversation_id=meeting_id,
                occurred_at=_instant(data["created_at"]) if data.get("created_at") else start,
                author={"email": account_email}, recipients=[], subject=topic,
                text=f"{topic}\n{agenda}\nMeeting starts: {start.isoformat()}\nMeeting ends: {end.isoformat()}",
                permalink=permalink, raw_payload={"zoom_meeting_id": meeting_id, "calendar_event": calendar},
            )
        except (KeyError, TypeError, ValueError, OverflowError):
            raise ProviderError("invalid") from None
