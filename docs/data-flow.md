# Data Flow

```mermaid
flowchart TD
    A["Mock / Gmail / Outlook / Slack / Zoom"] --> B["EventEnvelope"]
    B --> C["Store RawItem"]
    C --> D["Queue Processing"]
    D --> E["Content Router"]
    E --> F["ExtractionResult"]
    F --> G["TaskCandidate list"]
    G --> H["Tasks + Evidence"]
    H --> I["Tasks / Calendar APIs"]
```

## EventEnvelope

`EventEnvelope` is the stable boundary for all sources. It includes `event_id`, `provider`, `connection_id`, `event_type`, `external_id`, `conversation_id`, `occurred_at`, `author`, `recipients`, `subject`, `text`, `attachments`, `permalink`, and `raw_payload`.

Provider-specific payloads must not enter task extraction directly.

## Processing Status

`RawItem.processing_status` moves through:

- `received`
- `queued`
- `processing`
- `processed`
- `retrying`
- `failed`
- `ignored`

The current Celery task retries transient exceptions up to three times with backoff.

## Idempotency

Duplicate prevention uses both application logic and database constraints:

- `RawItem(connection, event_id)` is unique.
- `RawItem(connection, content_hash)` is indexed for investigation and future fuzzy dedupe, but it is not unique.
- `TaskEvidence(task, raw_item)` is unique.
- One `RawItem` may create many `Task` records when a source message or meeting contains multiple action items.
- Seed data uses `get_or_create`.

On duplicate event submission, the existing `RawItem` is returned and no new task is created.
Two distinct events with identical content and different `event_id` values are preserved.

## Event to Task

1. API or mock provider submits an `EventEnvelope`.
2. The envelope is validated.
3. `ingest_event` computes a stable content hash.
4. `RawItem` and `Attachment` metadata are persisted.
5. Celery queues `process_raw_item_task`.
6. `ModelRouter` builds a `ContentBundle`.
7. For local providers (mock, GLiNER) the rule-based email filter runs first and filtered items are marked ignored; DeepSeek receives the message and decides relevance itself. The configured extractor returns `ExtractionResult` with a list of `TaskCandidate` items.
8. `AIRun` records route, provider, model, structured output, latency, and errors without duplicating unnecessary raw content.
9. Each actionable candidate creates one `Task` and one `TaskEvidence` row tied back to the same `RawItem`.
10. If a candidate due time is present, a simple `TimeBlock` is created for display.
