"""Windows Ansible 文件分发的可恢复调度状态。

Celery ``job`` 任务只负责短提交和短查询。远端 ``task_id``、执行节点、
文件进度和截止时间落在这里，worker 重试或进程退出后都从同一条记录继续。
"""

from django.db import models
from django.utils import timezone

from apps.job_mgmt.models.execution import JobExecution


class WindowsAnsibleFileDispatch(models.Model):
    """一个执行目标上的 Windows Ansible 文件分发状态机。"""

    class Phase(models.TextChoices):
        WAITING_SLOT = "waiting_slot", "等待在途名额"
        SUBMITTING = "submitting", "提交中"
        POLLING = "polling", "查询中"
        DONE = "done", "已完成"
        STOPPED = "stopped", "已停止推进"

    class PendingRpc(models.TextChoices):
        NONE = "", "无"
        SUBMIT = "submit", "待提交"
        SUBMIT_INFLIGHT = "submit_inflight", "提交已发出"
        QUERY = "query", "待查询"

    execution = models.ForeignKey(
        JobExecution,
        on_delete=models.CASCADE,
        related_name="windows_ansible_dispatches",
        verbose_name="作业执行",
    )
    target_id = models.BigIntegerField(verbose_name="目标ID")
    target_key = models.CharField(max_length=128, verbose_name="目标键")
    target_name = models.CharField(max_length=256, blank=True, default="", verbose_name="目标名称")
    target_ip = models.CharField(max_length=128, blank=True, default="", verbose_name="目标IP")
    ansible_node_id = models.CharField(max_length=128, blank=True, default="", verbose_name="Ansible执行节点")
    files = models.JSONField(default=list, verbose_name="待分发文件")
    target_path = models.CharField(max_length=512, blank=True, default="", verbose_name="目标路径")
    overwrite = models.BooleanField(default=True, verbose_name="覆盖已存在文件")
    timeout_seconds = models.PositiveIntegerField(default=600, verbose_name="单文件超时秒数")
    protected = models.BooleanField(default=False, verbose_name="隐藏执行器错误正文")
    file_index = models.PositiveIntegerField(default=0, verbose_name="当前文件序号")
    file_results = models.JSONField(default=list, verbose_name="已完成文件结果")
    reservations = models.JSONField(default=list, verbose_name="已占用的远端任务")
    remote_task_id = models.CharField(max_length=128, blank=True, default="", verbose_name="当前远端任务ID")
    submit_accepted = models.BooleanField(default=False, verbose_name="远端已受理当前任务")
    submit_attempts = models.PositiveIntegerField(default=0, verbose_name="当前文件提交次数")
    query_failures = models.PositiveIntegerField(default=0, verbose_name="连续查询失败次数")
    counts_inflight = models.BooleanField(default=False, verbose_name="计入跨作业在途名额")
    phase = models.CharField(max_length=32, choices=Phase.choices, default=Phase.WAITING_SLOT, verbose_name="阶段")
    pending_rpc = models.CharField(max_length=32, choices=PendingRpc.choices, blank=True, default="", verbose_name="下一步RPC")
    file_deadline_at = models.DateTimeField(null=True, blank=True, verbose_name="当前文件固定截止时间")
    next_action_at = models.DateTimeField(null=True, blank=True, verbose_name="下次可推进时间")
    version = models.PositiveIntegerField(default=0, verbose_name="状态版本")
    started_at = models.DateTimeField(default=timezone.now, verbose_name="目标开始时间")

    class Meta:
        db_table = "job_windows_ansible_file_dispatch"
        verbose_name = "Windows Ansible文件分发调度"
        verbose_name_plural = verbose_name
        constraints = [
            models.UniqueConstraint(fields=["execution", "target_id"], name="job_win_ansible_target_uniq"),
        ]
        indexes = [
            models.Index(fields=["phase", "next_action_at"], name="job_win_ansible_due_idx"),
            models.Index(fields=["counts_inflight"], name="job_win_ansible_inflight_idx"),
        ]

    def __str__(self):
        return f"execution={self.execution_id} target={self.target_id} phase={self.phase}"


class WindowsAnsibleInflightGate(models.Model):
    """跨作业在途名额的串行化闸门。同一时刻只允许一个事务增减在途计数。"""

    id = models.PositiveSmallIntegerField(primary_key=True)

    class Meta:
        db_table = "job_windows_ansible_inflight_gate"
        verbose_name = "Windows Ansible在途闸门"
        verbose_name_plural = verbose_name


class WindowsAnsibleDistributionBarrier(models.Model):
    """混合目标作业的同步半区完成标记。

    异步半区先结束时不能把整单收敛掉，否则后写完的非 Windows 结果会被丢掉。
    """

    execution = models.OneToOneField(
        JobExecution,
        on_delete=models.CASCADE,
        related_name="windows_ansible_barrier",
        verbose_name="作业执行",
    )
    sync_ready = models.BooleanField(default=False, verbose_name="同步目标结果已写回")

    class Meta:
        db_table = "job_windows_ansible_dist_barrier"
        verbose_name = "Windows Ansible分发汇合"
        verbose_name_plural = verbose_name
