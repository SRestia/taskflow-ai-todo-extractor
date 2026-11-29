from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command

from apps.inbox.models import RawItem
from apps.integrations.models import ConnectionStatus, SourceConnection
from apps.work.models import Task


@pytest.mark.django_db
def test_showcase_messages_go_through_the_pipeline_and_can_be_removed():
    user = get_user_model().objects.create_user("showcase", password="unused-test-password")
    other = get_user_model().objects.create_user("other", password="unused-test-password")
    SourceConnection.objects.create(user=user, provider="gmail", identity_kind="provider", account_namespace="google",
                                    provider_account_id="sample", display_name="sample@example.com", status=ConnectionStatus.CONNECTED)

    call_command("seed_showcase", user_id=user.id, stdout=StringIO())
    items = RawItem.objects.filter(connection__user=user, event_id__startswith="showcase:")
    assert items.exists() and not items.exclude(connection__provider="gmail").exists()
    assert not items.filter(processing_status="received").exists()
    assert Task.objects.filter(user=user).exists() and not Task.objects.filter(user=other).exists()

    count = items.count()
    call_command("seed_showcase", user_id=user.id, stdout=StringIO())
    assert items.count() == count

    call_command("seed_showcase", user_id=user.id, remove=True, stdout=StringIO())
    assert not items.exists() and not Task.objects.filter(user=user).exists()
