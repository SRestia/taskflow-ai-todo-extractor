"""Provider dispatch at the integration boundary; SDKs stay in adapters."""
from apps.integrations.providers.errors import ProviderError

REAL_PROVIDERS = ("gmail", "outlook", "slack", "zoom")


def client_for(provider):
    if provider == "gmail":
        from apps.integrations.providers.google.gmail import GmailClient
        return GmailClient()
    if provider == "outlook":
        from apps.integrations.providers.microsoft.outlook import OutlookClient
        return OutlookClient()
    if provider == "slack":
        from apps.integrations.providers.slack.slack import SlackClient
        return SlackClient()
    if provider == "zoom":
        from apps.integrations.providers.zoom.client import ZoomClient
        return ZoomClient()
    raise ProviderError("invalid")


def required_scopes(provider):
    if provider == "gmail":
        from apps.integrations.providers.google.gmail import GMAIL_SCOPE
        return (GMAIL_SCOPE,)
    return client_for(provider).required_scopes
