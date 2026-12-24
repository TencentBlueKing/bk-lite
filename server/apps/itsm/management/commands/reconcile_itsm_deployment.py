from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.itsm.flowable.client import FlowableClient, FlowableError
from apps.itsm.models import WorkflowVersion


class Command(BaseCommand):
    help = "核对丢失的 Flowable 回执。仅修复指定草稿的部署记录，不部署或发布流程。"

    def add_arguments(self, parser):
        parser.add_argument("--domain", required=True)
        parser.add_argument("--version-id", required=True, type=int)
        outcome = parser.add_mutually_exclusive_group(required=True)
        outcome.add_argument("--deployment-id", help="核对域、流程标识及 BPMN 原文后确认的部署 ID")
        outcome.add_argument("--confirmed-not-deployed", action="store_true", help="确认引擎没有执行本次部署后，允许管理员重新发布")

    @transaction.atomic
    def handle(self, *args, **options):
        domain = options["domain"]
        version = (
            WorkflowVersion.objects.select_related("workflow")
            .select_for_update()
            .filter(pk=options["version_id"], domain=domain, workflow__domain=domain, is_published=False, flowable_deployment_id="")
            .first()
        )
        if not version or not version.bpmn_xml:
            raise CommandError("指定域和版本没有待核对的部署")
        if options["confirmed_not_deployed"]:
            version.bpmn_xml = ""
        else:
            if not options["deployment_id"] or len(options["deployment_id"]) > 64:
                raise CommandError("部署 ID 无效")
            client = FlowableClient(settings.FLOWABLE_URL, settings.FLOWABLE_USER, settings.FLOWABLE_PASSWORD)
            try:
                client.definition_for_deployment(options["deployment_id"], version.workflow.key)
            except FlowableError as error:
                raise CommandError("无法确认部署对应的流程定义，保留待核对状态") from error
            version.flowable_deployment_id = options["deployment_id"]
        version.save(update_fields=["bpmn_xml", "flowable_deployment_id", "updated_at"])
        self.stdout.write(self.style.SUCCESS("已更新部署记录。请由管理员在流程设计中发布草稿。"))
