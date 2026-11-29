import pytest

from apps.accounts.services import get_demo_user
from apps.integrations.services import ensure_demo_connections
from rest_framework.test import APIClient


@pytest.fixture(autouse=True)
def no_real_source_network(monkeypatch):
    import requests
    original = requests.Session.request

    def guarded(self, method, url, **kwargs):
        if any(host in url for host in ("googleapis.com", "accounts.google.com", "microsoftonline.com", "graph.microsoft.com", "slack.com", "zoom.us", "deepseek.com", "openai.com", "anthropic.com", "11434")):
            raise AssertionError("Tests must mock source network calls; never contact a real account.")
        return original(self, method, url, **kwargs)

    monkeypatch.setattr(requests.Session, "request", guarded)


@pytest.fixture(autouse=True)
def ocr_packages_present(monkeypatch):
    """OCR packages are optional and absent from the CI image; tests that mock OCR treat them as installed."""
    monkeypatch.setattr("apps.ai.engine.ocr_installed", lambda: True)
    monkeypatch.setattr("apps.ai.router.ocr_installed", lambda: True)
    monkeypatch.setattr("apps.ai.providers.ocr_installed", lambda: True)


@pytest.fixture(autouse=True)
def isolated_throttle_cache():
    from django.core.cache import cache
    cache.clear()


@pytest.fixture
def demo_user(db):
    return get_demo_user()


@pytest.fixture
def demo_connections(demo_user):
    return ensure_demo_connections(demo_user)


@pytest.fixture
def api_client(demo_user):
    client = APIClient()
    client.force_authenticate(user=demo_user)
    return client
