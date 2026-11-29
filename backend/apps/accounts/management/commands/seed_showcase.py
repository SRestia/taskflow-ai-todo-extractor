"""Fill a real account with realistic sample messages, extracted by the configured engine.

Messages go through the normal pipeline (EventEnvelope -> RawItem -> extraction), so with
AI_TEXT_PROVIDER=deepseek the model decides what is a task and works out the dates. Sample
items use "showcase:" event IDs and no permalink, and --remove deletes them again.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.inbox.models import RawItem
from apps.inbox.schemas import EventEnvelope
from apps.inbox.services.ingest import ingest_event
from apps.integrations.models import ConnectionStatus, SourceConnection
from apps.work.models import Task
from apps.work.services.processing import process_raw_item

PREFIX = "showcase:"

# (key, provider, event_type, hours_ago, sender name, sender email, subject, text)
MESSAGES = [
    ("assignment-report", "gmail", "email", 3, "Dr. Morgan Hale", "morgan.hale@uni.example", "Capstone – Stage 2 report due",
     "Hi team,\n\nA reminder that your Stage 2 progress report is due this Friday at 11:59pm on the course site. "
     "Please also book a 15-minute check-in with me for next Tuesday afternoon via the booking link.\n\nBest,\nMorgan"),
    ("dentist", "gmail", "email", 20, "Bright Smile Dental", "bookings@dental.example", "Appointment reminder",
     "This is a reminder of your dental check-up next Wednesday at 9:30am at 12 Example Street. "
     "Please reply to confirm or call us to reschedule."),
    ("rent", "gmail", "email", 30, "Harbour Property", "rentals@property.example", "Rent invoice – October",
     "Your rent of $500.00 for the period starting next Monday is due by next Monday. "
     "Please pay via the tenant portal. Late payments incur a fee."),
    ("group-meeting-zh", "gmail", "email", 5, "李明", "li.ming@uni.example", "周四小组会 + 分工",
     "大家好，周四下午4点在图书馆 3 楼开小组会，大概一小时。\n会前请 Shuo 把前端的演示视频录好，"
     "我来整理会议纪要。另外周日前每个人把自己负责的部分写进报告里。"),
    ("promo", "gmail", "email", 8, "Outfitters Store", "news@shop.example", "48-hour sale: 30% off outerwear",
     "Our biggest outerwear sale is here. Shop now and save 30% on jackets for 48 hours only. Unsubscribe"),
    ("otp", "gmail", "email", 1, "Example Bank", "noreply@bank.example", "Your one-time code",
     "Your one-time code is 482913. It expires in 5 minutes. Never share this code with anyone."),
    ("utility", "gmail", "email", 50, "示例能源公司", "service@energy.example", "请更新您的账户信息",
     "尊敬的客户，请在本月底前登录客户中心 → 账户 → 更新资料，补充您的联系地址，"
     "否则下期账单可能无法按时寄送。"),
    ("internship", "outlook", "email", 26, "Contoso Graduate Team", "graduates@contoso.example", "Interview invitation – Graduate Software Engineer",
     "Hi Shuo,\n\nThanks for applying. We'd like to invite you to a 45-minute technical interview on Zoom next Thursday at 2:00pm Sydney time. "
     "Please complete the short online coding assessment before then, ideally by Monday."),
    ("library", "outlook", "email", 40, "University Library", "library@uni.example", "Items due soon",
     "The following item is due back tomorrow: 'Designing Data-Intensive Applications'. Renew online or return it to the main library."),
    ("newsletter", "outlook", "email", 60, "Campus News", "news@uni.example", "This week's highlights",
     "This week's top stories: new research centre opens, campus sustainability week and more. Manage your preferences."),
    ("slack-demo", "slack", "message", 2, "Robin Example", "", "#capstone-taskflow",
     "@Shuo can you update the README with the new DeepSeek setup steps before our demo on Friday? I'll handle the slides."),
    ("slack-pr", "slack", "message", 6, "Kai Sample", "", "#capstone-taskflow",
     "Could someone review my PR for the calendar conflict check by tomorrow morning? It's blocking the merge."),
    ("zoom-standup", "zoom", "meeting_transcript", 22, "", "", "TaskFlow weekly sync",
     "Subject: TaskFlow weekly sync\n\nAlex: Let's lock the demo scope today.\nShuo: I'll finish the language switch and push it by Wednesday.\n"
     "Priya: I'll write the evaluation section. Can we all meet again next Monday at 10am to rehearse?\nAlex: Sounds good, I'll send an invite."),
]


class Command(BaseCommand):
    help = "Add (or --remove) realistic sample messages for an existing user and extract tasks from them."

    def add_arguments(self, parser):
        parser.add_argument("--user-id", type=int, required=True)
        parser.add_argument("--remove", action="store_true", help="Delete the sample messages and the tasks created only from them.")

    def handle(self, *args, user_id, remove, **options):
        user = get_user_model().objects.filter(id=user_id, is_active=True).first()
        if not user:
            raise CommandError(f"No active user {user_id}.")
        if remove:
            self.remove(user)
            return
        connections = {}
        for connection in SourceConnection.objects.filter(user=user, status=ConnectionStatus.CONNECTED).order_by("id"):
            connections[connection.provider] = connection
        now = timezone.now()
        created = skipped = 0
        for key, provider, event_type, hours_ago, name, email, subject, text in MESSAGES:
            connection = connections.get(provider)
            if not connection:
                skipped += 1
                continue
            envelope = EventEnvelope(
                event_id=f"{PREFIX}{key}", provider=provider, connection_id=connection.id, event_type=event_type,
                external_id=f"{PREFIX}{key}", conversation_id=f"{PREFIX}{key}", occurred_at=now - timedelta(hours=hours_ago),
                author={"name": name, "email": email} if name or email else {}, recipients=[], subject=subject, text=text,
                raw_payload={"showcase": True},
            )
            raw_item, is_new = ingest_event(envelope, user_id=user.id, enqueue=False)
            if is_new:
                process_raw_item(raw_item.id, user_id=user.id)
                created += 1
        tasks = Task.objects.filter(user=user, evidence__raw_item__event_id__startswith=PREFIX).distinct().count()
        self.stdout.write(self.style.SUCCESS(f"Processed {created} new sample messages ({skipped} skipped: no connected source); {tasks} sample tasks."))

    @transaction.atomic
    def remove(self, user):
        items = RawItem.objects.filter(connection__user=user, event_id__startswith=PREFIX)
        tasks = Task.objects.filter(user=user, evidence__raw_item__in=items).distinct()
        own = [task.id for task in tasks if not task.evidence.exclude(raw_item__in=items).exists()]
        Task.objects.filter(id__in=own).delete()
        count = items.count()
        items.delete()
        self.stdout.write(self.style.SUCCESS(f"Removed {count} sample messages and {len(own)} tasks."))
