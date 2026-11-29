from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone

from apps.inbox.schemas import EventEnvelope


DEMO_EVENTS = {
    "gmail": [
        {
            "key": "partner-notes",
            "day_offset": 1,
            "hour": 10,
            "minute": 30,
            "subject": "Send partner notes",
            "text": "Please send the partner notes before tomorrow's review. This should be tracked.",
        },
        {
            "key": "contract-redlines",
            "day_offset": 3,
            "hour": 9,
            "minute": 45,
            "subject": "Review contract redlines",
            "text": "Please review the contract redlines before the client call. This is important.",
        },
        {
            "key": "board-pack",
            "day_offset": 5,
            "hour": 15,
            "minute": 20,
            "subject": "Send board pack",
            "text": "Please send the board pack once the final figures are attached.",
        },
    ],
    "outlook": [
        {
            "key": "finance-summary",
            "day_offset": 2,
            "hour": 14,
            "minute": 0,
            "subject": "Prepare finance summary",
            "text": "Please prepare the finance summary for the stakeholder update. This is important.",
        },
        {
            "key": "vendor-renewal",
            "day_offset": 4,
            "hour": 10,
            "minute": 0,
            "subject": "Confirm vendor renewal",
            "text": "Please confirm the vendor renewal owner and send the next-step note.",
        },
    ],
    "teams": [
        {
            "key": "launch-checklist",
            "day_offset": 3,
            "hour": 11,
            "minute": 15,
            "subject": "Confirm launch checklist",
            "text": "Please confirm the launch checklist with the delivery team. This is urgent.",
        },
        {
            "key": "qa-signoff",
            "day_offset": 5,
            "hour": 14,
            "minute": 30,
            "subject": "Share QA sign-off notes",
            "text": "Please share the QA sign-off notes with engineering. This is important.",
        },
    ],
    "slack": [
        {
            "key": "support-handoff",
            "day_offset": 4,
            "hour": 16,
            "minute": 45,
            "subject": "Review support handoff",
            "text": "Please review the support handoff notes and send any missing owner names.",
        },
        {
            "key": "onboarding-checklist",
            "day_offset": 2,
            "hour": 9,
            "minute": 15,
            "subject": "Update onboarding checklist",
            "text": "Please update the onboarding checklist with the new trial steps.",
        },
        {
            "key": "pricing-blocker",
            "day_offset": 6,
            "hour": 13,
            "minute": 30,
            "subject": "Resolve pricing blocker",
            "text": "Please resolve the pricing blocker before the launch readiness check. This is urgent.",
        },
    ],
}

COMPLETED_DEMO_TASK_TITLES = {"Review support handoff", "Confirm vendor renewal"}


def build_mock_events(provider: str, connection_id: int) -> list[EventEnvelope]:
    return [build_mock_event(provider, connection_id, index) for index in range(len(DEMO_EVENTS.get(provider, DEMO_EVENTS["gmail"])))]


def build_mock_event(provider: str, connection_id: int, index: int = 0) -> EventEnvelope:
    now = timezone.now()
    demo_zone = ZoneInfo("Australia/Sydney")
    local_now = timezone.localtime(now, demo_zone)
    demos = DEMO_EVENTS.get(provider, DEMO_EVENTS["gmail"])
    demo = demos[index % len(demos)]
    due_at = (local_now + timedelta(days=demo["day_offset"])).replace(
        hour=demo["hour"],
        minute=demo["minute"],
        second=0,
        microsecond=0,
    )
    event_id = f"mock-{provider}-{demo['key']}-phase1-v4"
    return EventEnvelope(
        event_id=event_id,
        provider=provider,
        connection_id=connection_id,
        event_type="message",
        external_id=event_id,
        conversation_id=f"thread-{provider}-demo",
        occurred_at=now,
        author={"name": "Demo Lead", "email": "lead@example.local"},
        recipients=[{"name": "Demo User", "email": "demo@example.local"}],
        subject=demo["subject"],
        text=(
            f"{demo['text']} Due at {due_at.isoformat()}."
        ),
        attachments=_demo_attachments(provider, due_at.isoformat()),
        permalink=f"https://example.local/{provider}/{event_id}",
        raw_payload={"source": "mock-provider", "provider": provider},
    )


def _demo_attachments(provider: str, due_at: str) -> list[dict]:
    if provider != "gmail" or settings.AI_VISION_PROVIDER not in {"easyocr", "paddleocr", "hybrid_ocr"}:
        return []
    path = _write_demo_whiteboard(due_at)
    return [
        {
            "external_id": "demo-whiteboard",
            "filename": path.name,
            "mime_type": "image/png",
            "size_bytes": path.stat().st_size,
            "local_path": str(path),
            "metadata": {"demo": True, "local_path": str(path), "ocr_language": "en"},
        }
    ]


def _write_demo_whiteboard(due_at: str) -> Path:
    from PIL import Image, ImageDraw, ImageFont

    media = Path(settings.MEDIA_ROOT) / "demo"
    media.mkdir(parents=True, exist_ok=True)
    path = media / "whiteboard-checklist.png"
    image = Image.new("RGB", (1100, 420), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 36)
    except OSError:
        font = ImageFont.load_default()
    lines = [
        "TODO",
        "Please prepare the launch checklist",
        f"by {due_at}",
        "This is urgent.",
    ]
    top = 50
    for line in lines:
        draw.text((40, top), line, fill="black", font=font)
        top += 80
    image.save(path)
    return path
