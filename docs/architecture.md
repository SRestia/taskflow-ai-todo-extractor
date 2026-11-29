# Architecture

TaskFlow Phase 1 is a Django modular monolith. The backend owns the normalized data model, ingestion pipeline, mock AI boundary, and API. The frontend consumes only versioned HTTP APIs.

## Module Boundaries

- `accounts`: registration, session login/logout, time preferences, and explicit demo seeding.
- `integrations`: source connection state, sync cursors, sync runs, and provider interfaces.
- `integrations/providers`: provider adapters live here because Gmail, Microsoft, Slack, and Zoom are source variants inside the same integration domain. They are not independent Django apps because they share connection lifecycle, sync state, auditing, and normalized EventEnvelope output.
- `inbox`: normalized `RawItem` and attachment metadata. All external source content must land here before task extraction.
- `ai`: routing contracts, extraction result schema, task candidate schema, AI run records, the rule-based email filter, and text/vision providers (mock, local GLiNER, EasyOCR, DeepSeek) under `ai/providers`.
- `work`: tasks, evidence, calendar events, and time blocks.
- `audit`: append-only audit events for key processing actions.

## Dependency Direction

Providers normalize source payloads into `EventEnvelope`. `inbox` persists raw items. `ai` extracts a list of structured task candidates from `ContentBundle`. `work` creates tasks and evidence from extraction results. A single raw item may produce multiple tasks. Views orchestrate services, but SDK calls and model calls must stay in provider/AI adapter layers.

## API and LLM Integration Points

- Google OAuth and Gmail/Calendar sync should extend `integrations/providers/google`.
- Microsoft Graph for Outlook, Teams, and Calendar should share `integrations/providers/microsoft`.
- Slack Socket Mode should extend `integrations/providers/slack`.
- Zoom transcript and recording metadata should extend `integrations/providers/zoom`.
- Text and vision model code lives under `apps/ai/providers`, returning the same `ExtractionResult` used by the mock extractor. DeepSeek (`deepseek_text.py`) is the only cloud LLM provider.

Read-only Gmail, Outlook, Slack and Zoom OAuth/polling and DeepSeek extraction are implemented. With a local provider, `ModelRouter` applies the rule-based email filter first; with DeepSeek, the model judges relevance itself. Other real source APIs, other LLM providers, public webhooks and audio/video processing remain out of scope.
