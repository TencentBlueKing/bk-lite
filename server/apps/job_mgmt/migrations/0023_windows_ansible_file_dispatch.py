from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


def create_inflight_gate(apps, schema_editor):
    gate_model = apps.get_model("job_mgmt", "WindowsAnsibleInflightGate")
    gate_model.objects.get_or_create(pk=1)


def remove_inflight_gate(apps, schema_editor):
    gate_model = apps.get_model("job_mgmt", "WindowsAnsibleInflightGate")
    gate_model.objects.filter(pk=1).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("job_mgmt", "0022_jobexecution_credential_actor"),
    ]

    operations = [
        migrations.CreateModel(
            name="WindowsAnsibleInflightGate",
            fields=[
                ("id", models.PositiveSmallIntegerField(primary_key=True, serialize=False)),
            ],
            options={
                "verbose_name": "Windows Ansible在途闸门",
                "verbose_name_plural": "Windows Ansible在途闸门",
                "db_table": "job_windows_ansible_inflight_gate",
            },
        ),
        migrations.CreateModel(
            name="WindowsAnsibleFileDispatch",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("target_id", models.BigIntegerField(verbose_name="目标ID")),
                ("target_key", models.CharField(max_length=128, verbose_name="目标键")),
                ("target_name", models.CharField(blank=True, default="", max_length=256, verbose_name="目标名称")),
                ("target_ip", models.CharField(blank=True, default="", max_length=128, verbose_name="目标IP")),
                ("ansible_node_id", models.CharField(blank=True, default="", max_length=128, verbose_name="Ansible执行节点")),
                ("files", models.JSONField(default=list, verbose_name="待分发文件")),
                ("target_path", models.CharField(blank=True, default="", max_length=512, verbose_name="目标路径")),
                ("overwrite", models.BooleanField(default=True, verbose_name="覆盖已存在文件")),
                ("timeout_seconds", models.PositiveIntegerField(default=600, verbose_name="单文件超时秒数")),
                ("protected", models.BooleanField(default=False, verbose_name="隐藏执行器错误正文")),
                ("file_index", models.PositiveIntegerField(default=0, verbose_name="当前文件序号")),
                ("file_results", models.JSONField(default=list, verbose_name="已完成文件结果")),
                ("reservations", models.JSONField(default=list, verbose_name="已占用的远端任务")),
                ("remote_task_id", models.CharField(blank=True, default="", max_length=128, verbose_name="当前远端任务ID")),
                ("submit_accepted", models.BooleanField(default=False, verbose_name="远端已受理当前任务")),
                ("submit_attempts", models.PositiveIntegerField(default=0, verbose_name="当前文件提交次数")),
                ("query_failures", models.PositiveIntegerField(default=0, verbose_name="连续查询失败次数")),
                ("counts_inflight", models.BooleanField(default=False, verbose_name="计入跨作业在途名额")),
                (
                    "phase",
                    models.CharField(
                        choices=[
                            ("waiting_slot", "等待在途名额"),
                            ("submitting", "提交中"),
                            ("polling", "查询中"),
                            ("done", "已完成"),
                            ("stopped", "已停止推进"),
                        ],
                        default="waiting_slot",
                        max_length=32,
                        verbose_name="阶段",
                    ),
                ),
                (
                    "pending_rpc",
                    models.CharField(
                        blank=True,
                        choices=[("", "无"), ("submit", "待提交"), ("submit_inflight", "提交已发出"), ("query", "待查询")],
                        default="",
                        max_length=32,
                        verbose_name="下一步RPC",
                    ),
                ),
                ("file_deadline_at", models.DateTimeField(blank=True, null=True, verbose_name="当前文件固定截止时间")),
                ("next_action_at", models.DateTimeField(blank=True, null=True, verbose_name="下次可推进时间")),
                ("version", models.PositiveIntegerField(default=0, verbose_name="状态版本")),
                ("started_at", models.DateTimeField(default=django.utils.timezone.now, verbose_name="目标开始时间")),
                (
                    "execution",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="windows_ansible_dispatches",
                        to="job_mgmt.jobexecution",
                        verbose_name="作业执行",
                    ),
                ),
            ],
            options={
                "verbose_name": "Windows Ansible文件分发调度",
                "verbose_name_plural": "Windows Ansible文件分发调度",
                "db_table": "job_windows_ansible_file_dispatch",
            },
        ),
        migrations.CreateModel(
            name="WindowsAnsibleDistributionBarrier",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("sync_ready", models.BooleanField(default=False, verbose_name="同步目标结果已写回")),
                (
                    "execution",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="windows_ansible_barrier",
                        to="job_mgmt.jobexecution",
                        verbose_name="作业执行",
                    ),
                ),
            ],
            options={
                "verbose_name": "Windows Ansible分发汇合",
                "verbose_name_plural": "Windows Ansible分发汇合",
                "db_table": "job_windows_ansible_dist_barrier",
            },
        ),
        migrations.AddIndex(
            model_name="windowsansiblefiledispatch",
            index=models.Index(fields=["phase", "next_action_at"], name="job_win_ansible_due_idx"),
        ),
        migrations.AddIndex(
            model_name="windowsansiblefiledispatch",
            index=models.Index(fields=["counts_inflight"], name="job_win_ansible_inflight_idx"),
        ),
        migrations.AddConstraint(
            model_name="windowsansiblefiledispatch",
            constraint=models.UniqueConstraint(fields=("execution", "target_id"), name="job_win_ansible_target_uniq"),
        ),
        migrations.RunPython(create_inflight_gate, remove_inflight_gate),
    ]
