from datetime import date, datetime, timezone

import pytest

from apps.ai.providers.llm_common import LlmApiError, extraction_result
from apps.ai.schemas import ContentBundle

SENT = datetime(2026, 10, 24, 1, tzinfo=timezone.utc)


def extract(quotes, *, resolution='', review=(), kind='deadline', **times):
    bundle = ContentBundle(subject='', text=' / '.join(quotes), attachments=[], source_label='Gmail', reference_at=SENT)
    item = dict(title='Send PPT', evidence=quotes[0], kind=kind, time_evidence=quotes,
                time_resolution=resolution, time_review=list(review), **times)
    return extraction_result(bundle, {'tasks': [item]}, {}, label='Test', model='test').tasks[0]


def test_conflicting_repeated_request_clears_every_proposed_time():
    quotes = ['你明天（25号）把ppt给我', '好那记得24号给我ppt']
    task = extract(quotes, due_date='2026-10-24')
    assert 'conflicting_time_statements' in task.review_reasons
    assert not any([task.due_date, task.due_at, task.starts_at, task.ends_at])
    assert task.time_interpretation['time_conflict_evidence'] == quotes


def test_explicit_rejection_uses_replacement_and_retains_audit_quotes():
    quotes = ['你明天（25号）把ppt给我', '那不行，24号晚上（今天）就要']
    task = extract(quotes, resolution=quotes[1], due_date='2026-10-24')
    assert 'conflicting_time_statements' not in task.review_reasons
    assert task.due_date == date(2026, 10, 24)
    assert task.time_interpretation['time_resolution'] == quotes[1]
    # An explicit correction cannot justify the superseded date.
    assert 'conflicting_time_statements' in extract(quotes, resolution=quotes[1], due_date='2026-10-25').review_reasons


@pytest.mark.parametrize('second', ['Remember to send PPT on 2026-10-24.', 'Could we reschedule to 2026-10-24?', 'If needed, move it to 2026-10-24.'])
def test_reminders_questions_and_conditions_do_not_resolve(second):
    task = extract(['Send PPT on 2026-10-25.', second], resolution=second, due_date='2026-10-24')
    assert 'conflicting_time_statements' in task.review_reasons
    assert task.due_date is None


@pytest.mark.parametrize('quotes', [
    ['Send PPT tomorrow.', 'Send PPT today.'],
    ['Send PPT on 2026-10-25 at 3pm.', 'Send PPT on 2026-10-25 at 5pm.'],
    ['Send PPT on 2026-10-25 / remember 2026-10-24.'],
])
def test_dates_and_clocks_are_compared_even_when_model_missed_review(quotes):
    assert 'conflicting_time_statements' in extract(quotes, due_date='2026-10-25').review_reasons


def test_refinement_same_instant_and_unrelated_task_dates_are_not_conflicts():
    for quotes in [
        ['Send PPT on 2026-10-25.', 'Send PPT on 2026-10-25 at 3pm.'],
        ['Send PPT on 2026-10-25 at 3pm UTC.', 'Send PPT on 2026-10-26 at 2am Sydney time.'],
    ]:
        assert 'conflicting_time_statements' not in extract(quotes, due_date='2026-10-25').review_reasons
    bundle = ContentBundle(subject='', text='Send PPT on 2026-10-25. Pay invoice on 2026-10-24.', attachments=[], source_label='Gmail', reference_at=SENT)
    items = [dict(title=q, evidence=q, time_evidence=[q], due_date=d, kind='deadline') for q, d in [('Send PPT on 2026-10-25.', '2026-10-25'), ('Pay invoice on 2026-10-24.', '2026-10-24')]]
    result = extraction_result(bundle, {'tasks': items}, {}, label='Test', model='test')
    assert len(result.tasks) == 2 and not any(t.review_reasons for t in result.tasks)


def test_conflicting_meeting_has_no_block_or_prefilled_start():
    task = extract(['Meet on 2026-10-25 at 3-4pm.', 'Meet on 2026-10-26 at 3-4pm.'], kind='meeting', starts_at='2026-10-25T15:00', ends_at='2026-10-25T16:00')
    assert 'missing_meeting_time' in task.review_reasons
    assert task.starts_at is None and task.ends_at is None and task.due_date is None
    assert 'proposed_starts_at' not in task.time_interpretation
    valid = extract(['Meet on 2026-10-25 at 3-4pm.'], kind='meeting', starts_at='2026-10-25T15:00', ends_at='2026-10-25T16:00')
    assert not valid.review_reasons and valid.starts_at and valid.ends_at


def test_semantic_conflict_is_kept_even_when_parser_cannot_read_the_dates():
    task = extract(['Send it before the conference.', 'Send it after the conference.'], review=['conflicting_time_statements'])
    assert 'conflicting_time_statements' in task.review_reasons
    assert len(task.time_interpretation['time_conflict_evidence']) == 2


@pytest.mark.parametrize('fields', [{'time_evidence': 'invented'}, {'time_evidence': ['invented']}, {'time_resolution': 'Correction: send it today.'}])
def test_invalid_or_ungrounded_claims_fail_instead_of_accepting_a_date(fields):
    bundle = ContentBundle(subject='', text='Send PPT tomorrow.', attachments=[], source_label='Gmail', reference_at=SENT)
    with pytest.raises(LlmApiError):
        extraction_result(bundle, {'tasks': [dict(title='Send PPT', evidence=bundle.text, **fields)]}, {}, label='Test', model='test')


def test_conflict_is_persisted_and_manual_confirmation_clears_it(demo_user, api_client):
    from apps.work.models import Task, TimeBlock
    candidate = extract(['你明天（25号）把ppt给我', '好那记得24号给我ppt'], due_date='2026-10-24')
    task = Task.objects.create(user=demo_user, title=candidate.title, status='needs_review',
                               review_reasons=list(candidate.review_reasons), time_interpretation=candidate.time_interpretation)
    response = api_client.get(f'/api/v1/tasks/{task.id}/')
    assert response.status_code == 200
    assert response.json()['status'] == 'needs_review'
    assert response.json()['time_interpretation']['time_conflict_evidence'] == candidate.time_interpretation['time_conflict_evidence']
    assert not TimeBlock.objects.filter(task=task).exists()
    response = api_client.patch(f'/api/v1/tasks/{task.id}/', {'due_date': '2026-10-24'}, format='json')
    assert response.status_code == 200
    data = response.json()
    assert 'conflicting_time_statements' not in data['review_reasons']
    assert data['status'] == 'todo'
    assert data['time_interpretation']['timezone_basis'] == 'user_confirmed'
    assert data['time_interpretation']['previous_interpretation']['time_conflict_evidence']


def test_local_qwen_retains_conflict_and_explicit_correction():
    from apps.ai.providers.qwen_text import _to_candidate
    for last, correction in [('好那记得24号给我ppt', ''), ('那不行，24号晚上（今天）就要', '那不行，24号晚上（今天）就要')]:
        quotes = ['你明天（25号）把ppt给我', last]
        bundle = ContentBundle(subject='', text=' / '.join(quotes), attachments=[], source_label='Gmail', reference_at=SENT)
        task = _to_candidate(bundle, dict(title='Send PPT', evidence=quotes[0], time_evidence=quotes, time_resolution=correction), quotes[0], False, True)
        assert ('conflicting_time_statements' in task.review_reasons) == (not correction)
        assert task.due_date == (date(2026, 10, 24) if correction else None)


def test_explicit_clock_correction_checks_new_quote_not_superseded_clock():
    quotes = ['Send PPT on 2026-10-25 at 3pm.', 'Correction: send PPT on 2026-10-24 at 5pm.']
    task = extract(quotes, resolution=quotes[1], due_at='2026-10-24T17:00')
    assert not task.review_reasons
    assert task.due_at == datetime(2026, 10, 24, 6, tzinfo=timezone.utc)


def test_relative_day_shorthand_across_month_boundary_is_not_conflict():
    from apps.ai.time_conflicts import inspect_claims
    assert inspect_claims(['明天（1号）给我ppt', '明天给我ppt'], '', 'Australia/Sydney', datetime(2026, 10, 31, 1, tzinfo=timezone.utc)) == (False, '')


@pytest.mark.django_db(transaction=True)
def test_conflicting_meeting_through_authenticated_ingestion_has_one_review_task(settings, api_client, monkeypatch):
    import json
    from uuid import uuid4
    from apps.ai.providers import qwen_text
    from apps.inbox.models import RawItem
    from apps.work.models import Task, TimeBlock
    settings.AI_TEXT_PROVIDER = 'qwen35'
    settings.AI_QWEN_BACKEND = 'llamacpp'
    settings.CELERY_TASK_ALWAYS_EAGER = True
    quotes = ['Meet on 2026-10-25 at 3-4pm.', 'Remember our meeting on 2026-10-24 at 3-4pm.']
    monkeypatch.setattr(qwen_text, '_generate', lambda *_: json.dumps({'tasks': [dict(title='Attend meeting', evidence=quotes[0], time_evidence=quotes, time_conflict=True)]}))
    result = api_client.post('/api/v1/import/text/', {'source_type': 'email', 'subject': 'Synthetic conflict regression', 'content': ' '.join(quotes), 'content_format': 'text', 'request_id': str(uuid4())}, format='json')
    assert result.status_code == 201
    assert result.data['processing_status'] == 'processed'
    task = Task.objects.get()
    assert task.status == 'needs_review' and 'conflicting_time_statements' in task.review_reasons
    assert task.evidence.get().raw_item_id == result.data['raw_item_id']
    assert RawItem.objects.count() == 1 and not TimeBlock.objects.exists()
    assert task.due_at is None and task.due_date is None


def test_history_can_explain_conflict_but_cannot_create_a_task():
    current = 'Remember to send PPT on 2026-10-24.'
    history = 'Send PPT on 2026-10-25.'
    bundle = ContentBundle(subject='', text=current, quoted_context=history, attachments=[], source_label='Gmail', reference_at=SENT)
    result = extraction_result(bundle, {'tasks': [dict(title='Send PPT', evidence=current, time_evidence=[current, history], due_date='2026-10-24'), dict(title='Old request', evidence=history, due_date='2026-10-25')]}, {}, label='Test', model='test')
    assert len(result.tasks) == 1
    assert 'conflicting_time_statements' in result.tasks[0].review_reasons
    assert result.tasks[0].due_date is None


def test_history_relative_time_never_uses_current_reply_timestamp():
    from apps.ai.time_conflicts import inspect_claims
    # Yesterday's "tomorrow" can be today's "today": not a deterministic conflict.
    old = 'Send PPT tomorrow.'
    assert inspect_claims(['Send PPT today.', old], '', 'Australia/Sydney', SENT, historical_quotes=[old]) == (False, '')


def test_same_instant_with_different_civil_dates_inside_one_quote_is_not_conflict():
    quote = 'Send PPT by 2026-10-25T15:00+00:00 / 2026-10-26T02:00+11:00.'
    task = extract([quote], due_at='2026-10-26T02:00')
    assert 'conflicting_time_statements' not in task.review_reasons


def test_correction_does_not_settle_a_later_contradictory_reminder():
    quotes = ['Send PPT on 2026-10-25.', 'Correction: send PPT on 2026-10-24.', 'Remember to send PPT on 2026-10-26.']
    task = extract(quotes, resolution=quotes[1], due_date='2026-10-24')
    assert 'conflicting_time_statements' in task.review_reasons
    assert task.due_date is None
