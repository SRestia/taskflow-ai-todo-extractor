from pathlib import Path
from unittest.mock import MagicMock

import pytest

from apps.ai.providers.easyocr_vision import EasyOcrVisionExtractor, is_image_attachment, reset_easyocr_cache
from apps.ai.router import ModelRouter
from apps.ai.schemas import ContentBundle


@pytest.fixture(autouse=True)
def _reset_easyocr_cache():
    reset_easyocr_cache()
    yield
    reset_easyocr_cache()


def _bundle(**overrides) -> ContentBundle:
    payload = {
        "subject": "Photo follow-up",
        "text": "",
        "attachments": [
            {
                "filename": "whiteboard.png",
                "mime_type": "image/png",
                "local_path": "/tmp/missing-whiteboard.png",
            }
        ],
        "source_label": "Gmail",
    }
    payload.update(overrides)
    return ContentBundle(**payload)


def test_router_uses_text_extractor_for_placeholder_vision(settings):
    settings.AI_VISION_PROVIDER = "placeholder"
    settings.AI_TEXT_PROVIDER = "mock"
    result, route, provider, model = ModelRouter().extract(
        _bundle(text="Please prepare the launch checklist by 2026-09-03T10:00:00+00:00. This is urgent.")
    )

    assert route == "vision"
    assert provider == "mock"
    assert model == "mock-text-extractor-v1"
    assert result.is_actionable is True


def test_router_rejects_unknown_vision_provider(settings):
    settings.AI_VISION_PROVIDER = "gemini"
    with pytest.raises(ValueError, match="Unsupported AI_VISION_PROVIDER"):
        ModelRouter().extract(_bundle())


def test_easyocr_merges_recognized_text_into_text_extractor(settings, monkeypatch, tmp_path):
    settings.AI_VISION_PROVIDER = "easyocr"
    settings.AI_TEXT_PROVIDER = "mock"
    settings.AI_VISION_MODEL = "easyocr-en"
    image = tmp_path / "whiteboard.png"
    image.write_bytes(b"fake-png")
    fake_reader = MagicMock()
    fake_reader.readtext.return_value = [
        ([[0, 0], [10, 0], [10, 10], [0, 10]], "Please prepare the launch checklist by 2026-09-03T10:00:00+00:00", 0.93),
        ([[0, 20], [10, 20], [10, 30], [0, 30]], "This is urgent.", 0.88),
    ]
    monkeypatch.setattr("apps.ai.providers.easyocr_vision._load_reader", lambda: fake_reader)

    result, route, provider, model = ModelRouter().extract(
        _bundle(attachments=[{"filename": "whiteboard.png", "mime_type": "image/png", "local_path": str(image)}])
    )

    assert route == "vision"
    assert provider == "easyocr"
    assert model == "easyocr-en"
    assert result.is_actionable is True
    assert result.tasks[0].priority == "urgent"
    assert "EasyOCR recognized" in result.reasoning_summary
    fake_reader.readtext.assert_called_once_with(str(image))


def test_easyocr_skips_missing_image_files(settings, monkeypatch):
    settings.AI_TEXT_PROVIDER = "mock"
    fake_reader = MagicMock()
    monkeypatch.setattr("apps.ai.providers.easyocr_vision._load_reader", lambda: fake_reader)

    result = EasyOcrVisionExtractor().extract(_bundle(text="Please send the notes. This is urgent."))

    assert result.is_actionable is True
    fake_reader.readtext.assert_not_called()


def test_easyocr_missing_package_raises_install_hint(settings, monkeypatch, tmp_path):
    image = tmp_path / "note.png"
    image.write_bytes(b"fake-png")

    def _boom():
        raise RuntimeError("EasyOCR is not installed. From backend/ run: pip install -r requirements-easyocr.txt")

    monkeypatch.setattr("apps.ai.providers.easyocr_vision._load_reader", _boom)

    with pytest.raises(RuntimeError, match="requirements-easyocr.txt"):
        EasyOcrVisionExtractor().extract(
            _bundle(attachments=[{"filename": "note.png", "mime_type": "image/png", "local_path": str(image)}])
        )


def test_image_paths_dedupes_and_requires_existing_file(tmp_path):
    from apps.ai.providers.easyocr_vision import image_paths

    image = tmp_path / "shot.jpg"
    image.write_bytes(b"x")
    paths = image_paths(
        [
            {"mime_type": "image/jpeg", "local_path": str(image)},
            {"mime_type": "image/jpeg", "local_path": str(image)},
            {"mime_type": "image/png", "local_path": str(tmp_path / "missing.png")},
            {"mime_type": "text/plain", "local_path": str(image)},
        ]
    )

    assert paths == [Path(image)]


@pytest.mark.parametrize("item,expected", [
    ({"filename": "scan.TIFF"}, True),
    ({"filename": "scan.tif"}, True),
    ({"mime_type": "IMAGE/PNG", "filename": "x"}, True),
    ({"filename": "report.pdf", "mime_type": "application/pdf"}, False),
])
def test_router_and_ocr_share_image_detection(item, expected):
    assert is_image_attachment(item) is expected


def test_router_routes_tiff_attachment_to_vision(settings):
    settings.AI_VISION_PROVIDER = "placeholder"
    settings.AI_TEXT_PROVIDER = "mock"
    _, route, _, _ = ModelRouter().extract(_bundle(text="Please prepare the checklist.", attachments=[{"filename": "scan.tiff"}]))
    assert route == "vision"
