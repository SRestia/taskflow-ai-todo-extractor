from datetime import datetime, timezone
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, override_settings

from apps.ai.providers.mock_text import MockTextExtractor
from apps.ai.router import ModelRouter
from apps.ai.schemas import ContentBundle
from apps.ai.transcripts import MAX_CHUNK_CHARS, TranscriptLimitError, cue_chunks, extract_transcript, normalized_cues


def bundle(text, **metadata):
    return ContentBundle(subject="Meeting review 2026-10-06", text=text, attachments=[], source_label="Zoom",
                         structured_payload={"source_kind": "cloud_transcript", **metadata},
                         reference_at=datetime(2026, 10, 6, tzinfo=timezone.utc))


def vtt(cues):
    return "WEBVTT\n\n" + "\n\n".join(f"{index}\n00:{index // 60:02d}:{index % 60:02d}.000 --> 00:{index // 60:02d}:{index % 60:02d}.900\n{text}" for index, text in enumerate(cues))


@override_settings(AI_TEXT_PROVIDER="mock")
class TranscriptExtractionTests(SimpleTestCase):
    def test_late_tasks_are_found_without_meeting_deadline(self):
        text = vtt(["Alice: Please send the draft."] + ["We discussed the background and context. " * 10] * 30 + ["Bob: Please review the final report."])
        result, route, provider, _ = ModelRouter().extract(bundle("Subject: Meeting review\nRecorded at: 2026-10-06T09:00:00Z\n\n" + text,
                                                               start="2026-10-06T09:00:00Z", end="2026-10-06T10:00:00Z"))
        self.assertEqual((route, provider), ("mock", "mock"))
        self.assertEqual(len(result.tasks), 2)
        self.assertIn("final report", result.tasks[-1].title)
        for task in result.tasks:
            self.assertIsNone(task.due_at)
            self.assertIsNone(task.due_date)
            self.assertIsNone(task.starts_at)
            self.assertIsNone(task.ends_at)
        self.assertIn("Bob:", result.tasks[-1].evidence_excerpt)
        self.assertIn("00:00:31.000", result.tasks[-1].evidence_excerpt)

    def test_vtt_voice_and_timing_are_preserved_only_as_evidence(self):
        text = "WEBVTT\n\n1\n00:01:23.000 --> 00:01:25.000\n<v Alice>Please submit the report.</v>\n"
        extractor = Mock(wraps=MockTextExtractor())
        result = extract_transcript(bundle(text), extractor)
        passed = extractor.extract.call_args.args[0]
        self.assertEqual(passed.text, "Alice: Please submit the report.")
        self.assertEqual(passed.subject, "")
        self.assertEqual(passed.structured_payload, {})
        self.assertEqual(result.tasks[0].evidence_excerpt, "00:01:23.000 --> 00:01:25.000\n<v Alice>Please submit the report.</v>")

    def test_overlapping_boundary_cue_is_deduplicated(self):
        text = vtt(["Context " * 100, "Alice: Please send the slides.", "Background " * 90])
        cues = normalized_cues(text)
        chunks = cue_chunks(cues)
        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0][-1], chunks[1][0])
        result = extract_transcript(bundle(text), MockTextExtractor())
        self.assertEqual(len(result.tasks), 1)

    def test_spoken_deadline_survives(self):
        result = extract_transcript(bundle(vtt(["Alice: Please send the slides by 2026-10-20."])), MockTextExtractor())
        self.assertEqual(result.tasks[0].due_date.isoformat(), "2026-10-20")

    def test_extractive_summary_labels_selected_quotes(self):
        result = extract_transcript(bundle(vtt(["Alice: Please send the slides.", "Bob: Please review the report."])), MockTextExtractor())
        self.assertIn("Extractive transcript summary (not an LLM summary)", result.reasoning_summary)
        self.assertIn("Alice: Please send the slides.", result.reasoning_summary)
        self.assertIn("2 distinct task candidates", result.reasoning_summary)

    def test_size_limit_fails_before_inference(self):
        extractor = Mock()
        with self.assertRaisesMessage(TranscriptLimitError, "2 MiB"):
            extract_transcript(bundle("x" * (2 * 1024 * 1024 + 1)), extractor)
        extractor.extract.assert_not_called()

    def test_oversized_cue_fails_before_inference(self):
        extractor = Mock()
        with self.assertRaisesMessage(TranscriptLimitError, "1200-character"):
            extract_transcript(bundle(vtt(["Please send report.", "x" * (MAX_CHUNK_CHARS + 1)])), extractor)
        extractor.extract.assert_not_called()

    @patch("apps.ai.transcripts.MAX_CHUNKS", 1)
    def test_chunk_limit_is_explicit(self):
        extractor = Mock()
        with self.assertRaisesMessage(TranscriptLimitError, "chunk"):
            extract_transcript(bundle(vtt(["Context " * 100, "Background " * 90])), extractor)
        extractor.extract.assert_not_called()

    def test_txt_timestamp_is_not_a_deadline(self):
        result = extract_transcript(bundle("[00:12:34] Alice: Please review the report."), MockTextExtractor())
        self.assertIsNone(result.tasks[0].due_at)
        self.assertIn("[00:12:34]", result.tasks[0].evidence_excerpt)

    def test_every_model_chunk_is_bounded(self):
        cues = normalized_cues(vtt(["Context " * 70] * 20))
        chunks = cue_chunks(cues)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len("\n".join(cue.text for cue in chunk)), MAX_CHUNK_CHARS)


@override_settings(AI_TEXT_PROVIDER="mock")
class SplitUtteranceTests(SimpleTestCase):
    def test_same_speaker_sentence_split_across_cues_keeps_deadline(self):
        text = vtt(["Alice: Bob, please send the budget report", "Alice: by October 20, 2026."])
        cues = normalized_cues(text)
        self.assertEqual([cue.text for cue in cues], ["Alice: Bob, please send the budget report by October 20, 2026."])
        self.assertTrue(cues[0].evidence.startswith("00:00:00.000 --> 00:00:00.900"))
        self.assertIn("00:00:01.000 --> 00:00:01.900", cues[0].evidence)
        result = extract_transcript(bundle(text), MockTextExtractor())
        self.assertEqual(result.tasks[0].due_date.isoformat(), "2026-10-20")
        self.assertIn("Alice: by October 20, 2026.", result.tasks[0].evidence_excerpt)

    def test_finished_sentences_and_other_speakers_are_not_merged(self):
        cues = normalized_cues(vtt(["Alice: Please send the slides.", "Alice: Thanks", "Bob: by Friday."]))
        self.assertEqual(len(cues), 3)

    def test_merge_never_exceeds_utterance_limit(self):
        first = "Alice: " + "word " * 200
        cues = normalized_cues(vtt([first.strip(), "Alice: " + "more " * 150]))
        self.assertEqual(len(cues), 2)
        for cue in cues:
            self.assertLessEqual(len(cue.text), MAX_CHUNK_CHARS)
