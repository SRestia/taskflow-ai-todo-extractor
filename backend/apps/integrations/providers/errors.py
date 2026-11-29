class ProviderError(Exception):
    def __init__(self, kind="temporary", retry_after=60):
        self.kind = kind
        self.retry_after = max(5, min(int(retry_after), 86400))
        messages = {
            "reauth": "Authorization expired or was revoked. Reconnect this account.",
            "rate_limit": "The provider rate limit was reached. Sync will retry later.",
            "temporary": "The provider is unavailable. Sync will retry later.",
            "cursor_expired": "The provider history cursor expired. A bounded resync is required.",
            "missing": "The source message is no longer available.",
            "invalid": "The provider returned an invalid response. Reconnect or retry.",
            "permissions": "Required source permissions were not granted. Reconnect this account.",
            "origin": "Open TaskFlow using the same host and port as this provider's configured OAuth callback before connecting.",
        }
        super().__init__(messages.get(kind, messages["temporary"]))


def normalized_or_none(normalize, *args, **kwargs):
    """One malformed source item must not block the feed; sync counts None as failed."""
    try:
        return normalize(*args, **kwargs)
    except ProviderError as exc:
        if exc.kind != "invalid":
            raise
        return None
