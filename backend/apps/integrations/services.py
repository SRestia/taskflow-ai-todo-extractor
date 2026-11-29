from django.core.exceptions import ValidationError
from apps.integrations.models import ConnectionIdentity, ConnectionMode, ConnectionStatus, Provider, SourceConnection


CONNECTION_DEFAULTS = {
    Provider.GMAIL: ("Google", "Gmail + Google Calendar"),
    Provider.OUTLOOK: ("Microsoft Outlook", "Outlook + Microsoft Calendar"),
    Provider.TEAMS: ("Microsoft Teams", "Teams messages"),
    Provider.SLACK: ("Slack", "Slack messages"),
    Provider.ZOOM: ("Zoom", "Coming soon placeholder"),
}


def ensure_demo_connections(user):
    connections = []
    for provider, (display_name, label) in CONNECTION_DEFAULTS.items():
        connection_obj, _ = SourceConnection.objects.get_or_create(
            user=user,
            provider=provider,
            account_namespace="taskflow:mock",
            provider_account_id="default",
            defaults={
                "identity_kind": ConnectionIdentity.MOCK,
                "display_name": display_name,
                "mode": ConnectionMode.MOCK,
                "status": ConnectionStatus.DISCONNECTED,
                "config": {"label": label, "demo": True},
            },
        )
        connections.append(connection_obj)
    return connections


def ensure_user_connections(user):
    ensure_demo_connections(user)
    return list(SourceConnection.objects.filter(user=user).order_by("provider", "id"))


def get_manual_connection(user, provider):
    return next(item for item in ensure_demo_connections(user) if item.provider == provider)


def get_provider_connection(user, provider, provider_account_id, *, account_namespace="", display_name=""):
    """Internal adapter boundary: IDs must come from a verified platform response."""
    if provider not in Provider.values:
        raise ValidationError("Unsupported provider.")
    if not isinstance(provider_account_id, str) or not provider_account_id.strip() or len(provider_account_id) > 255:
        raise ValidationError("A stable platform account ID is required.")
    if not isinstance(account_namespace, str) or len(account_namespace) > 128 or account_namespace.startswith("taskflow:"):
        raise ValidationError("Invalid platform account namespace.")
    if provider in {Provider.OUTLOOK, Provider.TEAMS, Provider.SLACK} and not account_namespace:
        raise ValidationError("A tenant or workspace ID is required.")
    connection, _ = SourceConnection.objects.get_or_create(
        user=user, provider=provider, account_namespace=account_namespace, provider_account_id=provider_account_id,
        defaults={"identity_kind": ConnectionIdentity.PROVIDER, "display_name": display_name or Provider(provider).label, "mode": ConnectionMode.POLLING},
    )
    if connection.identity_kind != ConnectionIdentity.PROVIDER:
        raise ValidationError("This connection has not been verified by the provider.")
    return connection
