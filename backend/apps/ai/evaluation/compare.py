"""Compare complete extraction pipelines (router + filters + model) on synthetic cases.

Run inside the backend image:  python manage.py shell -c "from apps.ai.evaluation.compare import main; main()"
Prints one JSON document; nothing is written to the database.
"""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from django.test import override_settings

from apps.ai.providers.deepseek_text import PRICE_PER_MILLION as DEEPSEEK_PRICE
from apps.ai.router import ModelRouter
from apps.ai.schemas import ContentBundle

CASE_PATH = Path(__file__).with_name("extraction_cases.json")


def expected_times(task, default_zone):
    zone = ZoneInfo(task.get("tz") or default_zone)
    instant = lambda key: datetime.fromisoformat(task[key]).replace(tzinfo=zone).astimezone(timezone.utc) if task.get(key) else None
    return {"due_at": instant("due_at"), "due_date": task.get("due_date"), "starts_at": instant("starts_at"), "ends_at": instant("ends_at")}


def actual_times(candidate):
    return {"due_at": candidate.due_at, "due_date": candidate.due_date.isoformat() if candidate.due_date else None,
            "starts_at": candidate.starts_at, "ends_at": candidate.ends_at}


def score_case(case, tasks, zone):
    remaining = list(tasks)
    matched = timed = 0
    for expected in case["expected"]:
        keywords = [word.casefold() for word in expected["keywords"]]
        hit = next((task for task in remaining if any(word in f"{task.title} {task.evidence_excerpt}".casefold() for word in keywords)), None)
        if hit is None:
            continue
        remaining.remove(hit)
        matched += 1
        timed += actual_times(hit) == expected_times(expected, zone)
    count_ok = len(tasks) == len(case["expected"])
    return {"matched": matched, "timed": timed, "count_ok": count_ok,
            "passed": count_ok and matched == timed == len(case["expected"])}


def evaluate(provider, fixture):
    zone, reference = fixture["planning_timezone"], datetime.fromisoformat(fixture["reference_at"])
    records, usage = [], {}
    with override_settings(AI_TEXT_PROVIDER=provider, AI_VISION_PROVIDER="placeholder"):
        router = ModelRouter()
        for case in fixture["cases"]:
            bundle = ContentBundle(subject=case["subject"], text=case["text"], attachments=[], source_label="Gmail",
                                   planning_timezone=zone, event_type="email", structured_payload=case.get("payload", {}),
                                   reference_at=reference)
            started = time.perf_counter()
            try:
                result, _, used_provider, model = router.extract(bundle)
            except Exception as exc:  # A crash is a failed case, not a failed experiment.
                records.append({"id": case["id"], "category": case["category"], "passed": False, "error": type(exc).__name__})
                continue
            for key, value in result.usage.items():
                usage[key] = usage.get(key, 0) + value
            records.append({
                "id": case["id"], "category": case["category"], "latency_ms": round((time.perf_counter() - started) * 1000),
                "decided_by": f"{used_provider}/{model}", **score_case(case, result.tasks, zone),
                "expected_tasks": len(case["expected"]),
                "actual": [{"title": task.title, **{key: (value.isoformat() if hasattr(value, "isoformat") else value)
                            for key, value in actual_times(task).items()}, "review": list(task.review_reasons)} for task in result.tasks],
            })
    return {"provider": provider, "records": records, "usage": usage, "summary": summarize(records, usage)}


def summarize(records, usage):
    ok = [record for record in records if "error" not in record]
    negatives = [record for record in ok if record["expected_tasks"] == 0]
    positives = [record for record in ok if record["expected_tasks"] > 0]
    expected_total = sum(record["expected_tasks"] for record in positives)
    summary = {
        "cases": len(records), "errors": len(records) - len(ok),
        "case_pass_rate": round(sum(record["passed"] for record in records) / len(records), 3),
        "non_task_correctly_ignored": f"{sum(not record['actual'] for record in negatives)}/{len(negatives)}",
        "task_messages_detected": f"{sum(bool(record['actual']) for record in positives)}/{len(positives)}",
        "task_recall": round(sum(record["matched"] for record in positives) / expected_total, 3) if expected_total else None,
        "time_accuracy": round(sum(record["timed"] for record in positives) / expected_total, 3) if expected_total else None,
        "exact_task_count": f"{sum(record['count_ok'] for record in ok)}/{len(ok)}",
        "median_latency_ms": sorted(record["latency_ms"] for record in ok)[len(ok) // 2] if ok else None,
    }
    if usage:
        prompt = usage.get("prompt_cache_hit_tokens", 0) + usage.get("prompt_cache_miss_tokens", 0)
        summary["cache_hit_rate"] = round(usage.get("prompt_cache_hit_tokens", 0) / prompt, 3) if prompt else None
        summary["cost_usd_peak"] = round(sum(DEEPSEEK_PRICE[key] * value for key, value in usage.items() if key in DEEPSEEK_PRICE) / 1e6, 5)
    return summary


def main(providers=("mock", "gliner", "deepseek")):
    fixture = json.loads(CASE_PATH.read_text(encoding="utf-8"))
    report = {"fixture_version": fixture["version"], "reference_at": fixture["reference_at"],
              "results": [evaluate(provider, fixture) for provider in providers]}
    json.dump(report, sys.stdout, ensure_ascii=False, indent=1)
