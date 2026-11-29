from django.conf import settings
from django.db import models
from django.db.models.functions import Greatest, Least

from apps.inbox.models import RawItem
from apps.integrations.models import SourceConnection


class TaskStatus(models.TextChoices):
    TODO = "todo", "Todo"
    NEEDS_REVIEW = "needs_review", "Needs review"
    COMPLETED = "completed", "Completed"
    DISMISSED = "dismissed", "Dismissed"


class TaskPriority(models.TextChoices):
    URGENT = "urgent", "Urgent"
    HIGH = "high", "High"
    NORMAL = "normal", "Normal"


class TimeBlockStatus(models.TextChoices):
    PLANNED = "planned", "Planned"
    DONE = "done", "Done"
    SKIPPED = "skipped", "Skipped"


class DuplicateCandidateStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    MERGED = "merged", "Merged"
    KEPT_SEPARATE = "kept_separate", "Kept separate"
    USED_AS_UPDATE = "used_as_update", "Used as update"
    SUPERSEDED = "superseded", "Superseded"


class Task(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tasks")
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=32, choices=TaskStatus.choices, default=TaskStatus.TODO)
    is_starred = models.BooleanField(default=False)
    priority = models.CharField(max_length=32, choices=TaskPriority.choices, default=TaskPriority.NORMAL)
    ai_importance = models.CharField(max_length=16, choices=[("", "Unspecified"), ("low", "Low"), ("urgent", "Urgent")], default="", blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    assignee = models.CharField(max_length=160, blank=True)
    confidence = models.DecimalField(max_digits=3, decimal_places=2, default=0)
    created_by_ai = models.BooleanField(default=True)
    user_modified = models.BooleanField(default=False)
    merged_into = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="merged_tasks")
    review_reasons = models.JSONField(default=list, blank=True)
    # Reminders the user accepted ("keep anyway"), tied to the schedule they were accepted for.
    review_acknowledgement = models.JSONField(default=dict, blank=True)
    # When the user marked this task's important-sender reminder as seen.
    important_reminder_seen_at = models.DateTimeField(null=True, blank=True)
    time_interpretation = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["user", "status"]),
            models.Index(fields=["priority"]),
            models.Index(fields=["due_at"]),
            models.Index(fields=["due_date"], name="work_task_due_date_idx"),
        ]

    def __str__(self) -> str:
        return self.title

    def first_time_block(self):
        # Reads prefetched time_blocks; never trusts blocks owned by another account.
        blocks = [block for block in self.time_blocks.all() if block.user_id == self.user_id]
        return min(blocks, key=lambda block: block.id) if blocks else None


class TaskEvidence(models.Model):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="evidence")
    raw_item = models.ForeignKey(RawItem, on_delete=models.CASCADE, related_name="task_evidence")
    excerpt = models.TextField()
    source_label = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["task", "raw_item"], name="unique_evidence_per_task_raw_item"),
        ]
        indexes = [models.Index(fields=["source_label"])]

    def __str__(self) -> str:
        return f"{self.source_label}: {self.task_id}"


class CalendarEvent(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="calendar_events")
    source_connection = models.ForeignKey(SourceConnection, null=True, blank=True, on_delete=models.SET_NULL)
    external_id = models.CharField(max_length=160, blank=True)
    title = models.CharField(max_length=255)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    all_day = models.BooleanField(default=False)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source_connection", "external_id"],
                condition=~models.Q(external_id=""),
                name="unique_calendar_external_event",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "starts_at"]),
            models.Index(fields=["ends_at"]),
        ]

    def __str__(self) -> str:
        return self.title


class TimeBlock(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="time_blocks")
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="time_blocks")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    status = models.CharField(max_length=32, choices=TimeBlockStatus.choices, default=TimeBlockStatus.PLANNED)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["user", "starts_at"]),
            models.Index(fields=["task", "status"]),
        ]

    def __str__(self) -> str:
        return f"{self.task_id} {self.starts_at.isoformat()}"


class DuplicateCandidate(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="duplicate_candidates")
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="duplicate_matches")
    candidate_task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="duplicate_match_candidates")
    score = models.DecimalField(max_digits=4, decimal_places=3)
    reasons = models.JSONField(default=list, blank=True)
    status = models.CharField(
        max_length=32,
        choices=DuplicateCandidateStatus.choices,
        default=DuplicateCandidateStatus.PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_target = models.ForeignKey(Task, null=True, blank=True, on_delete=models.SET_NULL, related_name="resolved_duplicates")

    class Meta:
        constraints = [
            models.UniqueConstraint(Least("task", "candidate_task"), Greatest("task", "candidate_task"), name="unique_unordered_duplicate_pair"),
            models.CheckConstraint(condition=~models.Q(task=models.F("candidate_task")), name="duplicate_tasks_must_differ"),
        ]

    def __str__(self) -> str:
        return f"{self.task_id} may duplicate {self.candidate_task_id}"


class ProtectedTimeRule(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="protected_time_rules")
    weekday = models.PositiveSmallIntegerField()
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    all_day = models.BooleanField(default=False)
    label = models.CharField(max_length=80, default="Rest")
    timezone = models.CharField(max_length=64, default="Australia/Sydney")
    enabled = models.BooleanField(default=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["weekday", "all_day", "start_time", "id"]
        indexes = [models.Index(fields=["user", "weekday", "enabled"], name="work_protec_user_id_1374e4_idx")]

    def __str__(self) -> str:
        if self.all_day:
            return f"{self.get_weekday_display()} all day"
        return f"{self.get_weekday_display()} {self.start_time}-{self.end_time}"

    def get_weekday_display(self) -> str:
        return ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][self.weekday]
