"""Bounded provider transport. Response bodies and credentials are never logged."""
import base64
import hashlib

import requests

from apps.integrations.providers.errors import ProviderError


def pkce_challenge(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def request_json(method, url, **kwargs):
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.request(method, url, timeout=(5, 20), allow_redirects=False, **kwargs)
        if len(response.content) > 15 * 1024 * 1024:
            raise ProviderError("invalid")
        if response.status_code == 429:
            try:
                retry = int(response.headers.get("Retry-After", "60"))
            except (ValueError, TypeError):
                retry = 60
            raise ProviderError("rate_limit", retry)
        if response.status_code >= 500:
            raise ProviderError("temporary")
        if response.status_code == 401:
            raise ProviderError("reauth")
        if response.status_code == 403:
            raise ProviderError("permissions")
        data = response.json()
        if not isinstance(data, dict):
            raise ProviderError("invalid")
        if not response.ok:
            raise ProviderError("reauth" if data.get("error") in ("invalid_grant", "invalid_client") else "invalid")
        return data
    except requests.RequestException:
        raise ProviderError("temporary") from None
    except ValueError:
        raise ProviderError("invalid") from None
