# Roadmap

Phase 1 is limited to the local mock vertical slice. The repository also contains separate local provider spikes for OAuth/API validation; those spikes do not feed the Django pipeline or persist provider tokens. Later phases should add:

1. Gmail and Google Calendar OAuth with incremental sync.
2. Microsoft Graph for Outlook, Teams, and Microsoft Calendar in the main application (the standalone Outlook spike is available for validation).
3. Slack Socket Mode and main-application Slack sync (the standalone Slack OAuth spike is available for validation).
4. Zoom cloud recording and transcript ingestion.
5. DeepSeek text adapter behind the AI provider interface (implemented: `apps/ai/providers/deepseek_text.py`).
6. Gemini vision adapter behind the AI provider interface.
7. Review queue, reminders, stronger privacy controls, deployment, and production operations.

Gmail, main-app Outlook mail, Slack channel polling, Zoom transcripts and the DeepSeek adapter are now implemented (read-only sources); Google/Microsoft Calendar, Teams, Slack Socket Mode, Gemini vision and item 7 remain future work.
