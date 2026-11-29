import pytest
from django.utils import timezone
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from apps.inbox.models import RawItem
from apps.integrations.models import SourceConnection
from apps.integrations.services import ensure_demo_connections, ensure_user_connections, get_provider_connection
from apps.work.models import DuplicateCandidate, TaskEvidence
from apps.work.services.duplicates import detect_duplicate_candidates, resolve_duplicate
from tests.test_duplicate_resolution import meeting
from tests.test_duplicate_resolution import race


def test_multiple_accounts_same_provider_and_label_are_distinct(demo_user, api_client):
    first = get_provider_connection(demo_user, "gmail", "opaque-1", display_name="Email")
    second = get_provider_connection(demo_user, "gmail", "opaque-2", display_name="Email")
    assert first.id != second.id
    assert get_provider_connection(demo_user, "gmail", "opaque-1").id == first.id
    assert len(ensure_demo_connections(demo_user)) == 5
    assert len(ensure_user_connections(demo_user)) == 7
    response = api_client.get("/api/v1/connections/")
    assert {item["provider_account_id"] for item in response.json() if item["identity_kind"] == "provider"} == {"opaque-1", "opaque-2"}


def test_tenant_and_taskflow_user_are_part_of_identity(demo_user):
    other = get_user_model().objects.create_user(username="other-account")
    a = get_provider_connection(demo_user, "outlook", "user-id", account_namespace="tenant-a")
    b = get_provider_connection(demo_user, "outlook", "user-id", account_namespace="tenant-b")
    c = get_provider_connection(other, "outlook", "user-id", account_namespace="tenant-a")
    assert len({a.id, b.id, c.id}) == 3


@pytest.mark.parametrize("provider,identity,namespace", [("gmail", "", ""), ("slack", "member", ""), ("outlook", "member", ""), ("teams", "member", ""), ("gmail", "member", "taskflow:mock"), ("unknown", "member", ""), ("gmail", "x" * 256, "")])
def test_provider_identity_validation(demo_user, provider, identity, namespace):
    with pytest.raises(ValidationError):
        get_provider_connection(demo_user, provider, identity, account_namespace=namespace)


def test_database_identity_uniqueness_and_nonempty_provider_id(demo_user):
    connection = get_provider_connection(demo_user, "gmail", "account")
    with pytest.raises(IntegrityError), transaction.atomic():
        SourceConnection.objects.create(user=demo_user, provider="gmail", identity_kind="provider", provider_account_id="account", display_name="Changed label")
    with pytest.raises(IntegrityError), transaction.atomic():
        SourceConnection.objects.create(user=demo_user, provider="gmail", identity_kind="provider", provider_account_id="", account_namespace="other", display_name="Blank")
    assert SourceConnection.objects.filter(pk=connection.id).exists()


@pytest.mark.parametrize("endpoint", ["mock-connect", "mock-sync"])
def test_demo_controls_cannot_modify_provider_accounts(demo_user, api_client, endpoint):
    connection = get_provider_connection(demo_user, "gmail", "account")
    response = api_client.post(f"/api/v1/connections/{connection.id}/{endpoint}/", {}, format="json")
    assert response.status_code == 400
    connection.refresh_from_db()
    assert connection.mode == "polling" and connection.status == "disconnected"


def test_manual_import_does_not_select_a_provider_account(demo_user, api_client):
    get_provider_connection(demo_user, "gmail", "account")
    response = api_client.post("/api/v1/import/text/", {"source_type": "gmail", "subject": "Note", "content": "No action required."}, format="json")
    assert response.status_code == 201
    raw = RawItem.objects.get(pk=response.json()["raw_item_id"])
    assert raw.connection.identity_kind == "mock"
    assert raw.connection.account_namespace == "taskflow:mock"


def test_cross_connection_matching_never_crosses_taskflow_users(demo_user, api_client):
    other = get_user_model().objects.create_user(username="different-user")
    connections = [get_provider_connection(demo_user, "gmail", "one"), get_provider_connection(demo_user, "gmail", "two"), get_provider_connection(other, "gmail", "one")]
    tasks = []
    for connection in connections:
        task = meeting(connection.user)
        raw = RawItem.objects.create(connection=connection, event_id="same-message", external_id="same-message", occurred_at=timezone.now(), event_type="email", text="Design review")
        TaskEvidence.objects.create(task=task, raw_item=raw, excerpt=raw.text, source_label="Gmail")
        tasks.append(task)
    detect_duplicate_candidates(tasks[1])
    assert DuplicateCandidate.objects.count() == 1
    candidate = DuplicateCandidate.objects.get()
    assert {candidate.task_id, candidate.candidate_task_id} == {tasks[0].id, tasks[1].id}
    ids = {item["id"] for item in api_client.get("/api/v1/connections/").json()}
    assert connections[2].id not in ids
    retained = resolve_duplicate(candidate, "merge", user_id=demo_user.id)
    assert retained.evidence.count() == 2
    assert set(retained.evidence.values_list("raw_item__connection_id", flat=True)) == {connections[0].id, connections[1].id}
    tasks[2].refresh_from_db()
    assert tasks[2].status == "todo" and tasks[2].evidence.count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_account_registration_is_idempotent():
    user = get_user_model().objects.create_user(username="race-account")
    ids = race([lambda: get_provider_connection(user, "gmail", "stable-id").id, lambda: get_provider_connection(user, "gmail", "stable-id").id])
    assert ids[0] == ids[1]
    assert SourceConnection.objects.filter(user=user).count() == 1
