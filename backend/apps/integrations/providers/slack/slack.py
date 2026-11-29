"""Slack user OAuth and read-only channel polling; never joins or posts."""
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode

from django.conf import settings

from apps.inbox.schemas import EventEnvelope
from apps.integrations.providers.errors import ProviderError, normalized_or_none
from apps.integrations.providers.http import request_json

REQUIRED_SCOPES = ("channels:read", "channels:history", "groups:read", "groups:history")
SCOPES = REQUIRED_SCOPES
API_URL = "https://slack.com/api/"


def slack_permalink(channel_id, ts):
    """Message link Slack itself redirects to the right workspace; empty for unexpected IDs."""
    if not isinstance(channel_id, str) or not re.fullmatch(r"[A-Z0-9]{1,32}", channel_id):
        return ""
    if not isinstance(ts, str) or not re.fullmatch(r"\d{1,12}\.\d{1,9}", ts):
        return ""
    return f"https://slack.com/archives/{channel_id}/p{ts.replace('.', '')}"


class SlackClient:
    required_scopes = REQUIRED_SCOPES

    def authorization_url(self, *, state, redirect_uri, verifier):
        return "https://slack.com/oauth/v2/authorize?" + urlencode({
            "client_id": settings.SLACK_CLIENT_ID, "user_scope": ",".join(SCOPES),
            "redirect_uri": redirect_uri, "state": state,
        })

    def call(self, method, *, token=None, data=None):
        if method not in {"oauth.v2.access", "auth.test", "auth.revoke", "users.conversations", "conversations.history"}:
            raise ProviderError("invalid")
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        result = request_json("POST", API_URL + method, headers=headers, data=data or {})
        if result.get("ok") is not True:
            error = result.get("error")
            kind = ("reauth" if error in {"invalid_auth", "token_revoked", "token_expired", "not_authed", "invalid_refresh_token", "invalid_code"}
                    else "permissions" if error in {"missing_scope", "not_allowed_token_type"}
                    else "missing" if error in {"not_in_channel", "channel_not_found"}
                    else "rate_limit" if error in {"ratelimited", "rate_limited"}
                    else "temporary" if error in {"internal_error", "service_unavailable", "fatal_error"}
                    else "invalid")
            raise ProviderError(kind)
        return result

    def token(self, **data):
        result = self.call("oauth.v2.access", data={
            "client_id": settings.SLACK_CLIENT_ID, "client_secret": settings.SLACK_CLIENT_SECRET, **data,
        })
        # Initial user OAuth nests the user grant; refresh responses can be flat.
        grant = result.get("authed_user", result)
        if not isinstance(grant, dict) or not grant.get("access_token"):
            raise ProviderError("invalid")
        normalized = {key: grant[key] for key in ("access_token", "refresh_token", "expires_in", "token_type") if key in grant}
        normalized["scope"] = str(grant.get("scope", "")).replace(",", " ")
        return normalized

    def exchange(self, *, code, redirect_uri, verifier):
        return self.token(code=code, redirect_uri=redirect_uri)

    def refresh(self, refresh_token):
        return self.token(grant_type="refresh_token", refresh_token=refresh_token)

    def identity(self, access_token):
        data = self.call("auth.test", token=access_token)
        for field in ("team_id", "user_id"):
            if not isinstance(data.get(field), str) or not data[field] or len(data[field]) > 128:
                raise ProviderError("invalid")
        return {"sub": data["user_id"], "account_namespace": data["team_id"],
                "email": f"{data.get('user', data['user_id'])} @ {data.get('team', data['team_id'])}"}

    def revoke(self, token):
        try:
            self.call("auth.revoke", token=token)
        except ProviderError as exc:
            if exc.kind != "reauth":
                raise

    def get(self, path, token, **params):
        return self.call(path, token=token, data=params)

    def normalize(self, data, channel, connection_id):
        try:
            ts = data["ts"]
            number = Decimal(ts)
            if not number.is_finite() or number < 0:
                raise ValueError()
            occurred = datetime.fromtimestamp(float(number), timezone.utc)
            external_id = f"{channel['id']}:{ts}"
            profile = data.get("user_profile") if isinstance(data.get("user_profile"), dict) else {}
            name = next((value.strip() for value in (profile.get("display_name"), profile.get("real_name")) if isinstance(value, str) and value.strip()), "")
            return EventEnvelope(
                event_id=f"slack:message:{external_id}", provider="slack", connection_id=connection_id,
                event_type="message", external_id=external_id, conversation_id=channel["id"],
                occurred_at=occurred, author={"id": data.get("user") or data.get("bot_id", ""), **({"name": name[:160]} if name else {})},
                recipients=[], subject=f"#{channel.get('name', channel['id'])}", text=data.get("text", ""),
                permalink=slack_permalink(channel["id"], ts),
                raw_payload={"slack_channel_id": channel["id"], "slack_message_ts": ts},
            )
        except (KeyError, TypeError, ValueError, InvalidOperation, OverflowError, OSError):
            raise ProviderError("invalid") from None

    def fetch_page(self, token, state, connection_id, account_email=""):
        # Persist one history page per call. A run may stop at any page and resume
        # without moving its timestamp watermark until every channel completes.
        state = dict(state)
        if not state.get("until"):
            now = datetime.now(timezone.utc)
            state.update(until=str(now.timestamp()), since=state.get("since") or str((now - timedelta(days=settings.SOURCE_INITIAL_SYNC_DAYS)).timestamp()),
                         channel_cursor="", channels=[], channel_index=0, page="")
        channels = state.get("channels", [])
        index = state.get("channel_index", 0)
        if index >= len(channels):
            listing = self.get("users.conversations", token, types="public_channel,private_channel", exclude_archived="true", limit=100,
                               **({"cursor": state["channel_cursor"]} if state.get("channel_cursor") else {}))
            channels = listing.get("channels")
            if not isinstance(channels, list):
                raise ProviderError("invalid")
            state.update(channels=[{"id": c["id"], "name": c.get("name", c["id"])} for c in channels], channel_index=0,
                         channel_cursor=listing.get("response_metadata", {}).get("next_cursor", ""))
            channels, index = state["channels"], 0
        if not channels:
            more = bool(state.get("channel_cursor"))
            return [], state if more else {"since": str(max(Decimal("0"), Decimal(state["until"]) - 60)), "page": ""}, more
        channel = channels[index]
        try:
            history = self.get("conversations.history", token, channel=channel["id"], oldest=state["since"], latest=state["until"], inclusive="true", limit=15,
                               **({"cursor": state["page"]} if state.get("page") else {}))
        except ProviderError as exc:
            if exc.kind != "missing":
                raise
            # The user left or lost this channel after it was listed; skip it, not the grant.
            history = {"messages": []}
        messages = history.get("messages")
        if not isinstance(messages, list):
            raise ProviderError("invalid")
        envelopes = [normalized_or_none(self.normalize, item, channel, connection_id) for item in messages
                     if item.get("type") == "message" and item.get("subtype") not in {"message_deleted", "message_changed"}]
        state["page"] = history.get("response_metadata", {}).get("next_cursor", "")
        if history.get("has_more") and not state["page"]:
            raise ProviderError("invalid")
        if not state["page"]:
            state["channel_index"] += 1
        more = bool(state["page"] or state["channel_index"] < len(channels) or state.get("channel_cursor"))
        if not more:
            state = {"since": str(max(Decimal("0"), Decimal(state["until"]) - 60)), "page": ""}
        return envelopes, state, more
