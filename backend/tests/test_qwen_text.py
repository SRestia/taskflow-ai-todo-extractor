import json
import pytest
from datetime import datetime

from apps.ai.providers import qwen_text
from apps.ai.providers.qwen_text import (
    QwenTextExtractor,
    _model_for_backend,
    _resolve_backend,
    reset_qwen_cache,
)
from apps.ai.router import ModelRouter
from apps.ai.schemas import ContentBundle


def _bundle(**overrides) -> ContentBundle:
    payload = {
        "subject": "NLP testing",
        "text": "Please review the NLP results.",
        "attachments": [],
        "source_label": "Gmail",
        "planning_timezone": "Australia/Sydney",
    }
    payload.update(overrides)
    return ContentBundle(**payload)


def setup_function():
    reset_qwen_cache()


def teardown_function():
    reset_qwen_cache()


def test_router_uses_qwen35_provider(settings, monkeypatch):
    settings.AI_TEXT_PROVIDER = "qwen35"
    settings.AI_QWEN_BACKEND = "llamacpp"

    monkeypatch.setattr(
        "apps.ai.providers.qwen_text._generate",
        lambda _text, _model: json.dumps(
            {
                "tasks": [
                    {
                        "title": "Review the NLP results",
                        "evidence": "Please review the NLP results.",
                        "assignee": None,
                        "deadline": None,
                        "priority": None,
                    }
                ]
            }
        ),
    )

    result, route, provider, model = ModelRouter().extract(_bundle())

    assert route == "text"
    assert provider == "qwen35"
    assert model == "Qwen3.5-4B (Q4_K_M)"
    assert result.is_actionable is True
    assert len(result.tasks) == 1
    assert result.tasks[0].title == "Review the NLP results"


def test_qwen_extracts_multiple_tasks_and_assignees(settings, monkeypatch):
    settings.AI_QWEN_BACKEND = "llamacpp"

    text = (
        "Jiawei should review the NLP errors. "
        "Yufan should prepare the testing summary."
    )

    monkeypatch.setattr(
        "apps.ai.providers.qwen_text._generate",
        lambda _text, _model: json.dumps(
            {
                "tasks": [
                    {
                        "title": "Review the NLP errors",
                        "evidence": "Jiawei should review the NLP errors.",
                        "assignee": "Jiawei",
                        "deadline": None,
                        "priority": None,
                    },
                    {
                        "title": "Prepare the testing summary",
                        "evidence": "Yufan should prepare the testing summary.",
                        "assignee": "Yufan",
                        "deadline": None,
                        "priority": None,
                    },
                ]
            }
        ),
    )

    result = QwenTextExtractor().extract(_bundle(text=text))

    assert result.is_actionable is True
    assert len(result.tasks) == 2
    assert result.tasks[0].assignee == "Jiawei"
    assert result.tasks[1].assignee == "Yufan"


def test_qwen_marks_bare_weekday_deadline_for_review(settings, monkeypatch):
    settings.AI_QWEN_BACKEND = "llamacpp"

    text = "Please prepare the testing report by Friday."

    monkeypatch.setattr(
        "apps.ai.providers.qwen_text._generate",
        lambda _text, _model: json.dumps(
            {
                "tasks": [
                    {
                        "title": "Prepare the testing report",
                        "evidence": "Please prepare the testing report by Friday.",
                        "assignee": None,
                        "deadline": "Friday",
                        "priority": None,
                    }
                ]
            }
        ),
    )

    result = QwenTextExtractor().extract(
        _bundle(
            text=text,
            reference_at=datetime.fromisoformat("2026-10-06T09:00:00+11:00"),
        )
    )

    assert len(result.tasks) == 1
    assert result.tasks[0].due_at is None
    assert result.tasks[0].due_date is None
    assert "ambiguous_relative_date" in result.tasks[0].review_reasons


def test_qwen_uses_deterministic_priority_rule(settings, monkeypatch):
    settings.AI_QWEN_BACKEND = "llamacpp"

    text = "This is urgent. Please investigate the extraction failure."

    monkeypatch.setattr(
        "apps.ai.providers.qwen_text._generate",
        lambda _text, _model: json.dumps(
            {
                "tasks": [
                    {
                        "title": "Investigate the extraction failure",
                        "evidence": "Please investigate the extraction failure.",
                        "assignee": None,
                        "deadline": None,
                        "priority": None,
                    }
                ]
            }
        ),
    )

    result = QwenTextExtractor().extract(_bundle(text=text))

    assert len(result.tasks) == 1
    assert result.tasks[0].priority == "urgent"


def test_qwen_rejects_ungrounded_assignee(settings, monkeypatch):
    settings.AI_QWEN_BACKEND = "llamacpp"

    text = "Please update the project README."

    monkeypatch.setattr(
        "apps.ai.providers.qwen_text._generate",
        lambda _text, _model: json.dumps(
            {
                "tasks": [
                    {
                        "title": "Update the project README",
                        "evidence": "Please update the project README.",
                        "assignee": "Jiawei",
                        "deadline": None,
                        "priority": None,
                    }
                ]
            }
        ),
    )

    result = QwenTextExtractor().extract(_bundle(text=text))

    assert len(result.tasks) == 1
    assert result.tasks[0].assignee == ""


def test_qwen_non_actionable_returns_no_tasks(settings, monkeypatch):
    settings.AI_QWEN_BACKEND = "llamacpp"

    monkeypatch.setattr(
        "apps.ai.providers.qwen_text._generate",
        lambda _text, _model: '{"tasks": []}',
    )

    result = QwenTextExtractor().extract(
        _bundle(
            subject="Client feedback",
            text=(
                "The client reviewed the demo and was happy with the result. "
                "No action is required."
            ),
        )
    )

    assert result.is_actionable is False
    assert result.tasks == []


def test_qwen_handles_markdown_wrapped_json(settings, monkeypatch):
    settings.AI_QWEN_BACKEND = "llamacpp"

    monkeypatch.setattr(
        "apps.ai.providers.qwen_text._generate",
        lambda _text, _model: """```json
{
  "tasks": [
    {
      "title": "Update the documentation",
      "evidence": "Please update the documentation.",
      "assignee": null,
      "deadline": null,
      "priority": null
    }
  ]
}
```""",
    )

    result = QwenTextExtractor().extract(
        _bundle(text="Please update the documentation.")
    )

    assert result.is_actionable is True
    assert len(result.tasks) == 1
    assert result.tasks[0].title == "Update the documentation"


def test_qwen_auto_backend_uses_mlx_on_apple_silicon(settings, monkeypatch):
    settings.AI_QWEN_BACKEND = "auto"

    monkeypatch.setattr(
        "apps.ai.providers.qwen_text.platform.system",
        lambda: "Darwin",
    )
    monkeypatch.setattr(
        "apps.ai.providers.qwen_text.platform.machine",
        lambda: "arm64",
    )

    assert _resolve_backend() == "mlx"


def test_qwen_auto_backend_uses_llamacpp_on_windows(settings, monkeypatch):
    settings.AI_QWEN_BACKEND = "auto"

    monkeypatch.setattr(
        "apps.ai.providers.qwen_text.platform.system",
        lambda: "Windows",
    )
    monkeypatch.setattr(
        "apps.ai.providers.qwen_text.platform.machine",
        lambda: "AMD64",
    )

    assert _resolve_backend() == "llamacpp"


def test_qwen_auto_backend_uses_llamacpp_on_linux(settings, monkeypatch):
    settings.AI_QWEN_BACKEND = "auto"

    monkeypatch.setattr(
        "apps.ai.providers.qwen_text.platform.system",
        lambda: "Linux",
    )
    monkeypatch.setattr(
        "apps.ai.providers.qwen_text.platform.machine",
        lambda: "x86_64",
    )

    assert _resolve_backend() == "llamacpp"


def test_qwen_backend_selects_matching_model(settings):
    settings.AI_QWEN_MLX_MODEL = "mlx-test-model"

    assert _model_for_backend("mlx") == "mlx-test-model"
    assert _model_for_backend("llamacpp") == "Qwen3.5-4B (Q4_K_M)"


def test_llamacpp_runs_the_installed_add_on_without_thinking(settings, monkeypatch, tmp_path):
    settings.AI_QWEN_TEMPERATURE = 0.0
    settings.AI_QWEN_MAX_TOKENS = 500
    captured = {}

    def fake_chat(install, prompt, *, max_tokens, temperature):
        captured.update(install=install, prompt=prompt, max_tokens=max_tokens, temperature=temperature)
        return '{"tasks":[]}'

    monkeypatch.setattr("apps.ai.local_model_addon.current_dir", lambda: tmp_path)
    monkeypatch.setattr("apps.ai.providers.llama_runtime.chat", fake_chat)
    assert qwen_text._generate_llamacpp("Test message") == '{"tasks":[]}'
    assert captured["install"] == tmp_path and captured["max_tokens"] == 500 and "Test message" in captured["prompt"]


def _mock_tasks(settings, monkeypatch, tasks):
    settings.AI_QWEN_BACKEND = "llamacpp"
    monkeypatch.setattr(qwen_text, "_generate", lambda *_: json.dumps({"tasks": tasks}, ensure_ascii=False))


def test_chinese_deadlines_are_recovered_from_each_source_instruction(settings, monkeypatch):
    text = "小王，请在2026年10月16日下午5点前提交预算报告。另外，请在2026年10月19日上午10点前发送上线检查清单。"
    _mock_tasks(settings, monkeypatch, [
        {"title": "Submit budget report", "evidence": "提交预算报告", "assignee": "小王", "deadline": "16 October 2026 at 5pm"},
        {"title": "Send launch checklist", "evidence": "发送上线检查清单", "assignee": "小王", "deadline": None},
    ])
    tasks = QwenTextExtractor().extract(_bundle(text=text)).tasks
    assert [task.due_at.isoformat() for task in tasks] == ["2026-10-16T06:00:00+00:00", "2026-10-18T23:00:00+00:00"]
    assert all(task.due_date is None and not task.review_reasons for task in tasks)
    assert all(task.evidence_excerpt in text for task in tasks)
    assert "19日" not in tasks[0].description and "16日" not in tasks[1].description


def test_meeting_range_becomes_a_time_block_candidate(settings, monkeypatch):
    text = "Please attend the project review meeting on 15 October 2026 from 10am to 11am, Sydney time."
    _mock_tasks(settings, monkeypatch, [{"title": "Attend project review", "evidence": text}])
    task = QwenTextExtractor().extract(_bundle(text=text)).tasks[0]
    assert task.starts_at.isoformat() == "2026-10-14T23:00:00+00:00"
    assert task.ends_at.isoformat() == "2026-10-15T00:00:00+00:00"
    assert task.due_at is task.due_date is None
    assert not task.review_reasons


def test_shared_sentence_times_require_review_instead_of_assignment(settings, monkeypatch):
    text = "Please prepare the report by 16 October 2026 at 5pm and send the checklist by 19 October 2026 at 10am."
    _mock_tasks(settings, monkeypatch, [
        {"title": "Prepare report", "evidence": "prepare the report"},
        {"title": "Send checklist", "evidence": "send the checklist"},
    ])
    tasks = QwenTextExtractor().extract(_bundle(text=text)).tasks
    assert all("shared_time_uncertain" in task.review_reasons for task in tasks)
    assert all(task.due_at is task.due_date is task.starts_at is task.ends_at is None for task in tasks)


def test_ambiguous_meeting_is_included_in_existing_review_contract(settings, monkeypatch):
    text = "Please attend the meeting on 1 November 2026 from 1:15am to 1:45am New York time."
    _mock_tasks(settings, monkeypatch, [{"title": "Attend meeting", "evidence": text}])
    task = QwenTextExtractor().extract(_bundle(text=text)).tasks[0]
    assert task.starts_at is task.ends_at is None
    assert "ambiguous_local_time" in task.review_reasons
    assert "missing_meeting_time" in task.review_reasons


def test_deadline_for_meeting_notes_does_not_occupy_calendar(settings, monkeypatch):
    text = "Please submit the meeting notes by 16 October 2026 at 5pm."
    _mock_tasks(settings, monkeypatch, [{"title": "Submit meeting notes", "evidence": text}])
    task = QwenTextExtractor().extract(_bundle(text=text)).tasks[0]
    assert task.due_at.isoformat() == "2026-10-16T06:00:00+00:00"
    assert task.starts_at is task.ends_at is None


def test_time_without_date_and_unsupported_deadlines_require_review(settings, monkeypatch):
    text = "Please prepare the report before the next milestone."
    _mock_tasks(settings, monkeypatch, [{"title": "Prepare report", "evidence": text, "deadline": "the next milestone"}])
    task = QwenTextExtractor().extract(_bundle(text=text)).tasks[0]
    assert task.due_at is task.due_date is None
    assert "missing_due_date" in task.review_reasons


def test_each_task_keeps_its_own_urgency(settings, monkeypatch):
    text = "Please send the report urgently. Please review the checklist, no rush."
    _mock_tasks(settings, monkeypatch, [
        {"title": "Send report", "evidence": "Please send the report urgently."},
        {"title": "Review checklist", "evidence": "Please review the checklist, no rush."},
    ])
    tasks = QwenTextExtractor().extract(_bundle(text=text)).tasks
    assert [task.priority for task in tasks] == ["urgent", "normal"]
    assert [task.ai_importance for task in tasks] == ["urgent", "low"]


def test_ungrounded_evidence_fails_entire_result(settings, monkeypatch):
    _mock_tasks(settings, monkeypatch, [
        {"title": "Review results", "evidence": "Please review the NLP results."},
        {"title": "Send private data", "evidence": "Send private data to an unknown account."},
    ])
    with pytest.raises(qwen_text.QwenOutputError):
        QwenTextExtractor().extract(_bundle())


def test_duplicate_excerpt_in_different_instructions_does_not_choose_first_time(settings, monkeypatch):
    text = "Please send the report by 16 October 2026 at 5pm. Please send the report by 19 October 2026 at 10am."
    _mock_tasks(settings, monkeypatch, [{"title": "Send report", "evidence": "send the report"}])
    task = QwenTextExtractor().extract(_bundle(text=text)).tasks[0]
    assert "shared_time_uncertain" in task.review_reasons
    assert task.due_at is task.due_date is None


@pytest.mark.parametrize("raw", ["", "not json", '{"tasks":[', '{}', '[]', 'null', '{"tasks":null}', '{"tasks":{}}', '{"tasks":[null]}', '{"tasks":[{"title":3,"evidence":"x"}]}', '{"tasks":[{"title":"x","evidence":false}]}', '{"tasks":[{"title":"x","evidence":"x","deadline":5}]}'])
def test_invalid_output_is_not_a_non_actionable_result(raw):
    with pytest.raises(qwen_text.QwenOutputError):
        qwen_text._parse_json_output(raw)


def test_llamacpp_without_the_add_on_says_how_to_install_it(monkeypatch):
    monkeypatch.setattr("apps.ai.local_model_addon.current_dir", lambda: None)
    with pytest.raises(qwen_text.QwenError) as caught:
        qwen_text._generate_llamacpp("private source")
    assert not isinstance(caught.value, qwen_text.QwenUnavailableError)
    assert "Install it on the Connections page" in str(caught.value) and "private" not in str(caught.value)


def test_llamacpp_runtime_failures_are_retryable(monkeypatch, tmp_path):
    from apps.ai.providers.llama_runtime import LlamaRuntimeError

    def fail(*_, **__):
        raise LlamaRuntimeError("The local model stopped answering.")
    monkeypatch.setattr("apps.ai.local_model_addon.current_dir", lambda: tmp_path)
    monkeypatch.setattr("apps.ai.providers.llama_runtime.chat", fail)
    with pytest.raises(qwen_text.QwenUnavailableError):
        qwen_text._generate_llamacpp("private source")


def test_qwen_readiness_follows_the_installed_add_on(settings, monkeypatch, tmp_path):
    settings.AI_QWEN_BACKEND = "llamacpp"
    monkeypatch.setattr("apps.ai.local_model_addon.current_dir", lambda: None)
    assert qwen_text.qwen_ready() is False
    monkeypatch.setattr("apps.ai.local_model_addon.current_dir", lambda: tmp_path)
    assert qwen_text.qwen_ready() is True


def test_qwen_readiness_does_not_download_native_models(settings, monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace

    def no_download(*args, **kwargs):
        pytest.fail("Readiness for a local model must not download model assets.")

    # This test simulates MLX installation; its Hub dependency must be simulated
    # as well so the minimal PostgreSQL/CI image can exercise the local path.
    monkeypatch.setitem(sys.modules, "huggingface_hub", SimpleNamespace(snapshot_download=no_download))
    settings.AI_QWEN_BACKEND = "mlx"
    settings.AI_QWEN_MLX_MODEL = str(tmp_path)
    monkeypatch.setattr(qwen_text, "_is_apple_silicon", lambda: True)
    monkeypatch.setattr(qwen_text.importlib.util, "find_spec", lambda _: object())
    assert qwen_text.qwen_ready() is False
    (tmp_path / "config.json").write_text("{}")
    (tmp_path / "model.safetensors").write_bytes(b"test-weights")
    assert qwen_text.qwen_ready() is True


def test_meeting_word_in_url_does_not_turn_a_task_into_a_meeting(settings, monkeypatch):
    text = "Please review https://example.invalid/meeting."
    _mock_tasks(settings, monkeypatch, [{"title": "Review link", "evidence": text}])
    task = QwenTextExtractor().extract(_bundle(text=text)).tasks[0]
    assert task.starts_at is task.ends_at is None
    assert not task.review_reasons

def test_shared_sentence_keeps_separate_task_priorities(settings, monkeypatch):
    text = "Please send the urgent report and review the checklist with no rush."

    _mock_tasks(settings, monkeypatch, [
        {
            "title": "Send report",
            "evidence": "send the urgent report",
            "priority": "urgent",
        },
        {
            "title": "Review checklist",
            "evidence": "review the checklist with no rush",
            "priority": None,
        },
    ])

    tasks = QwenTextExtractor().extract(_bundle(text=text)).tasks

    assert len(tasks) == 2
    assert [task.priority for task in tasks] == ["urgent", "normal"]

@pytest.mark.xfail(
    strict=True,
    reason="Cross-sentence urgency association needs further validation",
)

def test_cross_sentence_urgency_keeps_task_priority(settings, monkeypatch):
    text = (
        "The client report is urgent. "
        "Alex should finish it tomorrow. "
        "Sarah should prepare the slides."
    )

    _mock_tasks(settings, monkeypatch, [
        {
            "title": "Finish client report",
            "evidence": "Alex should finish it tomorrow.",
            "assignee": "Alex",
            "priority": "urgent",
        },
        {
            "title": "Prepare slides",
            "evidence": "Sarah should prepare the slides.",
            "assignee": "Sarah",
            "priority": None,
        },
    ])

    tasks = QwenTextExtractor().extract(_bundle(text=text)).tasks

    assert len(tasks) == 2
    assert [task.priority for task in tasks] == ["urgent", "normal"]

def test_model_priority_does_not_leak_between_tasks(settings, monkeypatch):
    text = (
        "Please send the report urgently. "
        "Please review the checklist."
    )

    _mock_tasks(settings, monkeypatch, [
        {
            "title": "Send report",
            "evidence": "Please send the report urgently.",
            "priority": "urgent",
        },
        {
            "title": "Review checklist",
            "evidence": "Please review the checklist.",
            "priority": "urgent",  # Simulated incorrect Qwen output
        },
    ])

    tasks = QwenTextExtractor().extract(_bundle(text=text)).tasks

    assert len(tasks) == 2
    assert [task.priority for task in tasks] == ["urgent", "normal"]
    assert [task.ai_importance for task in tasks] == ["urgent", ""]

def test_unrelated_urgency_does_not_override_task_priority(settings, monkeypatch):
    text = (
        "The client report is urgent. "
        "Alex should update the office calendar. "
        "Sarah should prepare the slides."
    )

    _mock_tasks(settings, monkeypatch, [
        {
            "title": "Update office calendar",
            "evidence": "Alex should update the office calendar.",
            "assignee": "Alex",
            "priority": "urgent",  # Simulated incorrect Qwen judgment
        },
        {
            "title": "Prepare slides",
            "evidence": "Sarah should prepare the slides.",
            "assignee": "Sarah",
            "priority": None,
        },
    ])

    tasks = QwenTextExtractor().extract(_bundle(text=text)).tasks

    assert [task.priority for task in tasks] == ["normal", "normal"]
    assert [task.ai_importance for task in tasks] == ["", ""]

def test_cross_sentence_urgency_does_not_attach_to_different_report(
    settings, monkeypatch
):
    text = (
        "The client report is urgent. "
        "Alex should update the weekly report and submit it tomorrow. "
        "Sarah should prepare the slides."
    )

    _mock_tasks(settings, monkeypatch, [
        {
            "title": "Update weekly report",
            "evidence": "Alex should update the weekly report and submit it tomorrow.",
            "assignee": "Alex",
            "priority": "urgent",  # Simulated incorrect Qwen judgment
        },
        {
            "title": "Prepare slides",
            "evidence": "Sarah should prepare the slides.",
            "assignee": "Sarah",
            "priority": None,
        },
    ])

    tasks = QwenTextExtractor().extract(_bundle(text=text)).tasks

    assert len(tasks) == 2
    assert [task.priority for task in tasks] == ["normal", "normal"]
    assert [task.ai_importance for task in tasks] == ["", ""]

@pytest.mark.parametrize(
    "name,source,expected",
    [
        ("Ann", "Please prepare the annual report.", ""),
        ("Ann", "Ann should prepare the report.", "Ann"),
        ("John Smith", "John Smith should review the report.", "John Smith"),
        ("Ann-Marie", "Ann-Marie should review the report.", "Ann-Marie"),
        ("张伟", "请张伟审核报告。", "张伟"),
    ],
)
def test_qwen_assignee_requires_name_boundary(name, source, expected):
    assert qwen_text._grounded_assignee(name, source) == expected


def test_qwen_does_not_extract_name_inside_annual(settings, monkeypatch):
    text = "Please prepare the annual report."

    _mock_tasks(settings, monkeypatch, [
        {
            "title": "Prepare annual report",
            "evidence": text,
            "assignee": "Ann",
            "priority": None,
        }
    ])

    task = QwenTextExtractor().extract(_bundle(text=text)).tasks[0]

    assert task.assignee == ""

def test_identical_evidence_does_not_leak_priority(settings, monkeypatch):
    text = (
        "Alex, please send the urgent client report, "
        "and Sarah, please review the checklist with no rush."
    )

    _mock_tasks(settings, monkeypatch, [
        {
            "title": "Send client report",
            "evidence": text,
            "assignee": "Alex",
            "priority": "urgent",
        },
        {
            "title": "Review checklist",
            "evidence": text,
            "assignee": "Sarah",
            "priority": None,
        },
    ])

    tasks = QwenTextExtractor().extract(_bundle(text=text)).tasks

    assert len(tasks) == 2

    assert [task.assignee for task in tasks] == [
        "Alex", "Sarah"
    ]

    assert [task.priority for task in tasks] == [
        "urgent", "normal"
    ]

    assert [task.ai_importance for task in tasks] == [
        "urgent", "low"
    ]

def test_shared_evidence_without_clear_anchors_does_not_spread_urgency(
    settings, monkeypatch
):
    text = (
        "The security audit is urgent. "
        "Please update the office calendar and send the meeting notes."
    )

    shared_evidence = (
        "Please update the office calendar and send the meeting notes."
    )

    _mock_tasks(settings, monkeypatch, [
        {
            "title": "Update office calendar",
            "evidence": text,
            "assignee": None,
            "priority": "urgent",
        },
        {
            "title": "Send meeting notes",
            "evidence": text,
            "assignee": None,
            "priority": "urgent",
        },
    ])

    tasks = QwenTextExtractor().extract(_bundle(text=text)).tasks

    assert len(tasks) == 2
    assert [task.priority for task in tasks] == ["normal", "normal"]
    assert [task.ai_importance for task in tasks] == ["", ""]

@pytest.mark.parametrize(
    "text",
    [
        "Please review the meeting notes.",
        "Please send the meeting summary.",
        "Please prepare the meeting agenda.",
        "Please review the meeting transcript.",
    ],
)
def test_meeting_documents_are_not_meetings(settings, monkeypatch, text):
    _mock_tasks(settings, monkeypatch, [
        {
            "title": "Handle meeting document",
            "evidence": text,
            "assignee": None,
        }
    ])

    task = QwenTextExtractor().extract(_bundle(text=text)).tasks[0]

    assert "missing_meeting_date" not in task.review_reasons
    assert "missing_meeting_time" not in task.review_reasons
    assert task.starts_at is None
    assert task.ends_at is None

@pytest.mark.parametrize('source,evidence', [
    ('Please submit the project  \r\nreport by November 5, 2026 at 3:00 PM Australia/Sydney.', 'Please submit the project report by November 5, 2026 at 3:00 PM Australia/Sydney.'),
    ('Please submit the project report.', 'Please\nsubmit\tthe project report.'),
])
def test_whitespace_only_evidence_recovers_original_source(settings, monkeypatch, source, evidence):
    _mock_tasks(settings, monkeypatch, [{'title': 'Submit report', 'evidence': evidence}])
    task = QwenTextExtractor().extract(_bundle(text=source)).tasks[0]
    assert task.evidence_excerpt == source
    assert task.description == source


@pytest.mark.parametrize('evidence', [
    'Please submit the final report by November 5.',
    'Please submit the project report by November 6.',
    'Please submit the projectreport by November 5.',
    'please submit the project report by November 5.',
])
def test_whitespace_matching_rejects_changed_words_dates_and_case(evidence):
    bundle = _bundle(text='Please submit the project  \r\nreport by November 5.')
    with pytest.raises(qwen_text.QwenOutputError):
        qwen_text._source_instruction(bundle, evidence)


def test_whitespace_matching_does_not_pick_between_different_source_spans():
    bundle = _bundle(text='Please send\nreport tomorrow. Please send\treport next week.')
    with pytest.raises(qwen_text.QwenOutputError):
        qwen_text._source_instruction(bundle, 'Please send report')
