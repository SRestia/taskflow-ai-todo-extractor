from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from apps.ai.models import AIRun
from apps.inbox.models import RawItem
from apps.inbox.services.status import import_detail
from apps.integrations.models import SourceConnection


class TranscriptSummaryTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username="transcript-summary")
        connection = SourceConnection.objects.create(user=user, provider="zoom", display_name="Zoom")
        self.item = RawItem.objects.create(
            connection=connection, event_id="summary", external_id="summary", event_type="meeting_transcript",
            occurred_at=timezone.now(), content_hash="summary", processing_status="processed",
            raw_payload={"source_kind": "cloud_transcript"},
        )
        self.summary = "Extractive transcript summary (not an LLM summary): selected source excerpts."
        self.run = AIRun.objects.create(raw_item=self.item, status="succeeded", provider="mock", model="mock", route="mock",
                                        structured_output={"reasoning_summary": self.summary})

    def test_exposes_only_deterministic_transcript_summary(self):
        self.assertEqual(import_detail(self.item)["transcript_summary"], self.summary)
        self.run.structured_output = {"reasoning_summary": "Private model reasoning"}
        self.run.save()
        self.assertIsNone(import_detail(self.item)["transcript_summary"])

    def test_new_failed_attempt_hides_older_summary(self):
        AIRun.objects.create(raw_item=self.item, status="failed", provider="mock", model="mock", route="mock")
        self.assertIsNone(import_detail(self.item)["transcript_summary"])

    def test_non_transcript_and_pending_imports_do_not_expose_summary(self):
        self.item.event_type = "meeting"
        self.assertIsNone(import_detail(self.item)["transcript_summary"])
        self.item.event_type = "meeting_transcript"
        self.item.processing_status = "queued"
        self.assertIsNone(import_detail(self.item)["transcript_summary"])

    def test_other_provider_does_not_expose_summary(self):
        self.item.connection.provider = "gmail"
        self.assertIsNone(import_detail(self.item)["transcript_summary"])
