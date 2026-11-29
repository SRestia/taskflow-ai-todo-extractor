from unittest.mock import MagicMock

import pytest

from apps.ai.providers.gliner_text import WINDOW_CHARS, GlinerTextExtractor, reset_gliner_cache, text_windows
from apps.ai.router import ModelRouter
from apps.ai.schemas import ContentBundle


@pytest.fixture(autouse=True)
def _reset_gliner_cache():
    reset_gliner_cache()
    yield
    reset_gliner_cache()


def _bundle(**overrides) -> ContentBundle:
    payload = {
        "subject": "",
        "text": "Please prepare the launch checklist by 2026-09-03T10:00:00+00:00. This is urgent.",
        "attachments": [],
        "source_label": "Gmail",
    }
    payload.update(overrides)
    return ContentBundle(**payload)


def test_router_uses_mock_extractor_by_default(settings):
    settings.AI_TEXT_PROVIDER = "mock"
    result, route, provider, model = ModelRouter().extract(_bundle())

    assert route == "mock"
    assert provider == "mock"
    assert model == "mock-text-extractor-v1"
    assert result.is_actionable is True
    assert result.tasks[0].priority == "urgent"


def test_router_rejects_unknown_text_provider(settings):
    settings.AI_TEXT_PROVIDER = "unknown-llm"
    with pytest.raises(ValueError, match="Unsupported AI_TEXT_PROVIDER"):
        ModelRouter().extract(_bundle())


def test_gliner_extractor_maps_entities_to_task_candidates(settings, monkeypatch):
    settings.AI_TEXT_PROVIDER = "gliner"
    settings.AI_GLINER_MODEL = "urchade/gliner_small-v2.1"
    text = "Please prepare the launch checklist by 2026-09-03T10:00:00+00:00. This is urgent."
    fake_model = MagicMock()
    fake_model.predict_entities.return_value = [
        {"text": "prepare the launch checklist", "label": "task", "start": 7, "end": 35, "score": 0.91},
        {"text": "2026-09-03T10:00:00+00:00", "label": "due date", "start": 39, "end": 64, "score": 0.88},
        {"text": "urgent", "label": "priority", "start": 71, "end": 77, "score": 0.8},
    ]
    monkeypatch.setattr("apps.ai.providers.gliner_text._load_model", lambda _model_id: fake_model)

    result, route, provider, model = ModelRouter().extract(_bundle(text=text))

    assert route == "text"
    assert provider == "gliner"
    assert model == "urchade/gliner_small-v2.1"
    assert result.is_actionable is True
    assert len(result.tasks) == 1
    task = result.tasks[0]
    assert "launch checklist" in task.title or "launch checklist" in task.description
    assert task.due_at.isoformat().startswith("2026-09-03T10:00:00")
    assert task.priority == "urgent"
    fake_model.predict_entities.assert_called_once()


def test_gliner_extractor_creates_one_candidate_per_task_span(settings, monkeypatch):
    settings.AI_GLINER_MODEL = "urchade/gliner_small-v2.1"
    text = "Prepare the budget summary. Send the launch notes."
    fake_model = MagicMock()
    fake_model.predict_entities.return_value = [
        {"text": "Prepare the budget summary", "label": "task", "start": 0, "end": 26, "score": 0.9},
        {"text": "Send the launch notes", "label": "task", "start": 28, "end": 49, "score": 0.86},
        {"text": "Alex", "label": "assignee", "start": 0, "end": 0, "score": 0.7},
    ]
    monkeypatch.setattr("apps.ai.providers.gliner_text._load_model", lambda _model_id: fake_model)

    result = GlinerTextExtractor().extract(_bundle(text=text))

    assert result.is_actionable is True
    assert len(result.tasks) == 2
    assert result.tasks[0].title.startswith("Prepare")
    assert result.tasks[0].description.startswith("Prepare")
    assert result.tasks[1].description.startswith("Send")
    assert result.tasks[1].assignee == "Alex"


def test_gliner_extractor_maps_low_priority_to_normal(settings, monkeypatch):
    settings.AI_GLINER_MODEL = "urchade/gliner_small-v2.1"
    fake_model = MagicMock()
    fake_model.predict_entities.return_value = [
        {"text": "Update the archive", "label": "task", "start": 0, "end": 18, "score": 0.9},
        {"text": "low priority", "label": "priority", "start": 20, "end": 32, "score": 0.8},
    ]
    monkeypatch.setattr("apps.ai.providers.gliner_text._load_model", lambda _model_id: fake_model)

    result = GlinerTextExtractor().extract(_bundle(text="Update the archive, low priority."))

    assert result.tasks[0].priority == "normal"


def test_gliner_does_not_resolve_ambiguous_us_time_as_planning_time(settings, monkeypatch):
    text = "Please meet at US time 2026-09-21T14:00"
    fake_model = MagicMock()
    fake_model.predict_entities.return_value = [
        {"text": "Please meet", "label": "task", "start": 0, "end": 11, "score": 0.9},
        {"text": "2026-09-21T14:00", "label": "due date", "start": 24, "end": 40, "score": 0.8},
    ]
    monkeypatch.setattr("apps.ai.providers.gliner_text._load_model", lambda _model_id: fake_model)

    result = GlinerTextExtractor().extract(_bundle(text=text))

    assert result.tasks[0].due_at is None
    assert result.tasks[0].due_date.isoformat() == "2026-09-21"
    assert "ambiguous_timezone" in result.tasks[0].review_reasons


def test_gliner_extractor_ignores_text_without_entities(settings, monkeypatch):
    fake_model = MagicMock()
    fake_model.predict_entities.return_value = []
    monkeypatch.setattr("apps.ai.providers.gliner_text._load_model", lambda _model_id: fake_model)

    result = GlinerTextExtractor().extract(_bundle(text="Weekly status notes, no action required."))

    assert result.is_actionable is False
    assert result.tasks == []


def test_gliner_missing_package_raises_install_hint(settings, monkeypatch):
    def _boom(_model_id):
        raise RuntimeError("GLiNER is not installed. From backend/ run: pip install -r requirements-gliner.txt")

    monkeypatch.setattr("apps.ai.providers.gliner_text._load_model", _boom)

    with pytest.raises(RuntimeError, match="requirements-gliner.txt"):
        GlinerTextExtractor().extract(_bundle())


def test_text_windows_keep_short_text_whole_and_split_long_text_on_lines():
    assert text_windows("Please send the report.") == [(0, "Please send the report.")]
    paragraph = ("Context sentence number one. " * 30).strip()
    text = "\n\n".join([paragraph] * 4)
    windows = text_windows(text)
    assert len(windows) > 1
    assert "".join(window for _, window in windows) == text
    for offset, window in windows:
        assert len(window) <= WINDOW_CHARS
        assert text[offset:offset + len(window)] == window
    assert all(window.endswith("\n\n") for _, window in windows[:-1])


def test_long_email_is_predicted_per_window_with_global_offsets(settings, monkeypatch):
    filler = ("Background notes. " * 70).strip()
    text = filler + "\n\nPlease prepare the launch checklist by 2026-10-20."
    task_text = "prepare the launch checklist"

    def predict(window, labels, threshold=None):
        at = window.find(task_text)
        return [{"text": task_text, "label": "task", "start": at, "end": at + len(task_text), "score": 0.9}] if at >= 0 else []

    fake_model = MagicMock()
    fake_model.predict_entities.side_effect = predict
    monkeypatch.setattr("apps.ai.providers.gliner_text._load_model", lambda _model_id: fake_model)

    result = GlinerTextExtractor().extract(_bundle(text=text))

    assert fake_model.predict_entities.call_count == len(text_windows(text)) > 1
    assert len(result.tasks) == 1
    assert result.tasks[0].due_date.isoformat() == "2026-10-20"
