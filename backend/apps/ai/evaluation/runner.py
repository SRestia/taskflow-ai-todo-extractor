import json
from dataclasses import asdict
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from django.conf import settings

from apps.ai.providers.gliner_text import GlinerTextExtractor
from apps.ai.providers.mock_text import MockTextExtractor
from apps.ai.schemas import ContentBundle
from apps.ai.time_extraction import parse_time_signal

CASE_PATH = Path(__file__).with_name("time_cases.json")
TIME_FIELDS = ("due_at", "due_date", "starts_at", "ends_at")


def load_cases():
    return json.loads(CASE_PATH.read_text(encoding="utf-8"))


def normalized(value):
    data = asdict(value)
    return {
        **{field: (data[field].astimezone(timezone.utc).isoformat() if isinstance(data[field], datetime)
                    else data[field].isoformat() if data[field] else None) for field in TIME_FIELDS},
        "review_reasons": sorted(data["review_reasons"]),
        "time_interpretation": data.get("time_interpretation", data.get("interpretation")),
    }


def matches(actual, expected):
    return all(actual[field] == expected.get(field) for field in TIME_FIELDS) and set(actual["review_reasons"]) == set(expected.get("review_reasons", []))


def runtime_metadata(provider):
    packages = {}
    for name in ("gliner", "torch", "transformers", "huggingface-hub", "tzdata", "icalendar"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    return {
        "packages": packages,
        "device": str(settings.AI_GLINER_DEVICE) if provider == "gliner" else None,
        "threshold": float(settings.AI_GLINER_THRESHOLD) if provider == "gliner" else None,
        "cloud_llm": False,
    }


def evaluate(provider):
    fixture = load_cases()
    records = []
    extractor = GlinerTextExtractor() if provider == "gliner" else MockTextExtractor()
    for case in fixture["cases"]:
        try:
            bundle_args = dict(subject="", text=case["text"], attachments=[], source_label="Synthetic evaluation", planning_timezone="Australia/Sydney")
            bundle_args["reference_at"] = datetime.fromisoformat(fixture["reference_at"])
            if provider == "rules" and case["category"] != "multiple":
                values = [parse_time_signal(case["text"], "Australia/Sydney", reference_at=bundle_args["reference_at"])]
            else:
                values = extractor.extract(ContentBundle(**bundle_args)).tasks
            actual = [normalized(value) for value in values]
            passed = len(actual) == len(case["expected"]) and all(matches(item, expected) for item, expected in zip(actual, case["expected"]))
            records.append({"id": case["id"], "category": case["category"], "passed": passed, "expected": case["expected"], "actual": actual})
        except Exception as exc:
            records.append({"id": case["id"], "category": case["category"], "passed": False, "error": type(exc).__name__})
    return {"fixture_version": fixture["version"], "reference_at": fixture["reference_at"], "provider": provider,
            "runtime": runtime_metadata(provider),
            "model": extractor.model if provider == "gliner" else "deterministic-time-rules",
            "total": len(records), "passed": sum(item["passed"] for item in records), "results": records}
