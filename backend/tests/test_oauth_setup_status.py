import importlib
import os
from types import SimpleNamespace
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.test import SimpleTestCase, override_settings

from apps.integrations.serializers import SourceConnectionSerializer
from config.settings import base as base_settings


@override_settings(GOOGLE_OAUTH_CLIENT_ID="example-client-id", GOOGLE_OAUTH_CLIENT_SECRET="example-client-secret",
                   SOURCE_TOKEN_ENCRYPTION_KEYS=[Fernet.generate_key().decode()],
                   SOURCE_OAUTH_REDIRECT_URI="https://localhost:5174/api/v1/oauth/gmail/callback/")
class OAuthSetupStatusTests(SimpleTestCase):
    def status(self, provider="gmail"):
        return SourceConnectionSerializer().get_oauth_setup(SimpleNamespace(provider=provider))

    def test_ready_only_reports_local_configuration_not_credentials(self):
        self.assertEqual(self.status(), {"configured": True, "missing_settings": [], "invalid_settings": []})

    @override_settings(GOOGLE_OAUTH_CLIENT_SECRET="", SOURCE_TOKEN_ENCRYPTION_KEYS=[])
    def test_missing_settings_names_are_actionable_without_values(self):
        self.assertEqual(self.status(), {"configured": False, "missing_settings": ["GOOGLE_OAUTH_CLIENT_SECRET", "SOURCE_TOKEN_ENCRYPTION_KEYS"], "invalid_settings": []})

    @override_settings(SOURCE_TOKEN_ENCRYPTION_KEYS=["broken-key"])
    def test_invalid_key_does_not_break_the_connections_list(self):
        self.assertEqual(self.status(), {"configured": False, "missing_settings": [], "invalid_settings": ["SOURCE_TOKEN_ENCRYPTION_KEYS"]})

    @override_settings(SOURCE_OAUTH_REDIRECT_URI="https://user:secret@example.test/callback")
    def test_unsafe_callback_is_reported_without_echoing_it(self):
        self.assertEqual(self.status(), {"configured": False, "missing_settings": [], "invalid_settings": ["SOURCE_OAUTH_REDIRECT_URI"]})

    @override_settings(ZOOM_OAUTH_PUBLIC_CLIENT=True, ZOOM_OAUTH_CLIENT_ID="public-client", ZOOM_OAUTH_CLIENT_SECRET="", ZOOM_OAUTH_REDIRECT_URI="https://localhost:5174/api/v1/oauth/zoom/callback/")
    def test_zoom_public_client_does_not_require_a_secret(self):
        self.assertTrue(self.status("zoom")["configured"])
        with override_settings(ZOOM_OAUTH_PUBLIC_CLIENT=False):
            self.assertEqual(self.status("zoom")["missing_settings"], ["ZOOM_OAUTH_CLIENT_SECRET"])

    def test_unimplemented_provider_has_no_setup_contract(self):
        self.assertIsNone(self.status("teams"))


class ZoomClientModeDefaultTests(SimpleTestCase):
    def public_client(self, flag, secret):
        with patch.dict(os.environ, {"ZOOM_OAUTH_PUBLIC_CLIENT": flag, "ZOOM_OAUTH_CLIENT_SECRET": secret}):
            value = importlib.reload(base_settings).ZOOM_OAUTH_PUBLIC_CLIENT
        importlib.reload(base_settings)
        return value

    def test_blank_flag_follows_whether_a_secret_is_configured(self):
        self.assertFalse(self.public_client("", "confidential-secret"))
        self.assertTrue(self.public_client("", ""))

    def test_explicit_flag_wins(self):
        self.assertTrue(self.public_client("true", "confidential-secret"))
        self.assertFalse(self.public_client("false", ""))
