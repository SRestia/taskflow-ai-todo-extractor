from dataclasses import replace
from datetime import timedelta
from io import StringIO
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.ai.email_filter import classify_email, filter_email_candidates, verified_filtering_reason, FILTER_PROVIDER, FILTER_MODEL
from apps.ai.router import ModelRouter
from apps.ai.schemas import ContentBundle, ExtractionResult, TaskCandidate


def mail(text, subject="Monthly update", **kwargs):
    return ContentBundle(subject=subject, text=text, attachments=[], source_label="Gmail", event_type="email", **kwargs)


@pytest.mark.parametrize("text,category", [
    ("Save 30% off our sale today. Unsubscribe", "promotional"),
    ("Weekly digest: latest news from our team. Manage your preferences", "newsletter"),
    ("People you may know and popular posts. Unsubscribe", "social"),
    ("本周促销享折扣。点击退订", "promotional"),
])
def test_bulk_and_content_signals_are_combined(text, category):
    result = classify_email(mail(text))
    assert result.category == category
    assert len(result.signals) >= 2


@pytest.mark.parametrize("text,subject", [
    ("Unsubscribe", "Important update"),
    ("This is an automated message. Please do not reply.", "Important"),
    ("Big sale today, buy now!", "Discount"),
    ("Invoice 123: payment due tomorrow. Discount for early payment. Unsubscribe", "Monthly statement"),
    ("Order confirmation: your purchase has shipped. Sale offer unsubscribe", "Order"),
    ("Please send me the report tomorrow. Sale offers. Unsubscribe", "Work request"),
    ("Submit the draft by Friday. Newsletter. Unsubscribe", "Assignment"),
    ("Please review the invoice. Weekly digest. Unsubscribe", "Review"),
    ("Can you prepare slides? This week's newsletter, unsubscribe below.", "Mixed mail"),
    ("请明天提交报告。促销信息，退订链接", "请处理"),
    ("Subscription renewal notice. Special offer unsubscribe", "Renewal"),
])
def test_transactional_personal_and_uncertain_mail_preserved(text, subject):
    assert classify_email(mail(text, subject)) is None


def test_provider_labels_alone_never_filter():
    assert classify_email(mail("An update for you", structured_payload={"label_ids": ["CATEGORY_PROMOTIONS"]})) is None
    assert classify_email(mail("Sale today", structured_payload={"label_ids": ["CATEGORY_PROMOTIONS"]})).category == "promotional"
    assert classify_email(mail("People you may know", structured_payload={"label_ids": ["CATEGORY_SOCIAL"]})).category == "social"
    assert classify_email(mail("Weekly digest", structured_payload={"email_delivery": {"list_unsubscribe": True}})).category == "newsletter"


@pytest.mark.parametrize("label,category", [("CATEGORY_PROMOTIONS", "promotional"), ("CATEGORY_SOCIAL", "social")])
def test_bulk_delivery_and_provider_category_cover_unfamiliar_copy(label, category):
    assert classify_email(mail("Your teammates are missing out. Unsubscribe", structured_payload={"label_ids": [label]})).category == category
    assert classify_email(mail("An update", structured_payload={"label_ids": [label], "email_delivery": {"list_id": True}})).category == category
    assert classify_email(mail("Please submit the report by Friday. Unsubscribe", structured_payload={"label_ids": [label]})) is None
    assert classify_email(mail("Invoice payment due tomorrow. Unsubscribe", structured_payload={"label_ids": [label]})) is None


def test_general_security_awareness_notification_is_not_a_task():
    assert classify_email(mail("Scammers send requests for urgent payments. Learn to spot scams.", "Reminder to Think Before You Click!")).category == "security"


def test_bulk_social_notification_count_is_not_a_personal_assignment():
    assert classify_email(mail("有动态更新等你查看：3条新通知。请勿转发这封邮件。点击退订。", "最近动态")).category == "social"
    assert classify_email(mail("Please review the report by Friday. 3 new notifications. Unsubscribe")) is None


@pytest.mark.parametrize("text,subject,category", [
    ("Your verification code is 123456", "Sign in", "verification"),
    ("验证码：123456，请完成登录验证", "登录验证", "verification"),
    ("Urgent: please review this security alert for your account.", "Action required", "security"),
    ("New login detected. Please review before tomorrow.", "Security notification", "security"),
    ("Password reset requested", "Reset", "security"),
    ("An application was authorized to access your data.", "Account access", "security"),
    ("检测到新设备登录，请确认。", "重要安全提醒", "security"),
    ("请重置你的密码。", "密码重置安全通知", "security"),
    ("You authorized an application.", "You shared some Google Account data with Zoom", "security"),
    ("Check your account activity.", "Security alert", "security"),
])
def test_account_verification_and_security_notifications_are_filtered(text, subject, category):
    assert classify_email(mail(text, subject)).category == category


@pytest.mark.parametrize("text", [
    "Please prepare the security audit report by Friday. Include analysis of recent security alerts.",
    "Can you review our password reset verification system implementation by tomorrow?",
    "请明天完成安全审计报告，包含新登录检测策略。",
    "Invoice payment due tomorrow. Sign in using your verification code to pay.",
    "本月账单请明天支付。登录时会收到验证码及安全通知。",
])
def test_security_engineering_tasks_and_bills_are_preserved(text):
    assert classify_email(mail(text)) is None


@pytest.mark.parametrize("body", [
    "Please send the report by Friday. For reference, the account email said verification code.",
    "Please complete the proposal by tomorrow. The separate account notification was a security alert.",
    "请明天提交报告。作为参考，账号邮件里有验证码。",
])
def test_independent_personal_deadline_survives_quoted_account_notification(body):
    assert classify_email(mail(body, "Project request")) is None


@pytest.mark.parametrize("text,subject", [
    ("请花点时间在新设备上设置Google应用和相关配置吧。如果您不想再收到此类电子邮件，请取消订阅。", "快在您的Windows上完成 Google 设置吧"),
    ("Get the most out of your new device. Unsubscribe", "Finish setting up Google on your Windows computer"),
    ("Your account is ready.", "Welcome to your new Google Account"),
])
def test_provider_account_setup_mail_is_filtered(text, subject):
    assert classify_email(mail(text, subject)).category == "account"


@pytest.mark.parametrize("text,subject", [
    ("Please set up the new laptop for Alice by Friday.", "IT request"),
    ("请周五前在新设备上设置VPN，并提交配置报告。", "设备配置"),
    ("Please finish setting up Google Workspace for the client and send the setup report by Friday.", "Client onboarding"),
])
def test_device_setup_work_is_preserved(text, subject):
    assert classify_email(mail(text, subject)) is None


def test_chinese_unsubscribe_footer_counts_as_bulk_delivery():
    assert classify_email(mail("本周促销享折扣。如果您不想再收到此类电子邮件，请点击这里。", "本周精选")).category == "promotional"


def test_unsubscribe_footer_candidate_is_removed():
    source = mail("Routine information.")
    footer = candidate("如果您不想再收到此类电子邮件，请")
    actual = candidate("Please reply by Friday.")
    assert filter_email_candidates(source, ExtractionResult(True, [footer, actual], "Test")).tasks == [actual]
    assert filter_email_candidates(source, ExtractionResult(True, [footer], "Test")).tasks == []


def test_generic_security_action_is_still_a_notification():
    assert classify_email(mail("Please review your login by tomorrow.", "Security alert")).category == "security"


@pytest.mark.parametrize("subject,body,category", [
    ("Student Experience Survey", "Please complete the survey and share your views for a chance to win a prize.", "survey"),
    ("Share your experience", "You're invited to participate in our voluntary survey. Prize draw available.", "survey"),
    ("We're updating our T&Cs", "Updated terms and conditions. Please don’t reply to this email. If you would like to get in touch, please send us a message.", "policy"),
    ("Privacy policy updated", "For your information. No action is required.", "policy"),
])
def test_optional_surveys_and_informational_policy_updates(subject, body, category):
    assert classify_email(mail(body, subject)).category == category


@pytest.mark.parametrize("subject,body", [
    ("Mandatory employee survey", "Please complete the required survey by Friday. Optional prize draw available."),
    ("Design request", "Please design the student survey by Friday. Participation will be voluntary."),
    ("Updated terms", "Please confirm acceptance of the updated terms and conditions by Friday."),
    ("Updated terms", "Please sign the revised terms of service."),
    ("Invoice", "Payment due tomorrow. We are updating our terms and conditions."),
    ("Optional survey", "Please complete the survey for a chance to win. Please send the report by Friday."),
    ("Policy update", "We updated the privacy policy. Please prepare the project slides."),
])
def test_required_surveys_terms_actions_and_mixed_work_are_kept(subject, body):
    assert classify_email(mail(body, subject)) is None


def candidate(text):
    return TaskCandidate(title=text, description=text, assignee="", due_at=None, starts_at=None,
                         ends_at=None, priority="normal", confidence=0.8, evidence_excerpt=text)


@pytest.mark.parametrize("provider_setting", ["mock", "gliner", "gpt"])
def test_post_model_footer_filter_is_common_to_all_providers(settings, provider_setting):
    settings.AI_TEXT_PROVIDER = provider_setting
    footer = candidate("Please don’t reply to this email.")
    contact = candidate("If you would like to get in touch, please send us a message.")
    work = candidate("Please send the report by Friday.")
    extractor = Mock(provider=provider_setting, model="test-only")
    extractor.extract.return_value = ExtractionResult(True, [footer, contact, work], "Test")
    with patch.object(ModelRouter, "_text_extractor", return_value=extractor):
        result, _, _, _ = ModelRouter().extract(mail("Please send the report by Friday. No-reply footer."))
    assert result.tasks == [work]


def test_footer_only_model_result_is_ignored_but_nonemail_unchanged():
    source = mail("Routine information.")
    extraction = ExtractionResult(True, [candidate("Please do not reply to this email.")], "Test")
    filtered = filter_email_candidates(source, extraction)
    assert not filtered.is_actionable and filtered.tasks == []
    assert "Email footer" in filtered.reasoning_summary
    assert filter_email_candidates(replace(source, event_type="message", source_label="Slack"), extraction) is extraction
    actual = candidate("Please reply by Friday.")
    assert filter_email_candidates(source, ExtractionResult(True, [actual], "Test")).tasks == [actual]


@pytest.mark.parametrize("title", ["Call Alice", "Book travel"])
def test_future_model_real_task_survives_footer_in_description(settings, title):
    settings.AI_TEXT_PROVIDER = "gpt"  # Routing spy, no real API.
    task = replace(candidate(title), description=title + ". Please do not reply to this email. If you would like to get in touch, please send us a message.", evidence_excerpt=title)
    extractor = Mock(provider="future-test", model="test-only")
    extractor.extract.return_value = ExtractionResult(True, [task], "Test")
    with patch.object(ModelRouter, "_text_extractor", return_value=extractor):
        result, _, _, _ = ModelRouter().extract(mail(title))
    assert result.tasks == [task]


def test_generic_footer_action_requires_footer_evidence():
    source = mail("Routine update")
    footer = replace(candidate("Send us a message"), evidence_excerpt="If you would like to get in touch, please send us a message.")
    actual = replace(candidate("Send us a message"), evidence_excerpt="Please send us a message by Friday.")
    result = filter_email_candidates(source, ExtractionResult(True, [footer, actual], "Test"))
    assert result.tasks == [actual]


@pytest.mark.parametrize("subject,text,category", [
    ("来看看专为你新增的内容", "Facebook 的热门动态。退订", "social"),
    ("这是为你准备的", "Facebook recommendations. Unsubscribe", "social"),
    ("Join us at Paris Fashion Week", "Discover the latest collection. Unsubscribe", "promotional"),
])
def test_synthetic_push_and_event_marketing_examples(subject, text, category):
    assert classify_email(mail(text, subject)).category == category


def test_personal_task_wins_even_with_promotion_category():
    assert classify_email(mail("Please attend our project review by Friday. Unsubscribe", "Personal invitation",
        structured_payload={"label_ids": ["CATEGORY_PROMOTIONS"]})) is None


@pytest.mark.parametrize("footer", [
    "Please do not reply to this email.",
    "Please don't reply to this message.",
    "Please don’t reply.",
    "Don't reply to this email address.",
    "请勿回复本邮件。",
    "If you would like to get in touch, please send us a message at support@example.invalid.",
    "If you have any questions, please contact us.",
    "如有任何疑问，请联系我们。",
])
def test_no_reply_and_contact_boilerplate_do_not_preserve_advertisement(footer):
    assert classify_email(mail("Sale offers. Unsubscribe.\n" + footer)).category == "promotional"


@pytest.mark.parametrize("task_request", [
    "Please reply by Friday.",
    "Please do not reply to this email. Please send the report by Friday.",
    "If you have any questions, please reply to this email by Friday.",
    "If you would like to get in touch, please send us a message before tomorrow.",
    "请勿回复本邮件。请明天提交报告。",
])
def test_actual_reply_and_task_requests_survive_footer_cleanup(task_request):
    assert classify_email(mail("Sale unsubscribe.\n" + task_request)) is None


@pytest.mark.parametrize("source,event_type", [("Slack", "message"), ("Zoom", "meeting_transcript"), ("Gmail", "message"), ("Manual", "email")])
def test_filter_is_email_specific(source, event_type):
    bundle = replace(mail("Sale newsletter unsubscribe"), source_label=source, event_type=event_type)
    assert classify_email(bundle) is None


def test_attachments_and_mixed_assignments_are_preserved():
    assert classify_email(replace(mail("Sale unsubscribe"), attachments=[{"filename": "report.pdf"}])) is None
    assert classify_email(mail("Weekly digest. Unsubscribe.\nSam: please complete the proposal by Friday.")) is None


def test_router_skips_model_and_retains_explanation():
    with patch.object(ModelRouter, "_text_extractor", side_effect=AssertionError("No model for clear bulk mail")):
        result, route, provider, model = ModelRouter().extract(mail("Sale ends today. Unsubscribe"))
    assert not result.is_actionable and result.tasks == []
    assert "Promotional email" in result.reasoning_summary and "Original email retained" in result.reasoning_summary
    assert (route, provider, model) == ("text", FILTER_PROVIDER, FILTER_MODEL)


@pytest.mark.parametrize("provider_setting", ["mock", "gliner", "gpt"])
def test_filter_is_model_independent_even_for_future_provider(settings, provider_setting):
    settings.AI_TEXT_PROVIDER = provider_setting
    with patch.object(ModelRouter, "_text_extractor", side_effect=AssertionError("Filtered before choosing a model")) as factory:
        result, _, provider, _ = ModelRouter().extract(mail("Sale offers. Unsubscribe."))
    factory.assert_not_called()
    assert not result.is_actionable and provider == FILTER_PROVIDER


@pytest.mark.parametrize("bundle", [
    mail("Invoice payment due tomorrow. Discount footer unsubscribe"),
    mail("Please reply with the project plan by Friday. Unsubscribe"),
    replace(mail("Sale newsletter unsubscribe"), source_label="Slack", event_type="message"),
])
def test_preserved_content_continues_to_selected_future_model(settings, bundle):
    settings.AI_TEXT_PROVIDER = "gpt"  # A routing spy only; no GPT SDK or API is implemented/called.
    extractor = Mock(provider="future-test-provider", model="test-only")
    extractor.extract.return_value = ExtractionResult(False, [], "test-only result")
    with patch.object(ModelRouter, "_text_extractor", return_value=extractor) as factory:
        ModelRouter().extract(bundle)
    factory.assert_called_once()
    extractor.extract.assert_called_once_with(bundle)


def test_outlook_uses_same_conservative_filter():
    assert classify_email(replace(mail("Weekly digest unsubscribe"), source_label="Outlook")).category == "newsletter"


def test_reason_ui_accepts_only_our_fixed_filter_output():
    result, _, provider, model = ModelRouter().extract(mail("Sale unsubscribe"))
    run = SimpleNamespace(provider=provider, model=model, status="succeeded", structured_output=result.to_dict())
    assert verified_filtering_reason(run) == "Promotional email"
    run.provider = "mock"
    assert verified_filtering_reason(run) is None
    run.provider = provider
    run.structured_output["reasoning_summary"] = "Arbitrary provider instructions or private content"
    assert verified_filtering_reason(run) is None


@pytest.mark.django_db
def test_filtered_ingestion_keeps_raw_item_and_reason_in_summary(demo_connections):
    from apps.inbox.schemas import EventEnvelope
    from apps.inbox.services.ingest import ingest_event
    from apps.inbox.services.status import import_summary, import_detail
    connection = next(c for c in demo_connections if c.provider == "gmail")
    envelope = EventEnvelope(event_id="bulk-mail", provider="gmail", connection_id=connection.id,
        event_type="email", external_id="bulk-mail", conversation_id="", occurred_at=timezone.now(),
        author={}, recipients=[], subject="Sale", text="Discount offers. Unsubscribe")
    raw, created = ingest_event(envelope, user_id=connection.user_id)
    raw.refresh_from_db()
    assert created and raw.processing_status == "ignored" and raw.text == envelope.text
    assert raw.task_evidence.count() == 0
    assert import_summary(raw)["filtering_reason"] == "Promotional email"
    assert import_detail(raw)["filtering_reason"] == "Promotional email"


@pytest.mark.django_db
def test_cleanup_dryrun_and_apply_protect_user_work_and_multiple_sources(demo_connections):
    from apps.audit.models import AuditEvent
    from apps.inbox.models import RawItem
    from apps.work.models import Task, TaskEvidence, TimeBlock
    connection = next(c for c in demo_connections if c.provider == "gmail")
    raw = RawItem.objects.create(connection=connection, event_id="bulk-old", external_id="bulk-old",
        event_type="email", subject="Sale", text="Big sale. Unsubscribe", occurred_at=timezone.now(), content_hash="old")
    another = RawItem.objects.create(connection=connection, event_id="other-old", external_id="other-old",
        event_type="email", subject="Project", text="Please submit the report", occurred_at=timezone.now(), content_hash="other")
    tasks = []
    for flags in ({}, {"user_modified": True}, {"created_by_ai": False}, {"status": "completed"}, {}, {}):
        task = Task.objects.create(user_id=connection.user_id, title="test", **flags)
        TaskEvidence.objects.create(task=task, raw_item=raw, excerpt="test", source_label="Gmail")
        tasks.append(task)
    TaskEvidence.objects.create(task=tasks[4], raw_item=another, excerpt="real action", source_label="Gmail")
    TimeBlock.objects.create(task=tasks[5], user_id=connection.user_id, starts_at=timezone.now(), ends_at=timezone.now() + timedelta(hours=1))
    output = StringIO()
    call_command("dismiss_filtered_email_tasks", user_id=connection.user_id, stdout=output)
    assert "mode=dry-run" in output.getvalue() and "eligible=1" in output.getvalue()
    assert Task.objects.filter(status="dismissed").count() == 0
    call_command("dismiss_filtered_email_tasks", user_id=connection.user_id, apply=True, stdout=StringIO())
    assert Task.objects.filter(status="dismissed").values_list("id", flat=True).get() == tasks[0].id
    assert RawItem.objects.filter(pk=raw.pk).exists() and raw.task_evidence.count() == 6
    assert AuditEvent.objects.get(action="email_filter_task_dismissed").metadata["before_status"] == "todo"
    call_command("dismiss_filtered_email_tasks", user_id=connection.user_id, apply=True, stdout=StringIO())
    assert AuditEvent.objects.filter(action="email_filter_task_dismissed").count() == 1


@pytest.mark.parametrize("text,subject", [
    ("Please design the new login screen by Friday.", "Design request"),
    ("请在周五前设计新登录页面", "设计任务"),
    ("Please draft the updated privacy policy for the client app before Friday.", "Client work"),
    ("Can you fix the sign-in page layout by Thursday?", "Bug"),
])
def test_work_mentioning_login_or_policy_is_not_a_notification(text, subject):
    assert classify_email(mail(text, subject)) is None


@pytest.mark.parametrize("text,subject", [
    ("We detected a new sign-in to your account from Windows. If this was you, you can ignore this email.", "Account notice"),
    ("New sign-in attempt from Chrome on Mac.", "Google"),
    ("您的账号有登录提醒：新设备登录。", "账号通知"),
])
def test_sign_in_notification_wording_is_still_filtered(text, subject):
    assert classify_email(mail(text, subject)).category == "security"


@pytest.mark.parametrize("text", [
    "Hi all, can we meet Thursday to go over the deal terms?",
    "Hi all, can we meet this week in room 204",
])
def test_list_header_and_one_generic_word_do_not_filter_discussion(text):
    assert classify_email(mail(text, "Team list", structured_payload={"email_delivery": {"list_id": True}})) is None


def test_list_header_with_marketing_phrase_or_unsubscribe_is_still_filtered():
    headers = {"email_delivery": {"list_id": True}}
    assert classify_email(mail("Flash sale: 40% off everything", structured_payload=headers)).category == "promotional"
    assert classify_email(mail("Big sale with discount prices", structured_payload=headers)).category == "promotional"
    assert classify_email(mail("Big sale today. Unsubscribe", structured_payload=headers)).category == "promotional"
