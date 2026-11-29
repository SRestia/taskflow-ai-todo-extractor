import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@pytest.mark.django_db(transaction=True)
def test_legacy_identity_and_inverse_pairs_migrate_without_losing_sources():
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    old_targets = [("work", "0010_duplicatecandidate"), ("integrations", "0001_initial")]
    try:
        executor.migrate(old_targets)
        old = executor.loader.project_state(old_targets).apps
        User = old.get_model("auth", "User")
        Connection = old.get_model("integrations", "SourceConnection")
        Task = old.get_model("work", "Task")
        Candidate = old.get_model("work", "DuplicateCandidate")
        user = User.objects.create(username="migration-owner")
        demo = Connection.objects.create(user=user, provider="gmail", mode="polling", display_name="Legacy demo", config={"demo": True})
        unverified = Connection.objects.create(user=user, provider="outlook", mode="polling", display_name="Unverified")
        a, b = [Task.objects.create(user=user, title="Same meeting", priority=priority) for priority in ("urgent", "high")]
        keep = Candidate.objects.create(user=user, task=a, candidate_task=b, score="0.9", reasons=["same_title"])
        removed = Candidate.objects.create(user=user, task=b, candidate_task=a, score="0.8", reasons=["similar_title"])
        executor = MigrationExecutor(connection)
        executor.migrate(latest)
        new = executor.loader.project_state(latest).apps
        NewConnection = new.get_model("integrations", "SourceConnection")
        NewCandidate = new.get_model("work", "DuplicateCandidate")
        Audit = new.get_model("audit", "AuditEvent")
        assert NewConnection.objects.get(pk=demo.id).provider_account_id == "default"
        assert NewConnection.objects.get(pk=demo.id).identity_kind == "mock"
        assert NewConnection.objects.get(pk=unverified.id).provider_account_id == ""
        assert NewConnection.objects.get(pk=unverified.id).identity_kind == "placeholder"
        assert NewCandidate.objects.count() == 1
        assert NewCandidate.objects.get(pk=keep.id).status == "pending"
        assert Audit.objects.get(action="duplicate_pair_migrated").metadata["removed_id"] == removed.id
        assert new.get_model("work", "Task").objects.filter(user_id=user.id).count() == 2
        assert list(new.get_model("work", "Task").objects.filter(user_id=user.id).order_by("id").values_list("priority", "ai_importance")) == [("urgent", ""), ("high", "")]
    finally:
        MigrationExecutor(connection).migrate(latest)
