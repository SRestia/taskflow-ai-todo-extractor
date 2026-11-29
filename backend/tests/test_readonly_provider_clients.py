from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from django.test import SimpleTestCase, override_settings

from apps.integrations.providers.errors import ProviderError
from apps.integrations.providers.http import request_json
from apps.integrations.providers.microsoft.outlook import OutlookClient
from apps.integrations.providers.slack.slack import SlackClient


@override_settings(MICROSOFT_OAUTH_CLIENT_ID="test-client", MICROSOFT_OAUTH_CLIENT_SECRET="test-secret", MICROSOFT_OAUTH_TENANT_ID="common")
class OutlookClientTests(SimpleTestCase):
    def test_authorize_uses_readonly_scopes_and_pkce(self):
        url = OutlookClient().authorization_url(state="state", redirect_uri="http://localhost/callback", verifier="verifier")
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertIn("Mail.Read", query["scope"][0])
        self.assertNotIn("Write", query["scope"][0])

    def test_message_without_sender_is_not_malformed(self):
        envelope = OutlookClient().normalize({"id": "m1", "receivedDateTime": "2026-10-06T09:00:00Z", "from": None}, 1)
        self.assertEqual(envelope.author, {"name": "", "email": ""})

    @patch("apps.integrations.providers.microsoft.outlook.request_json")
    def test_next_link_cannot_leak_token(self, request):
        for link in ("https://attacker.test/v1.0/me/messages", "https://graph.microsoft.com.evil.test/v1.0/me/messages",
                     "https://graph.microsoft.com/v1.0/users/victim/messages", "http://graph.microsoft.com/v1.0/me/messages", "https://graph.microsoft.com/v1.0/me/messages",
                     "https://graph.microsoft.com/v1.0/me/mailFolders/sentitems/messages"):
            with self.assertRaises(ProviderError):
                OutlookClient().fetch_page("secret", {"mailbox_scope": "inbox-v1", "page": link}, 1)
        request.assert_not_called()

    @patch.object(OutlookClient, "get")
    def test_pages_preserve_watermark_until_completion(self, get):
        next_link = "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages?$skip=50"
        get.side_effect = [
            {"value": [{"id": "m1", "receivedDateTime": "2026-01-02T10:00:00Z", "subject": "Review", "body": {"contentType": "html", "content": "<p>Review report</p><script>hidden</script>"}}], "@odata.nextLink": next_link},
            {"value": []},
        ]
        client = OutlookClient()
        items, state, more = client.fetch_page("token", {"mailbox_scope": "inbox-v1", "since": "2026-01-01T00:00:00+00:00"}, 8)
        self.assertTrue(more)
        self.assertEqual(state["since"], "2026-01-01T00:00:00+00:00")
        self.assertEqual(items[0].event_id, "outlook:message:m1")
        self.assertEqual(items[0].connection_id, 8)
        self.assertEqual(get.call_args.args[0], "me/mailFolders/inbox/messages")
        self.assertNotIn("hidden", items[0].text)
        _, finished, more = client.fetch_page("token", state, 8)
        self.assertFalse(more)
        self.assertNotIn("until", finished)
        get.assert_called_with(next_link, "token")

    @patch.object(OutlookClient, "get", return_value={"value": []})
    def test_legacy_all_mail_cursor_resets_to_bounded_inbox(self, get):
        _, state, more = OutlookClient().fetch_page("token", {
            "since": "2000-01-01T00:00:00+00:00", "until": "2000-01-02T00:00:00+00:00",
            "page": "https://graph.microsoft.com/v1.0/me/messages?$skip=50",
        }, 1)
        self.assertFalse(more)
        self.assertEqual(get.call_args.args[0], "me/mailFolders/inbox/messages")
        self.assertNotIn("2000-01", get.call_args.kwargs["$filter"])
        self.assertEqual(state["mailbox_scope"], "inbox-v1")

    @patch.object(OutlookClient, "get", return_value={"value": [], "@odata.nextLink": "https://graph.microsoft.com/v1.0/me/messages?$skip=50"})
    def test_response_cannot_expand_inbox_scope(self, get):
        with self.assertRaises(ProviderError):
            OutlookClient().fetch_page("token", {}, 1)

    @patch("apps.integrations.providers.microsoft.outlook.request_json")
    def test_adapter_rejects_all_mail_even_without_poller(self, request):
        with self.assertRaises(ProviderError):
            OutlookClient().get("me/messages", "token")
        request.assert_not_called()

    @patch.object(OutlookClient, "get", return_value={"id": "verified-id", "mail": "owner@example.test"})
    def test_identity_uses_authenticated_profile(self, get):
        self.assertEqual(OutlookClient().identity("token"), {"sub": "verified-id", "account_namespace": "microsoft-graph", "email": "owner@example.test"})


@override_settings(SLACK_CLIENT_ID="test-client", SLACK_CLIENT_SECRET="test-secret")
class SlackClientTests(SimpleTestCase):
    def test_authorization_requests_user_readonly_grant(self):
        query = parse_qs(urlsplit(SlackClient().authorization_url(state="state", redirect_uri="https://localhost/callback", verifier="verifier")).query)
        self.assertIn("channels:history", query["user_scope"][0])
        self.assertNotIn("scope", query)
        self.assertNotIn("join", query["user_scope"][0])

    @patch.object(SlackClient, "call", return_value={"authed_user": {"access_token": "user-token", "scope": "channels:read,channels:history"}, "access_token": "bot-token"})
    def test_exchange_selects_user_token_and_normalizes_scopes(self, call):
        result = SlackClient().exchange(code="code", redirect_uri="https://localhost/callback", verifier="v")
        self.assertEqual(result["access_token"], "user-token")
        self.assertEqual(result["scope"], "channels:read channels:history")
        self.assertNotIn("expires_in", result)

    @patch.object(SlackClient, "get")
    def test_channel_and_history_cursors_resume_without_skipping(self, get):
        get.side_effect = [
            {"channels": [{"id": "C1", "name": "one"}], "response_metadata": {"next_cursor": "channels-next"}},
            {"messages": [{"type": "message", "ts": "1700000000.000001", "text": "Review", "user": "U1"}], "response_metadata": {"next_cursor": "history-next"}},
            {"messages": [], "response_metadata": {}},
            {"channels": [{"id": "C2", "name": "two"}], "response_metadata": {}},
            {"messages": [{"type": "message", "ts": "1700000000.000001", "text": "Review", "user": "U1"}], "response_metadata": {}},
        ]
        client = SlackClient()
        one, state, more = client.fetch_page("token", {}, 4)
        self.assertTrue(more)
        self.assertEqual(state["page"], "history-next")
        _, state, more = client.fetch_page("token", state, 4)
        self.assertTrue(more)
        two, state, more = client.fetch_page("token", state, 4)
        self.assertFalse(more)
        self.assertNotEqual(one[0].event_id, two[0].event_id)
        self.assertEqual(one[0].conversation_id, "C1")
        self.assertEqual(two[0].conversation_id, "C2")
        self.assertNotIn("until", state)
        history_calls = [call for call in get.call_args_list if call.args[0] == "conversations.history"]
        self.assertEqual(history_calls[1].kwargs["cursor"], "history-next")

    @patch.object(SlackClient, "call", return_value={"team_id": "T1", "user_id": "U1", "team": "Team", "user": "User"})
    def test_identity_workspace_is_from_auth_test(self, call):
        result = SlackClient().identity("token")
        self.assertEqual((result["sub"], result["account_namespace"]), ("U1", "T1"))
        call.assert_called_once_with("auth.test", token="token")

    @patch("apps.integrations.providers.slack.slack.request_json", return_value={"ok": False, "error": "missing_scope"})
    def test_permission_error_is_safe(self, request):
        with self.assertRaises(ProviderError) as caught:
            SlackClient().get("conversations.history", "token")
        self.assertEqual(caught.exception.kind, "permissions")

    @patch("apps.integrations.providers.slack.slack.request_json")
    def test_channel_left_mid_cycle_is_skipped_not_reauth(self, request):
        request.side_effect = lambda method, url, **kwargs: {"ok": False, "error": "not_in_channel"}
        state = {"since": "1", "until": "2", "channels": [{"id": "C1", "name": "gone"}, {"id": "C2", "name": "qa"}], "channel_index": 0, "page": "", "channel_cursor": ""}
        envelopes, state, more = SlackClient().fetch_page("token", state, 1)
        self.assertEqual((envelopes, state["channel_index"], more), ([], 1, True))

    @patch("apps.integrations.providers.slack.slack.request_json")
    def test_writes_are_not_supported(self, request):
        with self.assertRaises(ProviderError):
            SlackClient().get("conversations.join", "token", channel="C1")
        request.assert_not_called()


class ProviderTransportTests(SimpleTestCase):
    @patch("apps.integrations.providers.http.requests.Session")
    def test_rate_limit_preserves_retry_after_without_payload(self, session):
        response = Mock(status_code=429, content=b"sensitive", headers={"Retry-After": "120"})
        session.return_value.__enter__.return_value.request.return_value = response
        with self.assertRaises(ProviderError) as caught:
            request_json("GET", "https://provider.test")
        self.assertEqual(caught.exception.retry_after, 120)
        self.assertNotIn("sensitive", str(caught.exception))
        self.assertFalse(session.return_value.__enter__.return_value.request.call_args.kwargs["allow_redirects"])
