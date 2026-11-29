"""Load a small set of realistic demo messages into one user's demo sources.

They go through the normal pipeline (EventEnvelope -> RawItem -> the user's own extraction
engine), so tasks, review flags and calendar blocks look exactly like synced mail. Every item is
tagged raw_payload["demo_seed"], and --remove deletes those items and the tasks made only from them.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.inbox.models import RawItem
from apps.inbox.schemas import EventEnvelope
from apps.inbox.services.ingest import ingest_event
from apps.integrations.models import ConnectionIdentity, SourceConnection
from apps.integrations.services import ensure_demo_connections
from apps.work.models import Task
from apps.work.services.duplicates import DUPLICATE_REVIEW_REASON, refresh_review

TAG = "demo_seed"


def _messages(now, zone):
    day = now.astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)

    def at(days, hour, minute=0):
        return (day + timedelta(days=days)).replace(hour=hour, minute=minute)

    def label(when):
        return f"{when:%A} {when.day} {when:%B}"

    fri, mon, wed, sat = at(1, 14), at(4, 10), at(6, 23, 59), at(2, 10)
    return [
        ("gmail", "email", "Erin Example <erin.example@northwind.example>", "Q4 client report: first draft",
         f"Hi Shuo,\n\nCould you send me the first draft of the Q4 client report by {label(mon)} 5pm? "
         "Please include the revenue chart we discussed last week.\n\nThanks,\nEmma", 3),
        ("gmail", "email", "Northwind Accounts <accounts@northwind.example>", "Invoice INV-2048 is due soon",
         f"Hello,\n\nInvoice INV-2048 for AUD 1,250 is due on {label(at(8, 0))}. Please arrange payment before then "
         "so the account stays active.\n\nNorthwind Accounts", 20),
        ("gmail", "email", "SuperMart Deals <deals@supermart.example>", "Spring sale: 40% off everything this weekend",
         "Don't miss our biggest sale of the season! 40% off everything this weekend only.\n\n"
         "You are receiving this email because you subscribed. Unsubscribe at any time.", 45),
        ("outlook", "email", "Drew Sample <drew.sample@contoso.example>", "Sprint review",
         f"Hi Shuo,\n\nCan we meet {label(fri)} from 2pm to 3pm in Room 4.12 to go through the sprint review? "
         "Please bring the demo build.\n\nCheers,\nDaniel", 60),
        ("outlook", "email", "COMP5703 Coordinator <comp5703@uni.example>", "Mandatory: lab safety module",
         f"Dear students,\n\nAll COMP5703 students must complete the online lab safety module by {label(wed)} 11:59pm. "
         "This is mandatory and needed before the final demo.\n\nRegards,\nCourse coordinator", 90),
        ("slack", "message", "Taylor Demo", "#capstone-team",
         f"@Shuo can you update the slides for the client presentation before {label(sat)} 10am? "
         "I'll handle the speaker notes.", 15),
        ("slack", "message", "Taylor Demo", "#capstone-team",
         f"硕，{label(fri).split()[0]}下午三点前把演示视频剪好发到群里，这个比较紧急。", 30),
        ("zoom", "meeting_transcript", "Zoom", "Weekly sync with client",
         "WEBVTT\n\n00:01:05.000 --> 00:01:12.000\nClient: Overall the demo looks good.\n\n"
         f"00:02:10.000 --> 00:02:24.000\nClient: Shuo, please send us the updated timeline by {label(at(5, 0))}.\n\n"
         "00:03:02.000 --> 00:03:15.000\nShuo: Sure, I will also share the test account details with your team.\n\n"
         f"00:04:40.000 --> 00:04:55.000\nClient: Let's schedule the final walkthrough for {label(mon)} 10am to 10:45am.", 120),
    ]


class Command(BaseCommand):
    help = "Load demo messages into a user's demo sources (or remove them with --remove)."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--remove", action="store_true")

    def handle(self, *args, username, remove, **options):
        user = get_user_model().objects.filter(username=username, is_active=True).first()
        if user is None:
            raise CommandError(f"No active user named {username!r}.")
        if remove:
            return self._remove(user)
        from apps.accounts.services import get_planning_timezone

        zone = ZoneInfo(get_planning_timezone(user))
        now = datetime.now(ZoneInfo("UTC"))
        demo = {c.provider: c for c in ensure_demo_connections(user) if c.identity_kind != ConnectionIdentity.PROVIDER}
        created = 0
        for index, (provider, kind, author, subject, text, minutes_ago) in enumerate(_messages(now, zone)):
            connection = demo.get(provider)
            if connection is None:
                self.stdout.write(f"skip {provider}: no demo source")
                continue
            sent = now - timedelta(minutes=minutes_ago)
            payload = {TAG: now.date().isoformat()}
            if kind == "meeting_transcript":
                payload.update({"source_kind": "cloud_transcript", "meeting_start": sent.isoformat()})
                text = f"Subject: {subject}\nRecorded at: {sent.isoformat()}\n\n{text}"
            envelope = EventEnvelope(
                event_id=f"{TAG}:{now.date().isoformat()}:{index}", provider=provider, connection_id=connection.id,
                event_type=kind, external_id=f"{TAG}-{now.date().isoformat()}-{index}", conversation_id=f"{TAG}-{index}",
                occurred_at=sent, author={"name": author}, recipients=[{"name": user.username}],
                subject=subject, text=text, attachments=[], permalink="", raw_payload=payload,
            )
            _, new = ingest_event(envelope, user_id=user.id)
            created += int(new)
        self.stdout.write(f"queued {created} demo message(s) for {username}")

    @transaction.atomic
    def _remove(self, user):
        items = RawItem.objects.filter(connection__user=user, raw_payload__has_key=TAG)
        tasks = Task.objects.filter(user=user, evidence__raw_item__in=items).distinct()
        only_demo = [task.pk for task in tasks if not task.evidence.exclude(raw_item__in=items).exists()]
        deleted_tasks = Task.objects.filter(pk__in=only_demo).delete()[0]
        deleted_items = items.delete()[0]
        # Real tasks matched against the demo ones keep a stale "possible duplicate" flag otherwise.
        flagged = Task.objects.filter(user=user, review_reasons__contains=[DUPLICATE_REVIEW_REASON])
        for task in flagged:
            refresh_review(task)
        self.stdout.write(f"removed {deleted_items} demo row(s) and {deleted_tasks} task row(s); rechecked {len(flagged)} flagged task(s)")
