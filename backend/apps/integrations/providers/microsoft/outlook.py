"""Read-only delegated Microsoft Graph mail polling."""
import base64
import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode, urlsplit

from django.conf import settings

from apps.inbox.schemas import EventEnvelope
from apps.inbox.services.attachments import store_attachment
from apps.inbox.services.ingest import fit_identifier
from apps.integrations.providers.errors import ProviderError, normalized_or_none
from apps.integrations.providers.google.gmail import PlainHTML
from apps.integrations.providers.http import pkce_challenge, request_json

SCOPES = ("openid", "profile", "offline_access", "User.Read", "Mail.Read")
REQUIRED_SCOPES = ("User.Read", "Mail.Read")
API_URL = "https://graph.microsoft.com/v1.0/"
INBOX_PATH = "me/mailFolders/inbox/messages"
INBOX_SCOPE_VERSION = "inbox-v1"
ATTACHMENT_MIME_TYPES = {"application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp"}
ATTACHMENT_LIMIT = 5
_ATTACHMENTS_PATH = re.compile(r"^/v1\.0/me/messages/([A-Za-z0-9._~%+=@-]+)/attachments/?$", re.IGNORECASE)


def inbox_page_url(value):
    if not isinstance(value, str):
        raise ProviderError("invalid")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or parsed.netloc != "graph.microsoft.com" or parsed.path.lower() != "/v1.0/" + INBOX_PATH.lower() or parsed.fragment:
        raise ProviderError("invalid")
    return value


class OutlookClient:
    required_scopes = REQUIRED_SCOPES

    def endpoint(self, action):
        tenant = settings.MICROSOFT_OAUTH_TENANT_ID
        if not re.fullmatch(r"[A-Za-z0-9.-]+", tenant):
            raise ProviderError("invalid")
        return f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/{action}"

    def authorization_url(self, *, state, redirect_uri, verifier):
        challenge = pkce_challenge(verifier)
        return self.endpoint("authorize") + "?" + urlencode({
            "client_id": settings.MICROSOFT_OAUTH_CLIENT_ID, "response_type": "code",
            "redirect_uri": redirect_uri, "response_mode": "query", "scope": " ".join(SCOPES),
            "state": state, "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account",
        })

    def token(self, **data):
        return request_json("POST", self.endpoint("token"), data={
            "client_id": settings.MICROSOFT_OAUTH_CLIENT_ID,
            "client_secret": settings.MICROSOFT_OAUTH_CLIENT_SECRET, **data,
        })

    def exchange(self, *, code, redirect_uri, verifier):
        return self.token(grant_type="authorization_code", code=code, redirect_uri=redirect_uri,
                          code_verifier=verifier, scope=" ".join(SCOPES))

    def refresh(self, refresh_token):
        return self.token(grant_type="refresh_token", refresh_token=refresh_token, scope=" ".join(SCOPES))

    def get(self, path, token, **params):
        url = path if path.startswith("https://") else API_URL + path
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.netloc != "graph.microsoft.com" or parsed.fragment:
            raise ProviderError("invalid")
        path_lower = parsed.path.lower()
        allowed = path_lower in {"/v1.0/me", "/v1.0/" + INBOX_PATH.lower()}
        attachment_match = _ATTACHMENTS_PATH.match(parsed.path)
        if attachment_match:
            # Only the attachments listing under a validated message id is in scope.
            allowed = bool(re.fullmatch(r"[A-Za-z0-9._~%+=@-]+", attachment_match.group(1)))
        if not allowed:
            raise ProviderError("invalid")
        return request_json("GET", url, params=params, headers={
            "Authorization": f"Bearer {token}", "Prefer": 'outlook.body-content-type="text", IdType="ImmutableId"',
        })

    def identity(self, access_token):
        data = self.get("me", access_token, **{"$select": "id,mail,userPrincipalName,displayName"})
        if not isinstance(data.get("id"), str) or not data["id"] or len(data["id"]) > 255:
            raise ProviderError("invalid")
        # The object ID returned by authenticated Graph /me is globally unique;
        # no unverified JWT claims are used to establish account ownership.
        return {"sub": data["id"], "account_namespace": "microsoft-graph", "email": data.get("mail") or data.get("userPrincipalName") or data.get("displayName") or "Microsoft"}

    def revoke(self, token):
        # Microsoft offers no narrow per-grant revocation endpoint. Disconnect
        # deletes our encrypted tokens; users can remove consent in My Apps.
        return None

    @staticmethod
    def collect_attachments(listing):
        """Typed, bounded file attachments from a Graph ``/attachments`` listing.

        Returns ``(collected, skipped)``. Collected items carry decoded
        ``content`` bytes; skipped items carry ``metadata.skipped_reason``.
        """
        items = listing.get("value") if isinstance(listing, dict) else None
        if not isinstance(items, list):
            return [], []
        collected = []
        skipped = []
        for entry in items:
            if not isinstance(entry, dict):
                continue
            filename = (entry.get("name") or "").strip()
            if not filename:
                continue
            item = {
                "external_id": fit_identifier(str(entry.get("id") or "")) if entry.get("id") else "",
                "filename": filename[:255],
                "mime_type": (entry.get("contentType") or "").lower(),
                "size_bytes": int(entry.get("size") or 0),
            }
            if entry.get("@odata.type") != "#microsoft.graph.fileAttachment":
                skipped.append({**item, "external_id": "", "metadata": {"skipped_reason": "unsupported_type"}})
                continue
            if len(collected) >= ATTACHMENT_LIMIT:
                skipped.append({**item, "external_id": "", "metadata": {"skipped_reason": "limit"}})
                continue
            if item["mime_type"] not in ATTACHMENT_MIME_TYPES:
                skipped.append({**item, "external_id": "", "metadata": {"skipped_reason": "unsupported_type"}})
                continue
            if item["size_bytes"] > settings.ATTACHMENT_MAX_BYTES:
                skipped.append({**item, "external_id": "", "metadata": {"skipped_reason": "too_large"}})
                continue
            encoded = entry.get("contentBytes")
            if not isinstance(encoded, str) or not encoded:
                # Graph inlines only smaller attachments; larger files need $value.
                skipped.append({**item, "external_id": "", "metadata": {"skipped_reason": "too_large"}})
                continue
            try:
                content = base64.b64decode(encoded)
            except (ValueError, TypeError):
                skipped.append({**item, "external_id": "", "metadata": {"skipped_reason": "invalid_content"}})
                continue
            if len(content) > settings.ATTACHMENT_MAX_BYTES:
                skipped.append({**item, "external_id": "", "metadata": {"skipped_reason": "too_large"}})
                continue
            collected.append({**item, "content": content})
        return collected, skipped

    def load_attachments(self, envelope, token, *, user_id):
        """Fetch and store a message's file attachments; skipped ones keep a reason."""
        try:
            listing = self.get(f"me/messages/{quote(envelope.external_id, safe='')}/attachments", token)
        except ProviderError as exc:
            if exc.kind in {"rate_limit", "temporary", "reauth"}:
                raise
            # One unreadable attachment list must not hold back the email or the page.
            return replace(envelope, attachments=[{"external_id": "", "filename": "attachments", "mime_type": "",
                                                   "size_bytes": 0, "metadata": {"skipped_reason": "missing" if exc.kind == "missing" else "invalid_content"}}])
        collected, skipped = self.collect_attachments(listing)
        attachments = skipped
        for item in collected:
            content = item.pop("content")
            stored = store_attachment(user_id=user_id, data=content, mime_type=item["mime_type"])
            if stored is None:
                attachments.append({**item, "external_id": "", "metadata": {"skipped_reason": "invalid_content"}})
                continue
            attachments.append({**item, **stored, "metadata": {}})
        return replace(envelope, attachments=attachments)

    def normalize(self, data, connection_id, *, account_email=""):
        try:
            message_id = data["id"]
            occurred = datetime.fromisoformat(data["receivedDateTime"].replace("Z", "+00:00"))
            if not isinstance(message_id, str) or not message_id or occurred.tzinfo is None:
                raise ValueError()
            body = data.get("body", {})
            text = body.get("content", "")
            if body.get("contentType", "").lower() == "html":
                parser = PlainHTML()
                parser.feed(text)
                text = "".join(parser.text)
            sender = (data.get("from") or {}).get("emailAddress") or {}
            recipients = [{"name": item.get("emailAddress", {}).get("name", ""), "email": item.get("emailAddress", {}).get("address", "")}
                          for item in data.get("toRecipients", [])]
            link = data.get("webLink", "")
            if urlsplit(link).scheme != "https":
                link = ""
            return EventEnvelope(
                event_id=f"outlook:message:{message_id}", provider="outlook", connection_id=connection_id,
                event_type="email", external_id=message_id, conversation_id=data.get("conversationId", ""),
                occurred_at=occurred, author={"name": sender.get("name", ""), "email": sender.get("address", "")},
                recipients=recipients, subject=data.get("subject", ""), text=text, permalink=link,
                raw_payload={"outlook_message_id": message_id},
            )
        except (KeyError, TypeError, ValueError, AttributeError):
            raise ProviderError("invalid") from None

    def fetch_page(self, token, state, connection_id, account_email="", *, user_id=None):
        state = dict(state)
        if state.get("mailbox_scope") != INBOX_SCOPE_VERSION:
            # A legacy all-mail watermark/page can omit Inbox messages or fetch
            # other folders. Start a bounded Inbox resync with stable event IDs.
            state = {"mailbox_scope": INBOX_SCOPE_VERSION}
        now = datetime.now(timezone.utc)
        if not state.get("until"):
            # One-minute overlap makes timestamp ties and delayed delivery safe;
            # EventEnvelope event IDs provide ingestion idempotency.
            since = state.get("since") or (now - timedelta(days=settings.SOURCE_INITIAL_SYNC_DAYS)).isoformat()
            state.update(since=since, until=now.isoformat())
        if state.get("page"):
            # get() never sends a bearer token outside the Graph Inbox path.
            page = self.get(state["page"], token)
        else:
            page = self.get(INBOX_PATH, token, **{
                "$top": 50, "$filter": f"receivedDateTime ge {state['since']} and receivedDateTime le {state['until']}",
                "$orderby": "receivedDateTime asc",
                "$select": "id,subject,body,from,toRecipients,receivedDateTime,conversationId,webLink,hasAttachments",
            })
        items = page.get("value")
        if not isinstance(items, list):
            raise ProviderError("invalid")
        envelopes = []
        for item in items:
            envelope = normalized_or_none(self.normalize, item, connection_id, account_email=account_email)
            if envelope is not None and item.get("hasAttachments") is True:
                envelope = self.load_attachments(envelope, token, user_id=user_id)
            envelopes.append(envelope)
        next_link = page.get("@odata.nextLink", "")
        if next_link:
            inbox_page_url(next_link)
        state["page"] = next_link
        if not next_link:
            state = {"mailbox_scope": INBOX_SCOPE_VERSION, "since": (datetime.fromisoformat(state["until"]) - timedelta(minutes=1)).isoformat(), "page": ""}
        return envelopes, state, bool(next_link)
