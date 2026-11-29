from dataclasses import replace

from apps.inbox.services.ingest import ingest_event
from apps.integrations.providers.slack.slack import SlackClient, slack_permalink
from apps.integrations.services import get_provider_connection
from apps.work.models import Task, TaskEvidence
from apps.work.serializers import TaskEvidenceSerializer

CHANNEL = {"id": "C0TEAM1", "name": "team"}


def test_slack_message_link_and_sender_name():
    envelope = SlackClient().normalize(
        {"ts": "1700000000.000123", "user": "U2", "text": "Please review", "user_profile": {"display_name": "Jordan", "real_name": "Taylor Demo"}},
        CHANNEL, 7)
    assert envelope.permalink == "https://slack.com/archives/C0TEAM1/p1700000000000123"
    assert envelope.author == {"id": "U2", "name": "Jordan"}


def test_slack_permalink_rejects_unexpected_ids():
    assert slack_permalink("C0TEAM1", "1700000000.000123").endswith("/p1700000000000123")
    assert slack_permalink("../evil", "1700000000.000123") == ""
    assert slack_permalink("C0TEAM1", "javascript:1") == ""


def _evidence(user, author_id, permalink=""):
    connection = get_provider_connection(user, "slack", "U1", account_namespace="T1", display_name="me @ Team")
    envelope = SlackClient().normalize({"ts": "1700000000.000123", "user": author_id, "text": "Please review"}, CHANNEL, connection.id)
    if not permalink:
        envelope = replace(envelope, permalink="")
    raw, _ = ingest_event(envelope, user_id=user.id, enqueue=False)
    task = Task.objects.create(user=user, title="Review")
    return TaskEvidenceSerializer(TaskEvidence.objects.create(task=task, raw_item=raw, excerpt="Please review", source_label="Slack")).data


def test_own_slack_messages_read_from_you(demo_user):
    data = _evidence(demo_user, "U1", permalink="stored")
    assert data["sender"]["is_self"] is True
    assert data["permalink"] == "https://slack.com/archives/C0TEAM1/p1700000000000123"


def test_older_slack_items_get_a_link_from_their_channel_and_timestamp(demo_user):
    data = _evidence(demo_user, "U9")
    assert data["sender"]["is_self"] is False
    assert data["permalink"] == "https://slack.com/archives/C0TEAM1/p1700000000000123"
