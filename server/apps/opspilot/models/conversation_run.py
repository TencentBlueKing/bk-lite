import json
import uuid

from django.conf import settings
from django.db import models

from apps.core.mixinx import EncryptMixin


class ConversationQueue(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    team_id = models.PositiveBigIntegerField()
    entry = models.CharField(max_length=8)
    target_id = models.PositiveBigIntegerField()
    session_id = models.CharField(max_length=100)
    paused = models.BooleanField(default=False)
    title = models.CharField(max_length=100, default="")
    fork_key = models.CharField(max_length=64, default="")
    fork_attachment_ids = models.JSONField(default=list)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("owner", "team_id", "entry", "target_id", "session_id"), name="opspilot_chat_scope")]


class ConversationRun(models.Model):
    class Status(models.TextChoices):
        QUEUED = "queued"
        RUNNING = "running"
        WAITING = "waiting"
        STOPPING = "stopping"
        STOPPED = "stopped"
        CANCELLED = "cancelled"
        FAILED = "failed"
        COMPLETED = "completed"

    conversation = models.ForeignKey(ConversationQueue, on_delete=models.CASCADE, related_name="runs")
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client_id = models.CharField(max_length=100)
    execution_id = models.CharField(max_length=36, unique=True, default=uuid.uuid4)
    include_children = models.BooleanField()
    message = models.TextField()
    snapshot = models.TextField()
    attachments = models.ManyToManyField("ChatAttachment", related_name="conversation_runs")
    choice = models.JSONField(default=dict)
    waiting_choice = models.CharField(max_length=128, default="")
    assistant_message_id = models.PositiveBigIntegerField(null=True)
    user_message_id = models.PositiveBigIntegerField(null=True)
    priority = models.BooleanField(default=False)
    position = models.PositiveBigIntegerField(default=0)
    steer_context = models.CharField(max_length=64, default="")
    can_replay = models.BooleanField(default=True)
    feedback = models.CharField(max_length=7, choices=[("like", "点赞"), ("dislike", "点踩")], null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.QUEUED)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("conversation", "client_id"), name="opspilot_chat_submit")]
        indexes = [
            models.Index(fields=("conversation", "status", "created_at")),
            models.Index(fields=("conversation", "position"), name="opspilot_turn_order"),
            models.Index(fields=("status", "updated_at")),
        ]

    @property
    def owner_id(self):
        return self.conversation.owner_id

    @property
    def team_id(self):
        return self.conversation.team_id

    @property
    def entry(self):
        return self.conversation.entry

    @property
    def target_id(self):
        return self.conversation.target_id

    @property
    def session_id(self):
        return self.conversation.session_id

    @property
    def payload(self):
        if not self.snapshot:
            return {}
        return json.loads(EncryptMixin.get_cipher_suite().decrypt(self.snapshot.encode()))

    @payload.setter
    def payload(self, value):
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        self.snapshot = EncryptMixin.get_cipher_suite().encrypt(encoded).decode()


class ConversationInstruction(models.Model):
    run = models.ForeignKey(ConversationRun, on_delete=models.CASCADE, related_name="instructions")
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client_id = models.CharField(max_length=100)
    message = models.TextField()
    status = models.CharField(max_length=10, default="pending")
    inline = models.BooleanField(default=False)
    snapshot = models.TextField(default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("run", "client_id"), name="opspilot_chat_steer")]


class ConversationEvent(models.Model):
    run = models.ForeignKey(ConversationRun, on_delete=models.CASCADE, related_name="events")
    event = models.JSONField()

    class Meta:
        indexes = [models.Index(fields=("run", "id"))]


class ReportDelivery(models.Model):
    """An interactive report can be republished without replaying its queries."""

    run = models.OneToOneField(ConversationRun, on_delete=models.CASCADE, primary_key=True, related_name="report_delivery")
    file_type = models.CharField(max_length=4)
    partial = models.BooleanField(default=False)
    expires_at = models.DateTimeField(db_index=True)
    draft = models.BinaryField(null=True)
