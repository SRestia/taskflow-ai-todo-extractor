"""Conservative non-actionable email classification before local model inference.

Provider categories and bulk-delivery markers are evidence, not instructions.
No single unsubscribe/automated/importance marker is enough to discard an email.
"""
import re
from dataclasses import dataclass

FILTER_PROVIDER = "email-filter"
FILTER_MODEL = "conservative-email-v1"
FILTER_REASONS = {
    "promotional": "Promotional email",
    "newsletter": "Newsletter digest",
    "social": "Social digest",
    "verification": "Verification code",
    "security": "Security notification",
    "account": "Account notification",
    "survey": "Optional survey",
    "policy": "Informational policy update",
    "footer": "Email footer",
}

UNSUBSCRIBE = re.compile(r"\bunsubscribe\b|manage (?:your )?(?:email |subscription )?preferences|取消订阅|退订|不(?:想|希望)再收到|不再接收", re.I)
PROMOTION = re.compile(
    r"\b(?:coupons?|promo codes?|promotional|special offers?|exclusive (?:offers?|deals?)|shop now|buy now|"
    r"limited[- ]time(?: offers?| only)?|flash sale|clearance sale|deals? of the day|best deals|\d+% off|"
    r"join us at [^\n.!?]{0,50}fashion week)\b|\bsave (?:up to )?\d+%|促销|优惠券|限时优惠", re.I,
)
# Single commerce words also occur in ordinary discussion ("go over the deal terms").
WEAK_PROMOTION = re.compile(r"\b(?:sale|discount|deals?|promo(?:tion)?)\b|折扣", re.I)
NEWSLETTER = re.compile(r"\b(?:newsletter|weekly digest|daily digest|monthly digest|weekly roundup|news roundup|this week['’]s (?:digest|highlights|top stories|roundup|edition|issue)|top stories|latest news)\b|每周精选|每日摘要|新闻简报|订阅简报", re.I)
BULK_HEADERS = ("list_unsubscribe", "list_id", "bulk_precedence")
SOCIAL = re.compile(r"\b(?:liked your|reacted to your|new followers?|people you may know|friend suggestions?|suggested posts?|trending posts?|popular posts?|posts? you (?:may have )?missed|your network|connection suggestions?)\b|赞了你|推荐好友|热门动态|你可能认识", re.I)
TRANSACTIONAL = re.compile(
    r"\b(?:invoice|receipt|payment (?:due|failed|received|overdue)|bill(?:ing)? (?:statement|due)|"
    r"order (?:confirmation|confirmed|number|shipped|delivered)|shipping (?:confirmation|update)|"
    r"appointment (?:confirmation|reminder)|booking (?:confirmation|reference)|"
    r"reservation (?:confirmed|confirmation)|subscription (?:renewal|expires)|"
    r"renewal (?:notice|due)|tax (?:return|payment)|legal notice)\b"
    r"|账单|发票|付款失败|应付金额|预约提醒|订单确认", re.I,
)
VERIFICATION = re.compile(r"\b(?:verification code|one[- ]time (?:password|code)|login code|sign[- ]?in code|authentication code|verify your (?:email|identity))\b|验证码|登录验证|身份验证代码", re.I)
# Notification wording, not bare "new login": "design the new login screen" is work.
SECURITY = re.compile(
    r"\b(?:security (?:alert|notice|notification)|think before you click|"
    r"new (?:sign[- ]?in|login) (?:detected|attempt|alert|notification|activity|from|to your)|"
    r"(?:sign[- ]?in|login) (?:attempt|alert|notification)|we (?:detected|noticed) (?:a |an )?(?:new|unusual|suspicious)|"
    r"if this (?:was|wasn['’]t|was not) you|unusual (?:sign[- ]?in|activity)|"
    r"password (?:reset|changed|change)|account (?:suspended|compromised)|"
    r"(?:app|application) (?:was )?(?:authorized|connected)|access (?:was )?granted to your account|"
    r"you shared (?:some )?(?:google|microsoft|slack|zoom) account data with|"
    r"(?:authorized|connected) to your (?:google|microsoft|slack|zoom|email) account)\b"
    r"|安全(?:提醒|通知|警报)|新设备登录|登录(?:提醒|通知|警报)|检测到(?:新的?|异常的?)?登录|异地登录|账号授权|账户授权|密码(?:重置|已更改)", re.I,
)
# Provider onboarding ("finish setting up Google on Windows"). A provider name is
# required: "set up the new laptop for Alice" is ordinary work.
ACCOUNT_SETUP = re.compile(
    r"\b(?:finish|complete) setting up (?:google|gmail|microsoft|outlook|windows|your new (?:device|phone|computer))\b(?! workspace)"
    r"|\bset up (?:google|gmail|microsoft|outlook)\b[^.!?\n]{0,40}\b(?:on your|device|phone|computer)\b"
    r"|\bwelcome to (?:your new )?(?:google|gmail|microsoft|outlook)(?: account)?\b"
    r"|新设备上设置\s*(?:Google|谷歌|Gmail|Microsoft|微软)|完成\s*(?:Google|谷歌|Gmail|Microsoft|微软)\s*(?:账号|帐号|账户)?\s*设置"
    r"|欢迎使用\s*(?:Google|谷歌|Gmail|Microsoft|微软|Outlook)", re.I,
)
SECURITY_WORK = re.compile(r"\b(?:security audit|security review|security assessment|security report|penetration test|threat model|security policy|incident report|audit report|verification (?:system|feature|implementation|bug))\b|安全审计|安全评估|安全报告|安全策略|渗透测试|验证码(?:功能|系统|实现|缺陷)", re.I)
NO_REPLY_TEMPLATE = re.compile(
    r"\b(?:please\s+)?(?:do not|don['’]t)\s+reply(?:\s+to\s+(?:this\s+)?(?:email|e-mail|message|address))?\b"
    r"|(?:请勿|请不要|不要)回复(?:此|本)?(?:邮件|信息|消息)?", re.I,
)
CONTACT_TEMPLATE = re.compile(
    r"\bif you (?:would like to get in touch|(?:have|need) (?:any )?(?:questions|help|assistance))"
    r"\s*[,，:]?\s*(?:then\s+)?please\s+(?:send us (?:a message|an email)|contact us|reply to this email)\b"
    r"|(?:如有|如果您有)(?:任何)?(?:疑问|问题)[，,：:]?\s*请(?:联系我们|给我们发邮件)", re.I,
)
DEADLINE = r"\b(?:by|before|due|deadline|tomorrow|today|monday|tuesday|wednesday|thursday|friday)\b"
CONTACT_DEADLINE = re.compile(DEADLINE + r"|截止|之前|明天", re.I)


def assignment_content(text):
    """Remove only conventional no-reply/contact phrases, not real reply requests."""
    text = NO_REPLY_TEMPLATE.sub("", text)

    def remove_contact(match):
        # A timed reply request is potentially real work, even with a polite
        # conditional prefix. Preserve it rather than hide it as a footer.
        tail = re.split(r"[.!?。\n]", text[match.end():match.end() + 120], maxsplit=1)[0]
        return match.group() if CONTACT_DEADLINE.search(tail) else ""

    return CONTACT_TEMPLATE.sub(remove_contact, text)
WORK_VERB = r"(?:submit|send|prepare|complete|review|approve|upload|sign|finish|deliver|respond|reply|attend|pay|provide|update)"
# Explicitly requested work ("please design ...") uses a broader vocabulary;
# unprompted imperatives keep the narrow list because marketing copy uses them.
REQUEST_VERB = (r"(?:submit|send|prepare|complete|review|approve|upload|sign|finish|deliver|respond|reply|attend|pay|provide|update|"
                r"design|draft|fix|implement|build|write(?!\s+to\s+us)|create|schedule|plan(?!\s+accordingly)|organi[sz]e)")
ZH_WORK_VERB = r"(?:提交|发送|准备|完成|审核|批准|上传|签署|支付|回复|设计|起草|修复|实现|编写|撰写|制作)"
ASSIGNMENT = re.compile(
    rf"\b(?:please|can you|could you|would you|you (?:must|need to|are required to))\b[^.!?\n]{{0,80}}\b{REQUEST_VERB}\b"
    rf"|\b{WORK_VERB}\b[^.!?\n]{{0,100}}{DEADLINE}"
    rf"|\b(?:action required|response required|assigned to you|your assignment)\b"
    rf"|请[^。！？\n]{{0,40}}{ZH_WORK_VERB}|(?:提交|完成|回复)[^。！？\n]{{0,40}}(?:截止|之前|明天)", re.I,
)
WORK_DELIVERABLE = re.compile(
    rf"\b{REQUEST_VERB}\b[^.!?\n]{{0,70}}\b(?:report|draft|proposal|slides|project|document|contract|homework|assignment|presentation|design|budget|package|application form)\b"
    rf"|{ZH_WORK_VERB}[^。！？\n]{{0,40}}(?:报告|方案|文档|作业|合同|项目|设计)", re.I,
)


def has_independent_work_assignment(text):
    # A concrete, dated work request in its own sentence survives quoted account
    # notifications elsewhere. Generic "review your login by tomorrow" does not.
    for sentence in re.split(r"[.!?。！？\n]", text):
        if (ASSIGNMENT.search(sentence) and WORK_DELIVERABLE.search(sentence)
                and CONTACT_DEADLINE.search(sentence)
                and not VERIFICATION.search(sentence) and not SECURITY.search(sentence)):
            return True
    return False


SURVEY = re.compile(r"\bsurvey\b|问卷|调查", re.I)
OPTIONAL_SURVEY = re.compile(r"\b(?:optional|voluntary|prize draw|chance to win|win a|share your (?:views|opinion|feedback|experience)|invite you|invited to participate)\b|自愿|可选|抽奖|分享(?:意见|体验)", re.I)
MANDATORY_SURVEY = re.compile(r"\b(?:mandatory|compulsory|required|assigned|you must|you need to)\b|必须|强制|必填|指派", re.I)
SURVEY_DESIGN = re.compile(r"\b(?:design|create|prepare|implement|analyse|analyze|review)\b[^.!?\n]{0,60}\bsurvey\b|(?:设计|制作|分析|审核)[^。\n]{0,30}(?:问卷|调查)", re.I)
POLICY = re.compile(r"\b(?:terms (?:and|&) conditions|terms of (?:service|use)|t&cs|privacy policy)\b|条款|隐私政策", re.I)
POLICY_UPDATE = re.compile(r"\b(?:updating|updated|changes? to|changing|revised|no action (?:is )?required|for your information)\b|更新|变更|无需操作|仅供参考", re.I)
POLICY_ACTION = re.compile(r"\b(?:please|you must|you need to|action required)\b[^.!?\n]{0,70}\b(?:accept|sign|confirm|acknowledge|agree)\b|请[^。\n]{0,40}(?:确认|签署|接受|同意)", re.I)


def optional_information(text, assignment_text):
    if SURVEY.search(text) and OPTIONAL_SURVEY.search(text):
        if MANDATORY_SURVEY.search(text) or SURVEY_DESIGN.search(text):
            return None
        other_requests = any(ASSIGNMENT.search(sentence) for sentence in re.split(r"[.!?。！？\n]", assignment_text)
                             if not SURVEY.search(sentence) and not OPTIONAL_SURVEY.search(sentence))
        if not other_requests and not has_independent_work_assignment(assignment_text):
            return EmailFilterDecision("survey", ("survey invitation", "optional participation or prize incentive"))
    if POLICY.search(text) and POLICY_UPDATE.search(text) and not POLICY_ACTION.search(assignment_text) and not ASSIGNMENT.search(assignment_text):
        return EmailFilterDecision("policy", ("policy change notice", "no independent requested action"))
    return None


def _is_provider_email(bundle):
    return bundle.event_type == "email" and bundle.source_label.casefold() in {"gmail", "outlook"}


def filter_email_candidates(bundle, result):
    """Remove footer pseudo-actions after any model; preserve independent work."""
    if not _is_provider_email(bundle):
        return result
    kept = []
    for candidate in result.tasks:
        text = "\n".join((candidate.title, candidate.description, candidate.evidence_excerpt))
        # Descriptions often include the whole email. A footer appearing only
        # there is not evidence that a real task (e.g. "Call Alice") is noise.
        title_footer = (NO_REPLY_TEMPLATE.search(candidate.title) or CONTACT_TEMPLATE.search(candidate.title)
                        or UNSUBSCRIBE.search(candidate.title))
        evidence_footer = NO_REPLY_TEMPLATE.search(candidate.evidence_excerpt) or CONTACT_TEMPLATE.search(candidate.evidence_excerpt)
        generic_contact_title = re.fullmatch(
            r"(?:please\s+)?(?:reply(?:\s+to\s+(?:this\s+)?(?:email|message))?|send us (?:a message|an email)|contact us)[.!]?",
            candidate.title.strip(), re.I,
        )
        boilerplate = title_footer or (evidence_footer and generic_contact_title)
        remaining = assignment_content(text)
        if boilerplate and not ASSIGNMENT.search(remaining) and not WORK_DELIVERABLE.search(remaining):
            continue
        kept.append(candidate)
    if len(kept) == len(result.tasks):
        return result
    from apps.ai.schemas import ExtractionResult
    summary = (result.reasoning_summary + " Email footer pseudo-actions were removed.") if kept else EmailFilterDecision("footer", ("only no-reply or conditional contact boilerplate",)).summary
    return ExtractionResult(bool(kept), kept, summary)


@dataclass(frozen=True)
class EmailFilterDecision:
    category: str
    signals: tuple[str, ...]

    @property
    def reason(self):
        return FILTER_REASONS[self.category]

    @property
    def summary(self):
        return f"{self.reason}. Skipped automatic task extraction: {', '.join(self.signals)}. Original email retained."


def classify_email(bundle):
    if not _is_provider_email(bundle):
        return None
    text = f"{bundle.subject}\n{bundle.text}"
    # TaskFlow is a task inbox: account-security and OTP notifications are
    # intentionally excluded, even if their templates say "urgent" or "review".
    # Explicit security engineering assignments are still personal work.
    assignment_text = assignment_content(text)
    if (SURVEY.search(text) and (MANDATORY_SURVEY.search(text) or SURVEY_DESIGN.search(text))) or (POLICY.search(text) and POLICY_ACTION.search(assignment_text)):
        return None
    if not TRANSACTIONAL.search(text) and not bundle.attachments:
        informational = optional_information(text, assignment_text)
        if informational:
            return informational
    security_assignment = bool(ASSIGNMENT.search(assignment_text) and SECURITY_WORK.search(text))
    if not security_assignment and not has_independent_work_assignment(assignment_text) and not TRANSACTIONAL.search(text):
        if VERIFICATION.search(text):
            return EmailFilterDecision("verification", ("account verification template",))
        if SECURITY.search(text):
            return EmailFilterDecision("security", ("account security notification template",))
        if ACCOUNT_SETUP.search(text):
            return EmailFilterDecision("account", ("provider account setup template",))
    # A real instruction anywhere in a mixed message wins over marketing signals.
    # Preserve uncertain mail for extraction/review rather than silently discarding it.
    if TRANSACTIONAL.search(text) or ASSIGNMENT.search(assignment_text) or bundle.attachments:
        return None
    payload = bundle.structured_payload
    labels = payload.get("label_ids", [])
    labels = set(labels) if isinstance(labels, list) and all(isinstance(label, str) for label in labels) else set()
    headers = payload.get("email_delivery", {})
    headers = headers if isinstance(headers, dict) else {}
    unsubscribe_text = bool(UNSUBSCRIBE.search(text))
    list_headers = any(headers.get(key) is True for key in BULK_HEADERS)
    promotions, social = "CATEGORY_PROMOTIONS" in labels, "CATEGORY_SOCIAL" in labels
    signals = [name for present, name in (
        (unsubscribe_text, "unsubscribe footer"), (list_headers, "mailing-list delivery headers"),
        (promotions, "provider promotions category"), (social, "provider social category"),
    ) if present]
    if not signals:
        return None
    bulk_delivery = unsubscribe_text or list_headers
    # Provider category plus independent bulk-delivery evidence also covers
    # unfamiliar marketing copy. Personal work/bills were protected above.
    if bulk_delivery and promotions:
        return EmailFilterDecision("promotional", tuple(signals))
    if bulk_delivery and social:
        return EmailFilterDecision("social", tuple(signals))
    # Discussion lists also carry List-Id; with only a list header, one generic
    # commerce word ("deal") is not marketing evidence.
    header_only = not (unsubscribe_text or promotions or social)
    weak_promotion = {match.group().casefold() for match in WEAK_PROMOTION.finditer(text)}
    if PROMOTION.search(text) or len(weak_promotion) >= (2 if header_only else 1):
        return EmailFilterDecision("promotional", (*signals, "commercial offer language"))
    if NEWSLETTER.search(text):
        return EmailFilterDecision("newsletter", (*signals, "newsletter/digest language"))
    if SOCIAL.search(text) or re.search(r"\d+\s*条新通知|\b\d+\s+new notifications\b", text, re.I) or (re.search(r"facebook|instagram|linkedin", text, re.I) and re.search(r"来看看专为你新增的内容|这是为你准备的", text)):
        return EmailFilterDecision("social", (*signals, "social activity digest language"))
    return None


def verified_filtering_reason(ai_run):
    """Only our completed filter output maps to a fixed safe UI label."""
    if ai_run is None or ai_run.status != "succeeded":
        return None
    if (ai_run.provider, ai_run.model) != (FILTER_PROVIDER, FILTER_MODEL) and ai_run.provider != "deepseek":
        return None
    output = ai_run.structured_output
    if not isinstance(output, dict) or output.get("is_actionable") is not False or output.get("tasks") != []:
        return None
    summary = output.get("reasoning_summary", "")
    if not isinstance(summary, str):
        return None
    return next((reason for reason in FILTER_REASONS.values() if summary.startswith(reason + ". Skipped automatic task extraction: ")), None)
