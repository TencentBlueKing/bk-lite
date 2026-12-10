"""写入 OpsPilot 使用的 kubeconfig、客户端证书与 Jenkins 凭据类型。"""

from django.core.management import BaseCommand

from apps.opspilot.services.credential_type_seed import seed_opspilot_credential_types


class Command(BaseCommand):
    help = "写入 kubeconfig、客户端证书与 Jenkins 三类内置凭据类型"

    def handle(self, *args, **options):
        seeded = seed_opspilot_credential_types()
        self.stdout.write(self.style.SUCCESS(f"OpsPilot 凭据类型已同步，共 {len(seeded)} 个"))
