import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from apps.ai.providers.easyocr_vision import OcrLine
from apps.ai.providers.hybrid_ocr_vision import recognize_attachment, recognize_images
from apps.ai.providers.paddleocr_vision import (
    PaddleOcrVisionExtractor,
    _load_engine,
    _lines_from_result,
    reset_paddleocr_cache,
)
from apps.ai.router import ModelRouter
from apps.ai.schemas import ContentBundle


@pytest.fixture(autouse=True)
def _reset_paddle_cache():
    reset_paddleocr_cache()
    yield
    reset_paddleocr_cache()


def _bundle(path, **metadata) -> ContentBundle:
    return ContentBundle(
        subject="Photo follow-up",
        text="",
        attachments=[
            {
                "filename": path.name,
                "mime_type": "image/png",
                "local_path": str(path),
                "metadata": metadata,
            }
        ],
        source_label="Gmail",
    )


def test_paddleocr_reads_v3_result_shape(settings, monkeypatch, tmp_path):
    settings.AI_TEXT_PROVIDER = "mock"
    settings.AI_PADDLEOCR_MODEL = "PP-OCRv5"
    settings.AI_PADDLEOCR_ENGINE = "onnxruntime"
    settings.AI_PADDLEOCR_THRESHOLD = 0.3
    image = tmp_path / "notice.png"
    image.write_bytes(b"fake-png")
    engine = MagicMock()
    engine.predict.return_value = [
        {"res": {"rec_texts": ["Please send the report.", "忽略低分行"], "rec_scores": [0.95, 0.1]}}
    ]
    monkeypatch.setattr("apps.ai.providers.paddleocr_vision._load_engine", lambda: engine)

    result = PaddleOcrVisionExtractor().extract(_bundle(image))

    assert result.is_actionable is True
    assert "PaddleOCR recognized" in result.reasoning_summary
    engine.predict.assert_called_once_with(str(image), text_rec_score_thresh=0.3)


def test_paddleocr_result_parser_accepts_direct_payload():
    lines = _lines_from_result({"rec_texts": ["中文", "English"], "rec_scores": [0.91, 0.8]}, 0.85)

    assert lines == [OcrLine(text="中文", score=0.91)]


def test_router_supports_paddleocr(settings, monkeypatch, tmp_path):
    settings.AI_VISION_PROVIDER = "paddleocr"
    settings.AI_TEXT_PROVIDER = "mock"
    settings.AI_PADDLEOCR_MODEL = "PP-OCRv5"
    settings.AI_PADDLEOCR_ENGINE = "onnxruntime"
    image = tmp_path / "notice.png"
    image.write_bytes(b"fake-png")
    monkeypatch.setattr(
        "apps.ai.providers.paddleocr_vision.recognize_image",
        lambda path: [OcrLine("Please send the report.", 0.9)],
    )

    result, route, provider, model = ModelRouter().extract(_bundle(image))

    assert result.is_actionable is True
    assert (route, provider, model) == ("vision", "paddleocr", "PP-OCRv5@onnxruntime")


def test_paddleocr_loader_uses_configured_onnx_engine(settings, monkeypatch):
    settings.AI_PADDLEOCR_LANG = "ch"
    settings.AI_PADDLEOCR_MODEL = "PP-OCRv5"
    settings.AI_PADDLEOCR_DEVICE = "cpu"
    settings.AI_PADDLEOCR_ENGINE = "onnxruntime"
    captured = {}

    class FakePaddleOCR:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setitem(sys.modules, "paddleocr", SimpleNamespace(PaddleOCR=FakePaddleOCR))

    loaded = _load_engine()

    assert isinstance(loaded, FakePaddleOCR)
    assert captured["engine"] == "onnxruntime"
    assert captured["device"] == "cpu"
    assert captured["ocr_version"] == "PP-OCRv5"


def test_hybrid_routes_explicit_english_and_chinese_hints(settings, monkeypatch, tmp_path):
    english = tmp_path / "english.png"
    chinese = tmp_path / "chinese.png"
    english.write_bytes(b"en")
    chinese.write_bytes(b"zh")
    easy = MagicMock(return_value=[OcrLine("English task", 0.9)])
    paddle = MagicMock(return_value=[OcrLine("中文任务", 0.95)])
    monkeypatch.setattr("apps.ai.providers.hybrid_ocr_vision.easyocr_vision.recognize_image", easy)
    monkeypatch.setattr("apps.ai.providers.hybrid_ocr_vision.paddleocr_vision.recognize_image", paddle)

    text, engines = recognize_images(
        [
            {
                "filename": english.name,
                "mime_type": "image/png",
                "local_path": str(english),
                "metadata": {"ocr_language": "en"},
            },
            {
                "filename": chinese.name,
                "mime_type": "image/png",
                "local_path": str(chinese),
                "metadata": {"ocr_language": "zh-CN"},
            },
        ]
    )

    assert text == "English task\n中文任务"
    assert engines == ["easyocr(en)", "paddleocr(zh)"]
    easy.assert_called_once_with(english)
    paddle.assert_called_once_with(chinese)


def test_hybrid_auto_prefers_paddle_when_it_detects_cjk(settings, monkeypatch, tmp_path):
    settings.AI_HYBRID_OCR_ENGLISH_THRESHOLD = 0.65
    image = tmp_path / "mixed.png"
    image.write_bytes(b"mixed")
    monkeypatch.setattr(
        "apps.ai.providers.hybrid_ocr_vision.easyocr_vision.recognize_image",
        lambda path: [OcrLine("Meeting 3pm", 0.98)],
    )
    monkeypatch.setattr(
        "apps.ai.providers.hybrid_ocr_vision.paddleocr_vision.recognize_image",
        lambda path: [OcrLine("会议 Meeting 3pm", 0.88)],
    )

    lines, engine = recognize_attachment({}, image)

    assert lines == [OcrLine("会议 Meeting 3pm", 0.88)]
    assert engine == "paddleocr(auto-cjk)"


def test_hybrid_auto_prefers_confident_easyocr_for_english(settings, monkeypatch, tmp_path):
    settings.AI_HYBRID_OCR_ENGLISH_THRESHOLD = 0.65
    image = tmp_path / "english.png"
    image.write_bytes(b"english")
    monkeypatch.setattr(
        "apps.ai.providers.hybrid_ocr_vision.easyocr_vision.recognize_image",
        lambda path: [OcrLine("English task", 0.9)],
    )
    monkeypatch.setattr(
        "apps.ai.providers.hybrid_ocr_vision.paddleocr_vision.recognize_image",
        lambda path: [OcrLine("English task", 0.8)],
    )

    lines, engine = recognize_attachment({}, image)

    assert lines == [OcrLine("English task", 0.9)]
    assert engine == "easyocr(auto-en)"
