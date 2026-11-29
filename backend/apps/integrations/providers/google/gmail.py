import base64
from datetime import datetime, timezone as dt_timezone
from email.utils import getaddresses, parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urlencode

import requests
from django.conf import settings
from oauthlib.oauth2 import OAuth2Error, WebApplicationClient
from requests_oauthlib import OAuth2Session

from apps.inbox.schemas import EventEnvelope
from apps.integrations.providers.errors import ProviderError
from apps.integrations.providers.http import pkce_challenge

GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
SCOPES = ("openid", "email", GMAIL_SCOPE)
TOKEN_URL = "https://oauth2.googleapis.com/token"
API_URL = "https://gmail.googleapis.com/gmail/v1/users/me/"
INBOX_SCOPE_VERSION = "inbox-v1"
ATTACHMENT_MIME_TYPES = {"application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp"}
ATTACHMENT_LIMIT = 5


class PlainHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        # Reply history sits in <blockquote>; it is not part of this message.
        if tag in {"script", "style", "blockquote"}:
            self.hidden += 1
        elif tag in {"p", "br", "div", "li"}:
            self.text.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "blockquote"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(data)


def checked_response(response, *, history=False, revoke=False):
    if revoke and response.status_code == 200:
        return {}
    if response.status_code == 401:
        raise ProviderError("reauth")
    if response.status_code == 404:
        raise ProviderError("cursor_expired" if history else "missing")
    try:
        data = response.json()
    except ValueError:
        raise ProviderError("temporary" if response.status_code >= 500 else "invalid") from None
    if not isinstance(data, dict):
        raise ProviderError("invalid")
    if revoke and response.status_code == 400 and data.get("error") == "invalid_token":
        return {}
    if response.status_code in {429, 403}:
        reasons = {item.get("reason") for item in data.get("error", {}).get("errors", [])} if isinstance(data.get("error"), dict) else set()
        if response.status_code == 429 or reasons & {"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded"}:
            try:
                retry = int(response.headers.get("Retry-After", "60"))
            except ValueError:
                retry = 60
            raise ProviderError("rate_limit", retry)
        raise ProviderError("permissions")
    if response.status_code >= 500:
        raise ProviderError()
    if not response.ok:
        raise ProviderError("reauth" if data.get("error") == "invalid_grant" else "invalid")
    return data


class FixedTokenSession(OAuth2Session):
    def request(self, method, url, **kwargs):
        if url != TOKEN_URL:
            raise ProviderError("invalid")
        kwargs["allow_redirects"] = False
        response = super().request(method, url, **kwargs)
        checked_response(response)
        return response


class GmailClient:
    """All Google network calls are confined to this adapter; never log responses."""
    def authorization_url(self, *, state, redirect_uri, verifier):
        challenge = pkce_challenge(verifier)
        client = WebApplicationClient(settings.GOOGLE_OAUTH_CLIENT_ID)
        return client.prepare_request_uri(
            "https://accounts.google.com/o/oauth2/v2/auth", redirect_uri=redirect_uri, scope=SCOPES,
            state=state, code_challenge=challenge, code_challenge_method="S256",
            access_type="offline", prompt="consent select_account",
        )

    def exchange(self, *, code, redirect_uri, verifier):
        try:
            # No browser-provided URL is fetched; the token endpoint is fixed.
            with FixedTokenSession(settings.GOOGLE_OAUTH_CLIENT_ID, redirect_uri=redirect_uri) as session:
                session.trust_env = False
                return session.fetch_token(TOKEN_URL, code=code, code_verifier=verifier,
                                           client_secret=settings.GOOGLE_OAUTH_CLIENT_SECRET,
                                           include_client_id=True, timeout=(5, 20))
        except requests.RequestException:
            raise ProviderError() from None
        except (OAuth2Error, ValueError):
            raise ProviderError("reauth") from None

    def request(self, method, url, **kwargs):
        try:
            with requests.Session() as session:
                session.trust_env = False
                response = session.request(method, url, timeout=(5, 20), allow_redirects=False, **kwargs)
            if len(response.content) > 15 * 1024 * 1024:
                raise ProviderError("invalid")
            return response
        except requests.RequestException:
            raise ProviderError() from None

    def refresh(self, refresh_token):
        response = self.request("POST", TOKEN_URL, data={
            "client_id": settings.GOOGLE_OAUTH_CLIENT_ID, "client_secret": settings.GOOGLE_OAUTH_CLIENT_SECRET,
            "grant_type": "refresh_token", "refresh_token": refresh_token,
        })
        return checked_response(response)

    def identity(self, access_token):
        data = checked_response(self.request("GET", "https://openidconnect.googleapis.com/v1/userinfo", headers={"Authorization": f"Bearer {access_token}"}))
        if not isinstance(data.get("sub"), str) or not data["sub"] or data.get("email_verified") is not True:
            raise ProviderError("invalid")
        if len(data["sub"]) > 255 or not isinstance(data.get("email"), str) or not data["email"]:
            raise ProviderError("invalid")
        return data

    def get(self, path, token, **params):
        return checked_response(self.request("GET", API_URL + path, headers={"Authorization": f"Bearer {token}"}, params=params), history=path == "history")

    def revoke(self, token):
        checked_response(self.request("POST", "https://oauth2.googleapis.com/revoke", data={"token": token}), revoke=True)

    @staticmethod
    def is_inbox_message(data):
        # List/history can race with archive or delete. Check the current
        # fetched message before normalization/persistence, never old history labels.
        labels = data.get("labelIds")
        return isinstance(labels, list) and "INBOX" in labels

    @staticmethod
    def collect_attachments(data):
        """Attachment parts from a full message, bounded and typed.

        Collects at most ``ATTACHMENT_LIMIT`` supported parts whose declared
        size fits ``ATTACHMENT_MAX_BYTES``. Skipped parts stay in the list with
        ``metadata.skipped_reason`` so ingestion records why nothing was read.
        """
        payload = data.get("payload", {})

        def walk(part):
            yield part
            for child in part.get("parts", []) if isinstance(part, dict) else []:
                yield from walk(child)

        attachments = []
        collected = 0
        for part in walk(payload):
            filename = (part.get("filename") or "").strip()
            if not filename:
                continue
            body = part.get("body") if isinstance(part.get("body"), dict) else {}
            item = {
                "external_id": str(body.get("attachmentId") or ""),
                "filename": filename[:255],
                "mime_type": (part.get("mimeType") or "").lower(),
                "size_bytes": int(body.get("size") or 0),
            }
            if collected >= ATTACHMENT_LIMIT:
                attachments.append({**item, "external_id": "", "metadata": {"skipped_reason": "limit"}})
                continue
            if item["mime_type"] not in ATTACHMENT_MIME_TYPES:
                attachments.append({**item, "external_id": "", "metadata": {"skipped_reason": "unsupported_type"}})
                continue
            if item["size_bytes"] > settings.ATTACHMENT_MAX_BYTES:
                attachments.append({**item, "external_id": "", "metadata": {"skipped_reason": "too_large"}})
                continue
            if not item["external_id"]:
                attachments.append({**item, "external_id": "", "metadata": {"skipped_reason": "unsupported_type"}})
                continue
            collected += 1
            attachments.append({**item, "metadata": {}})
        return attachments

    @staticmethod
    def decode_attachment(data):
        """Base64url-decode a Gmail attachment body without trusting its size."""
        encoded = data.get("data") if isinstance(data, dict) else None
        if not isinstance(encoded, str) or not encoded:
            raise ProviderError("invalid")
        return base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))

    def attachment_bytes(self, message_id, attachment_id, token):
        return self.decode_attachment(self.get(f"messages/{message_id}/attachments/{attachment_id}", token))

    @staticmethod
    def inbox_history_ids(page):
        ids = []
        for entry in page.get("history", []):
            ids.extend(item["message"]["id"] for item in entry.get("messagesAdded", []))
            ids.extend(item["message"]["id"] for item in entry.get("labelsAdded", []) if "INBOX" in item.get("labelIds", []))
        return list(dict.fromkeys(ids))

    def normalize(self, data, connection_id, *, account_email=""):
        try:
            message_id = data["id"]
            headers = {h["name"].lower(): h["value"] for h in data.get("payload", {}).get("headers", [])}
            plain, html = [], []

            def collect(part):
                if part.get("filename"):
                    return
                content = part.get("body", {}).get("data")
                if content and part.get("mimeType") in {"text/plain", "text/html"}:
                    raw = base64.urlsafe_b64decode(content + "=" * (-len(content) % 4))
                    value = raw.decode("utf-8", errors="replace")
                    (plain if part["mimeType"] == "text/plain" else html).append(value)
                for child in part.get("parts", []):
                    collect(child)

            collect(data.get("payload", {}))
            parser = PlainHTML()
            if not plain:
                parser.feed("\n".join(html))
            text = "\n".join(plain) if plain else "".join(parser.text)
            if data.get("internalDate"):
                occurred_at = datetime.fromtimestamp(int(data["internalDate"]) / 1000, dt_timezone.utc)
            else:
                occurred_at = parsedate_to_datetime(headers["date"])
                if occurred_at.tzinfo is None:
                    raise ValueError()
            sender = getaddresses([headers.get("from", "")])[0]
            recipients = [{"name": name, "email": address} for name, address in getaddresses([headers.get("to", ""), headers.get("cc", "")])]
            attachments = self.collect_attachments(data)
            return EventEnvelope(
                event_id=f"gmail:message:{message_id}", provider="gmail", connection_id=connection_id,
                event_type="email", external_id=message_id, conversation_id=data.get("threadId", ""),
                occurred_at=occurred_at, author={"name": sender[0], "email": sender[1]}, recipients=recipients,
                subject=headers.get("subject", ""), text=text, attachments=attachments,
                permalink="https://mail.google.com/mail/?" + urlencode({"authuser": account_email}) + "#all/" + message_id,
                raw_payload={"gmail_message_id": message_id, "label_ids": data.get("labelIds", []),
                             "email_delivery": {"list_unsubscribe": bool(headers.get("list-unsubscribe")),
                                                "list_id": bool(headers.get("list-id")),
                                                "bulk_precedence": headers.get("precedence", "").lower() in {"bulk", "list"}}},
            )
        except (KeyError, ValueError, TypeError, IndexError):
            raise ProviderError("invalid") from None
