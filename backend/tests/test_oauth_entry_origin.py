from types import SimpleNamespace
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase, override_settings

from apps.integrations.authorization import start_authorization
from apps.integrations.providers.errors import ProviderError
from apps.integrations.serializers import SourceConnectionSerializer


@override_settings(DEBUG=True, SOURCE_OAUTH_REDIRECT_URI="http://127.0.0.1:5173/api/v1/oauth/gmail/callback/",
                   OUTLOOK_OAUTH_REDIRECT_URI="https://127.0.0.1:5174/api/v1/oauth/outlook/callback/",
                   SLACK_OAUTH_REDIRECT_URI="https://127.0.0.1:5174/api/v1/oauth/slack/callback/",
                   ZOOM_OAUTH_REDIRECT_URI="http://127.0.0.1:5173/api/v1/oauth/zoom/callback/")
class OAuthEntryOriginTests(SimpleTestCase):
    def entry(self, provider):
        return SourceConnectionSerializer().get_oauth_entry_url(SimpleNamespace(provider=provider))

    def test_each_provider_has_its_configured_application_entrance(self):
        for provider in ("gmail", "outlook", "slack", "zoom"):
            origin = "https://127.0.0.1:5174" if provider in {"outlook", "slack"} else "http://127.0.0.1:5173"
            self.assertEqual(self.entry(provider), f"{origin}/connections?setup={provider}")
        self.assertIsNone(self.entry("teams"))

    def test_origin_mismatch_still_rejected_before_state_creation(self):
        request = RequestFactory().post("/api/v1/connections/1/oauth/start/", HTTP_ORIGIN="http://127.0.0.1:5173")
        with patch("apps.integrations.authorization.OAuthAttempt.objects.create") as create:
            with self.assertRaises(ProviderError) as failure:
                start_authorization(request, SimpleNamespace(provider="slack"))
        self.assertEqual(failure.exception.kind, "origin")
        create.assert_not_called()

    def test_no_user_controlled_query_or_credentials_in_navigation(self):
        for callback in ("javascript:alert(1)", "https://user:secret@example.test/callback", "https://example.test/callback?redirect=https://evil.test", "https://example.test/callback#fragment", "https:///missing-host"):
            with override_settings(OUTLOOK_OAUTH_REDIRECT_URI=callback):
                self.assertIsNone(self.entry("outlook"))

    @override_settings(OUTLOOK_OAUTH_REDIRECT_URI="")
    def test_default_same_origin_does_not_need_a_handoff(self):
        self.assertIsNone(self.entry("outlook"))
